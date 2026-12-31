from uuid import UUID

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.schemas import Identity
from app.chat.service import _authorized_case
from app.models import AIRequest


async def validate_stream_request(
    db: AsyncSession,
    case_id: int,
    request_id: UUID,
    user: Identity,
) -> None:
    """Check that the passenger can access the queued reply."""
    if user.role != "passenger":
        raise HTTPException(status_code=403, detail="Forbidden")

    case, _, _ = await _authorized_case(db, case_id, user)

    request = await db.scalar(
        sa.select(AIRequest).where(
            AIRequest.case_id == case.id,
            AIRequest.request_id == request_id,
            AIRequest.purpose == "chat",
        )
    )

    if request is None:
        raise HTTPException(status_code=404, detail="Reply request not found")

    if case.status != "ai_active" or request.status != "queued":
        raise HTTPException(status_code=409, detail="Reply is not available")
