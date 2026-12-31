import hashlib
import json
from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.schemas import Identity
from app.accounts.service import invalid_credentials
from app.models import Case, CaseEvent, Item, Message, Reservation, User

from .schemas import ReserveItemInput, ReserveItemResult

KEY_CONFLICT = "Idempotency key conflict"


async def _record_reservation(
    db: AsyncSession,
    case: Case,
    item: Item,
    operator_id: int,
    reason: str,
    request_id: UUID,
    request_hash: str,
) -> ReserveItemResult:
    """The caller holds the case and root item locks until the transaction ends."""
    # Both partial unique indexes apply: a live item and a live case must each be unique.
    reservation_id = await db.scalar(
        insert(Reservation)
        .values(
            case_id=case.id,
            item_id=item.id,
            reserved_by=operator_id,
            status="active",
            reserve_reason=reason,
        )
        .on_conflict_do_nothing()
        .returning(Reservation.id)
    )
    if reservation_id is None:
        raise HTTPException(409, "Item or case already reserved or delivered")

    event_id = await db.scalar(
        insert(CaseEvent)
        .values(
            case_id=case.id,
            reservation_id=reservation_id,
            actor_id=operator_id,
            kind="reserved",
            request_id=request_id,
            request_hash=request_hash,
        )
        .on_conflict_do_nothing(
            index_elements=[CaseEvent.actor_id, CaseEvent.kind, CaseEvent.request_id]
        )
        .returning(CaseEvent.id)
    )
    if event_id is None:
        # The same key raced on a different case. Roll back the provisional reservation.
        raise HTTPException(409, KEY_CONFLICT)

    last = await db.scalar(select(func.max(Message.seq_no)).where(Message.case_id == case.id))
    db.add(
        Message(
            case_id=case.id,
            event_id=event_id,
            seq_no=(last or 0) + 1,
            sender="system",
            body="یک وسیله برای شما رزرو شد.",
            status="complete",
            finished_at=datetime.now(UTC),
        )
    )
    case.version += 1
    case.chat_version += 1
    item.version += 1
    return ReserveItemResult(reservation_id=reservation_id)


async def reserve_item(
    db: AsyncSession,
    operator: Identity,
    item_id: int,
    request_id: UUID,
    payload: ReserveItemInput,
) -> ReserveItemResult:
    normalized = json.dumps(
        ["POST", f"/api/v1/items/{item_id}/reservations", payload.model_dump()],
        sort_keys=True,
        separators=(",", ":"),
    )
    request_hash = hashlib.sha256(normalized.encode()).hexdigest()

    async with db.begin():
        # Lock order: active account (shared), case, then root item.
        active = await db.scalar(
            select(User.id)
            .where(User.id == operator.id, User.is_active.is_(True), User.role == "operator")
            .with_for_update(read=True)
        )
        if active is None:
            raise invalid_credentials()

        case = await db.scalar(select(Case).where(Case.id == payload.case_id).with_for_update())
        # A concurrent identical request has committed by the time we acquire its case lock.
        previous = await db.scalar(
            select(CaseEvent).where(
                CaseEvent.actor_id == operator.id,
                CaseEvent.kind == "reserved",
                CaseEvent.request_id == request_id,
            )
        )
        if previous is not None and previous.request_hash != request_hash:
            raise HTTPException(409, KEY_CONFLICT)
        if case is None:
            raise HTTPException(404, "Case not found")
        if case.operator_id != operator.id:
            raise HTTPException(403, "Forbidden")
        if previous is not None:
            return ReserveItemResult(reservation_id=previous.reservation_id)

        if case.status != "in_progress":
            raise HTTPException(409, "Case is not in progress")
        if case.chat_version != payload.chat_version:
            raise HTTPException(409, "Chat version conflict")

        item = await db.scalar(select(Item).where(Item.id == item_id).with_for_update())
        if item is None:
            raise HTTPException(404, "Item not found")
        if item.merged_into_id is not None:
            raise HTTPException(409, "Item has been merged")

        return await _record_reservation(
            db, case, item, operator.id, payload.reason, request_id, request_hash
        )
