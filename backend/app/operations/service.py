"""Case queries, atomic handoffs, and confidential internal notes."""

import hashlib
from uuid import UUID

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.schemas import Identity
from app.accounts.service import invalid_credentials
from app.assistant.lease import transition_gate
from app.models import AIRequest, Case, CaseEvent, InternalNote, Message, Trip, User

from .schemas import (
    CaseFilters,
    CaseSummary,
    HandoffBody,
    NoteCreate,
    NoteResult,
    RequestOperatorResult,
)

_notes = sa.select(
    InternalNote.id,
    InternalNote.case_id,
    InternalNote.author_id,
    User.display_name.label("author_name"),
    InternalNote.client_note_id,
    InternalNote.body,
    InternalNote.created_at,
).join(User, User.id == InternalNote.author_id)


async def find_cases(
    db: AsyncSession,
    operator: Identity,
    filters: CaseFilters,
    *,
    include_version: bool = False,
) -> tuple[list[CaseSummary], str | None]:
    statement = sa.select(
        Case.id, Case.tracking_code, Case.kind, Case.status, User.display_name.label("assignee")
    ).outerjoin(User, User.id == Case.operator_id)
    if filters.status:
        statement = statement.where(Case.status == filters.status)
    if filters.mine:
        statement = statement.where(Case.operator_id == operator.id)
    if filters.q:
        statement = statement.where(Case.tracking_code.icontains(filters.q, autoescape=True))
    if not include_version:
        rows = await db.execute(statement.order_by(Case.created_at.desc(), Case.id.desc()))
        return [CaseSummary.model_validate(row) for row in rows.mappings()], None

    queue = statement.add_columns(Case.operator_id, Case.version, Case.created_at).subquery()
    snapshot = sa.select(sa.cast(sa.func.pg_current_snapshot(), sa.Text).label("snapshot"))
    anchor = snapshot.subquery()
    # The outer join carries the same statement's snapshot even for an empty queue.
    rows = await db.execute(
        sa.select(anchor.c.snapshot, queue)
        .select_from(anchor.outerjoin(queue, sa.true()))
        .order_by(queue.c.created_at.desc(), queue.c.id.desc())
    )
    result = rows.mappings().all()
    return [CaseSummary.model_validate(row) for row in result if row["id"] is not None], result[0][
        "snapshot"
    ]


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
        await transition_gate(db, case_id)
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


async def _check_access(db: AsyncSession, operator: Identity, case_id: int) -> None:
    # Authentication finished its own transaction. Keep the account valid during this one.
    active = await db.scalar(
        sa.select(User.id)
        .where(User.id == operator.id, User.is_active, User.role == "operator")
        .with_for_update(read=True)
    )
    if active is None:
        raise invalid_credentials()
    # Notes are shared by all operators, independent of the current assignee.
    case = await db.scalar(
        sa.select(Case.id).where(Case.id == case_id).with_for_update(read=True, key_share=True)
    )
    if case is None:
        raise HTTPException(404, "Case not found")


async def list_notes(db: AsyncSession, operator: Identity, case_id: int) -> list[NoteResult]:
    async with db.begin():
        await _check_access(db, operator, case_id)
        rows = await db.execute(
            _notes.where(InternalNote.case_id == case_id).order_by(
                InternalNote.created_at, InternalNote.id
            )
        )
        return [NoteResult.model_validate(row) for row in rows.mappings()]


async def create_note(
    db: AsyncSession, operator: Identity, case_id: int, payload: NoteCreate
) -> NoteResult:
    key = dict(case_id=case_id, author_id=operator.id, client_note_id=payload.client_note_id)
    async with db.begin():
        await _check_access(db, operator, case_id)
        try:
            await db.execute(
                insert(InternalNote)
                .values(**key, body=payload.body)
                .on_conflict_do_nothing(index_elements=list(key))
            )
        except DBAPIError:
            # A driver error can include the confidential bound parameter.
            raise HTTPException(503, "Could not store note") from None
        # A separate statement sees the winner after ON CONFLICT waited for its commit.
        result = await db.execute(
            _notes.where(
                InternalNote.case_id == case_id,
                InternalNote.author_id == operator.id,
                InternalNote.client_note_id == payload.client_note_id,
            )
        )
        note = NoteResult.model_validate(result.mappings().one())
        if note.body != payload.body:
            raise HTTPException(409, "Note identifier already used")
        return note
