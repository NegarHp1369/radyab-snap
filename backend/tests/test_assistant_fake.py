import pytest

from app.assistant.fake_model import stream_fake_reply


@pytest.mark.asyncio
async def test_fake_model_returns_four_chunks():
    chunks = [chunk async for chunk in stream_fake_reply(delay=0)]

    assert len(chunks) == 4
    assert all(isinstance(chunk, str) and chunk for chunk in chunks)


@pytest.mark.asyncio
async def test_fake_model_can_stop_after_two_chunks():
    stream = stream_fake_reply(delay=0)

    first = await anext(stream)
    second = await anext(stream)
    await stream.aclose()

    assert first
    assert second

    with pytest.raises(StopAsyncIteration):
        await anext(stream)


@pytest.mark.asyncio
async def test_fake_model_waits_one_second_before_each_chunk(monkeypatch):
    delays = []

    async def fake_sleep(seconds):
        delays.append(seconds)

    monkeypatch.setattr("app.assistant.fake_model.asyncio.sleep", fake_sleep)

    chunks = [chunk async for chunk in stream_fake_reply()]

    assert len(chunks) == 4
    assert delays == [1.0, 1.0, 1.0, 1.0]


@pytest.mark.asyncio
async def test_fake_model_asks_for_missing_item_type():
    messages = ["من یک وسیله در ماشین جا گذاشتم."]

    chunks = [chunk async for chunk in stream_fake_reply(messages=messages, delay=0)]

    reply = "".join(chunks)

    assert len(chunks) == 4
    assert "نوع وسیله" in reply


@pytest.mark.asyncio
async def test_fake_model_does_not_ask_for_known_item_type():
    messages = ["هدفونم را در ماشین جا گذاشتم."]

    chunks = [chunk async for chunk in stream_fake_reply(messages=messages, delay=0)]

    reply = "".join(chunks)

    assert "نوع وسیله" not in reply
    assert "رنگ" in reply


@pytest.mark.asyncio
async def test_fake_model_uses_passengers_latest_correction():
    messages = [
        "هدفونم را در ماشین جا گذاشتم.",
        "اشتباه گفتم، وسیله‌ام کیف بود.",
    ]

    chunks = [chunk async for chunk in stream_fake_reply(messages=messages, delay=0)]

    reply = "".join(chunks)

    assert "کیف چه رنگی است؟" in reply
    assert "هدفون چه رنگی است؟" not in reply
