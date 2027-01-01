from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import delete, select
from test_passenger_chat import chat as chat
from test_passenger_chat import report

from app.assistant import summaries
from app.assistant.token_usage import conversation_tokens
from app.models import AIRequest, Case, ChatSummary, InternalNote, Message


def test_budget_preserves_latest_passenger_correction_after_assistant_reply():
    messages = [
        ("passenger", "کلمه " * 400 + "بندپارچه‌ای"),
        ("passenger", "کلمه " * 400 + "رنگ سرمه‌ای"),
        ("assistant", "سؤال " * 400),
    ]
    context = summaries.build_input(messages)
    assert conversation_tokens(context) <= 180
    assert "بندپارچه‌ای" in " ".join(context)
    assert "رنگ سرمه‌ای" in " ".join(context)


async def test_summary_is_private_bounded_and_stores_source_version(chat, monkeypatch):
    client, sessions, trip_id, tokens = chat
    case_id = (await client.post("cases", json=report(trip_id))).json()["case_id"]
    other_payload = report(trip_id)
    other_payload["body"] = "OTHER_CASE_SECRET"
    assert (await client.post("cases", json=other_payload)).status_code == 201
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
    async with sessions.begin() as db:
        case = await db.get(Case, case_id)
        first = await db.scalar(select(Message).where(Message.case_id == case_id))
        first.body = "بندپارچه‌ای " + "کلمه " * 400
        db.add(
            Message(
                case_id=case_id,
                author_id=first.author_id,
                client_message_id=uuid4(),
                seq_no=2,
                sender="passenger",
                body="رنگ صحیح سرمه‌ای",
                status="complete",
                finished_at=datetime.now(UTC),
            )
        )
        db.add(
            InternalNote(
                case_id=case_id,
                author_id=case.operator_id,
                client_note_id=uuid4(),
                body="SECRET_PRIVATE_NOTE",
            )
        )
        case.chat_version += 1
    seen = []

    async def model(messages):
        seen.extend(messages)
        return "بند پارچه‌ای؛ رنگ سرمه‌ای. محل دقیق نامشخص است. کجا مانده؟"

    monkeypatch.setattr(summaries, "generate_summary", model)
    path = f"cases/{case_id}/summaries"
    try:
        assert (await client.post(path)).status_code == 403
        assert (await client.get(path)).status_code == 403
        result = await client.post(path, headers={"Authorization": tokens[2]})
        assert result.status_code == 200
        data = result.json()
        assert data["source_chat_version"] == 2
        assert "سرمه‌ای" in data["model_text"]
        assert conversation_tokens(seen) <= 180
        assert "بندپارچه‌ای" in " ".join(seen)
        assert "سرمه‌ای" in " ".join(seen)
        assert "SECRET_PRIVATE_NOTE" not in " ".join(seen)
        assert "OTHER_CASE_SECRET" not in " ".join(seen)
        async with sessions() as db:
            job = await db.get(AIRequest, data["id"])
            assert job.status == "succeeded"
            assert job.input_tokens == conversation_tokens(seen)
        assert (await client.get(path, headers={"Authorization": tokens[2]})).json()[0][
            "id"
        ] == data["id"]
    finally:
        async with sessions.begin() as db:
            await db.execute(
                delete(ChatSummary).where(
                    ChatSummary.ai_request_id.in_(
                        select(AIRequest.id).where(AIRequest.case_id == case_id)
                    )
                )
            )
            await db.execute(delete(InternalNote).where(InternalNote.case_id == case_id))


async def test_model_failure_leaves_case_available(chat, monkeypatch):
    client, sessions, trip_id, tokens = chat
    case_id = (await client.post("cases", json=report(trip_id))).json()["case_id"]
    await client.post(
        f"cases/{case_id}/request-operator", headers={"Idempotency-Key": str(uuid4())}
    )
    await client.post(
        f"cases/{case_id}/accept",
        headers={"Authorization": tokens[2], "Idempotency-Key": str(uuid4())},
    )

    async def broken(messages):
        raise RuntimeError("private error")

    monkeypatch.setattr(summaries, "generate_summary", broken)
    response = await client.post(f"cases/{case_id}/summaries", headers={"Authorization": tokens[2]})
    assert response.status_code == 503
    assert "private error" not in response.text
    assert (await client.get(f"cases/{case_id}")).json()["status"] == "in_progress"
    async with sessions() as db:
        job = await db.scalar(
            select(AIRequest).where(AIRequest.case_id == case_id, AIRequest.purpose == "summary")
        )
        assert job.status == "failed"


async def test_new_chat_during_generation_marks_summary_stale(chat, monkeypatch):
    client, sessions, trip_id, tokens = chat
    case_id = (await client.post("cases", json=report(trip_id))).json()["case_id"]
    await client.post(
        f"cases/{case_id}/request-operator", headers={"Idempotency-Key": str(uuid4())}
    )
    await client.post(
        f"cases/{case_id}/accept",
        headers={"Authorization": tokens[2], "Idempotency-Key": str(uuid4())},
    )

    async def delayed(messages):
        async with sessions.begin() as db:
            case = await db.get(Case, case_id)
            case.chat_version += 1
        return "اطلاعات قدیمی"

    monkeypatch.setattr(summaries, "generate_summary", delayed)
    try:
        result = await client.post(
            f"cases/{case_id}/summaries", headers={"Authorization": tokens[2]}
        )
        assert result.status_code == 200
        assert result.json()["stale"] is True
        assert (
            await client.get(f"cases/{case_id}/summaries", headers={"Authorization": tokens[2]})
        ).json()[0]["stale"] is True
    finally:
        async with sessions.begin() as db:
            await db.execute(
                delete(ChatSummary).where(
                    ChatSummary.ai_request_id.in_(
                        select(AIRequest.id).where(AIRequest.case_id == case_id)
                    )
                )
            )


async def test_access_revoked_while_model_runs_does_not_return_summary(chat, monkeypatch):
    client, sessions, trip_id, tokens = chat
    case_id = (await client.post("cases", json=report(trip_id))).json()["case_id"]
    await client.post(
        f"cases/{case_id}/request-operator", headers={"Idempotency-Key": str(uuid4())}
    )
    await client.post(
        f"cases/{case_id}/accept",
        headers={"Authorization": tokens[2], "Idempotency-Key": str(uuid4())},
    )

    async def revoked(messages):
        async with sessions.begin() as db:
            case = await db.get(Case, case_id)
            case.operator_id = None
            case.status = "waiting"
        return "متن محرمانهٔ خلاصه"

    monkeypatch.setattr(summaries, "generate_summary", revoked)
    response = await client.post(f"cases/{case_id}/summaries", headers={"Authorization": tokens[2]})
    assert response.status_code == 404
    assert "متن محرمانه" not in response.text
    async with sessions() as db:
        job = await db.scalar(
            select(AIRequest).where(AIRequest.case_id == case_id, AIRequest.purpose == "summary")
        )
        assert job.status == "failed"
        assert await db.get(ChatSummary, job.id) is None
