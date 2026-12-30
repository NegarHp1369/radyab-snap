import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.schemas import Identity
from app.models import Case, Message, Trip, User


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
