import hashlib
from secrets import token_hex

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.schemas import Identity
from app.models import Case, CaseEvent, Message, Trip, User

from .schemas import ChatInput, OpenCase, OpenedCase


async def _authorized_case(db: AsyncSession, case_id: int, user: Identity):
    result = await db.execute(
        sa.select(Case, Trip.passenger_id, User.id, User.display_name)
        .join(Trip, Trip.id == Case.trip_id)
        .outerjoin(User, User.id == Case.operator_id)
        .where(Case.id == case_id)
    )
    row = result.one_or_none()

    if row is None:
        raise HTTPException(status_code=404, detail="Case not found")

    case, passenger_id, operator_id, operator_name = row

    if user.role == "passenger" and passenger_id != user.id:
        raise HTTPException(status_code=404, detail="Case not found")

    if user.role == "operator" and operator_id != user.id:
        raise HTTPException(status_code=404, detail="Case not found")

    return case, operator_id, operator_name


async def get_case_detail(db: AsyncSession, case_id: int, user: Identity) -> dict:
    case, operator_id, operator_name = await _authorized_case(db, case_id, user)

    operator = (
        {"id": operator_id, "display_name": operator_name} if operator_id is not None else None
    )

    return {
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
) -> list[dict]:
    await _authorized_case(db, case_id, user)

    messages = await db.scalars(
        sa.select(Message)
        .where(Message.case_id == case_id, Message.seq_no > after)
        .order_by(Message.seq_no.asc())
    )

    return [
        {
            "id": message.id,
            "seq_no": message.seq_no,
            "sender": message.sender,
            "body": message.body,
            "status": message.status,
            "created_at": message.created_at,
            "finished_at": message.finished_at,
        }
        for message in messages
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
        finished_at=sa.func.clock_timestamp(),
    )
    case.chat_version += 1
    db.add(message)
    await db.flush()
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
