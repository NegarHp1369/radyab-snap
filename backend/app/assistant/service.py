from collections.abc import AsyncIterator
from contextvars import ContextVar
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import AIRequest
from app.settings import Settings

from . import avalai
from .context import load_public_conversation, load_public_messages
from .fake_model import stream_fake_reply
from .token_usage import conversation_tokens

current_request: ContextVar[UUID | None] = ContextVar("assistant_request", default=None)
current_settings: ContextVar[Settings | None] = ContextVar("assistant_settings", default=None)

CHAT_SYSTEM = (
    "شما دستیار پشتیبانی وسایل جامانده هستید. فقط بر اساس گفت‌وگوی عمومی همین پرونده "
    "درباره مشخصات ناقص سؤال کوتاه بپرسید؛ اطلاعات تأییدنشده را حدس نزنید."
)


async def generate_reply(
    sessions: async_sessionmaker[AsyncSession],
    case_id: int,
) -> AsyncIterator[str]:
    """Read public context in a short session and stream the configured model."""
    settings = current_settings.get()
    async with sessions.begin() as db:
        if settings is not None and settings.llm_mode == "live":
            conversation = await load_public_conversation(db, case_id)
            # Keep the first report and most recent public messages; cap input size and spend.
            selected = (
                conversation[:1] + conversation[-29:] if len(conversation) > 30 else conversation
            )
            outbound = [{"role": "system", "content": CHAT_SYSTEM}]
            for index, (sender, body) in enumerate(selected):
                content = body[-2000:] if index == len(selected) - 1 else body[:2000]
                if sender == "operator":
                    content = "کارشناس: " + content
                outbound.append(
                    {
                        "role": "assistant" if sender == "assistant" else "user",
                        "content": content,
                    }
                )
            messages = [message["content"] for message in outbound]
        else:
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
                .values(
                    input_tokens=conversation_tokens(messages),
                    model_name=settings.llm_model
                    if settings and settings.llm_mode == "live"
                    else "fake",
                )
            )

    # The database session is closed before the model starts.
    if settings is not None and settings.llm_mode == "live":
        async for chunk in avalai.stream_reply(settings, outbound):
            yield chunk
    else:
        async for chunk in stream_fake_reply(messages):
            yield chunk
