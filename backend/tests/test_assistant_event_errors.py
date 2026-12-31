import json
from uuid import UUID

from app.assistant.events import format_event


def test_error_event_contains_request_and_error_code():
    request_id = UUID("00000000-0000-4000-8000-000000000013")

    event = format_event(
        "error",
        case_id=9,
        request_id=request_id,
        code="interrupted",
    )

    lines = event.splitlines()

    assert lines[0] == "event: error"
    assert event.endswith("\n\n")

    payload = json.loads(lines[1].removeprefix("data: "))
    assert payload == {
        "case_id": 9,
        "request_id": str(request_id),
        "code": "interrupted",
    }
