import asyncio
import json
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import delete, select
from test_passenger_chat import chat as chat
from test_passenger_chat import report

from app.assistant import avalai
from app.assistant.token_usage import conversation_tokens
from app.models import AIRequest, ChatSummary, InternalNote
from app.settings import Settings


def config():
    return Settings(_env_file=None, llm_mode="live", llm_api_key=SecretStr("synthetic-key"))


def test_settings_hide_key_and_disallow_untrusted_provider_hosts():
    assert "synthetic-key" not in repr(config())
    with pytest.raises(ValueError):
        Settings(_env_file=None, llm_base_url="https://evil.example/v1")


async def test_live_requires_key_and_never_uses_an_empty_credential():
    settings = Settings(_env_file=None, llm_mode="live", llm_api_key=SecretStr(""))
    with pytest.raises(avalai.ModelUnavailable):
        _ = [
            part async for part in avalai.stream_reply(settings, [{"role": "user", "content": "x"}])
        ]


async def test_mock_mode_never_contacts_provider(chat, monkeypatch):
    client, _, trip_id, _ = chat
    case_id = (await client.post("cases", json=report(trip_id))).json()["case_id"]
    request_id = (await client.get(f"cases/{case_id}")).json()["reply_request_id"]

    def forbidden():
        raise AssertionError("mock mode attempted a provider connection")

    monkeypatch.setattr(avalai, "make_client", forbidden)
    response = await client.get(f"cases/{case_id}/stream", params={"request_id": request_id})
    assert response.status_code == 200 and "event: done" in response.text


