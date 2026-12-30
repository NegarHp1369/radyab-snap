import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from secrets import token_urlsafe
from time import perf_counter_ns
from uuid import UUID, uuid4

import pytest
from argon2 import PasswordHasher
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Request, Response
from pydantic import SecretStr
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from app.main import create_app
from app.models import Case, CaseEvent, Message, Trip, User, Vehicle
from app.settings import Settings, async_url


@dataclass
class WaitingCase:
    id: int
    operators: tuple[User, User]
    passenger: User

    @property
    def path(self) -> str:
        return f"/api/v1/cases/{self.id}/accept"


@pytest.fixture
async def observer(database_url: str) -> AsyncIterator[AsyncEngine]:
    # Each observation gets a new PostgreSQL connection outside the app pool.
    engine = create_async_engine(async_url(database_url), poolclass=NullPool)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture
async def app(database_url: str) -> AsyncIterator[FastAPI]:
    api = create_app(
        Settings(_env_file=None, database_url=database_url, llm_mode="mock", preview_only=False)
    )
    async with api.router.lifespan_context(api):
        yield api


@pytest.fixture
def password() -> SecretStr:
    return SecretStr(token_urlsafe())


@pytest.fixture
async def waiting(app: FastAPI, password: SecretStr) -> AsyncIterator[WaitingCase]:
    password_hash = PasswordHasher().hash(password.get_secret_value())

    def account(role: str) -> User:
        return User(username=uuid4().hex, display_name=role, role=role, password_hash=password_hash)

    a, b, passenger = account("operator"), account("operator"), account("passenger")
    car = Vehicle(plate=uuid4().hex, model="test", color="blue")
    async with app.state.sessions.begin() as db:
        db.add_all([a, b, passenger, car])
        await db.flush()
        trip = Trip(
            passenger_id=passenger.id,
            vehicle_id=car.id,
            origin="A",
            destination="B",
            ended_at=datetime.now(UTC),
        )
        db.add(trip)
        await db.flush()
        case = Case(
            tracking_code=uuid4().hex,
            trip_id=trip.id,
            kind="keys",
            status="waiting",
            operator_id=None,
            version=5,
            chat_version=2,
        )
        db.add(case)
    try:
        yield WaitingCase(case.id, (a, b), passenger)
    finally:
        async with app.state.sessions.begin() as db:
            ids = select(Case.id).where(Case.trip_id == trip.id)
            await db.execute(delete(Message).where(Message.case_id.in_(ids)))
            await db.execute(delete(CaseEvent).where(CaseEvent.case_id.in_(ids)))
            await db.execute(delete(Case).where(Case.trip_id == trip.id))
            await db.execute(delete(Trip).where(Trip.id == trip.id))
            await db.execute(delete(Vehicle).where(Vehicle.id == car.id))
            await db.execute(delete(User).where(User.id.in_([a.id, b.id, passenger.id])))


def client(app: FastAPI) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def login(http: AsyncClient, user: User, password: SecretStr) -> None:
    response = await http.post(
        "/api/v1/auth/login",
        json={"username": user.username, "password": password.get_secret_value()},
    )
    assert response.status_code == 200
    assert response.json()["user"]["id"] == user.id
    http.headers["Authorization"] = "Bearer " + response.json()["access_token"]


@pytest.fixture
async def operator(
    app: FastAPI, waiting: WaitingCase, password: SecretStr
) -> AsyncIterator[AsyncClient]:
    async with client(app) as http:
        await login(http, waiting.operators[0], password)
        yield http


type State = tuple[str, int | None, int, int]
type Event = tuple[str, int, int | None, UUID]


async def observe(observer: AsyncEngine, case_id: int) -> tuple[State, list[Event]]:
    async with observer.connect() as conn:
        state = (
            await conn.execute(
                select(Case.status, Case.operator_id, Case.version, Case.chat_version).where(
                    Case.id == case_id
                )
            )
        ).one()
        events = (
            await conn.execute(
                select(
                    CaseEvent.kind,
                    CaseEvent.actor_id,
                    CaseEvent.new_operator_id,
                    CaseEvent.request_id,
                ).where(CaseEvent.case_id == case_id)
            )
        ).all()
        assert await conn.scalar(select(Message.id).where(Message.case_id == case_id)) is None
    return tuple(state), [tuple(event) for event in events]


