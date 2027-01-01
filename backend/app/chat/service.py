import hashlib
from datetime import UTC, datetime
from secrets import token_hex
from uuid import UUID, uuid4

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.schemas import Identity
from app.accounts.service import invalid_credentials
from app.assistant.lease import acquire_recovery_lock
from app.models import AIRequest, Case, CaseEvent, Message, Trip, User

from .schemas import ChatInput, MessageResult, OpenCase, OpenedCase, RetryResult


async def _authorized_case(db: AsyncSession, case_id: int, user: Identity, *, write: bool = False):
    statement = (
        sa.select(Case, Trip.passenger_id, User.id, User.display_name)
        .join(Trip, Trip.id == Case.trip_id)
        .outerjoin(User, User.id == Case.operator_id)
        .where(Case.id == case_id)
    )
    if write:
        statement = statement.with_for_update(of=Case)
    row = (await db.execute(statement)).one_or_none()

    if row is None:
        raise HTTPException(status_code=404, detail="Case not found")

    case, passenger_id, operator_id, operator_name = row

    if user.role == "passenger" and passenger_id != user.id:
        raise HTTPException(status_code=404, detail="Case not found")

    if user.role == "operator":
        if case.operator_id != user.id:
            raise HTTPException(status_code=404, detail="Case not found")
        if write and case.status != "in_progress":
            raise HTTPException(409, "Case is not writable")

    return case, operator_id, operator_name


RETRYABLE = {"interrupted", "failed", "cancelled"}


async def _latest_reply(db: AsyncSession, case_id: int) -> AIRequest | None:
    return await db.scalar(
        sa.select(AIRequest)
        .where(AIRequest.case_id == case_id, AIRequest.purpose == "chat")
        .order_by(AIRequest.id.desc())
        .limit(1)
    )


async def get_case_detail(db: AsyncSession, case_id: int, user: Identity) -> dict:
    async with db.begin():
        case, operator_id, operator_name = await _authorized_case(db, case_id, user)
        operator = (
            {"id": operator_id, "display_name": operator_name, "role": "operator"}
            if operator_id is not None
            else None
        )
        job = await _latest_reply(db, case.id) if case.status == "ai_active" else None
        if job and job.status == "streaming" and await acquire_recovery_lock(db, job.request_id):
            result = await db.execute(
                sa.update(AIRequest)
                .where(AIRequest.id == job.id, AIRequest.status == "streaming")
                .values(
                    status="interrupted",
                    error_code="server_disconnected",
                    finished_at=datetime.now(UTC),
                )
                .returning(AIRequest.trigger_message_id)
            )
            if result.scalar_one_or_none() is not None:
                job.status = "interrupted"
        return {
            "retry_message_id": job.trigger_message_id if job and job.status in RETRYABLE else None,
            "reply_request_id": job.request_id if job else None,
            "case_id": case.id,
            "tracking_code": case.tracking_code,
            "kind": case.kind,
            "status": case.status,
            "operator": operator,
            "version": case.version,
            "chat_version": case.chat_version,
        }


async def list_case_messages(
    db: AsyncSession, case_id: int, after: int, user: Identity
) -> list[MessageResult]:
    # One PostgreSQL snapshot for the assignment and the public messages.
    # A left join distinguishes an authorized empty history from no access.
    owner = (
        Trip.passenger_id == user.id if user.role == "passenger" else Case.operator_id == user.id
    )
    rows = await db.execute(
        sa.select(Case.id, Message)
        .join(Trip, Trip.id == Case.trip_id)
        .outerjoin(Message, (Message.case_id == Case.id) & (Message.seq_no > after))
        .where(Case.id == case_id, owner)
        .order_by(Message.seq_no.asc())
    )
    history = rows.all()
    if not history:
        raise HTTPException(404, "Case not found")
    return [
        MessageResult.model_validate(message, from_attributes=True)
        for _, message in history
        if message is not None
    ]


async def append_human_message(
    db: AsyncSession, case: Case, user: Identity, payload: ChatInput
) -> Message:
    """Caller owns the transaction and holds the case lock or just created it."""
    last = await db.scalar(sa.select(sa.func.max(Message.seq_no)).where(Message.case_id == case.id))
    message = Message(
        case_id=case.id,
        author_id=user.id,
        client_message_id=payload.client_message_id,
        seq_no=(last or 0) + 1,
        sender=user.role,
        body=payload.body,
        status="complete",
        finished_at=datetime.now(UTC),
    )
    case.chat_version += 1
    db.add(message)
    await db.flush()
    if case.status == "ai_active" and user.role == "passenger":
        await queue_reply(db, case, message.id, 1, uuid4())
    return message


