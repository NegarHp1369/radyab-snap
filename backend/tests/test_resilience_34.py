import asyncio
import os
import socket
import subprocess
import sys
import time
from datetime import UTC, datetime
from uuid import uuid4

import httpx
from sqlalchemy import delete, select
from test_passenger_chat import chat as chat
from test_passenger_chat import report

from app.assistant import service as assistant_service
from app.assistant import stream_events
from app.assistant.token_usage import conversation_tokens, text_tokens
from app.models import AIRequest, InternalNote


async def test_four_streams_do_not_block_read_or_note(chat, monkeypatch):
    client, sessions, trip_id, tokens = chat
    case_ids = []
    for index in range(5):
        payload = report(trip_id)
        payload["body"] = f"parcel {index}"
        case_ids.append((await client.post("cases", json=payload)).json()["case_id"])
    request_ids = [
        (await client.get(f"cases/{case_id}")).json()["reply_request_id"]
        for case_id in case_ids[:4]
    ]
    first_chunks = asyncio.Queue()
    times = {}

    async def model(messages):
        index = int(messages[-1].split()[-1])
        times[index] = [time.monotonic()]
        for part in range(4):
            await asyncio.sleep(1)
            yield f"case-{index}-part-{part} "
            if part == 0:
                times[index].append(time.monotonic())
                await first_chunks.put(index)
        times[index].append(time.monotonic())

    monkeypatch.setattr(assistant_service, "stream_fake_reply", model)
    streams = [
        asyncio.create_task(client.get(f"cases/{case_id}/stream", params={"request_id": rid}))
        for case_id, rid in zip(case_ids, request_ids, strict=False)
    ]
    note_id = str(uuid4())
    headers = {"Authorization": tokens[2]}
    try:
        assert len({await asyncio.wait_for(first_chunks.get(), 8) for _ in range(4)}) == 4
        for case_id in case_ids[:4]:
            detail = (await client.get(f"cases/{case_id}")).json()
            assert detail["retry_message_id"] is None
        async with sessions() as db:
            statuses = list(
                await db.scalars(
                    select(AIRequest.status).where(AIRequest.case_id.in_(case_ids[:4]))
                )
            )
            assert statuses == ["streaming"] * 4
        cases = await client.get("cases", headers=headers)
        assert cases.status_code == 200
        assert any(case["id"] == case_ids[4] for case in cases.json())
        read = await client.get(f"cases/{case_ids[4]}/notes", headers=headers)
        assert read.status_code == 200
        note = await client.post(
            f"cases/{case_ids[4]}/notes",
            headers=headers,
            json={"body": "local test note", "client_note_id": note_id},
        )
        assert note.status_code == 200
        assert not any(task.done() for task in streams)
        results = await asyncio.gather(*streams)
        for index, result in enumerate(results):
            assert result.status_code == 200
            assert all(f"case-{index}-part-{part}" in result.text for part in range(4))
            assert all(
                f"case-{other}-part-" not in result.text for other in range(4) if other != index
            )
            assert "event: done" in result.text
        notes = (await client.get(f"cases/{case_ids[4]}/notes", headers=headers)).json()
        assert [n["client_note_id"] for n in notes].count(note_id) == 1
        async with sessions() as db:
            for index, case_id in enumerate(case_ids[:4]):
                jobs = list(await db.scalars(select(AIRequest).where(AIRequest.case_id == case_id)))
                assert len(jobs) == 1
                job = jobs[0]
                assert job.input_tokens == conversation_tokens([f"parcel {index}"])
                assert job.output_tokens == text_tokens(
                    "".join(f"case-{index}-part-{part} " for part in range(4))
                )
                first_seconds = (job.first_chunk_at - job.started_at).total_seconds()
                total_seconds = (job.finished_at - job.started_at).total_seconds()
                print(
                    f"case={case_id} first={first_seconds:.3f}s total={total_seconds:.3f}s "
                    f"requests={len(jobs)} input={job.input_tokens} output={job.output_tokens}"
                )
    finally:
        for task in streams:
            if not task.done():
                task.cancel()
        await asyncio.gather(*streams, return_exceptions=True)
        async with sessions.begin() as db:
            await db.execute(delete(InternalNote).where(InternalNote.case_id == case_ids[4]))


