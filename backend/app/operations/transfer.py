"""Transfer ownership without changing the public conversation or reservation."""

from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.schemas import Identity
from app.models import Case, CaseEvent, User
from app.reservations.transitions import KEY_CONFLICT, lock_active_operator, request_fingerprint


class TransferTarget(BaseModel):
    id: int
    display_name: str


class TransferInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    operator_id: int = Field(gt=0, lt=2**63)
    version: int = Field(ge=0, lt=2**63)


class TransferResult(BaseModel):
    """Receipt for the original transition, even if the case was transferred again."""

    case_id: int
    operator_id: int
    status: Literal["in_progress"] = "in_progress"


def _targets(actor_id: int):
    return select(User.id, User.display_name).where(
        User.role == "operator", User.is_active.is_(True), User.id != actor_id
    )


async def eligible_operators(db: AsyncSession, operator: Identity) -> list[TransferTarget]:
    rows = await db.execute(_targets(operator.id).order_by(User.display_name, User.id))
    return [TransferTarget(id=row.id, display_name=row.display_name) for row in rows]


async def transfer_case(
    db: AsyncSession,
    operator: Identity,
    case_id: int,
    request_id: UUID,
    payload: TransferInput,
) -> TransferResult:
    fingerprint = request_fingerprint(f"/api/v1/cases/{case_id}/transfer", payload)
    async with db.begin():
        # Shared account locks precede the same case lock used by replies and reservations.
        await lock_active_operator(db, operator.id)
        target = await db.scalar(
            _targets(operator.id).where(User.id == payload.operator_id).with_for_update(read=True)
        )
        case = await db.scalar(select(Case).where(Case.id == case_id).with_for_update())

        # After any wait, the active actor may read only their own exact transfer receipt.
        previous = await db.scalar(
            select(CaseEvent).where(
                CaseEvent.actor_id == operator.id,
                CaseEvent.kind == "transferred",
                CaseEvent.request_id == request_id,
            )
        )
        if previous is not None:
            if previous.case_id != case_id or previous.request_hash != fingerprint:
                raise HTTPException(409, KEY_CONFLICT)
            return TransferResult(case_id=previous.case_id, operator_id=previous.new_operator_id)

        if case is None:
            raise HTTPException(404, "Case not found")
        if case.status != "in_progress":
            raise HTTPException(409, "Case is not in progress")
        if case.operator_id != operator.id:
            raise HTTPException(403, "Forbidden")
        if case.version != payload.version:
            raise HTTPException(409, "Case version conflict")
        if target is None:
            raise HTTPException(422, "Invalid transfer target")

        case.operator_id = target
        case.version += 1
        await db.flush()
        event_id = await db.scalar(
            insert(CaseEvent)
            .values(
                case_id=case_id,
                actor_id=operator.id,
                kind="transferred",
                new_operator_id=target,
                request_id=request_id,
                request_hash=fingerprint,
            )
            .on_conflict_do_nothing(
                index_elements=[CaseEvent.actor_id, CaseEvent.kind, CaseEvent.request_id]
            )
            .returning(CaseEvent.id)
        )
        if event_id is None:
            # One key raced on different case locks. Undo this assignment as well.
            raise HTTPException(409, KEY_CONFLICT)
    return TransferResult(case_id=case_id, operator_id=target)
