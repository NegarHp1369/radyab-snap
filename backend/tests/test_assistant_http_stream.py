from sqlalchemy import select
from test_passenger_chat import chat as chat
from test_passenger_chat import report

from app.assistant import stream_events
from app.models import AIRequest, Message


async def test_passenger_receives_and_saves_streamed_reply(chat, monkeypatch):
    client, sessions, trip_id, _ = chat

    async def fake_reply(sessions, case_id):
        yield "کیف "
        yield "چه رنگی است؟"

    monkeypatch.setattr(stream_events, "generate_reply", fake_reply)

    # ثبت پرونده، پیام اول و درخواست پاسخ مدل
    created = await client.post("cases", json=report(trip_id))
    assert created.status_code == 201
    case_id = created.json()["case_id"]

    detail = await client.get(f"cases/{case_id}")
    assert detail.status_code == 200
    request_id = detail.json()["reply_request_id"]
    assert request_id is not None

    # دریافت پاسخ از مسیر واقعی HTTP
    response = await client.get(
        f"cases/{case_id}/stream",
        params={"request_id": request_id},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.text.count("event: delta") == 2
    assert "event: done" in response.text
    assert "event: error" not in response.text

    # بررسی ثبت نتیجه با یک نشست جدید دیتابیس
    async with sessions() as db:
        job = await db.scalar(
            select(AIRequest).where(
                AIRequest.case_id == case_id,
                AIRequest.purpose == "chat",
            )
        )
        assert job is not None
        assert job.status == "succeeded"
        assert job.output_message_id is not None

        saved = await db.get(Message, job.output_message_id)
        assert saved is not None
        assert saved.sender == "assistant"
        assert saved.status == "complete"
        assert saved.body == "کیف چه رنگی است؟"
