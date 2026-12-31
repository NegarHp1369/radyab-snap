import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from secrets import token_urlsafe
from time import monotonic
from uuid import uuid4

import pytest
from argon2 import PasswordHasher
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import delete, select, text, update
from sqlalchemy.ext.asyncio import AsyncConnection

from app.main import create_app
from app.models import AIRequest, Case, CaseEvent, InternalNote, Message, Trip, User, Vehicle
from app.settings import Settings


@dataclass
class Scenario:
    app: FastAPI
    case: Case
    a: AsyncClient
    b: AsyncClient
    passenger: AsyncClient
    b_id: int

    @property
    def path(self) -> str:
        return f"/api/v1/cases/{self.case.id}/notes"


@pytest.fixture
async def scenario(database_url: str, tmp_path: Path) -> AsyncIterator[Scenario]:
    settings = Settings(
        _env_file=None, database_url=database_url, llm_mode="mock", preview_only=False
    )
    app = create_app(settings, tmp_path)
    password = token_urlsafe()
    password_hash = PasswordHasher().hash(password)
    users = [
        User(username=uuid4().hex, display_name=name, role=role, password_hash=password_hash)
        for name, role in [("A", "operator"), ("B", "operator"), ("P", "passenger")]
    ]
    car = Vehicle(plate=uuid4().hex, model="Test", color="White")
    async with app.router.lifespan_context(app), AsyncExitStack() as stack:
        async with app.state.sessions.begin() as db:
            db.add_all([*users, car])
            await db.flush()
            trip = Trip(
                passenger_id=users[2].id,
                vehicle_id=car.id,
                origin="Start",
                destination="End",
                ended_at=datetime.now(UTC),
            )
            db.add(trip)
            await db.flush()
            case = Case(
                tracking_code=uuid4().hex,
                trip_id=trip.id,
                operator_id=users[0].id,
                kind="keys",
                status="in_progress",
                version=5,
                chat_version=2,
            )
            db.add(case)
            await db.flush()
            db.add(
                Message(
                    case_id=case.id,
                    author_id=users[2].id,
                    client_message_id=uuid4(),
                    seq_no=1,
                    sender="passenger",
                    body="Public message",
                    status="complete",
                    finished_at=datetime.now(UTC),
                )
            )

        try:
            clients = []
            for user in users:
                client = await stack.enter_async_context(
                    AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
                )
                result = await client.post(
                    "/api/v1/auth/login", json={"username": user.username, "password": password}
                )
                assert result.status_code == 200
                client.headers["Authorization"] = "Bearer " + result.json()["access_token"]
                clients.append(client)
            yield Scenario(app, case, *clients, users[1].id)
        finally:
            async with app.state.sessions.begin() as db:
                ids = select(Case.id).where(Case.trip_id == trip.id)
                await db.execute(delete(InternalNote).where(InternalNote.case_id.in_(ids)))
                await db.execute(delete(Message).where(Message.case_id.in_(ids)))
                await db.execute(delete(Case).where(Case.trip_id == trip.id))
                await db.execute(delete(Trip).where(Trip.id == trip.id))
                await db.execute(delete(Vehicle).where(Vehicle.id == car.id))
                await db.execute(delete(User).where(User.id.in_([user.id for user in users])))


async def assert_stored(conn: AsyncConnection, s: Scenario, bodies: list[str]) -> None:
    notes = await conn.scalars(
        select(InternalNote.body).where(InternalNote.case_id == s.case.id).order_by(InternalNote.id)
    )
    assert list(notes) == bodies
    case = await conn.execute(
        select(Case.version, Case.chat_version, Case.operator_id, Case.status).where(
            Case.id == s.case.id
        )
    )
    assert case.one() == (5, 2, s.case.operator_id, "in_progress")
    messages = await conn.scalars(select(Message.body).where(Message.case_id == s.case.id))
    assert list(messages) == ["Public message"]
    for model in (CaseEvent, AIRequest):
        assert await conn.scalar(select(model.id).where(model.case_id == s.case.id)) is None