async def test_model_failure_preserves_case_and_allows_retry(chat, monkeypatch):
    client, sessions, trip_id, _ = chat
    case_id = (await client.post("cases", json=report(trip_id))).json()["case_id"]
    request_id = (await client.get(f"cases/{case_id}")).json()["reply_request_id"]

    async def failing_model(sessions, case_id):
        yield "partial"
        raise RuntimeError("simulated model disconnect")

    monkeypatch.setattr(stream_events, "generate_reply", failing_model)
    result = await client.get(f"cases/{case_id}/stream", params={"request_id": request_id})
    assert "event: delta" in result.text
    assert "event: error" in result.text
    assert "event: done" not in result.text
    detail = (await client.get(f"cases/{case_id}")).json()
    assert detail["status"] == "ai_active"
    assert detail["retry_message_id"] is not None
    async with sessions() as db:
        job = await db.scalar(select(AIRequest).where(AIRequest.case_id == case_id))
        assert job.status == "failed"
        assert job.output_message_id is None
    retry = await client.post(
        f"cases/{case_id}/messages/{detail['retry_message_id']}/retry",
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert retry.status_code == 202


def test_exercise_token_estimate_counts_words_punctuation_and_overhead():
    assert text_tokens("سلام، دنیا!") == 4
    assert conversation_tokens(["سلام، دنیا!"]) == 11
    assert conversation_tokens(["a", "12345"]) == 14


async def test_stream_records_exercise_token_estimates_and_first_chunk(chat, monkeypatch):
    client, sessions, trip_id, _ = chat
    case_id = (await client.post("cases", json=report(trip_id))).json()["case_id"]
    request_id = (await client.get(f"cases/{case_id}")).json()["reply_request_id"]

    async def model(messages):
        assert messages == ["کلید"]
        yield "سلام، "
        yield "دنیا!"

    monkeypatch.setattr(assistant_service, "stream_fake_reply", model)
    response = await client.get(f"cases/{case_id}/stream", params={"request_id": request_id})
    assert "event: done" in response.text
    async with sessions() as db:
        job = await db.scalar(select(AIRequest).where(AIRequest.case_id == case_id))
        assert job.input_tokens == conversation_tokens(["کلید"])
        assert job.output_tokens == text_tokens("سلام، دنیا!")
        assert job.started_at <= job.first_chunk_at <= job.finished_at


async def test_restart_recovers_a_reply_left_streaming_by_a_crash(chat):
    client, sessions, trip_id, _ = chat
    case_id = (await client.post("cases", json=report(trip_id))).json()["case_id"]
    async with sessions.begin() as db:
        job = await db.scalar(select(AIRequest).where(AIRequest.case_id == case_id))
        job.status = "streaming"
        job.started_at = datetime.now(UTC)
    # A new application lifespan simulates startup after an unclean shutdown.
    app = client._transport.app
    async with app.router.lifespan_context(app):
        detail = (await client.get(f"cases/{case_id}")).json()
        assert detail["retry_message_id"] is not None


async def test_real_server_kill_then_restart_recovers(chat, database_url):
    client, sessions, trip_id, tokens = chat
    case_id = (await client.post("cases", json=report(trip_id))).json()["case_id"]
    request_id = (await client.get(f"cases/{case_id}")).json()["reply_request_id"]
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = dict(os.environ)
    env.update(
        DATABASE_URL=database_url,
        JWT_SECRET=client._transport.app.state.settings.jwt_secret.get_secret_value(),
        PREVIEW_ONLY="false",
        LLM_MODE="mock",
    )
    process = None

    async def start():
        proc = await asyncio.to_thread(
            subprocess.Popen,
            [
                sys.executable,
                "-B",
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        for _ in range(100):
            if proc.poll() is not None:
                raise RuntimeError("test server failed to start")
            try:
                async with httpx.AsyncClient() as probe:
                    if (
                        await probe.get(f"http://127.0.0.1:{port}/api/v1/health")
                    ).status_code == 200:
                        return proc
            except httpx.TransportError:
                pass
            await asyncio.sleep(0.1)
        proc.kill()
        raise TimeoutError("test server failed to start")

    try:
        process = await start()
        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}/api/v1/",
            headers={"Authorization": tokens[0]},
            timeout=10,
        ) as http:
            async with http.stream(
                "GET", f"cases/{case_id}/stream", params={"request_id": request_id}
            ) as response:
                assert response.status_code == 200
                async for line in response.aiter_lines():
                    if line.startswith("data:"):
                        break
                process.kill()
                await asyncio.to_thread(process.wait, 10)
            process = await start()
            detail = (await http.get(f"cases/{case_id}")).json()
            assert detail["retry_message_id"] is not None
            retry = await http.post(
                f"cases/{case_id}/messages/{detail['retry_message_id']}/retry",
                headers={"Idempotency-Key": str(uuid4())},
            )
            assert retry.status_code == 202
    finally:
        if process and process.poll() is None:
            process.kill()
            await asyncio.to_thread(process.wait, 10)
