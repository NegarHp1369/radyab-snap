from sqlalchemy import select
from test_passenger_chat import chat as chat
from test_passenger_chat import report

from app.assistant import service
from app.models import AIRequest


async def test_http_stream_records_model_failure(chat, monkeypatch):
    client, sessions, trip_id, _ = chat

    async def failing_model(messages):
        yield "بخش اول پاسخ"
        raise RuntimeError("simulated model failure")

    monkeypatch.setattr(service, "stream_fake_reply", failing_model)

    created = await client.post("cases", json=report(trip_id))
    assert created.status_code == 201
    case_id = created.json()["case_id"]

    detail = await client.get(f"cases/{case_id}")
    request_id = detail.json()["reply_request_id"]

    response = await client.get(
        f"cases/{case_id}/stream",
        params={"request_id": request_id},
    )

    assert response.status_code == 200
    assert "event: delta" in response.text
    assert "event: error" in response.text
    assert "event: done" not in response.text

    async with sessions() as db:
        job = await db.scalar(
            select(AIRequest).where(
                AIRequest.case_id == case_id,
                AIRequest.purpose == "chat",
            )
        )
        assert job is not None
        assert job.status == "failed"
        assert job.finished_at is not None
