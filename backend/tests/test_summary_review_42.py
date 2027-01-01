import asyncio
from uuid import uuid4

from sqlalchemy import delete, select
from test_operations_notes import scenario as scenario
from test_passenger_chat import chat as chat
from test_passenger_chat import report

from app.assistant import summaries
from app.models import AIRequest, CaseEvent, ChatSummary, Item, Message, Reservation


async def test_review_preserves_original_and_checks_revision_and_role(chat):
    client, sessions, trip_id, tokens = chat
    case_id = (await client.post("cases", json=report(trip_id))).json()["case_id"]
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
    headers = {"Authorization": tokens[2]}
    try:
        summary = (await client.post(f"cases/{case_id}/summaries", headers=headers)).json()
        path = f"summaries/{summary['id']}"
        payload = {"action": "edited", "edited_text": "متن بازبینی شده", "revision": 0}
        assert (await client.patch(path, json=payload)).status_code == 403
        response = await client.patch(path, json=payload, headers=headers)
        assert response.status_code == 200
        body = response.json()
        assert body["model_text"] == summary["model_text"]
        assert body["edited_text"] == payload["edited_text"]
        assert body["status"] == "edited"
        assert body["revision"] == 1
        assert body["reviewed_by"] is not None and body["reviewed_at"] is not None
        assert (await client.patch(path, json=payload, headers=headers)).status_code == 409
        approved = await client.patch(
            path, json={"action": "approved", "revision": 1}, headers=headers
        )
        assert approved.status_code == 200
        assert approved.json()["edited_text"] == payload["edited_text"]
        assert approved.json()["status"] == "approved"
        rejected = await client.patch(
            path, json={"action": "rejected", "revision": 2}, headers=headers
        )
        assert rejected.status_code == 200
        assert rejected.json()["status"] == "rejected"
    finally:
        async with sessions.begin() as db:
            await db.execute(
                delete(ChatSummary).where(
                    ChatSummary.ai_request_id.in_(
                        select(AIRequest.id).where(AIRequest.case_id == case_id)
                    )
                )
            )


async def test_late_older_summary_never_overwrites_review(chat, monkeypatch):
    client, sessions, trip_id, tokens = chat
    case_id = (await client.post("cases", json=report(trip_id))).json()["case_id"]
    await client.post(
        f"cases/{case_id}/request-operator", headers={"Idempotency-Key": str(uuid4())}
    )
    await client.post(
        f"cases/{case_id}/accept",
        headers={"Authorization": tokens[2], "Idempotency-Key": str(uuid4())},
    )
    headers = {"Authorization": tokens[2]}
    started, release = asyncio.Event(), asyncio.Event()
    calls = 0

    async def model(messages):
        nonlocal calls
        calls += 1
        if calls == 1:
            started.set()
            await release.wait()
            return "پاسخ دیررس"
        return "پاسخ سریع"

    monkeypatch.setattr(summaries, "generate_summary", model)
    pending = asyncio.create_task(client.post(f"cases/{case_id}/summaries", headers=headers))
    try:
        await asyncio.wait_for(started.wait(), 5)
        fast = await client.post(f"cases/{case_id}/summaries", headers=headers)
        assert fast.status_code == 200
        reviewed = await client.patch(
            f"summaries/{fast.json()['id']}",
            headers=headers,
            json={"action": "edited", "edited_text": "نظر کارشناس", "revision": 0},
        )
        assert reviewed.status_code == 200
        release.set()
        slow = await asyncio.wait_for(pending, 5)
        assert slow.status_code == 200
        rows = (await client.get(f"cases/{case_id}/summaries", headers=headers)).json()
        assert len(rows) == 2
        edited = next(row for row in rows if row["id"] == fast.json()["id"])
        assert edited["model_text"] == "پاسخ سریع"
        assert edited["edited_text"] == "نظر کارشناس"
        assert edited["revision"] == 1
    finally:
        release.set()
        await asyncio.gather(pending, return_exceptions=True)
        async with sessions.begin() as db:
            await db.execute(
                delete(ChatSummary).where(
                    ChatSummary.ai_request_id.in_(
                        select(AIRequest.id).where(AIRequest.case_id == case_id)
                    )
                )
            )


