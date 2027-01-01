import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import aclosing
from datetime import UTC, datetime
from uuid import UUID

import anyio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, async_sessionmaker

from app.models import AIRequest, Case
from app.settings import Settings

from .complete import complete_reply
from .events import format_event
from .lease import publication_gate
from .lifecycle import mark_reply_failed, mark_reply_interrupted
from .service import current_request, current_settings, generate_reply
from .token_usage import text_tokens

logger = logging.getLogger(__name__)


async def can_publish_chunk(
    sessions: async_sessionmaker[AsyncSession],
    case_id: int,
    request_id: UUID,
) -> bool:
    """Check whether the case and request still allow a reply."""
    async with sessions() as db:
        active_id = await db.scalar(
            sa.select(AIRequest.id)
            .join(Case, Case.id == AIRequest.case_id)
            .where(
                Case.id == case_id,
                Case.status == "ai_active",
                AIRequest.request_id == request_id,
                AIRequest.purpose == "chat",
                AIRequest.status == "streaming",
            )
        )

    return active_id is not None


async def stream_reply_events(
    sessions: async_sessionmaker[AsyncSession],
    case_id: int,
    request_id: UUID,
    settings: Settings | None = None,
    lease: AsyncConnection | None = None,
) -> AsyncIterator[str]:
    """Clean up an abandoned response even when the request task is cancelled."""
    finished = False
    context_token = current_request.set(request_id)
    settings_token = current_settings.set(settings)
    try:
        async with aclosing(_stream_reply_events(sessions, case_id, request_id, lease)) as events:
            async for event in events:
                yield event
        finished = True
    except Exception:
        finished = True
        raise
    finally:
        try:
            if not finished:
                with anyio.CancelScope(shield=True):
                    async with sessions.begin() as db:
                        await mark_reply_interrupted(db, case_id, request_id, "client_disconnected")
        finally:
            current_settings.reset(settings_token)
            current_request.reset(context_token)


async def _stream_reply_events(
    sessions: async_sessionmaker[AsyncSession],
    case_id: int,
    request_id: UUID,
    lease: AsyncConnection | None = None,
) -> AsyncIterator[str]:
    """Stream reply events and persist the final outcome."""
    chunks: list[str] = []

    try:
        async with aclosing(generate_reply(sessions, case_id)) as reply:
            while True:
                pending = asyncio.create_task(anext(reply))
                try:
                    while not pending.done():
                        await asyncio.wait({pending}, timeout=0.25)
                        if not pending.done() and not await can_publish_chunk(
                            sessions, case_id, request_id
                        ):
                            yield format_event(
                                "error",
                                case_id=case_id,
                                request_id=request_id,
                                code="reply_not_current",
                            )
                            return
                    try:
                        chunk = pending.result()
                    except StopAsyncIteration:
                        break
                finally:
                    if not pending.done():
                        pending.cancel()
                        with anyio.CancelScope(shield=True):
                            await asyncio.gather(pending, return_exceptions=True)
                async with publication_gate(lease, case_id):
                    allowed = await can_publish_chunk(sessions, case_id, request_id)
                    updated = None
                    if allowed:
                        chunks.append(chunk)
                        async with sessions.begin() as db:
                            updated = await db.scalar(
                                sa.update(AIRequest)
                                .where(
                                    AIRequest.case_id == case_id,
                                    AIRequest.request_id == request_id,
                                    AIRequest.status == "streaming",
                                )
                                .values(
                                    first_chunk_at=sa.func.coalesce(
                                        AIRequest.first_chunk_at, datetime.now(UTC)
                                    ),
                                    output_tokens=text_tokens("".join(chunks)),
                                )
                                .returning(AIRequest.id)
                            )
                        if updated is not None:
                            yield format_event(
                                "delta", case_id=case_id, request_id=request_id, text=chunk
                            )
                if not allowed or updated is None:
                    yield format_event(
                        "error", case_id=case_id, request_id=request_id, code="reply_not_current"
                    )
                    return
    except Exception:
        logger.error("Assistant reply generation failed")

        async with sessions.begin() as db:
            await mark_reply_failed(db, case_id, request_id)

        yield format_event(
            "error",
            case_id=case_id,
            request_id=request_id,
            code="generation_failed",
        )
        return

    async with sessions.begin() as db:
        message_id = await complete_reply(
            db,
            case_id,
            request_id,
            "".join(chunks),
        )

    if message_id is None:
        yield format_event(
            "error",
            case_id=case_id,
            request_id=request_id,
            code="reply_not_current",
        )
        return

    yield format_event(
        "done",
        case_id=case_id,
        request_id=request_id,
    )
