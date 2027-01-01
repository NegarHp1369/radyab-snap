import asyncio
from collections.abc import AsyncIterator, Sequence


async def stream_fake_reply(
    messages: Sequence[str] = (),
    delay: float = 1.0,
) -> AsyncIterator[str]:
    """Produce a predictable four-part reply for local development."""
    conversation = " ".join(messages)

    # In this small fake model, the last recognized item name wins.
    items = ("کیف", "هدفون")
    item = max(items, key=conversation.rfind)

    if conversation.rfind(item) == -1:
        question = "لطفاً نوع وسیله را بگویید. "
    elif any(color in conversation for color in ("آبی", "قرمز", "سفید", "سیاه")):
        question = f"آیا {item} نشانهٔ ظاهری دیگری دارد؟ "
    else:
        question = f"{item} چه رنگی است؟ "

    chunks = (
        "متوجه شدم که وسیله‌ای را در سفر جا گذاشته‌اید. ",
        question,
        "لطفاً مشخصات آن را تا جایی که به خاطر دارید توضیح دهید. ",
        "ما اطلاعات شما را برای پیگیری بررسی می‌کنیم.",
    )

    for chunk in chunks:
        await asyncio.sleep(delay)
        yield chunk
