import asyncio
from uuid import uuid4

from test_passenger_chat import chat as chat
from test_passenger_chat import report

from app.assistant import stream_events


async def test_handoff_cannot_commit_between_stream_check_and_publication(chat, monkeypatch):
    client, _, trip_id, tokens = chat
    case_id = (await client.post("cases", json=report(trip_id))).json()["case_id"]
    request_id = (await client.get(f"cases/{case_id}")).json()["reply_request_id"]
    checked, resume, first_sent, next_chunk = (asyncio.Event() for _ in range(4))
    original = stream_events.can_publish_chunk
    first = True

    async def gated_check(*args):
        nonlocal first
        result = await original(*args)
        if first and result:
            first = False
            checked.set()
            await resume.wait()
        return result

    async def model(sessions, case_id):
        yield "FIRST"
        first_sent.set()
        await next_chunk.wait()
        yield "LATE"

    monkeypatch.setattr(stream_events, "can_publish_chunk", gated_check)
    monkeypatch.setattr(stream_events, "generate_reply", model)
    stream = asyncio.create_task(
        client.get(f"cases/{case_id}/stream", params={"request_id": request_id})
    )
    handoff = None
    try:
        await asyncio.wait_for(checked.wait(), 5)
        handoff = asyncio.create_task(
            client.post(
                f"cases/{case_id}/request-operator", headers={"Idempotency-Key": str(uuid4())}
            )
        )
        await asyncio.sleep(0.2)
        committed_before_send = handoff.done()
        if committed_before_send:
            assert (await handoff).status_code == 200
            assert (
                await client.post(
                    f"cases/{case_id}/accept",
                    headers={"Authorization": tokens[2], "Idempotency-Key": str(uuid4())},
                )
            ).status_code == 200
        resume.set()
        if not committed_before_send:
            await asyncio.wait_for(first_sent.wait(), 5)
            assert (await asyncio.wait_for(handoff, 5)).status_code == 200
            assert (
                await client.post(
                    f"cases/{case_id}/accept",
                    headers={"Authorization": tokens[2], "Idempotency-Key": str(uuid4())},
                )
            ).status_code == 200
        next_chunk.set()
        result = await asyncio.wait_for(stream, 5)
        assert "LATE" not in result.text
        assert "event: done" not in result.text
        if committed_before_send:
            assert "FIRST" not in result.text
    finally:
        resume.set()
        next_chunk.set()
        for task in (stream, handoff):
            if task is not None and not task.done():
                task.cancel()
        await asyncio.gather(
            *(t for t in (stream, handoff) if t is not None), return_exceptions=True
        )
