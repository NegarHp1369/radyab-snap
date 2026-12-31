from datetime import UTC, datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AIRequest, Case, Message


async def complete_reply(
    db: AsyncSession,
    case_id: int,
    request_id: UUID,
    text: str,
) -> int | None:
    """Finish a streaming request inside the caller's transaction."""
    case = await db.scalar(sa.select(Case).where(Case.id == case_id).with_for_update())

    if case is None:
        return None

    job = await db.scalar(
        sa.select(AIRequest)
        .where(
            AIRequest.case_id == case_id,
            AIRequest.request_id == request_id,
            AIRequest.purpose == "chat",
        )
        .with_for_update()
    )

    if job is None or job.status != "streaming":
        return None

    now = datetime.now(UTC)

    if (
        case.status != "ai_active"
        or job.source_chat_version != case.chat_version
        or not text.strip()
    ):
        job.status = "interrupted"
        job.error_code = "reply_not_current"
        job.finished_at = now
        return None

    last_seq = await db.scalar(
        sa.select(sa.func.max(Message.seq_no)).where(Message.case_id == case_id)
    )

    message = Message(
        case_id=case_id,
        seq_no=(last_seq or 0) + 1,
        sender="assistant",
        body=text,
        status="complete",
        finished_at=now,
    )
    db.add(message)
    await db.flush()

    case.chat_version += 1
    job.output_message_id = message.id
    job.status = "succeeded"
    job.finished_at = now

    return message.id
