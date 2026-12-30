import hashlib
import json
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, JsonValue, RootModel
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.schemas import Identity
from app.accounts.service import invalid_credentials
from app.models import Case, CaseEvent, User

INVALID_INPUT = "Invalid acceptance input"
KEY_CONFLICT = "Idempotency key conflict"


class AcceptBody(RootModel[dict[str, JsonValue]]):
    """Acceptance takes no editable fields. Omit the body or send an empty object."""


class AcceptResult(BaseModel):
    case_id: int
    status: Literal["in_progress"] = "in_progress"
    operator_id: int


class AcceptError(BaseModel):
    detail: str


async def _replay(
    db: AsyncSession, operator_id: int, case_id: int, request_id: UUID, request_hash: str
) -> AcceptResult | None:
    event = await db.scalar(
        select(CaseEvent).where(
            CaseEvent.actor_id == operator_id,
            CaseEvent.kind == "accepted",
            CaseEvent.request_id == request_id,
        )
    )
    if event is None:
        return None
    if event.case_id != case_id or event.request_hash != request_hash:
        raise HTTPException(409, KEY_CONFLICT)
    current = await db.scalar(
        select(Case.operator_id).where(Case.id == case_id).with_for_update(read=True)
    )
    if current != operator_id or event.new_operator_id != operator_id:
        raise HTTPException(403, "Forbidden")
    return AcceptResult(case_id=event.case_id, operator_id=event.new_operator_id)


async def accept_case(
    db: AsyncSession,
    operator: Identity,
    case_id: int,
    request_id: UUID,
    body: AcceptBody | None,
) -> AcceptResult:
    payload = body.root if body else {}
    normalized = json.dumps(
        ["POST", f"/api/v1/cases/{case_id}/accept", case_id, payload],
        sort_keys=True,
        separators=(",", ":"),
    )
    request_hash = hashlib.sha256(normalized.encode()).hexdigest()

    async with db.begin():
        # Authentication's read transaction has ended. Keep this account active for the write.
        active = await db.scalar(
            select(User.id)
            .where(User.id == operator.id, User.is_active.is_(True), User.role == "operator")
            .with_for_update(read=True)
        )
        if active is None:
            raise invalid_credentials()
        previous = await _replay(db, operator.id, case_id, request_id, request_hash)
        if previous is not None:
            return previous
        if payload:
            raise HTTPException(422, INVALID_INPUT)

        claimed = await db.scalar(
            update(Case)
            .where(Case.id == case_id, Case.status == "waiting", Case.operator_id.is_(None))
            .values(status="in_progress", operator_id=operator.id, version=Case.version + 1)
            .returning(Case.id)
        )
        if claimed is None:
            # A matching concurrent request may have committed while UPDATE waited.
            previous = await _replay(db, operator.id, case_id, request_id, request_hash)
            if previous is not None:
                return previous
            if await db.scalar(select(Case.id).where(Case.id == case_id)) is None:
                raise HTTPException(404, "Case not found")
            raise HTTPException(409, "Case is no longer available")

        event_id = await db.scalar(
            insert(CaseEvent)
            .values(
                case_id=claimed,
                actor_id=operator.id,
                new_operator_id=operator.id,
                kind="accepted",
                request_id=request_id,
                request_hash=request_hash,
            )
            .on_conflict_do_nothing(
                index_elements=[CaseEvent.actor_id, CaseEvent.kind, CaseEvent.request_id]
            )
            .returning(CaseEvent.id)
        )
        if event_id is None:
            # Two different cases can win their row updates under one key. Undo this one.
            raise HTTPException(409, KEY_CONFLICT)
    return AcceptResult(case_id=claimed, operator_id=operator.id)