def headers(key: UUID) -> dict[str, str]:
    return {"Idempotency-Key": str(key)}


# The second UPDATE can queue behind the first one instead of directly behind the gate.
# Follow only the blocking chain rooted at this test's connection.
BLOCKED_WRITERS = text("""
    WITH RECURSIVE blocked(pid) AS (
        SELECT pg_backend_pid()
        UNION
        SELECT locks.pid
        FROM pg_locks AS locks
        JOIN blocked ON blocked.pid = ANY(pg_blocking_pids(locks.pid))
        WHERE locks.relation = 'cases'::regclass AND locks.mode = 'RowExclusiveLock'
    )
    SELECT pid FROM blocked WHERE pid <> pg_backend_pid()
""")


async def race(
    observer: AsyncEngine,
    waiting: WaitingCase,
    clients: tuple[AsyncClient, AsyncClient],
    keys: tuple[UUID, UUID],
    expected: list[int],
    second_case: int | None = None,
) -> tuple[Response, Response]:
    barrier = asyncio.Barrier(2)
    sent: list[int] = []
    received: list[int] = []

    async def synchronize(_: Request) -> None:
        await barrier.wait()
        sent.append(perf_counter_ns())

    async def accept(http: AsyncClient, key: UUID, case_id: int) -> Response:
        http.event_hooks["request"].append(synchronize)
        try:
            result = await http.post(f"/api/v1/cases/{case_id}/accept", headers=headers(key))
            received.append(perf_counter_ns())
            return result
        finally:
            http.event_hooks["request"].remove(synchronize)

    # Hold the committed row until both HTTP requests reach the database.
    async with asyncio.timeout(10), asyncio.TaskGroup() as group:
        async with observer.begin() as gate:
            case_ids = waiting.id, second_case or waiting.id
            initial = (
                await gate.execute(
                    select(Case.status, Case.operator_id)
                    .where(Case.id.in_(case_ids))
                    .with_for_update()
                )
            ).all()
            assert initial == [("waiting", None)] * len(set(case_ids))
            tasks = [
                group.create_task(accept(c, k, case_id))
                for c, k, case_id in zip(clients, keys, case_ids, strict=True)
            ]
            pids = []
            while not received:
                pids = (await gate.scalars(BLOCKED_WRITERS)).all()
                if len(pids) == 2:
                    break
                await asyncio.sleep(0.01)
    results = tasks[0].result(), tasks[1].result()
    statuses = [r.status_code for r in results]
    print(f"HTTP {statuses}, overlap_ns={min(received) - max(sent)}, blocked_pids={pids}")
    assert sorted(statuses) == expected
    assert max(sent) < min(received)
    assert len(pids) == 2
    return results


async def test_two_operators_accept_same_waiting_case(
    app: FastAPI, waiting: WaitingCase, password: SecretStr, observer: AsyncEngine
) -> None:
    keys = uuid4(), uuid4()
    async with client(app) as a, client(app) as b:
        await login(a, waiting.operators[0], password)
        await login(b, waiting.operators[1], password)
        results = await race(observer, waiting, (a, b), keys, [200, 409])
    statuses = [r.status_code for r in results]
    index = statuses.index(200)
    winner = waiting.operators[index].id
    state, events = await observe(observer, waiting.id)
    assert state == ("in_progress", winner, 6, 2)
    assert events == [("accepted", winner, winner, keys[index])]
    print(f"case={state}, events={len(events)}, actor/target={events[0][1:3]}")


