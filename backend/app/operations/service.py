"""Case queries and atomic handoff operations."""

import hashlib
from uuid import UUID

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.schemas import Identity
from app.models import AIRequest, Case, CaseEvent, Message, Trip, User

from .schemas import CaseFilters, CaseSummary, HandoffBody, RequestOperatorResult


async def find_cases(
    db: AsyncSession, operator: Identity, filters: CaseFilters
) -> list[CaseSummary]:
    statement = sa.select(
        Case.id, Case.tracking_code, Case.kind, Case.status, User.display_name.label("assignee")
    ).outerjoin(User, User.id == Case.operator_id)
    if filters.status:
        statement = statement.where(Case.status == filters.status)
    if filters.mine:
        statement = statement.where(Case.operator_id == operator.id)
    if filters.q:
        statement = statement.where(Case.tracking_code.icontains(filters.q, autoescape=True))
    rows = await db.execute(statement.order_by(Case.created_at.desc(), Case.id.desc()))
    return [CaseSummary.model_validate(row) for row in rows.mappings()]


async def request_operator(
    db: AsyncSession,
    case_id: int,
    user: Identity,
    request_id: UUID,
    body: HandoffBody | None,
) -> RequestOperatorResult:
    # Keep the fingerprint compatible with already recorded bodyless requests.
    request_hash = hashlib.sha256(f"request-operator:{case_id}".encode()).hexdigest()
    result = RequestOperatorResult(case_id=case_id)
    async with db.begin():
        case = await db.scalar(
            sa.select(Case)
            .join(Trip, Trip.id == Case.trip_id)
            .where(Case.id == case_id, Trip.passenger_id == user.id)
            .with_for_update(of=Case)
        )
        if case is None:
            raise HTTPException(404, "Case not found")

        existing = await db.scalar(
            sa.select(CaseEvent).where(
                CaseEvent.actor_id == user.id,
                CaseEvent.kind == "operator_requested",
                CaseEvent.request_id == request_id,
            )
        )
        if existing is not None:
            if (
                existing.case_id != case_id
                or existing.request_hash != request_hash
                or (body and body.root)
            ):
                raise HTTPException(409, "Idempotency key conflict")
            return result
        if body and body.root:
            raise HTTPException(422, "Invalid operator request")
        if case.status != "ai_active":
            raise HTTPException(409, "Case cannot be handed off")

        # Different cases have different locks but still share an actor's key space.
        event_id = await db.scalar(
            insert(CaseEvent)
            .values(
                case_id=case_id,
                actor_id=user.id,
                kind="operator_requested",
                request_id=request_id,
                request_hash=request_hash,
            )
            .on_conflict_do_nothing(
                index_elements=[CaseEvent.actor_id, CaseEvent.kind, CaseEvent.request_id]
            )
            .returning(CaseEvent.id)
        )
        if event_id is None:
            raise HTTPException(409, "Idempotency key conflict")
        case.status = "waiting"
        case.version += 1
        await _interrupt_chat(db, case)
    return result


async def _interrupt_chat(db: AsyncSession, case: Case) -> None:
    interrupted_requests = await db.execute(
        sa.update(AIRequest)
        .where(
            AIRequest.case_id == case.id,
            AIRequest.purpose == "chat",
            AIRequest.status.in_(("queued", "streaming")),
        )
        .values(
            status="interrupted",
            finished_at=sa.func.now(),
            error_code="operator_requested",
        )
        .returning(AIRequest.output_message_id)
    )

    output_message_ids = [
        message_id for message_id in interrupted_requests.scalars().all() if message_id is not None
    ]

    if output_message_ids:
        await db.execute(
            sa.update(Message)
            .where(
                Message.case_id == case.id,
                Message.id.in_(output_message_ids),
                Message.status.in_(("pending", "streaming")),
            )
            .values(
                status="interrupted",
                finished_at=sa.func.now(),
            )
        )
