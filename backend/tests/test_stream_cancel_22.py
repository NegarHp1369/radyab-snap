import asyncio
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from test_passenger_chat import chat as chat
from test_passenger_chat import report

from app.accounts.schemas import Identity
from app.assistant import stream_events
from app.assistant.claim import claim_reply
from app.models import AIRequest


async def test_cancel_is_owned_repeatable_and_keeps_case_available(chat):
    client, sessions, trip_id, tokens = chat
    case_id = (await client.post("cases", json=report(trip_id))).json()["case_id"]
    detail = (await client.get(f"cases/{case_id}")).json()
    request_id = detail["reply_request_id"]
    url = f"cases/{case_id}/stream/cancel"
    params = {"request_id": request_id}
    assert (
        await client.post(url, params=params, headers={"Authorization": tokens[1]})
    ).status_code == 404
    assert (
        await client.post(url, params=params, headers={"Authorization": tokens[2]})
    ).status_code == 403
    assert (await client.post(url, params={"request_id": str(uuid4())})).status_code == 404
    first = await client.post(url, params=params)
    assert first.status_code == 200
    assert first.json() == {"case_id": case_id, "request_id": request_id, "status": "cancelled"}
    assert (await client.post(url, params=params)).json() == first.json()
    async with sessions() as db:
        job = await db.scalar(select(AIRequest).where(AIRequest.case_id == case_id))
        assert job.status == "cancelled"
        assert job.finished_at is not None
    after = (await client.get(f"cases/{case_id}")).json()
    assert after["status"] == "ai_active"
    assert after["retry_message_id"] is not None


async def test_disconnect_marks_stream_interrupted_in_database(chat, monkeypatch):
    client, sessions, trip_id, _ = chat
    case_id = (await client.post("cases", json=report(trip_id))).json()["case_id"]
    request_id = UUID((await client.get(f"cases/{case_id}")).json()["reply_request_id"])
    async with sessions.begin() as db:
        from app.models import Case, Trip

        case = await db.get(Case, case_id)
        trip = await db.get(Trip, case.trip_id)
        user = Identity(id=trip.passenger_id, display_name="passenger", role="passenger")
        await claim_reply(db, case_id, request_id, user)

    async def reply(sessions, case_id):
        yield "first"
        yield "late"

    monkeypatch.setattr(stream_events, "generate_reply", reply)
    stream = stream_events.stream_reply_events(sessions, case_id, request_id)
    assert "first" in await anext(stream)
    await stream.aclose()
    async with sessions() as db:
        job = await db.scalar(select(AIRequest).where(AIRequest.request_id == request_id))
        assert job.status == "interrupted"
        assert job.finished_at is not None
        assert job.output_message_id is None
    assert (await client.get(f"cases/{case_id}")).json()["retry_message_id"] is not None


@pytest.mark.parametrize("action", ["cancel", "handoff"])
async def test_manual_cancel_and_handoff_stop_late_stream_chunk(chat, monkeypatch, action):
    client, sessions, trip_id, tokens = chat
    case_id = (await client.post("cases", json=report(trip_id))).json()["case_id"]
    request_id = (await client.get(f"cases/{case_id}")).json()["reply_request_id"]
    reached = asyncio.Event()
    release = asyncio.Event()

    async def delayed_reply(sessions, case_id):
        yield "first"
        reached.set()
        await release.wait()
        yield "late"

    monkeypatch.setattr(stream_events, "generate_reply", delayed_reply)
    task = asyncio.create_task(
        client.get(f"cases/{case_id}/stream", params={"request_id": request_id})
    )
    try:
        await asyncio.wait_for(reached.wait(), timeout=5)
        if action == "cancel":
            response = await client.post(
                f"cases/{case_id}/stream/cancel", params={"request_id": request_id}
            )
            assert response.status_code == 200
        else:
            assert (
                await client.post(
                    f"cases/{case_id}/request-operator", headers={"Idempotency-Key": str(uuid4())}
                )
            ).status_code == 200
            assert (
                await client.post(
                    f"cases/{case_id}/accept",
                    headers={"Authorization": tokens[2], "Idempotency-Key": str(uuid4())},
                )
            ).status_code == 200
        stream = await asyncio.wait_for(task, timeout=5)
    finally:
        release.set()
    assert "first" in stream.text
    assert "late" not in stream.text
    assert "event: done" not in stream.text
    async with sessions() as db:
        job = await db.scalar(select(AIRequest).where(AIRequest.case_id == case_id))
        assert job.status == ("cancelled" if action == "cancel" else "interrupted")
        assert job.output_message_id is None
