"""Shared writes for reservation changes. The calling service owns the transaction."""

import hashlib
import json
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.service import invalid_credentials
from app.models import Case, CaseEvent, Item, Message, Reservation, User

type ReservationEnd = Literal["cancelled", "delivered"]
type Transition = Literal["reserved"] | ReservationEnd
type EventKind = Transition | Literal["closed"]
PUBLIC_MESSAGES = {
    "reserved": "یک وسیله برای شما رزرو شد.",
    "cancelled": "رزرو وسیله لغو شد.",
    "delivered": "وسیله به شما تحویل داده شد.",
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
    db: AsyncSession, operator_id: int, kind: EventKind, request_id: UUID, request_hash: str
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


async def record_case_event(
    db: AsyncSession,
    *,
    case_id: int,
    kind: EventKind,
    reservation_id: int | None,
    operator_id: int,
    request_id: UUID,
    request_hash: str,
) -> int:
    event_id = await db.scalar(
        insert(CaseEvent)
        .values(
            case_id=case_id,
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
    return event_id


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
    event_id = await record_case_event(
        db,
        case_id=case.id,
        kind=kind,
        reservation_id=reservation_id,
        operator_id=operator_id,
        request_id=request_id,
        request_hash=request_hash,
    )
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


async def finish_reservation(
    db: AsyncSession,
    *,
    operator_id: int,
    reservation_id: int,
    kind: ReservationEnd,
    request_id: UUID,
    request_hash: str,
    cancel_reason: str | None = None,
) -> int:
    """Cancel or deliver the exact reservation within the caller's transaction."""
    # Match creation's lock order: account, case, root item, then the exact reservation.
    await lock_active_operator(db, operator_id)
    target = (
        await db.execute(
            select(Case, Reservation.item_id)
            .join(Reservation, Reservation.case_id == Case.id)
            .where(Reservation.id == reservation_id)
            .with_for_update(of=Case)
        )
    ).one_or_none()
    previous = await previous_transition(db, operator_id, kind, request_id, request_hash)
    if target is None:
        raise HTTPException(404, "Reservation not found")
    case, item_id = target
    if case.operator_id != operator_id:
        raise HTTPException(403, "Forbidden")
    if previous is not None:
        # A successful delivery already closed the case. Recheck access, not the old state.
        return previous.reservation_id
    if case.status != "in_progress":
        raise HTTPException(409, "Case is not in progress")

    item, ended_at = await end_active_reservation(
        db,
        case_id=case.id,
        item_id=item_id,
        reservation_id=reservation_id,
        operator_id=operator_id,
        kind=kind,
        cancel_reason=cancel_reason,
    )
    if kind == "delivered":
        case.status = "closed"
        case.closed_at = ended_at

    await record_transition(
        db,
        case,
        item,
        kind=kind,
        reservation_id=reservation_id,
        operator_id=operator_id,
        request_id=request_id,
        request_hash=request_hash,
    )
    return reservation_id


async def end_active_reservation(
    db: AsyncSession,
    *,
    case_id: int,
    item_id: int,
    reservation_id: int,
    operator_id: int,
    kind: ReservationEnd,
    cancel_reason: str | None = None,
) -> tuple[Item, datetime]:
    """The caller holds the case lock and owns the events and version changes."""
    item = await db.scalar(select(Item).where(Item.id == item_id).with_for_update())
    if item is None or item.merged_into_id is not None:
        raise HTTPException(409, "Reservation item is no longer the root")

    # UPDATE takes the final row lock and rechecks the active state after waiting.
    ended_at = await db.scalar(
        update(Reservation)
        .where(
            Reservation.id == reservation_id,
            Reservation.case_id == case_id,
            Reservation.item_id == item.id,
            Reservation.status == "active",
        )
        .values(
            status=kind,
            ended_by=operator_id,
            ended_at=func.greatest(Reservation.reserved_at, func.clock_timestamp()),
            cancel_reason=cancel_reason,
        )
        .returning(Reservation.ended_at)
    )
    if ended_at is None:
        raise HTTPException(409, "Reservation is no longer active")
    return item, ended_at