async def test_concurrent_reviews_with_same_revision_do_not_overwrite(chat):
    client, sessions, trip_id, tokens = chat
    case_id = (await client.post("cases", json=report(trip_id))).json()["case_id"]
    await client.post(
        f"cases/{case_id}/request-operator", headers={"Idempotency-Key": str(uuid4())}
    )
    await client.post(
        f"cases/{case_id}/accept",
        headers={"Authorization": tokens[2], "Idempotency-Key": str(uuid4())},
    )
    headers = {"Authorization": tokens[2]}
    try:
        summary = (await client.post(f"cases/{case_id}/summaries", headers=headers)).json()
        results = await asyncio.gather(
            *[
                client.patch(
                    f"summaries/{summary['id']}",
                    headers=headers,
                    json={"action": "edited", "edited_text": text, "revision": 0},
                )
                for text in ("اول", "دوم")
            ]
        )
        assert sorted(result.status_code for result in results) == [200, 409]
        row = (await client.get(f"cases/{case_id}/summaries", headers=headers)).json()[0]
        assert row["revision"] == 1
        assert row["edited_text"] in ("اول", "دوم")
    finally:
        async with sessions.begin() as db:
            await db.execute(
                delete(ChatSummary).where(
                    ChatSummary.ai_request_id.in_(
                        select(AIRequest.id).where(AIRequest.case_id == case_id)
                    )
                )
            )


async def test_other_operator_and_invalid_payload_cannot_review(scenario):
    s = scenario
    case_id = s.case.id
    try:
        summary = (await s.a.post(f"/api/v1/cases/{case_id}/summaries")).json()
        path = f"/api/v1/summaries/{summary['id']}"
        payload = {"action": "edited", "edited_text": "SECRET_REVIEW", "revision": 0}
        denied = await s.b.patch(path, json=payload)
        missing = await s.b.patch(f"/api/v1/summaries/{2**62}", json=payload)
        assert denied.status_code == missing.status_code == 404
        assert denied.json() == missing.json()
        assert (await s.passenger.patch(path, json=payload)).status_code == 403
        for invalid in (
            {"action": "edited", "edited_text": " ", "revision": 0},
            {"action": "approved", "edited_text": "SECRET_REVIEW", "revision": 0},
            {"action": "edited", "edited_text": "SECRET_REVIEW\x00", "revision": 0},
            {"action": "approved", "revision": -1},
        ):
            response = await s.a.patch(path, json=invalid)
            assert response.status_code == 422
            assert "SECRET_REVIEW" not in response.text
        stored = (await s.a.get(f"/api/v1/cases/{case_id}/summaries")).json()[0]
        assert stored["status"] == "draft" and stored["revision"] == 0
    finally:
        async with s.app.state.sessions.begin() as db:
            ids = select(AIRequest.id).where(AIRequest.case_id == case_id)
            await db.execute(delete(ChatSummary).where(ChatSummary.ai_request_id.in_(ids)))
            await db.execute(delete(AIRequest).where(AIRequest.case_id == case_id))


async def test_new_passenger_message_requires_review_before_reservation(chat):
    client, sessions, trip_id, tokens = chat
    case_id = (await client.post("cases", json=report(trip_id))).json()["case_id"]
    await client.post(
        f"cases/{case_id}/request-operator", headers={"Idempotency-Key": str(uuid4())}
    )
    await client.post(
        f"cases/{case_id}/accept",
        headers={"Authorization": tokens[2], "Idempotency-Key": str(uuid4())},
    )
    operator = {"Authorization": tokens[2]}
    async with sessions.begin() as db:
        item = Item()
        db.add(item)
        await db.flush()
        item_id = item.id
    try:
        detail = (await client.get(f"cases/{case_id}", headers=operator)).json()
        version = detail["chat_version"]
        correction = await client.post(
            f"cases/{case_id}/messages",
            json={"body": "رنگ سرمه‌ای است", "client_message_id": str(uuid4())},
        )
        assert correction.status_code == 200
        path = f"items/{item_id}/reservations"
        body = {"case_id": case_id, "reason": "مطابقت", "chat_version": version}
        headers = {**operator, "Idempotency-Key": str(uuid4())}
        stale = await client.post(path, headers=headers, json=body)
        assert stale.status_code == 409 and stale.json()["detail"] == "Chat version conflict"
        messages = (await client.get(f"cases/{case_id}/messages", headers=operator)).json()
        assert messages[-1]["body"] == "رنگ سرمه‌ای است"
        current = (await client.get(f"cases/{case_id}", headers=operator)).json()
        saved = await client.post(
            path,
            headers={**operator, "Idempotency-Key": str(uuid4())},
            json={**body, "chat_version": current["chat_version"]},
        )
        assert saved.status_code == 201
    finally:
        async with sessions.begin() as db:
            await db.execute(
                delete(Message).where(Message.case_id == case_id, Message.sender == "system")
            )
            await db.execute(
                delete(CaseEvent).where(CaseEvent.case_id == case_id, CaseEvent.kind == "reserved")
            )
            await db.execute(delete(Reservation).where(Reservation.case_id == case_id))
            await db.execute(delete(Item).where(Item.id == item_id))