async def test_both_operators_can_write_retry_and_read(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    client_id = str(uuid4())
    notes = []
    for client, author_id, name in [(s.a, s.case.operator_id, "A"), (s.b, s.b_id, "B")]:
        payload = {"client_note_id": client_id, "body": f"Note by {name}"}
        first = await client.post(s.path, json=payload)
        retry = await client.post(s.path, json=payload)
        assert [first.status_code, retry.status_code] == [200, 200]
        assert first.headers["cache-control"] == "no-store"
        note = first.json()
        assert retry.json() == note
        assert note == {
            **payload,
            "id": note["id"],
            "case_id": s.case.id,
            "author_id": author_id,
            "author_name": name,
            "created_at": note["created_at"],
        }
        assert datetime.fromisoformat(note["created_at"]).tzinfo is not None
        notes.append(note)

    for client in (s.a, s.b):
        result = await client.get(s.path)
        assert result.status_code == 200
        assert result.headers["cache-control"] == "no-store"
        assert result.json() == notes
    ids = await conn.scalars(
        select(InternalNote.id).where(InternalNote.case_id == s.case.id).order_by(InternalNote.id)
    )
    assert list(ids) == [note["id"] for note in notes]
    await assert_stored(conn, s, [note["body"] for note in notes])


async def test_rejects_anonymous_invalid_passenger_and_deactivated_operator(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    payload = {"client_note_id": str(uuid4()), "body": uuid4().hex}
    assert (await s.b.post(s.path, json=payload)).status_code == 200
    async with s.app.state.sessions.begin() as db:
        await db.execute(update(User).where(User.id == s.b_id).values(is_active=False))

    async def denied(client: AsyncClient, status: int) -> None:
        for result in (
            await client.get(s.path),
            await client.post(s.path, json=payload),
            await client.post(s.path, json={**payload, "client_note_id": str(uuid4())}),
        ):
            assert result.status_code == status
            assert payload["body"] not in result.text
            if status == 401:
                assert result.headers["www-authenticate"] == "Bearer"

    async with AsyncClient(transport=ASGITransport(app=s.app), base_url="http://test") as client:
        await denied(client, 401)
        client.headers["Authorization"] = "Bearer invalid"
        await denied(client, 401)
    await denied(s.passenger, 403)
    await denied(s.b, 401)
    await assert_stored(conn, s, [payload["body"]])


async def test_rejects_missing_case_and_invalid_input_without_echo_or_writes(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    payload = {"body": uuid4().hex, "client_note_id": str(uuid4())}
    missing = f"/api/v1/cases/{2**63 - 1}/notes"
    assert (await s.a.get(missing)).status_code == 404
    assert (await s.b.post(missing, json=payload)).status_code == 404
    for override in (
        {"body": ""},
        {"body": " \t\n\u2003"},
        {"body": payload["body"] + "\x00"},
        {"body": None},
        {"client_note_id": payload["body"] + "-invalid"},
        {"author_id": s.b_id},
        {"role": "operator"},
        {"case_id": s.case.id},
    ):
        response = await s.a.post(s.path, json={**payload, **override})
        assert response.status_code == 422
        assert response.json() == {"detail": "Invalid note input"}
    await assert_stored(conn, s, [])


async def test_lost_response_and_changed_body_on_retry(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    payload = {"body": " Keep spacing\n", "client_note_id": str(uuid4())}
    # Discard the acknowledgement. Verify the committed ID outside the HTTP session.
    assert (await s.b.post(s.path, json=payload)).is_success
    stored = await conn.scalar(select(InternalNote.id).where(InternalNote.case_id == s.case.id))
    assert stored is not None
    retry = await s.b.post(s.path, json=payload)
    assert retry.status_code == 200
    assert retry.json()["id"] == stored
    conflict = await s.b.post(s.path, json={**payload, "body": payload["body"].strip()})
    assert conflict.status_code == 409
    assert conflict.json() == {"detail": "Note identifier already used"}
    assert (await s.a.get(s.path)).json() == [retry.json()]
    await assert_stored(conn, s, [payload["body"]])


async def test_case_isolation_and_timestamp_then_id_order(scenario: Scenario) -> None:
    s = scenario
    other = Case(tracking_code=uuid4().hex, trip_id=s.case.trip_id, kind="bag", status="waiting")
    async with s.app.state.sessions.begin() as db:
        db.add(other)
    other_path = f"/api/v1/cases/{other.id}/notes"
    payload = {"client_note_id": str(uuid4()), "body": "Same text"}
    assert (await s.a.post(other_path, json=payload)).status_code == 200
    assert (await s.b.get(s.path)).json() == []
    ids = []
    for _ in range(3):
        result = await s.a.post(s.path, json=payload)
        assert result.status_code == 200
        ids.append(result.json()["id"])
        payload["client_note_id"] = str(uuid4())
    assert len(set(ids)) == 3
    async with s.app.state.sessions.begin() as db:
        for note_id, day in zip(ids, [2, 1, 1], strict=True):
            await db.execute(
                update(InternalNote)
                .where(InternalNote.id == note_id)
                .values(created_at=datetime(2026, 1, day, tzinfo=UTC))
            )
    for client in (s.b, s.a):
        notes = (await client.get(s.path)).json()
        assert [note["id"] for note in notes] == [ids[1], ids[2], ids[0]]
    assert [n["case_id"] for n in (await s.b.get(other_path)).json()] == [other.id]


async def test_no_private_text_in_passenger_responses_errors_logs_or_chat(
    scenario: Scenario, conn: AsyncConnection, caplog: pytest.LogCaptureFixture
) -> None:
    s = scenario
    caplog.set_level(logging.INFO, logger="app")
    marker = uuid4().hex
    payload = {"body": marker, "client_note_id": str(uuid4())}
    assert (await s.a.post(s.path, json=payload)).status_code == 200
    assert (await s.b.get(s.path)).json()[0]["body"] == marker
    for path in ("/api/v1/me", "/api/v1/trips", "/api/v1/health", "/api/v1/ready"):
        result = await s.passenger.get(path)
        assert result.status_code == 200
        assert marker not in result.text
    for result, status in (
        (await s.passenger.get(s.path), 403),
        (await s.passenger.post(s.path, json=payload), 403),
        (await s.a.post(s.path, json={**payload, "body": marker + "!"}), 409),
        (await s.a.post(s.path, json={"body": marker}), 422),
    ):
        assert result.status_code == status
        assert marker not in result.text
    assert marker not in caplog.text
    await assert_stored(conn, s, [marker])


async def test_database_failure_rolls_back_without_disclosing_text(
    scenario: Scenario, conn: AsyncConnection, caplog: pytest.LogCaptureFixture
) -> None:
    s = scenario
    marker = uuid4().hex
    payload = {"body": marker, "client_note_id": str(uuid4())}
    # The app has its own pool per test. Limit its connection, never the database.
    async with s.app.state.sessions.begin() as db:
        await db.execute(text("SET lock_timeout = '200ms'"))
    gate = await conn.begin_nested()
    try:
        await conn.execute(text("LOCK TABLE internal_notes IN SHARE MODE"))
        async with asyncio.timeout(5):
            result = await s.b.post(s.path, json=payload)
    finally:
        await gate.rollback()
    assert result.status_code == 503
    assert result.json() == {"detail": "Could not store note"}
    assert marker not in caplog.text
    await assert_stored(conn, s, [])
    assert (await s.b.post(s.path, json=payload)).status_code == 200
    await assert_stored(conn, s, [marker])


@pytest.mark.parametrize("different", [False, True], ids=["identical", "conflict"])
async def test_concurrent_submissions(
    scenario: Scenario, conn: AsyncConnection, different: bool
) -> None:
    s = scenario
    start = asyncio.Barrier(2)
    client_id = str(uuid4())
    sent: list[float] = []
    received: list[float] = []

    async def submit(client: AsyncClient, body: str) -> Response:
        await start.wait()
        sent.append(monotonic())
        result = await client.post(s.path, json={"client_note_id": client_id, "body": body})
        received.append(monotonic())
        return result

    async with (
        AsyncClient(
            transport=ASGITransport(app=s.app), base_url="http://test", headers=s.b.headers
        ) as second,
        asyncio.timeout(10),
        asyncio.TaskGroup() as group,
    ):
        # Block inserts until two distinct PostgreSQL backends are actually waiting.
        async with s.app.state.sessions.begin() as gate:
            await gate.execute(text("LOCK TABLE internal_notes IN SHARE MODE"))
            first_request = group.create_task(submit(s.b, "First"))
            second_request = group.create_task(submit(second, "Second" if different else "First"))
            waiting = text("""
                SELECT count(DISTINCT pid) FROM pg_locks
                WHERE relation = 'internal_notes'::regclass AND NOT granted
                  AND mode = 'RowExclusiveLock' AND pg_backend_pid() = ANY(pg_blocking_pids(pid))
            """)
            while True:
                if await gate.scalar(waiting) == 2:
                    break
                await asyncio.sleep(0.01)
            assert not received

    assert max(sent) < min(received)
    results = [first_request.result(), second_request.result()]
    assert sorted(r.status_code for r in results) == [200, 409 if different else 200]
    saved = next(r.json() for r in results if r.status_code == 200)
    if not different:
        assert results[0].json() == results[1].json()
    assert (await s.a.get(s.path)).json() == [saved]
    await assert_stored(conn, s, [saved["body"]])
    print(f"Concurrent inserts: 2 connections, overlap {(min(received) - max(sent)) * 1000:.1f} ms")
