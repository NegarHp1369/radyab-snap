from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.schemas import Identity
from app.models import Case, CaseEvent, Reservation

from .closure_schemas import CloseCaseInput, CloseCaseResult
from .transitions import (
    end_active_reservation,
    lock_active_operator,
    previous_transition,
    record_case_event,
    request_fingerprint,
)


async def _closure_receipt(db: AsyncSession, event: CaseEvent) -> CloseCaseResult:
    # An independent cancellation can use the same key, but has a different fingerprint.
    cancelled_id = await db.scalar(
        select(CaseEvent.reservation_id).where(
            CaseEvent.case_id == event.case_id,
            CaseEvent.actor_id == event.actor_id,
            CaseEvent.kind == "cancelled",
            CaseEvent.request_id == event.request_id,
            CaseEvent.request_hash == event.request_hash,
        )
    )
    return CloseCaseResult(case_id=event.case_id, cancelled_reservation_id=cancelled_id)


async def close_case(
    db: AsyncSession,
    operator: Identity,
    case_id: int,
    request_id: UUID,
    payload: CloseCaseInput,
) -> CloseCaseResult:
    request_hash = request_fingerprint(f"/api/v1/cases/{case_id}/close", payload)
    async with db.begin():
        await lock_active_operator(db, operator.id)
        case = await db.scalar(select(Case).where(Case.id == case_id).with_for_update())
        if case is None:
            raise HTTPException(404, "Case not found")
        if case.operator_id != operator.id:
            raise HTTPException(403, "Forbidden")

        previous = await previous_transition(db, operator.id, "closed", request_id, request_hash)
        if previous is not None:
            return await _closure_receipt(db, previous)
        if case.status != "in_progress":
            raise HTTPException(409, "Case is not in progress")

        live = (
            await db.execute(
                select(Reservation.id, Reservation.item_id, Reservation.status).where(
                    Reservation.case_id == case_id,
                    Reservation.status.in_(("active", "delivered")),
                )
            )
        ).one_or_none()
        cancelled_id = None
        if live is None:
            closed_at = datetime.now(UTC)
        else:
            if live.status == "delivered":
                raise HTTPException(409, "Item has already been delivered")
            item, closed_at = await end_active_reservation(
                db,
                case_id=case_id,
                item_id=live.item_id,
                reservation_id=live.id,
                operator_id=operator.id,
                kind="cancelled",
                cancel_reason=payload.reason,
            )
            item.version += 1
            cancelled_id = live.id
            await record_case_event(
                db,
                case_id=case_id,
                kind="cancelled",
                reservation_id=cancelled_id,
                operator_id=operator.id,
                request_id=request_id,
                request_hash=request_hash,
            )

        # Closing is a single private change, even when it records two events.
        case.status = "closed"
        case.closed_at = closed_at
        case.close_reason = payload.reason
        case.version += 1
        await record_case_event(
            db,
            case_id=case_id,
            kind="closed",
            reservation_id=None,
            operator_id=operator.id,
            request_id=request_id,
            request_hash=request_hash,
        )
        return CloseCaseResult(case_id=case_id, cancelled_reservation_id=cancelled_id)
