from collections.abc import AsyncIterator
from contextvars import ContextVar
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import AIRequest

from .context import load_public_messages
from .fake_model import stream_fake_reply
from .token_usage import conversation_tokens

current_request: ContextVar[UUID | None] = ContextVar("assistant_request", default=None)


async def generate_reply(
    sessions: async_sessionmaker[AsyncSession],
    case_id: int,
) -> AsyncIterator[str]:
    """Read the context in a short session, then stream a fake reply."""
    async with sessions.begin() as db:
        messages = await load_public_messages(db, case_id)
        request_id = current_request.get()
        if request_id is not None:
            await db.execute(
                sa.update(AIRequest)
                .where(
                    AIRequest.case_id == case_id,
                    AIRequest.request_id == request_id,
                    AIRequest.status == "streaming",
                )
                .values(input_tokens=conversation_tokens(messages), model_name="fake")
            )

    # The database session is closed before the model starts.
    async for chunk in stream_fake_reply(messages):
        yield chunk