async def test_parallel_retries_return_one_acceptance(
    app: FastAPI,
    waiting: WaitingCase,
    password: SecretStr,
    observer: AsyncEngine,
    operator: AsyncClient,
) -> None:
    key = uuid4()
    user = waiting.operators[0]
    async with client(app) as other:
        await login(other, user, password)
        first, retry = await race(observer, waiting, (operator, other), (key, key), [200, 200])
    assert (
        first.json()
        == retry.json()
        == {
            "case_id": waiting.id,
            "status": "in_progress",
            "operator_id": user.id,
        }
    )
    assert await observe(observer, waiting.id) == (
        ("in_progress", user.id, 6, 2),
        [("accepted", user.id, user.id, key)],
    )


@pytest.fixture
async def second_case(app: FastAPI, waiting: WaitingCase) -> int:
    async with app.state.sessions.begin() as db:
        trip_id = await db.scalar(select(Case.trip_id).where(Case.id == waiting.id))
        case = Case(
            trip_id=trip_id,
            tracking_code=uuid4().hex,
            kind="phone",
            status="waiting",
            version=5,
            chat_version=2,
        )
        db.add(case)
    return case.id


async def test_concurrent_key_reuse_on_different_cases_rolls_back_loser(
    app: FastAPI,
    waiting: WaitingCase,
    password: SecretStr,
    observer: AsyncEngine,
    operator: AsyncClient,
    second_case: int,
) -> None:
    key = uuid4()
    user = waiting.operators[0]
    async with client(app) as other:
        await login(other, user, password)
        results = await race(
            observer, waiting, (operator, other), (key, key), [200, 409], second_case
        )
    for case_id, result in zip([waiting.id, second_case], results, strict=True):
        state, events = await observe(observer, case_id)
        if result.status_code == 200:
            assert result.json()["case_id"] == case_id
            assert state == ("in_progress", user.id, 6, 2)
            assert events == [("accepted", user.id, user.id, key)]
        else:
            assert state == ("waiting", None, 5, 2)
            assert events == []


async def test_lost_response_and_changed_input(
    operator: AsyncClient, waiting: WaitingCase, observer: AsyncEngine, second_case: int
) -> None:
    user_id = waiting.operators[0].id
    key = uuid4()
    # Discard the first HTTP response. Only the independent database read confirms commit.
    await operator.post(waiting.path, headers=headers(key))
    committed = await observe(observer, waiting.id)
    assert committed == (("in_progress", user_id, 6, 2), [("accepted", user_id, user_id, key)])
    replay = await operator.post(waiting.path, headers=headers(key), json={})
    assert replay.status_code == 200
    assert replay.headers["cache-control"] == "no-store"
    assert replay.json() == {"case_id": waiting.id, "status": "in_progress", "operator_id": user_id}
    changed = await operator.post(
        waiting.path, headers=headers(key), json={"operator_id": waiting.operators[1].id}
    )
    assert changed.status_code == 409
    other = await operator.post(f"/api/v1/cases/{second_case}/accept", headers=headers(key))
    assert other.status_code == 409
    assert (await operator.post(waiting.path, headers=headers(uuid4()))).status_code == 409
    assert await observe(observer, waiting.id) == committed
    assert await observe(observer, second_case) == (("waiting", None, 5, 2), [])


async def test_replay_checks_current_assignment_and_active_account(
    app: FastAPI,
    password: SecretStr,
    operator: AsyncClient,
    waiting: WaitingCase,
    observer: AsyncEngine,
) -> None:
    request = headers(uuid4())
    assert (await operator.post(waiting.path, headers=request)).status_code == 200
    a, b = waiting.operators
    accepted = await observe(observer, waiting.id)
    async with client(app) as other:
        await login(other, b, password)
        assert (await other.post(waiting.path, headers=request)).status_code == 409
    assert await observe(observer, waiting.id) == accepted
    # A fixture change represents a later assignment, without invoking the transfer API.
    async with observer.begin() as conn:
        await conn.execute(
            update(Case).where(Case.id == waiting.id).values(operator_id=b.id, version=7)
        )
    transferred = await observe(observer, waiting.id)
    denied = await operator.post(waiting.path, headers=request)
    assert denied.status_code == 403
    assert denied.json() == {"detail": "Forbidden"}
    async with observer.begin() as conn:
        await conn.execute(update(User).where(User.id == a.id).values(is_active=False))
    assert (await operator.post(waiting.path, headers=request)).status_code == 401
    assert await observe(observer, waiting.id) == transferred


