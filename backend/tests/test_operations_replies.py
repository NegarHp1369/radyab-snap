"""T07 uses the real waiting-case, login and independent observer fixtures from #13."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from time import perf_counter_ns
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from pydantic import SecretStr
from sqlalchemy import delete, select, text, update
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from test_operations_accept import WaitingCase, client, login
from test_operations_accept import app as app
from test_operations_accept import observer as observer
from test_operations_accept import operator as operator
from test_operations_accept import password as password
from test_operations_accept import waiting as waiting

from app.models import AIRequest, Case, InternalNote, Message, User


def message(body: str) -> dict[str, str]:
    return {"body": body, "client_message_id": str(uuid4())}


@pytest.fixture
async def passenger(
    app: FastAPI, waiting: WaitingCase, password: SecretStr
) -> AsyncIterator[AsyncClient]:
    async with client(app) as http:
        await login(http, waiting.passenger, password)
        yield http


@pytest.fixture
async def path(waiting: WaitingCase, operator: AsyncClient) -> str:
    accepted = await operator.post(waiting.path, headers={"Idempotency-Key": str(uuid4())})
    assert accepted.status_code == 200
    return f"/api/v1/cases/{waiting.id}/messages"


async def check_messages(
    observer: AsyncEngine,
    waiting: WaitingCase,
    passenger: AsyncClient,
    expected: list[tuple[int, dict[str, str]]],
    *,
    version: int = 6,
) -> None:
    # The waiting fixture starts at chat_version 2 with no stored messages.
    async with observer.connect() as db:
        versions = await db.execute(
            select(Case.version, Case.chat_version).where(Case.id == waiting.id)
        )
        assert versions.one() == (version, 2 + len(expected))
        assert await db.scalar(select(AIRequest.id).where(AIRequest.case_id == waiting.id)) is None
        rows = (
            await db.execute(
                select(
                    Message.id,
                    Message.author_id,
                    Message.client_message_id,
                    Message.sender,
                    Message.seq_no,
                    Message.body,
                    Message.status,
                )
                .where(Message.case_id == waiting.id)
                .order_by(Message.seq_no)
            )
        ).all()
    assert len(rows) == len(expected)
    history = await passenger.get(f"/api/v1/cases/{waiting.id}/messages?after=0")
    assert history.status_code == 200
    public = history.json()
    assert len(public) == len(rows)
    for seq, (row, (author, payload), item) in enumerate(
        zip(rows, expected, public, strict=True), 1
    ):
        sender = "passenger" if author == waiting.passenger.id else "operator"
        assert row[1:] == (
            author,
            UUID(payload["client_message_id"]),
            sender,
            seq,
            payload["body"],
            "complete",
        )
        assert set(item) == {
            "id",
            "sender",
            "seq_no",
            "body",
            "status",
            "created_at",
            "finished_at",
        }
        assert (item["id"], item["sender"], item["seq_no"], item["body"], item["status"]) == (
            row.id,
            sender,
            seq,
            payload["body"],
            "complete",
        )


async def wait_for_writers(gate: AsyncConnection, count: int) -> None:
    # Two SELECT FOR UPDATEs may form a queue behind this fixture's row lock.
    blocked = text("""
        WITH RECURSIVE writers(pid) AS (
            SELECT pg_backend_pid()
            UNION
            SELECT locks.pid FROM pg_locks AS locks
            JOIN writers ON writers.pid = ANY(pg_blocking_pids(locks.pid))
            WHERE locks.relation IN ('cases'::regclass, 'users'::regclass)
              AND locks.mode = 'RowShareLock'
        )
        SELECT count(*) - 1 FROM writers
    """)
    while True:
        if await gate.scalar(blocked) == count:
            return
        await asyncio.sleep(0.01)


@pytest.mark.parametrize("replay", [False, True], ids=["non_assignee", "parallel_retry"])
async def test_overlapping_replies(
    replay: bool,
    app: FastAPI,
    password: SecretStr,
    waiting: WaitingCase,
    observer: AsyncEngine,
    path: str,
    operator: AsyncClient,
    passenger: AsyncClient,
) -> None:
    a, b = waiting.operators
    first = message("Assigned reply")
    second = first if replay else message("Rejected reply")
    barrier = asyncio.Barrier(2)
    sent, received = [], []

    async def post(http: AsyncClient, payload: dict[str, str]) -> Response:
        await barrier.wait()
        sent.append(perf_counter_ns())
        response = await http.post(path, json=payload)
        received.append(perf_counter_ns())
        return response

    async with client(app) as other:
        await login(other, a if replay else b, password)
        async with asyncio.timeout(10), asyncio.TaskGroup() as group:
            async with observer.begin() as gate:
                await gate.execute(select(Case.id).where(Case.id == waiting.id).with_for_update())
                one = group.create_task(post(operator, first))
                two = group.create_task(post(other, second))
                await wait_for_writers(gate, 2)
    assert max(sent) < min(received)
    assert one.result().status_code == 200
    assert two.result().status_code == (200 if replay else 404)
    if replay:
        assert one.result().json() == two.result().json()
    else:
        assert two.result().json() == {"detail": "Case not found"}
    await check_messages(observer, waiting, passenger, [(a.id, first)])
    print(f"HTTP 200/{two.result().status_code}, overlap_ns={min(received) - max(sent)}, writers=2")


async def test_closed_case_rejects_even_a_previous_reply(
    path: str,
    operator: AsyncClient,
    observer: AsyncEngine,
    waiting: WaitingCase,
    passenger: AsyncClient,
) -> None:
    reply = message("First reply")
    assert (await operator.post(path, json=reply)).status_code == 200
    async with observer.begin() as db:
        await db.execute(
            update(Case)
            .where(Case.id == waiting.id)
            .values(status="closed", closed_at=datetime.now(UTC))
        )
    assert (await operator.post(path, json=reply)).status_code == 409
    assert (await operator.post(path, json=message("Late"))).status_code == 409
    await check_messages(observer, waiting, passenger, [(waiting.operators[0].id, reply)])


async def test_reassignment_while_sending_blocks_old_author_and_replay(
    app: FastAPI,
    password: SecretStr,
    waiting: WaitingCase,
    observer: AsyncEngine,
    path: str,
    operator: AsyncClient,
    passenger: AsyncClient,
) -> None:
    a, b = waiting.operators
    first, last = message("Before reassignment"), message("After reassignment")
    assert (await operator.post(path, json=first)).status_code == 200
    # #31 is pending. Commit a fixture reassignment while A waits on the case lock.
    async with asyncio.timeout(10), asyncio.TaskGroup() as group:
        async with observer.begin() as gate:
            await gate.execute(
                update(Case).where(Case.id == waiting.id).values(operator_id=b.id, version=7)
            )
            pending = group.create_task(operator.post(path, json=message("During reassignment")))
            await wait_for_writers(gate, 1)
    assert pending.result().status_code == 404
    assert (await operator.get("/api/v1/me")).status_code == 200
    for payload in [first, message("From stale panel")]:
        assert (await operator.post(path, json=payload)).status_code == 404
    await check_messages(observer, waiting, passenger, [(a.id, first)], version=7)
    async with client(app) as other:
        await login(other, b, password)
        assert (await other.post(path, json=last)).status_code == 200
    await check_messages(observer, waiting, passenger, [(a.id, first), (b.id, last)], version=7)


async def test_operator_deactivated_during_request_cannot_publish(
    waiting: WaitingCase,
    observer: AsyncEngine,
    path: str,
    operator: AsyncClient,
    passenger: AsyncClient,
) -> None:
    # Authentication sees the committed active user. Hold both rows so that the
    # write can only proceed after the deactivation transaction has committed.
    async with asyncio.timeout(10), asyncio.TaskGroup() as group:
        async with observer.begin() as gate:
            await gate.execute(
                update(User).where(User.id == waiting.operators[0].id).values(is_active=False)
            )
            await gate.execute(select(Case.id).where(Case.id == waiting.id).with_for_update())
            pending = group.create_task(operator.post(path, json=message("Revoked")))
            await wait_for_writers(gate, 1)
    assert pending.result().status_code == 401
    assert pending.result().headers["www-authenticate"] == "Bearer"
    await check_messages(observer, waiting, passenger, [])


async def test_retry_after_lost_ack_and_new_intent(
    waiting: WaitingCase,
    observer: AsyncEngine,
    path: str,
    operator: AsyncClient,
    passenger: AsyncClient,
) -> None:
    author = waiting.operators[0].id
    question, reply = message("Question"), message("Answer")
    assert (await passenger.post(path, json=question)).status_code == 200
    await operator.post(path, json=reply)  # Discard the acknowledgment.
    expected = [(waiting.passenger.id, question), (author, reply)]
    await check_messages(observer, waiting, passenger, expected)
    original = (await passenger.get(path + "?after=0")).json()[-1]
    retry = await operator.post(path, json=reply)
    assert retry.status_code == 200
    assert retry.headers["cache-control"] == "no-store"
    assert retry.json() == original
    changed = await operator.post(path, json={**reply, "body": "Different"})
    assert changed.status_code == 409
    await check_messages(observer, waiting, passenger, expected)
    fresh = message(reply["body"])
    assert (await operator.post(path, json=fresh)).status_code == 200
    await check_messages(observer, waiting, passenger, [*expected, (author, fresh)])


async def test_rejected_input_and_private_note_stay_out_of_chat(
    app: FastAPI,
    waiting: WaitingCase,
    observer: AsyncEngine,
    path: str,
    operator: AsyncClient,
    passenger: AsyncClient,
) -> None:
    async with client(app) as anonymous:
        assert (await anonymous.post(path, json=message("Anonymous"))).status_code == 401
    for http, payload in [
        (operator, message(" \n\t ")),
        (operator, {**message("Invalid"), "client_message_id": "invalid"}),
        (operator, {**message("Forged"), "author_id": waiting.operators[1].id}),
        (passenger, {**message("Spoofed"), "sender": "operator"}),
    ]:
        rejected = await http.post(path, json=payload)
        assert rejected.status_code == 422
        assert rejected.json() == {"detail": "Invalid chat input"}
    await check_messages(observer, waiting, passenger, [])
    note_id = uuid4()
    try:
        saved = await operator.post(
            f"/api/v1/cases/{waiting.id}/notes",
            json={"client_note_id": str(note_id), "body": uuid4().hex},
        )
        assert saved.status_code == 200
        reply = message("Public")
        assert (await operator.post(path, json=reply)).status_code == 200
        await check_messages(observer, waiting, passenger, [(waiting.operators[0].id, reply)])
    finally:
        async with observer.begin() as db:
            await db.execute(
                delete(InternalNote).where(
                    InternalNote.case_id == waiting.id, InternalNote.client_note_id == note_id
                )
            )


async def test_unassigned_case_denies_operator(
    waiting: WaitingCase,
    observer: AsyncEngine,
    operator: AsyncClient,
    passenger: AsyncClient,
) -> None:
    path = f"/api/v1/cases/{waiting.id}/messages"
    for status in ["waiting", "ai_active"]:
        async with observer.begin() as db:
            await db.execute(update(Case).where(Case.id == waiting.id).values(status=status))
        assert (await operator.post(path, json=message("No assignment"))).status_code == 404
        await check_messages(observer, waiting, passenger, [], version=5)
