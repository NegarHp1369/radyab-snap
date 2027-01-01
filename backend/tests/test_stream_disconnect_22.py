from contextlib import asynccontextmanager
from unittest.mock import AsyncMock
from uuid import uuid4

from app.assistant import stream_events


async def test_disconnect_marks_reply_interrupted_and_closes_generator(monkeypatch):
    closed = False
    db = AsyncMock()

    class Sessions:
        @asynccontextmanager
        async def begin(self):
            yield db

    async def reply(sessions, case_id):
        nonlocal closed
        try:
            yield "first"
            yield "second"
        finally:
            closed = True

    interrupted = AsyncMock()
    monkeypatch.setattr(stream_events, "generate_reply", reply)
    monkeypatch.setattr(stream_events, "can_publish_chunk", AsyncMock(return_value=True))
    monkeypatch.setattr(stream_events, "mark_reply_interrupted", interrupted, raising=False)
    request_id = uuid4()
    stream = stream_events.stream_reply_events(Sessions(), 1, request_id)
    assert "first" in await anext(stream)
    await stream.aclose()
    assert closed
    interrupted.assert_awaited_once_with(db, 1, request_id, "client_disconnected")
