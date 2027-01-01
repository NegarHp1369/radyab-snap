from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

import sqlalchemy as sa
from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.schemas import Identity
from app.chat.service import _authorized_case
from app.models import AIRequest

from .lease import transition_gate


class CancelResult(BaseModel):
    case_id: int
    request_id: UUID
    status: Literal["cancelled"] = "cancelled"


async def cancel_reply(
    db: AsyncSession, case_id: int, request_id: UUID, user: Identity
) -> CancelResult:
    if user.role != "passenger":
        raise HTTPException(403, "Forbidden")
    async with db.begin():
        await transition_gate(db, case_id)
        await _authorized_case(db, case_id, user, write=True)
        job = await db.scalar(
            sa.select(AIRequest)
            .where(
                AIRequest.case_id == case_id,
                AIRequest.request_id == request_id,
                AIRequest.purpose == "chat",
            )
            .with_for_update()
        )
        if job is None:
            raise HTTPException(404, "Reply request not found")
        if job.status == "cancelled":
            return CancelResult(case_id=case_id, request_id=request_id)
        if job.status not in ("queued", "streaming"):
            raise HTTPException(409, "Reply is not available")
        job.status = "cancelled"
        job.finished_at = datetime.now(UTC)
        job.error_code = "cancelled_by_passenger"
    return CancelResult(case_id=case_id, request_id=request_id)
