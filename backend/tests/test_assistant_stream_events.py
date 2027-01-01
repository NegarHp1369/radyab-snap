import json
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock
from uuid import UUID

import pytest

from app.assistant import stream_events


def parse_event(event: str) -> tuple[str, dict]:
    lines = event.splitlines()
    event_type = lines[0].removeprefix("event: ")
    payload = json.loads(lines[1].removeprefix("data: "))
    return event_type, payload


class FakeSessions:
    def __init__(self):
        self.db = AsyncMock()
        self.transaction_finished = False

    @asynccontextmanager
    async def begin(self):
        yield self.db
        self.transaction_finished = True


@pytest.fixture
def allow_chunks(monkeypatch):
    check = AsyncMock(return_value=True)
    monkeypatch.setattr(stream_events, "can_publish_chunk", check)
    return check


async def test_successful_reply_is_saved_before_done(monkeypatch, allow_chunks):
    request_id = UUID("00000000-0000-4000-8000-000000000012")
    sessions = FakeSessions()

    async def successful_reply(sessions, case_id):
        yield "بخش اول"
        yield "بخش دوم"

    complete = AsyncMock(return_value=123)
    monkeypatch.setattr(stream_events, "generate_reply", successful_reply)
    monkeypatch.setattr(stream_events, "complete_reply", complete)

    events = []
    async for raw_event in stream_events.stream_reply_events(sessions, 9, request_id):
        event = parse_event(raw_event)
        if event[0] == "done":
            assert sessions.transaction_finished
        events.append(event)

    complete.assert_awaited_once_with(
        sessions.db,
        9,
        request_id,
        "بخش اولبخش دوم",
    )
    assert allow_chunks.await_count == 2
    assert [event_type for event_type, _ in events] == [
        "delta",
        "delta",
        "done",
    ]


async def test_outdated_reply_sends_error_instead_of_done(
    monkeypatch,
    allow_chunks,
):
    request_id = UUID("00000000-0000-4000-8000-000000000013")
    sessions = FakeSessions()

    async def successful_reply(sessions, case_id):
        yield "پاسخ قدیمی"

    complete = AsyncMock(return_value=None)
    monkeypatch.setattr(stream_events, "generate_reply", successful_reply)
    monkeypatch.setattr(stream_events, "complete_reply", complete)

    events = [
        parse_event(event)
        async for event in stream_events.stream_reply_events(sessions, 9, request_id)
    ]

    assert [event_type for event_type, _ in events] == ["delta", "error"]
    assert events[1][1]["code"] == "reply_not_current"
    assert sessions.transaction_finished


async def test_model_failure_records_failure_before_error(
    monkeypatch,
    allow_chunks,
):
    request_id = UUID("00000000-0000-4000-8000-000000000014")
    sessions = FakeSessions()

    async def failing_reply(sessions, case_id):
        yield "بخش اول"
        raise RuntimeError("private model error details")

    mark_failed = AsyncMock(return_value=True)
    monkeypatch.setattr(stream_events, "generate_reply", failing_reply)
    monkeypatch.setattr(stream_events, "mark_reply_failed", mark_failed)

    events = [
        parse_event(event)
        async for event in stream_events.stream_reply_events(sessions, 9, request_id)
    ]

    mark_failed.assert_awaited_once_with(sessions.db, 9, request_id)
    assert [event_type for event_type, _ in events] == ["delta", "error"]
    assert events[1][1]["code"] == "generation_failed"
    assert "private model error details" not in str(events)
    assert sessions.transaction_finished


async def test_database_failure_does_not_send_done(monkeypatch, allow_chunks):
    request_id = UUID("00000000-0000-4000-8000-000000000015")
    sessions = FakeSessions()

    async def successful_reply(sessions, case_id):
        yield "بخش اول"

    complete = AsyncMock(side_effect=RuntimeError("database failed"))
    monkeypatch.setattr(stream_events, "generate_reply", successful_reply)
    monkeypatch.setattr(stream_events, "complete_reply", complete)

    events = []

    with pytest.raises(RuntimeError, match="database failed"):
        async for raw_event in stream_events.stream_reply_events(sessions, 9, request_id):
            events.append(parse_event(raw_event))

    assert [event_type for event_type, _ in events] == ["delta"]
