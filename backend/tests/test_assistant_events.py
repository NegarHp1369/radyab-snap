import json
from uuid import UUID

from app.assistant.events import format_event


def test_delta_event_contains_case_request_and_text():
    request_id = UUID("00000000-0000-4000-8000-000000000012")

    event = format_event(
        "delta",
        case_id=9,
        request_id=request_id,
        text="رنگ کیف چه بود؟",
    )

    lines = event.splitlines()

    assert lines[0] == "event: delta"
    assert event.endswith("\n\n")

    payload = json.loads(lines[1].removeprefix("data: "))
    assert payload == {
        "case_id": 9,
        "request_id": str(request_id),
        "text": "رنگ کیف چه بود؟",
    }


def test_done_event_has_no_text():
    request_id = UUID("00000000-0000-4000-8000-000000000012")

    event = format_event("done", case_id=9, request_id=request_id)

    lines = event.splitlines()
    assert lines[0] == "event: done"

    payload = json.loads(lines[1].removeprefix("data: "))
    assert payload == {
        "case_id": 9,
        "request_id": str(request_id),
    }
