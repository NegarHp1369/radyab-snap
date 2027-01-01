import json
from uuid import UUID


def format_event(
    event_type: str,
    *,
    case_id: int,
    request_id: UUID,
    text: str | None = None,
    code: str | None = None,
) -> str:
    """Format one server-sent event for the assistant stream."""
    payload: dict[str, int | str] = {
        "case_id": case_id,
        "request_id": str(request_id),
    }

    if text is not None:
        payload["text"] = text

    if code is not None:
        payload["code"] = code

    data = json.dumps(payload, ensure_ascii=False)

    return f"event: {event_type}\ndata: {data}\n\n"
