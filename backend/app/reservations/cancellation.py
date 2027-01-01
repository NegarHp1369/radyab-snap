from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.schemas import Identity
from app.models import Case, Item, Reservation

from .cancel_schemas import CancelReservationInput, CancelReservationResult
from .transitions import (
    lock_active_operator,
    previous_transition,
    record_transition,
    request_fingerprint,
)


async def cancel_reservation(
    db: AsyncSession,
    operator: Identity,
    reservation_id: int,
    request_id: UUID,
    payload: CancelReservationInput,
) -> CancelReservationResult:
    request_hash = request_fingerprint(f"/api/v1/reservations/{reservation_id}/cancel", payload)

    async with db.begin():
        # Match creation's lock order: account, case, root item, then the exact reservation.
        await lock_active_operator(db, operator.id)
        target = (
            await db.execute(
                select(Case, Reservation.item_id)
                .join(Reservation, Reservation.case_id == Case.id)
                .where(Reservation.id == reservation_id)
                .with_for_update(of=Case)
            )
        ).one_or_none()
        previous = await previous_transition(db, operator.id, "cancelled", request_id, request_hash)
        if target is None:
            raise HTTPException(404, "Reservation not found")
        case, item_id = target
        if case.operator_id != operator.id:
            raise HTTPException(403, "Forbidden")
        if previous is not None:
            # A new reservation can already exist. Never look it up or change it on replay.
            return CancelReservationResult(reservation_id=previous.reservation_id)
        if case.status != "in_progress":
            raise HTTPException(409, "Case is not in progress")

        item = await db.scalar(select(Item).where(Item.id == item_id).with_for_update())
        if item is None or item.merged_into_id is not None:
            raise HTTPException(409, "Reservation item is no longer the root")

        # UPDATE takes the final row lock and rechecks all predicates after waiting.
        cancelled_id = await db.scalar(
            update(Reservation)
            .where(
                Reservation.id == reservation_id,
                Reservation.case_id == case.id,
                Reservation.item_id == item.id,
                Reservation.status == "active",
            )
            .values(
                status="cancelled",
                ended_by=operator.id,
                ended_at=func.greatest(Reservation.reserved_at, func.clock_timestamp()),
                cancel_reason=payload.reason,
            )
            .returning(Reservation.id)
        )
        if cancelled_id is None:
            raise HTTPException(409, "Reservation is no longer active")

        await record_transition(
            db,
            case,
            item,
            kind="cancelled",
            reservation_id=cancelled_id,
            operator_id=operator.id,
            request_id=request_id,
            request_hash=request_hash,
        )
        return CancelReservationResult(reservation_id=cancelled_id)
