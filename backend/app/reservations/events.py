import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.accounts.schemas import Identity
from app.models import Case, CaseEvent, Reservation, User

from .event_schemas import CaseEventResult
from .transitions import lock_active_operator

_actor = aliased(User, name="actor")
_new_operator = aliased(User, name="new_operator")

_history = (
    sa.select(
        CaseEvent.id,
        CaseEvent.case_id,
        CaseEvent.kind,
        CaseEvent.occurred_at,
        CaseEvent.reservation_id,
        CaseEvent.actor_id,
        _actor.display_name.label("actor_name"),
        CaseEvent.new_operator_id,
        _new_operator.display_name.label("new_operator_name"),
        # A reservation can hold both reasons, but each event exposes only its own.
        sa.case(
            (CaseEvent.kind == "reserved", Reservation.reserve_reason),
            (CaseEvent.kind == "cancelled", Reservation.cancel_reason),
            (CaseEvent.kind == "closed", Case.close_reason),
        ).label("reason"),
    )
    .select_from(CaseEvent)
    .join(Case, Case.id == CaseEvent.case_id)
    .join(_actor, _actor.id == CaseEvent.actor_id)
    .outerjoin(_new_operator, _new_operator.id == CaseEvent.new_operator_id)
    .outerjoin(
        Reservation,
        sa.and_(
            Reservation.case_id == CaseEvent.case_id, Reservation.id == CaseEvent.reservation_id
        ),
    )
    .order_by(CaseEvent.occurred_at, CaseEvent.id)
)


async def list_case_events(
    db: AsyncSession, operator: Identity, case_id: int
) -> list[CaseEventResult]:
    async with db.begin():
        await lock_active_operator(db, operator.id)
        # All active operators can read a case, even after it changes hands.
        existing = await db.scalar(
            sa.select(Case.id).where(Case.id == case_id).with_for_update(read=True, key_share=True)
        )
        if existing is None:
            raise HTTPException(404, "Case not found")

        rows = await db.execute(_history.where(CaseEvent.case_id == case_id))
        return [
            CaseEventResult(
                id=row.id,
                case_id=row.case_id,
                kind=row.kind,
                occurred_at=row.occurred_at,
                # The operation determines the role at the time, even if the account changes.
                actor=Identity(
                    id=row.actor_id,
                    display_name=row.actor_name,
                    role="passenger"
                    if row.kind in ("opened", "operator_requested")
                    else "operator",
                ),
                new_operator=Identity(
                    id=row.new_operator_id,
                    display_name=row.new_operator_name,
                    role="operator",
                )
                if row.new_operator_id is not None
                else None,
                reservation_id=row.reservation_id,
                reason=row.reason,
            )
            for row in rows
        ]
