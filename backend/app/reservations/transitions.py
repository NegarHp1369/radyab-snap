"""Shared writes for reservation changes. The calling service owns the transaction."""

import hashlib
import json
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.service import invalid_credentials
from app.models import Case, CaseEvent, Item, Message, User

type Transition = Literal["reserved", "cancelled"]
PUBLIC_MESSAGES = {
    "reserved": "یک وسیله برای شما رزرو شد.",
    "cancelled": "رزرو وسیله لغو شد.",
}
KEY_CONFLICT = "Idempotency key conflict"


def request_fingerprint(path: str, payload: BaseModel) -> str:
    normalized = json.dumps(
        ["POST", path, payload.model_dump()], sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(normalized.encode()).hexdigest()


async def lock_active_operator(db: AsyncSession, operator_id: int) -> None:
    active = await db.scalar(
        select(User.id)
        .where(User.id == operator_id, User.is_active.is_(True), User.role == "operator")
        .with_for_update(read=True)
    )
    if active is None:
        raise invalid_credentials()


async def previous_transition(
    db: AsyncSession, operator_id: int, kind: Transition, request_id: UUID, request_hash: str
) -> CaseEvent | None:
    # Read after locking the case so a simultaneous retry sees the committed event.
    previous = await db.scalar(
        select(CaseEvent).where(
            CaseEvent.actor_id == operator_id,
            CaseEvent.kind == kind,
            CaseEvent.request_id == request_id,
        )
    )
    if previous is not None and previous.request_hash != request_hash:
        raise HTTPException(409, KEY_CONFLICT)
    return previous


async def record_transition(
    db: AsyncSession,
    case: Case,
    item: Item,
    *,
    kind: Transition,
    reservation_id: int,
    operator_id: int,
    request_id: UUID,
    request_hash: str,
) -> None:
    """The case lock serializes message sequence numbers and version updates."""
    event_id = await db.scalar(
        insert(CaseEvent)
        .values(
            case_id=case.id,
            reservation_id=reservation_id,
            actor_id=operator_id,
            kind=kind,
            request_id=request_id,
            request_hash=request_hash,
        )
        .on_conflict_do_nothing(
            index_elements=[CaseEvent.actor_id, CaseEvent.kind, CaseEvent.request_id]
        )
        .returning(CaseEvent.id)
    )
    if event_id is None:
        # The same key raced on a different case. Roll back this transaction.
        raise HTTPException(409, KEY_CONFLICT)

    last = await db.scalar(select(func.max(Message.seq_no)).where(Message.case_id == case.id))
    db.add(
        Message(
            case_id=case.id,
            event_id=event_id,
            seq_no=(last or 0) + 1,
            sender="system",
            body=PUBLIC_MESSAGES[kind],
            status="complete",
            finished_at=datetime.now(UTC),
        )
    )
    case.version += 1
    case.chat_version += 1
    item.version += 1
