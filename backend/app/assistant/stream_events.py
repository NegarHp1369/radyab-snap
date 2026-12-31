import logging
from collections.abc import AsyncIterator
from contextlib import aclosing
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import AIRequest, Case

from .complete import complete_reply
from .events import format_event
from .lifecycle import mark_reply_failed
from .service import generate_reply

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
) -> AsyncIterator[str]:
    """Stream reply events and persist the final outcome."""
    chunks: list[str] = []

    try:
        async with aclosing(generate_reply(sessions, case_id)) as reply:
            async for chunk in reply:
                allowed = await can_publish_chunk(
                    sessions,
                    case_id,
                    request_id,
                )

                if not allowed:
                    yield format_event(
                        "error",
                        case_id=case_id,
                        request_id=request_id,
                        code="reply_not_current",
                    )
                    return

                chunks.append(chunk)
                yield format_event(
                    "delta",
                    case_id=case_id,
                    request_id=request_id,
                    text=chunk,
                )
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
