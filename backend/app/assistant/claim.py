from datetime import UTC, datetime
from uuid import UUID

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.schemas import Identity
from app.chat.service import _authorized_case
from app.models import AIRequest


async def claim_reply(
    db: AsyncSession,
    case_id: int,
    request_id: UUID,
    user: Identity,
) -> None:
    """Claim a queued chat request inside the caller's transaction."""
    if user.role != "passenger":
        raise HTTPException(status_code=403, detail="Forbidden")

    # The caller owns the transaction. Lock the case while checking its state.
    case, _, _ = await _authorized_case(db, case_id, user, write=True)

    if case.status != "ai_active":
        raise HTTPException(status_code=409, detail="Reply is not available")

    claimed_id = await db.scalar(
        sa.update(AIRequest)
        .where(
            AIRequest.case_id == case.id,
            AIRequest.request_id == request_id,
            AIRequest.purpose == "chat",
            AIRequest.status == "queued",
        )
        .values(status="streaming", started_at=datetime.now(UTC))
        .returning(AIRequest.id)
    )

    if claimed_id is not None:
        return

    existing_id = await db.scalar(
        sa.select(AIRequest.id).where(
            AIRequest.case_id == case.id,
            AIRequest.request_id == request_id,
            AIRequest.purpose == "chat",
        )
    )

    if existing_id is None:
        raise HTTPException(status_code=404, detail="Reply request not found")

    raise HTTPException(status_code=409, detail="Reply is not available")
