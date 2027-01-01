from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.schemas import Identity
from app.models import DriverReport, Item, Reservation
from app.reservations.transitions import KEY_CONFLICT, lock_active_operator, request_fingerprint

from .schemas import MergeItemInput, MergeItemResult
from .service import _item_tree


async def merge_items(
    db: AsyncSession,
    operator: Identity,
    item_id: int,
    request_id: UUID,
    payload: MergeItemInput,
) -> MergeItemResult:
    request_hash = request_fingerprint(f"/api/v1/items/{item_id}/merge", payload)
    target_id = payload.target_item_id
    async with db.begin():
        await lock_active_operator(db, operator.id)
        if item_id == target_id:
            raise HTTPException(409, "Cannot merge an item with itself")

        locked = await db.scalars(
            select(Item)
            .where(Item.id.in_((item_id, target_id)))
            .order_by(Item.id)
            .with_for_update()
        )
        items = {item.id: item for item in locked}
        previous = await db.scalar(
            select(Item).where(Item.merged_by == operator.id, Item.merge_request_id == request_id)
        )
        if previous is not None:
            if previous.merge_request_hash != request_hash:
                raise HTTPException(409, KEY_CONFLICT)
            return MergeItemResult(root_item_id=previous.merged_into_id, merged_item_id=previous.id)
        if len(items) != 2:
            raise HTTPException(404, "Item not found")
        if any(item.merged_into_id is not None for item in items.values()):
            raise HTTPException(409, "Item has been merged")

        tree = _item_tree()
        vehicles = await db.execute(
            select(tree.c.root_id, DriverReport.vehicle_id)
            .join(DriverReport, DriverReport.item_id == tree.c.id)
            .where(tree.c.root_id.in_(items))
            .distinct()
        )
        reports = vehicles.all()
        if len(reports) != 2 or len({row.vehicle_id for row in reports}) != 1:
            raise HTTPException(409, "Items must belong to the same vehicle")

        live = (
            await db.execute(
                select(Reservation.item_id, Reservation.status)
                .where(
                    Reservation.item_id.in_(items), Reservation.status.in_(("active", "delivered"))
                )
                .order_by(Reservation.item_id)
                .with_for_update()
            )
        ).all()
        if len(live) > 1:
            if any(row.status == "delivered" for row in live):
                raise HTTPException(409, "Conflicting delivery")
            raise HTTPException(409, "Both items have active reservations")

        root = items[live[0].item_id if live else target_id]
        merged = items[item_id if root.id == target_id else target_id]
        merged.merged_into_id = root.id
        merged.merged_by = operator.id
        merged.merged_at = datetime.now(UTC)
        merged.merge_reason = payload.reason
        merged.merge_request_id = request_id
        merged.merge_request_hash = request_hash
        merged.version += 1
        root.version += 1
        try:
            await db.flush()
        except IntegrityError as exc:
            cause = getattr(exc.orig, "__cause__", None)
            if getattr(cause, "constraint_name", None) == "one_item_merge_per_request":
                raise HTTPException(409, KEY_CONFLICT) from exc
            raise
        return MergeItemResult(root_item_id=root.id, merged_item_id=merged.id)
