from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.schemas import Identity
from app.models import Case, Item, Reservation

from .schemas import ReserveItemInput, ReserveItemResult
from .transitions import (
    lock_active_operator,
    previous_transition,
    record_transition,
    request_fingerprint,
)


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

    await record_transition(
        db,
        case,
        item,
        kind="reserved",
        reservation_id=reservation_id,
        operator_id=operator_id,
        request_id=request_id,
        request_hash=request_hash,
    )
    return ReserveItemResult(reservation_id=reservation_id)


async def reserve_item(
    db: AsyncSession,
    operator: Identity,
    item_id: int,
    request_id: UUID,
    payload: ReserveItemInput,
) -> ReserveItemResult:
    request_hash = request_fingerprint(f"/api/v1/items/{item_id}/reservations", payload)

    async with db.begin():
        # Lock order: active account (shared), case, then root item.
        await lock_active_operator(db, operator.id)
        case = await db.scalar(select(Case).where(Case.id == payload.case_id).with_for_update())
        previous = await previous_transition(db, operator.id, "reserved", request_id, request_hash)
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