async def open_case(db: AsyncSession, user: Identity, payload: OpenCase) -> OpenedCase:
    digest = hashlib.sha256(payload.model_dump_json().encode()).hexdigest()
    async with db.begin():
        # Serialize opens by passenger, including retries on two different trips.
        owner = await db.scalar(
            sa.select(User.id)
            .where(User.id == user.id, User.is_active.is_(True), User.role == "passenger")
            .with_for_update()
        )
        if owner is None:
            raise HTTPException(401, "Invalid session")
        trip = await db.scalar(
            sa.select(Trip.id)
            .where(Trip.id == payload.trip_id, Trip.passenger_id == user.id)
            .with_for_update(read=True)
        )
        if trip is None:
            raise HTTPException(404, "Trip not found")
        previous = (
            await db.execute(
                sa.select(Case, CaseEvent.request_hash)
                .join(CaseEvent, CaseEvent.case_id == Case.id)
                .where(
                    CaseEvent.actor_id == user.id,
                    CaseEvent.kind == "opened",
                    CaseEvent.request_id == payload.client_message_id,
                )
            )
        ).one_or_none()
        if previous:
            case, old_hash = previous
            if digest != old_hash:
                raise HTTPException(409, "Idempotency key conflict")
        else:
            case = Case(
                trip_id=trip,
                tracking_code=f"C-{token_hex(12).upper()}",
                kind=payload.kind,
                status="ai_active",
                version=1,
                chat_version=0,
            )
            db.add(case)
            await db.flush()
            db.add(
                CaseEvent(
                    case_id=case.id,
                    actor_id=user.id,
                    kind="opened",
                    request_id=payload.client_message_id,
                    request_hash=digest,
                )
            )
            await append_human_message(db, case, user, payload)
        return OpenedCase(case_id=case.id, tracking_code=case.tracking_code)


async def queue_reply(
    db: AsyncSession, case: Case, message_id: int, attempt: int, key: UUID
) -> AIRequest:
    active = await db.scalar(
        sa.select(AIRequest.id).where(
            AIRequest.case_id == case.id,
            AIRequest.purpose == "chat",
            AIRequest.status.in_(("queued", "streaming")),
        )
    )
    if active is not None:
        raise HTTPException(409, "Reply already pending")
    job = await db.scalar(
        insert(AIRequest)
        .values(
            case_id=case.id,
            trigger_message_id=message_id,
            request_id=key,
            purpose="chat",
            attempt_no=attempt,
            source_chat_version=case.chat_version,
            status="queued",
            model_name="pending",
            input_tokens=0,
        )
        .on_conflict_do_nothing(index_elements=[AIRequest.request_id])
        .returning(AIRequest)
    )
    if job is None:
        raise HTTPException(409, "Request ID conflict")
    return job


async def post_message(
    db: AsyncSession, case_id: int, user: Identity, payload: ChatInput
) -> MessageResult:
    async with db.begin():
        if user.role == "operator":
            # Authentication used a separate transaction. Lock the account before
            # the case, as in acceptance, and recheck both even for a replay.
            active = await db.scalar(
                sa.select(User.id)
                .where(User.id == user.id, User.is_active, User.role == "operator")
                .with_for_update(read=True)
            )
            if active is None:
                raise invalid_credentials()
        case, _, _ = await _authorized_case(db, case_id, user, write=True)
        existing = await db.scalar(
            sa.select(Message).where(
                Message.case_id == case_id,
                Message.author_id == user.id,
                Message.client_message_id == payload.client_message_id,
            )
        )
        if existing is not None:
            if existing.body != payload.body:
                raise HTTPException(409, "Message ID conflict")
            return MessageResult.model_validate(existing, from_attributes=True)
        if case.status == "closed":
            raise HTTPException(409, "Case is not writable")
        message = await append_human_message(db, case, user, payload)
        return MessageResult.model_validate(message, from_attributes=True)


async def retry_message(
    db: AsyncSession, case_id: int, message_id: int, user: Identity, key: UUID
) -> RetryResult:
    async with db.begin():
        case, _, _ = await _authorized_case(db, case_id, user, write=True)
        original = await db.scalar(
            sa.select(Message.id).where(
                Message.case_id == case_id,
                Message.id == message_id,
                Message.author_id == user.id,
                Message.sender == "passenger",
            )
        )
        if original is None:
            raise HTTPException(404, "Message not found")
        existing = await db.scalar(sa.select(AIRequest).where(AIRequest.request_id == key))
        if existing:
            if (
                existing.case_id != case_id
                or existing.trigger_message_id != message_id
                or existing.attempt_no <= 1
            ):
                raise HTTPException(409, "Request ID conflict")
            return RetryResult(
                request_id=key, message_id=message_id, attempt_no=existing.attempt_no
            )
        latest = await _latest_reply(db, case.id)
        if (
            case.status != "ai_active"
            or latest is None
            or latest.trigger_message_id != message_id
            or latest.status not in RETRYABLE
        ):
            raise HTTPException(409, "Reply cannot be retried")
        job = await queue_reply(db, case, message_id, latest.attempt_no + 1, key)
        return RetryResult(request_id=key, message_id=message_id, attempt_no=job.attempt_no)
