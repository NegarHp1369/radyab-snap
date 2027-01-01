import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Message


async def load_public_messages(db: AsyncSession, case_id: int) -> list[str]:
    """Read complete public chat messages for one case in sequence order."""
    result = await db.scalars(
        sa.select(Message.body)
        .where(
            Message.case_id == case_id,
            Message.status == "complete",
            Message.sender.in_(("passenger", "operator", "assistant")),
        )
        .order_by(Message.seq_no)
    )
    return list(result)


async def load_public_conversation(db: AsyncSession, case_id: int) -> list[tuple[str, str]]:
    rows = await db.execute(
        sa.select(Message.sender, Message.body)
        .where(
            Message.case_id == case_id,
            Message.status == "complete",
            Message.sender.in_(("passenger", "operator", "assistant")),
        )
        .order_by(Message.seq_no)
    )
    return list(rows.tuples().all())
