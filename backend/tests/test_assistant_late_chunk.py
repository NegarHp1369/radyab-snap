import json
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock
from uuid import UUID

from app.assistant import stream_events


def parse_event(event: str) -> tuple[str, dict]:
    lines = event.splitlines()
    event_type = lines[0].removeprefix("event: ")
    payload = json.loads(lines[1].removeprefix("data: "))
    return event_type, payload


async def test_late_chunk_is_not_sent_after_reply_is_interrupted(monkeypatch):
    request_id = UUID("00000000-0000-4000-8000-000000000016")

    class FakeSessions:
        @asynccontextmanager
        async def begin(self):
            yield AsyncMock()

    async def delayed_reply(sessions, case_id):
        yield "بخش اول"
        yield "بخش دیررس"

    # بخش اول مجاز است؛ پیش از بخش دوم پاسخ متوقف شده است.
    can_publish = AsyncMock(side_effect=[True, False])

    monkeypatch.setattr(stream_events, "generate_reply", delayed_reply)
    monkeypatch.setattr(
        stream_events,
        "can_publish_chunk",
        can_publish,
        raising=False,
    )
    monkeypatch.setattr(
        stream_events,
        "complete_reply",
        AsyncMock(return_value=123),
    )

    events = [
        parse_event(event)
        async for event in stream_events.stream_reply_events(
            FakeSessions(),
            9,
            request_id,
        )
    ]

    deltas = [payload["text"] for event_type, payload in events if event_type == "delta"]

    assert deltas == ["بخش اول"]
    assert all(event_type != "done" for event_type, _ in events)
