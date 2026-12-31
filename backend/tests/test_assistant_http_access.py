from uuid import uuid4

from test_passenger_chat import chat as chat
from test_passenger_chat import report

from app.assistant import stream_events


async def test_stream_checks_case_owner_and_request_id(chat, monkeypatch):
    client, _, trip_id, tokens = chat

    async def fake_reply(sessions, case_id):
        yield "پاسخ آزمایشی"

    monkeypatch.setattr(stream_events, "generate_reply", fake_reply)

    # دو پروندهٔ مستقل برای مسافر اول بساز.
    first = await client.post("cases", json=report(trip_id))
    second = await client.post("cases", json=report(trip_id))

    assert first.status_code == 201
    assert second.status_code == 201

    case_id = first.json()["case_id"]
    other_case_id = second.json()["case_id"]

    detail = await client.get(f"cases/{case_id}")
    assert detail.status_code == 200
    request_id = detail.json()["reply_request_id"]
    assert request_id is not None

    path = f"cases/{case_id}/stream"

    # شناسهٔ ناشناس رد شود.
    unknown = await client.get(
        path,
        params={"request_id": str(uuid4())},
    )
    assert unknown.status_code == 404

    # شناسهٔ درخواست پروندهٔ اول برای پروندهٔ دوم پذیرفته نشود.
    wrong_case = await client.get(
        f"cases/{other_case_id}/stream",
        params={"request_id": request_id},
    )
    assert wrong_case.status_code == 404

    # مسافر دوم اجازهٔ خواندن استریم پروندهٔ اول را ندارد.
    denied = await client.get(
        path,
        params={"request_id": request_id},
        headers={"Authorization": tokens[1]},
    )
    assert denied.status_code == 404

    # مالک می‌تواند درخواست معتبر را اجرا کند.
    valid = await client.get(
        path,
        params={"request_id": request_id},
    )
    assert valid.status_code == 200
    assert "event: done" in valid.text

    # همان درخواست نباید دوباره اجرا شود.
    repeated = await client.get(
        path,
        params={"request_id": request_id},
    )
    assert repeated.status_code == 409
