"""Case queries and atomic handoff operations."""

import hashlib
from uuid import UUID

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.schemas import Identity
from app.models import AIRequest, Case, CaseEvent, Message, Trip, User

from .schemas import CaseFilters, CaseSummary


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
    db: AsyncSession, case_id: int, user: Identity, request_id: UUID
) -> dict:
    result = await db.execute(
        sa.select(Case, Trip.passenger_id)
        .join(Trip, Trip.id == Case.trip_id)
        .where(Case.id == case_id)
        .with_for_update()
    )
    row = result.one_or_none()

    if row is None:
        raise HTTPException(404, "Case not found")

    case, passenger_id = row

    if passenger_id != user.id:
        raise HTTPException(404, "Forbidden")

    request_hash = hashlib.sha256(f"request-operator:{case_id}".encode()).hexdigest()

    existing = await db.scalar(
        sa.select(CaseEvent).where(
            CaseEvent.actor_id == user.id,
            CaseEvent.kind == "operator_requested",
            CaseEvent.request_id == request_id,
        )
    )

    if existing:
        if existing.case_id != case_id or existing.request_hash != request_hash:
            raise HTTPException(409, "Idempotency key conflict")
        return {"case_id": case.id, "status": case.status}

    if case.status not in ("ai_active", "waiting"):
        raise HTTPException(409, "Case cannot be handed off")

    case.status = "waiting"
    case.version += 1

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

    db.add(
        CaseEvent(
            case_id=case.id,
            actor_id=user.id,
            kind="operator_requested",
            request_id=request_id,
            request_hash=request_hash,
        )
    )

    await db.commit()

    return {"case_id": case_id, "status": "waiting"}


async def accept_case(db: AsyncSession, case_id: int, user: Identity, request_id: UUID) -> dict:
    request_hash = hashlib.sha256(f"accept:{case_id}".encode()).hexdigest()

    existing = await db.scalar(
        sa.select(CaseEvent).where(
            CaseEvent.actor_id == user.id,
            CaseEvent.kind == "accepted",
            CaseEvent.request_id == request_id,
        )
    )

    if existing:
        if existing.case_id != case_id or existing.request_hash != request_hash:
            raise HTTPException(409, "Idempotency key conflict")

        case = await db.get(Case, case_id)
        if case is None:
            raise HTTPException(404, "Case not found")

        return {
            "case_id": case_id,
            "status": case.status,
            "operator_id": case.operator_id,
        }

    result = await db.execute(
        sa.update(Case)
        .where(
            Case.id == case_id,
            Case.status == "waiting",
            Case.operator_id.is_(None),
        )
        .values(
            status="in_progress",
            operator_id=user.id,
            version=Case.version + 1,
        )
        .returning(Case.id)
    )

    accepted_id = result.scalar_one_or_none()

    if accepted_id is None:
        existing = await db.scalar(
            sa.select(CaseEvent).where(
                CaseEvent.actor_id == user.id,
                CaseEvent.kind == "accepted",
                CaseEvent.request_id == request_id,
            )
        )
        if existing:
            if existing.case_id != case_id or existing.request_hash != request_hash:
                raise HTTPException(409, "Idempotency key conflict")

            case = await db.get(Case, case_id)
            if case is None:
                raise HTTPException(404, "Case not found")

            return {
                "case_id": case_id,
                "status": case.status,
                "operator_id": case.operator_id,
            }

        exists = await db.scalar(sa.select(Case.id).where(Case.id == case_id))
        if exists is None:
            raise HTTPException(404, "Case not found")
        raise HTTPException(409, "Case is no longer available")

    db.add(
        CaseEvent(
            case_id=case_id,
            actor_id=user.id,
            new_operator_id=user.id,
            kind="accepted",
            request_id=request_id,
            request_hash=request_hash,
        )
    )

    await db.commit()

    return {
        "case_id": case_id,
        "status": "in_progress",
        "operator_id": user.id,
    }
