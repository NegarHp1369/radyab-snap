from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.schemas import Identity

from .delivery_schemas import DeliverItemInput, DeliverItemResult
from .transitions import finish_reservation, request_fingerprint


async def deliver_item(
    db: AsyncSession,
    operator: Identity,
    reservation_id: int,
    request_id: UUID,
    payload: DeliverItemInput,
) -> DeliverItemResult:
    request_hash = request_fingerprint(f"/api/v1/reservations/{reservation_id}/deliver", payload)

    async with db.begin():
        delivered_id = await finish_reservation(
            db,
            operator_id=operator.id,
            reservation_id=reservation_id,
            kind="delivered",
            request_id=request_id,
            request_hash=request_hash,
        )
        return DeliverItemResult(reservation_id=delivered_id)