async def test_event_insert_failure_rolls_back_claim(
    operator: AsyncClient, waiting: WaitingCase, observer: AsyncEngine
) -> None:
    # PostgreSQL itself rejects only this fixture's event. No service is mocked.
    constraint = f"reject_accept_{waiting.id}"
    async with observer.begin() as conn:
        await conn.exec_driver_sql(
            f"ALTER TABLE case_events ADD CONSTRAINT {constraint} "
            f"CHECK (case_id <> {waiting.id} OR kind <> 'accepted') NOT VALID"
        )
    key = uuid4()
    try:
        with pytest.raises(IntegrityError, match=constraint):
            await operator.post(waiting.path, headers=headers(key))
        state, events = await observe(observer, waiting.id)
        assert state == ("waiting", None, 5, 2)
        assert events == []
        print(f"rejected event: case={state}, events={len(events)}")
    finally:
        async with observer.begin() as conn:
            await conn.exec_driver_sql(f"ALTER TABLE case_events DROP CONSTRAINT {constraint}")
    assert (await operator.post(waiting.path, headers=headers(key))).status_code == 200
    user_id = waiting.operators[0].id
    assert await observe(observer, waiting.id) == (
        ("in_progress", user_id, 6, 2),
        [("accepted", user_id, user_id, key)],
    )


async def test_identity_and_role_are_required(
    app: FastAPI, waiting: WaitingCase, password: SecretStr, observer: AsyncEngine
) -> None:
    async with client(app) as http:
        for auth in ({}, {"Authorization": "Bearer invalid"}):
            rejected = await http.post(waiting.path, headers={**headers(uuid4()), **auth})
            assert rejected.status_code == 401
            assert rejected.headers["www-authenticate"] == "Bearer"
            assert rejected.json() == {"detail": "Invalid authentication credentials"}
        await login(http, waiting.passenger, password)
        rejected = await http.post(waiting.path, headers=headers(uuid4()))
        assert rejected.status_code == 403
        assert rejected.json() == {"detail": "Forbidden"}
    assert await observe(observer, waiting.id) == (("waiting", None, 5, 2), [])


async def test_invalid_input_and_unknown_case_are_distinct(
    operator: AsyncClient, waiting: WaitingCase, observer: AsyncEngine
) -> None:
    for path, request, body in [
        (waiting.path, {}, None),
        (waiting.path, {"Idempotency-Key": "invalid"}, None),
        (waiting.path, headers(uuid4()), {"actor_id": waiting.operators[1].id}),
        (waiting.path, headers(uuid4()), {"role": "operator"}),
        ("/api/v1/cases/0/accept", headers(uuid4()), None),
        (f"/api/v1/cases/{2**63}/accept", headers(uuid4()), None),
    ]:
        response = await operator.post(path, headers=request, json=body)
        assert response.status_code == 422
        assert response.json() == {"detail": "Invalid acceptance input"}
    missing = await operator.post(f"/api/v1/cases/{2**63 - 1}/accept", headers=headers(uuid4()))
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Case not found"}
    assert await observe(observer, waiting.id) == (("waiting", None, 5, 2), [])


@pytest.mark.parametrize("status", ["ai_active", "in_progress", "closed"])
async def test_fresh_accept_requires_waiting_case(
    status: str, operator: AsyncClient, waiting: WaitingCase, observer: AsyncEngine
) -> None:
    owner = None if status == "ai_active" else waiting.operators[1].id
    async with observer.begin() as conn:
        await conn.execute(
            update(Case)
            .where(Case.id == waiting.id)
            .values(
                status=status,
                operator_id=owner,
                closed_at=datetime.now(UTC) if status == "closed" else None,
            )
        )
    conflict = await operator.post(waiting.path, headers=headers(uuid4()))
    assert conflict.status_code == 409
    assert await observe(observer, waiting.id) == ((status, owner, 5, 2), [])
