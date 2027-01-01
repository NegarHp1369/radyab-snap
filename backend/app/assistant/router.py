import asyncio
from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Annotated
from uuid import UUID

import anyio
from fastapi import APIRouter, HTTPException, Path, Request, Response
from fastapi.responses import StreamingResponse

from app.accounts.dependencies import CurrentUserDep, OperatorDep
from app.db import SessionDep
from app.errors import private_validation

from .cancel import CancelResult, cancel_reply
from .claim import claim_reply
from .lease import acquire_lease, release_lease
from .stream_events import stream_reply_events
from .summaries import ReviewInput, SummaryResult
from .summaries import create_summary as create_summary_service
from .summaries import list_summaries as list_summaries_service
from .summaries import review_summary as review_summary_service

router = APIRouter(tags=["Assistant & summaries"])


class BoundedStreamingResponse(StreamingResponse):
    async def stream_response(self, send):
        async def bounded_send(message):
            await asyncio.wait_for(send(message), timeout=5)

        await super().stream_response(bounded_send)


@router.get("/cases/{id}/stream")
async def stream_reply(
    id: int,
    request: Request,
    user: CurrentUserDep,
    request_id: UUID,
) -> StreamingResponse:
    sessions = request.app.state.sessions

    lease = await sessions.kw["bind"].connect()
    try:
        if not await acquire_lease(lease, request_id):
            raise HTTPException(409, "Reply is not available")
        async with sessions.begin() as db:
            await claim_reply(db, id, request_id, user)
    except BaseException:
        with anyio.CancelScope(shield=True):
            await lease.invalidate()
            await lease.close()
        raise

    async def leased_events() -> AsyncIterator[str]:
        try:
            async with aclosing(
                stream_reply_events(sessions, id, request_id, request.app.state.settings, lease)
            ) as events:
                async for event in events:
                    yield event
        finally:
            with anyio.CancelScope(shield=True):
                try:
                    await release_lease(lease, request_id)
                except BaseException:
                    await lease.invalidate()
                    raise
                finally:
                    await lease.close()

    return BoundedStreamingResponse(
        leased_events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/cases/{id}/stream/cancel")
async def cancel_stream(
    id: int, request_id: UUID, user: CurrentUserDep, db: SessionDep
) -> CancelResult:
    return await cancel_reply(db, id, request_id, user)


@router.get("/cases/{id}/summaries")
async def list_summaries(
    id: int, user: OperatorDep, db: SessionDep, response: Response
) -> list[SummaryResult]:
    response.headers["Cache-Control"] = "no-store"
    return await list_summaries_service(db, id, user)


@router.post("/cases/{id}/summaries")
async def create_summary(
    id: int, request: Request, user: OperatorDep, response: Response
) -> SummaryResult:
    response.headers["Cache-Control"] = "no-store"
    return await create_summary_service(
        request.app.state.sessions, id, user, request.app.state.settings
    )


@router.patch("/summaries/{id}")
@private_validation("Invalid summary review")
async def review_summary(
    id: Annotated[int, Path(gt=0, lt=2**63)],
    payload: ReviewInput,
    user: OperatorDep,
    db: SessionDep,
    response: Response,
) -> SummaryResult:
    response.headers["Cache-Control"] = "no-store"
    return await review_summary_service(db, id, user, payload)
