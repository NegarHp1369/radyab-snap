from datetime import UTC, datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AIRequest


async def mark_reply_interrupted(
    db: AsyncSession, case_id: int, request_id: UUID, reason: str
) -> bool:
    updated_id = await db.scalar(
        sa.update(AIRequest)
        .where(
            AIRequest.case_id == case_id,
            AIRequest.request_id == request_id,
            AIRequest.purpose == "chat",
            AIRequest.status == "streaming",
        )
        .values(status="interrupted", error_code=reason, finished_at=datetime.now(UTC))
        .returning(AIRequest.id)
    )
    return updated_id is not None


async def mark_reply_failed(
    db: AsyncSession,
    case_id: int,
    request_id: UUID,
) -> bool:
    """Mark a streaming chat request as failed inside the caller's transaction."""
    updated_id = await db.scalar(
        sa.update(AIRequest)
        .where(
            AIRequest.case_id == case_id,
            AIRequest.request_id == request_id,
            AIRequest.purpose == "chat",
            AIRequest.status == "streaming",
        )
        .values(
            status="failed",
            error_code="generation_failed",
            finished_at=datetime.now(UTC),
        )
        .returning(AIRequest.id)
    )

    return updated_id is not None