async def test_live_stream_uses_expected_provider_contract(monkeypatch):
    requests = []

    async def handler(request):
        requests.append(request)
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=(
                'data: {"choices":[{"delta":{"content":"سلام "},"finish_reason":null}]}\n\n'
                'data: {"choices":[{"delta":{"content":"دنیا"},"finish_reason":null}]}\n\n'
                'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
                "data: [DONE]\n\n"
            ),
        )

    monkeypatch.setattr(
        avalai, "make_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    messages = [{"role": "user", "content": "سلام"}]
    assert [part async for part in avalai.stream_reply(config(), messages)] == ["سلام ", "دنیا"]
    sent = requests[0]
    assert str(sent.url) == "https://api.avalai.ir/v1/chat/completions"
    assert sent.headers["authorization"] == "Bearer synthetic-key"
    payload = json.loads(sent.content)
    assert payload["model"] == "deepseek-v4.1-flash"
    assert payload["stream"] is True and payload["max_tokens"] <= 256
    assert payload["thinking"] == {"type": "disabled"}
    assert payload["messages"] == messages


async def test_truncated_or_failed_stream_never_completes(monkeypatch):
    async def handler(request):
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=(
                'data: {"choices":[{"delta":{"content":"partial"},"finish_reason":null}]}\n\n'
                'data: {"choices":[{"delta":{},"finish_reason":"length"}]}\n\n'
                "data: [DONE]\n\n"
            ),
        )

    monkeypatch.setattr(
        avalai, "make_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    with pytest.raises(avalai.ModelUnavailable):
        _ = [
            part async for part in avalai.stream_reply(config(), [{"role": "user", "content": "x"}])
        ]


def activate(client):
    settings = client._transport.app.state.settings
    settings.llm_mode = "live"
    settings.llm_api_key = SecretStr("synthetic-key")


async def test_live_chat_uses_only_public_messages_of_selected_case(chat, monkeypatch):
    client, sessions, trip_id, tokens = chat
    original = report(trip_id)
    original["body"] = "کیف من سرمه‌ای است"
    case_id = (await client.post("cases", json=original)).json()["case_id"]
    other = report(trip_id)
    other["body"] = "OTHER_CASE_SECRET"
    assert (await client.post("cases", json=other)).status_code == 201
    note = await client.post(
        f"cases/{case_id}/notes",
        headers={"Authorization": tokens[2]},
        json={"body": "INTERNAL_NOTE_SECRET", "client_note_id": str(uuid4())},
    )
    assert note.status_code == 200
    request_id = (await client.get(f"cases/{case_id}")).json()["reply_request_id"]
    activate(client)
    payloads = []

    async def handler(request):
        payloads.append(json.loads(request.content))
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=(
                'data: {"choices":[{"delta":{"content":"چه نشانه‌ای دارد؟"},'
                '"finish_reason":null}]}\n\n'
                'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
                "data: [DONE]\n\n"
            ),
        )

    monkeypatch.setattr(
        avalai, "make_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    try:
        response = await client.get(f"cases/{case_id}/stream", params={"request_id": request_id})
        assert response.status_code == 200 and "event: done" in response.text
        assert len(payloads) == 1
        sent = " ".join(message["content"] for message in payloads[0]["messages"])
        assert "کیف من سرمه‌ای است" in sent
        assert "INTERNAL_NOTE_SECRET" not in sent and "OTHER_CASE_SECRET" not in sent
        assert payloads[0]["messages"][0]["role"] == "system"
        async with sessions() as db:
            job = await db.scalar(select(AIRequest).where(AIRequest.case_id == case_id))
            assert job.status == "succeeded" and job.model_name == "deepseek-v4.1-flash"
    finally:
        async with sessions.begin() as db:
            await db.execute(delete(InternalNote).where(InternalNote.case_id == case_id))


async def test_live_summary_keeps_budget_and_does_not_send_notes(chat, monkeypatch):
    client, sessions, trip_id, tokens = chat
    case_id = (await client.post("cases", json=report(trip_id))).json()["case_id"]
    await client.post(
        f"cases/{case_id}/request-operator", headers={"Idempotency-Key": str(uuid4())}
    )
    await client.post(
        f"cases/{case_id}/accept",
        headers={"Authorization": tokens[2], "Idempotency-Key": str(uuid4())},
    )
    await client.post(
        f"cases/{case_id}/notes",
        headers={"Authorization": tokens[2]},
        json={"body": "DO_NOT_SEND", "client_note_id": str(uuid4())},
    )
    activate(client)
    payloads = []

    async def handler(request):
        payloads.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "خلاصهٔ عمومی"}, "finish_reason": "stop"}]},
        )

    monkeypatch.setattr(
        avalai, "make_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    try:
        response = await client.post(
            f"cases/{case_id}/summaries", headers={"Authorization": tokens[2]}
        )
        assert response.status_code == 200 and response.json()["model_text"] == "خلاصهٔ عمومی"
        assert len(payloads) == 1 and payloads[0]["stream"] is False
        assert "DO_NOT_SEND" not in str(payloads[0]["messages"])
        assert conversation_tokens([m["content"] for m in payloads[0]["messages"]]) <= 180
        async with sessions() as db:
            job = await db.get(AIRequest, response.json()["id"])
            assert job.model_name == "deepseek-v4.1-flash" and job.status == "succeeded"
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


async def test_live_cancel_closes_upstream_stream(chat, monkeypatch):
    client, sessions, trip_id, _ = chat
    case_id = (await client.post("cases", json=report(trip_id))).json()["case_id"]
    request_id = (await client.get(f"cases/{case_id}")).json()["reply_request_id"]
    activate(client)
    waiting, closed = asyncio.Event(), asyncio.Event()

    class DelayedStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            try:
                yield b'data: {"choices":[{"delta":{"content":"first"},"finish_reason":null}]}\n\n'
                waiting.set()
                await asyncio.Event().wait()
            finally:
                closed.set()

        async def aclose(self):
            closed.set()

    async def handler(request):
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, stream=DelayedStream()
        )

    monkeypatch.setattr(
        avalai, "make_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    task = asyncio.create_task(
        client.get(f"cases/{case_id}/stream", params={"request_id": request_id})
    )
    try:
        await asyncio.wait_for(waiting.wait(), 5)
        cancelled = await client.post(
            f"cases/{case_id}/stream/cancel", params={"request_id": request_id}
        )
        assert cancelled.status_code == 200
        response = await asyncio.wait_for(task, 5)
        assert "first" in response.text and "event: done" not in response.text
        assert closed.is_set()
        async with sessions() as db:
            job = await db.scalar(select(AIRequest).where(AIRequest.case_id == case_id))
            assert job.status == "cancelled"
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_live_provider_error_does_not_leak_private_details(chat, monkeypatch):
    client, sessions, trip_id, _ = chat
    case_id = (await client.post("cases", json=report(trip_id))).json()["case_id"]
    request_id = (await client.get(f"cases/{case_id}")).json()["reply_request_id"]
    activate(client)

    async def handler(request):
        return httpx.Response(401, text="synthetic-key PRIVATE_PROVIDER_ERROR")

    monkeypatch.setattr(
        avalai, "make_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    response = await client.get(f"cases/{case_id}/stream", params={"request_id": request_id})
    assert "event: error" in response.text and "event: done" not in response.text
    assert "synthetic-key" not in response.text and "PRIVATE_PROVIDER_ERROR" not in response.text
    async with sessions() as db:
        job = await db.scalar(select(AIRequest).where(AIRequest.case_id == case_id))
        assert job.status == "failed"
