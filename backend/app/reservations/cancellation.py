from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.schemas import Identity

from .cancel_schemas import CancelReservationInput, CancelReservationResult
from .transitions import finish_reservation, request_fingerprint


async def cancel_reservation(
    db: AsyncSession,
    operator: Identity,
    reservation_id: int,
    request_id: UUID,
    payload: CancelReservationInput,
) -> CancelReservationResult:
    request_hash = request_fingerprint(f"/api/v1/reservations/{reservation_id}/cancel", payload)

    async with db.begin():
        cancelled_id = await finish_reservation(
            db,
            operator_id=operator.id,
            reservation_id=reservation_id,
            kind="cancelled",
            request_id=request_id,
            request_hash=request_hash,
            cancel_reason=payload.reason,
        )
        return CancelReservationResult(reservation_id=cancelled_id)
