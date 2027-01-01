from collections.abc import AsyncIterator
from contextlib import aclosing
from uuid import UUID

import anyio
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.accounts.dependencies import CurrentUserDep
from app.db import SessionDep
from app.pending import Pending

from .cancel import CancelResult, cancel_reply
from .claim import claim_reply
from .lease import acquire_lease, release_lease
from .stream_events import stream_reply_events

router = APIRouter(tags=["Assistant & summaries"])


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
            async with aclosing(stream_reply_events(sessions, id, request_id)) as events:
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

    return StreamingResponse(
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


@router.get("/cases/{id}/summaries", status_code=501)
async def list_summaries(id: int) -> Pending:
    return Pending()


@router.post("/cases/{id}/summaries", status_code=501)
async def create_summary(id: int) -> Pending:
    return Pending()


@router.patch("/summaries/{id}", status_code=501)
async def review_summary(id: int) -> Pending:
    return Pending()
