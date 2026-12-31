from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .context import load_public_messages
from .fake_model import stream_fake_reply


async def generate_reply(
    sessions: async_sessionmaker[AsyncSession],
    case_id: int,
) -> AsyncIterator[str]:
    """Read the context in a short session, then stream a fake reply."""
    async with sessions() as db:
        messages = await load_public_messages(db, case_id)

    # The database session is closed before the model starts.
    async for chunk in stream_fake_reply(messages):
        yield chunk
