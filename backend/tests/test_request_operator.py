import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from secrets import token_urlsafe
from uuid import uuid4

import pytest
from argon2 import PasswordHasher
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select, update

from app.accounts.schemas import Identity
from app.main import create_app
from app.models import AIRequest, Case, CaseEvent, InternalNote, Message, Trip, User, Vehicle
from app.operations.service import accept_case
from app.settings import Settings


@pytest.fixture
def app(database_url: str, tmp_path: Path) -> FastAPI:
    settings = Settings(
        _env_file=None,
        database_url=database_url,
        preview_only=False,
        jwt_secret=token_urlsafe(32),
    )
    return create_app(settings, tmp_path)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        yield client


@pytest.fixture
async def account(app: FastAPI, client: AsyncClient) -> AsyncIterator[User]:
    password = token_urlsafe()
    user = User(
        username=uuid4().hex,
        display_name="آزمایشی",
        role="passenger",
        password_hash=PasswordHasher().hash(password),
    )
    async with app.state.sessions.begin() as db:
        db.add(user)

    try:
        result = await client.post(
            "/api/v1/auth/login",
            json={"username": user.username, "password": password},
        )
        assert result.status_code == 200
        client.headers["Authorization"] = "Bearer " + result.json()["access_token"]
        yield user
    finally:
        async with app.state.sessions.begin() as db:
            await db.execute(
                delete(CaseEvent).where(
                    (CaseEvent.actor_id == user.id) | (CaseEvent.new_operator_id == user.id)
                )
            )
            await db.execute(
                update(Case)
                .where(Case.operator_id == user.id)
                .values(status="waiting", operator_id=None)
            )
            await db.execute(delete(User).where(User.id == user.id))


@pytest.fixture
async def passenger_case(app: FastAPI, account: User) -> AsyncIterator[int]:
    vehicle = Vehicle(plate=uuid4().hex, model="آزمایشی", color="سفید")
    async with app.state.sessions.begin() as db:
        db.add(vehicle)
        await db.flush()
        trip = Trip(
            passenger_id=account.id,
            vehicle_id=vehicle.id,
            origin="مبدأ",
            destination="مقصد",
            ended_at=datetime.now(UTC),
        )
        db.add(trip)
        await db.flush()
        case = Case(
            tracking_code=uuid4().hex,
            trip_id=trip.id,
            kind="other",
            status="ai_active",
        )
        db.add(case)
        await db.flush()
        case_id = case.id
        trip_id = trip.id
        vehicle_id = vehicle.id

    try:
        yield case_id
    finally:
        async with app.state.sessions.begin() as db:
            await db.execute(delete(AIRequest).where(AIRequest.case_id == case_id))
            await db.execute(delete(Message).where(Message.case_id == case_id))
            await db.execute(delete(InternalNote).where(InternalNote.case_id == case_id))
            await db.execute(delete(CaseEvent).where(CaseEvent.case_id == case_id))
            await db.execute(delete(Case).where(Case.id == case_id))
            await db.execute(delete(Trip).where(Trip.id == trip_id))
            await db.execute(delete(Vehicle).where(Vehicle.id == vehicle_id))


async def test_passenger_request_moves_case_to_waiting_and_records_event(
    app: FastAPI,
    client: AsyncClient,
    account: User,
    passenger_case: int,
):
    request_id = uuid4()
    response = await client.post(
        f"/api/v1/cases/{passenger_case}/request-operator",
        headers={"Idempotency-Key": str(request_id)},
    )

    assert response.status_code == 200
    assert response.json() == {"case_id": passenger_case, "status": "waiting"}

    async with app.state.sessions() as db:
        case = await db.get(Case, passenger_case)
        events = (
            await db.scalars(
                select(CaseEvent).where(
                    CaseEvent.case_id == passenger_case,
                    CaseEvent.kind == "operator_requested",
                )
            )
        ).all()

    assert case.status == "waiting"
    assert case.version == 1
    assert len(events) == 1
    assert events[0].actor_id == account.id
    assert events[0].request_id == request_id


async def test_repeated_request_with_same_key_does_not_duplicate_event(
    app: FastAPI,
    client: AsyncClient,
    passenger_case: int,
):
    request_id = uuid4()
    headers = {"Idempotency-Key": str(request_id)}
    url = f"/api/v1/cases/{passenger_case}/request-operator"

    first = await client.post(url, headers=headers)
    second = await client.post(url, headers=headers)

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json() == second.json()

    async with app.state.sessions() as db:
        case = await db.get(Case, passenger_case)
        events = (
            await db.scalars(
                select(CaseEvent).where(
                    CaseEvent.case_id == passenger_case,
                    CaseEvent.kind == "operator_requested",
                )
            )
        ).all()

    assert case.version == 1
    assert len(events) == 1


async def test_request_operator_interrupts_active_ai_and_partial_message(
    app: FastAPI,
    client: AsyncClient,
    account: User,
    passenger_case: int,
):
    now = datetime.now(UTC)
    trigger_id = uuid4()
    ai_request_id = uuid4()

    async with app.state.sessions.begin() as db:
        trigger = Message(
            case_id=passenger_case,
            author_id=account.id,
            client_message_id=trigger_id,
            seq_no=1,
            sender="passenger",
            body="پیام مسافر",
            status="complete",
            created_at=now,
            finished_at=now,
        )
        db.add(trigger)
        await db.flush()

        output = Message(
            case_id=passenger_case,
            seq_no=2,
            sender="assistant",
            body="پاسخ ناقص",
            status="streaming",
            created_at=now,
        )
        db.add(output)
        await db.flush()

        request = AIRequest(
            case_id=passenger_case,
            trigger_message_id=trigger.id,
            output_message_id=output.id,
            request_id=ai_request_id,
            purpose="chat",
            attempt_no=1,
            source_chat_version=0,
            status="streaming",
            model_name="test-model",
            input_tokens=10,
            output_tokens=2,
            started_at=now,
        )
        db.add(request)

    response = await client.post(
        f"/api/v1/cases/{passenger_case}/request-operator",
        headers={"Idempotency-Key": str(uuid4())},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "waiting"

    async with app.state.sessions() as db:
        request = await db.scalar(select(AIRequest).where(AIRequest.request_id == ai_request_id))
        output = await db.scalar(
            select(Message).where(
                Message.case_id == passenger_case,
                Message.seq_no == 2,
            )
        )

    assert request.status == "interrupted"
    assert request.error_code == "operator_requested"
    assert request.finished_at is not None

    assert output.status == "interrupted"
    assert output.finished_at is not None
    assert output.status != "complete"


@pytest.fixture
async def operator_account(app: FastAPI, client: AsyncClient) -> AsyncIterator[User]:
    password = token_urlsafe()
    user = User(
        username=uuid4().hex,
        display_name="کارشناس آزمایشی",
        role="operator",
        password_hash=PasswordHasher().hash(password),
    )
    async with app.state.sessions.begin() as db:
        db.add(user)

    try:
        result = await client.post(
            "/api/v1/auth/login",
            json={"username": user.username, "password": password},
        )
        assert result.status_code == 200
        client.headers["Authorization"] = "Bearer " + result.json()["access_token"]
        yield user
    finally:
        async with app.state.sessions.begin() as db:
            await db.execute(
                delete(CaseEvent).where(
                    (CaseEvent.actor_id == user.id) | (CaseEvent.new_operator_id == user.id)
                )
            )
            await db.execute(
                update(Case)
                .where(Case.operator_id == user.id)
                .values(status="waiting", operator_id=None)
            )
            await db.execute(delete(User).where(User.id == user.id))


async def test_operator_accepts_waiting_case_and_records_event(
    app: FastAPI,
    client: AsyncClient,
    account: User,
    passenger_case: int,
    operator_account: User,
):
    async with app.state.sessions.begin() as db:
        case = await db.get(Case, passenger_case)
        case.status = "waiting"

    request_id = uuid4()
    response = await client.post(
        f"/api/v1/cases/{passenger_case}/accept",
        headers={"Idempotency-Key": str(request_id)},
    )

    assert response.status_code == 200
    assert response.json() == {
        "case_id": passenger_case,
        "status": "in_progress",
        "operator_id": operator_account.id,
    }

    async with app.state.sessions() as db:
        case = await db.get(Case, passenger_case)
        events = (
            await db.scalars(
                select(CaseEvent).where(
                    CaseEvent.case_id == passenger_case,
                    CaseEvent.kind == "accepted",
                )
            )
        ).all()

    assert case.status == "in_progress"
    assert case.operator_id == operator_account.id
    assert len(events) == 1
    assert events[0].actor_id == operator_account.id
    assert events[0].new_operator_id == operator_account.id
    assert events[0].request_id == request_id


async def test_repeated_accept_with_same_key_is_idempotent(
    app: FastAPI,
    client: AsyncClient,
    passenger_case: int,
    operator_account: User,
):
    async with app.state.sessions.begin() as db:
        case = await db.get(Case, passenger_case)
        case.status = "waiting"

    request_id = uuid4()
    headers = {"Idempotency-Key": str(request_id)}
    url = f"/api/v1/cases/{passenger_case}/accept"

    first = await client.post(url, headers=headers)
    second = await client.post(url, headers=headers)

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json() == second.json()

    async with app.state.sessions() as db:
        case = await db.get(Case, passenger_case)
        events = (
            await db.scalars(
                select(CaseEvent).where(
                    CaseEvent.case_id == passenger_case,
                    CaseEvent.kind == "accepted",
                )
            )
        ).all()

    assert case.status == "in_progress"
    assert case.operator_id == operator_account.id
    assert case.version == 1
    assert len(events) == 1
    assert events[0].request_id == request_id


async def test_concurrent_accept_with_same_key_is_idempotent(
    app: FastAPI,
    account: User,
    passenger_case: int,
    operator_account: User,
):
    async with app.state.sessions.begin() as db:
        case = await db.get(Case, passenger_case)
        case.status = "waiting"

    identity = Identity(
        id=operator_account.id,
        display_name=operator_account.display_name,
        role="operator",
    )
    request_id = uuid4()

    async def attempt():
        async with app.state.sessions() as db:
            return await accept_case(db, passenger_case, identity, request_id)

    results = await asyncio.gather(attempt(), attempt())

    assert results[0] == results[1]
    assert results[0]["status"] == "in_progress"
    assert results[0]["operator_id"] == operator_account.id

    async with app.state.sessions() as db:
        case = await db.get(Case, passenger_case)
        events = (
            await db.scalars(
                select(CaseEvent).where(
                    CaseEvent.case_id == passenger_case,
                    CaseEvent.kind == "accepted",
                )
            )
        ).all()

    assert case.version == 1
    assert len(events) == 1
    assert events[0].request_id == request_id


async def test_only_one_operator_wins_concurrent_acceptance(
    app: FastAPI,
    account: User,
    passenger_case: int,
    operator_account: User,
):
    second_operator = User(
        username=uuid4().hex,
        display_name="کارشناس دوم",
        role="operator",
        password_hash=PasswordHasher().hash(token_urlsafe()),
    )

    async with app.state.sessions.begin() as db:
        db.add(second_operator)
        await db.flush()
        second_operator_id = second_operator.id

        case = await db.get(Case, passenger_case)
        case.status = "waiting"

    first_identity = Identity(
        id=operator_account.id,
        display_name=operator_account.display_name,
        role="operator",
    )
    second_identity = Identity(
        id=second_operator_id,
        display_name=second_operator.display_name,
        role="operator",
    )

    async def attempt(operator: Identity):
        async with app.state.sessions() as db:
            try:
                return await accept_case(db, passenger_case, operator, uuid4())
            except Exception as error:
                return error

    try:
        results = await asyncio.gather(
            attempt(first_identity),
            attempt(second_identity),
        )

        successes = [result for result in results if isinstance(result, dict)]
        failures = [result for result in results if isinstance(result, Exception)]

        assert len(successes) == 1
        assert len(failures) == 1
        assert getattr(failures[0], "status_code", None) == 409

        async with app.state.sessions() as db:
            case = await db.get(Case, passenger_case)
            events = (
                await db.scalars(
                    select(CaseEvent).where(
                        CaseEvent.case_id == passenger_case,
                        CaseEvent.kind == "accepted",
                    )
                )
            ).all()

        assert case.status == "in_progress"
        assert case.operator_id in {operator_account.id, second_operator_id}
        assert len(events) == 1
        assert events[0].new_operator_id == case.operator_id

    finally:
        async with app.state.sessions.begin() as db:
            await db.execute(
                delete(CaseEvent).where(
                    (CaseEvent.actor_id == second_operator_id)
                    | (CaseEvent.new_operator_id == second_operator_id)
                )
            )
            await db.execute(
                update(Case)
                .where(
                    Case.id == passenger_case,
                    Case.operator_id == second_operator_id,
                )
                .values(status="waiting", operator_id=None)
            )
            await db.execute(delete(User).where(User.id == second_operator_id))


async def test_same_idempotency_key_for_different_cases_returns_conflict(
    app: FastAPI,
    client: AsyncClient,
    passenger_case: int,
):
    async with app.state.sessions.begin() as db:
        original = await db.get(Case, passenger_case)
        second_case = Case(
            tracking_code=uuid4().hex,
            trip_id=original.trip_id,
            kind="other",
            status="ai_active",
        )
        db.add(second_case)
        await db.flush()
        second_case_id = second_case.id

    request_id = uuid4()
    headers = {"Idempotency-Key": str(request_id)}

    try:
        first = await client.post(
            f"/api/v1/cases/{passenger_case}/request-operator",
            headers=headers,
        )
        second = await client.post(
            f"/api/v1/cases/{second_case_id}/request-operator",
            headers=headers,
        )

        assert first.status_code == 200
        assert second.status_code == 409

        async with app.state.sessions() as db:
            second = await db.get(Case, second_case_id)
            events = (
                await db.scalars(
                    select(CaseEvent).where(
                        CaseEvent.request_id == request_id,
                    )
                )
            ).all()

        assert second.status == "ai_active"
        assert len(events) == 1
        assert events[0].case_id == passenger_case
    finally:
        async with app.state.sessions.begin() as db:
            await db.execute(delete(CaseEvent).where(CaseEvent.case_id == second_case_id))
            await db.execute(delete(Case).where(Case.id == second_case_id))


async def test_another_passenger_cannot_request_operator_for_another_case(
    app: FastAPI,
    client: AsyncClient,
    passenger_case: int,
):
    password = token_urlsafe()
    another_passenger = User(
        username=uuid4().hex,
        display_name="مسافر دیگر",
        role="passenger",
        password_hash=PasswordHasher().hash(password),
    )

    async with app.state.sessions.begin() as db:
        db.add(another_passenger)
        await db.flush()
        another_passenger_id = another_passenger.id

    try:
        login = await client.post(
            "/api/v1/auth/login",
            json={
                "username": another_passenger.username,
                "password": password,
            },
        )
        assert login.status_code == 200
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]

        response = await client.post(
            f"/api/v1/cases/{passenger_case}/request-operator",
            headers={"Idempotency-Key": str(uuid4())},
        )

        assert response.status_code == 404
    finally:
        async with app.state.sessions.begin() as db:
            await db.execute(delete(User).where(User.id == another_passenger_id))


async def test_passenger_can_read_own_case_detail(
    client: AsyncClient,
    passenger_case: int,
):
    response = await client.get(f"/api/v1/cases/{passenger_case}")

    assert response.status_code == 200
    data = response.json()
    assert data["case_id"] == passenger_case
    assert data["status"] == "ai_active"
    assert data["operator"] is None
    assert "version" in data
    assert "chat_version" in data
    assert response.headers["cache-control"] == "no-store"


async def test_passenger_can_read_messages_in_order_and_after_cursor(
    app: FastAPI,
    client: AsyncClient,
    account: User,
    passenger_case: int,
):
    now = datetime.now(UTC)
    async with app.state.sessions.begin() as db:
        db.add_all(
            [
                Message(
                    case_id=passenger_case,
                    author_id=account.id,
                    client_message_id=uuid4(),
                    seq_no=1,
                    sender="passenger",
                    body="پیام اول",
                    status="complete",
                    created_at=now,
                    finished_at=now,
                ),
                Message(
                    case_id=passenger_case,
                    author_id=account.id,
                    client_message_id=uuid4(),
                    seq_no=2,
                    sender="passenger",
                    body="پیام دوم",
                    status="complete",
                    created_at=now,
                    finished_at=now,
                ),
                Message(
                    case_id=passenger_case,
                    seq_no=3,
                    sender="assistant",
                    body="پاسخ دستیار",
                    status="complete",
                    created_at=now,
                    finished_at=now,
                ),
            ]
        )
        db.add(
            InternalNote(
                case_id=passenger_case,
                author_id=account.id,
                client_note_id=uuid4(),
                body="یادداشت محرمانه",
                created_at=now,
            )
        )

    response = await client.get(f"/api/v1/cases/{passenger_case}/messages")
    assert response.status_code == 200
    messages = response.json()
    assert [message["seq_no"] for message in messages] == [1, 2, 3]
    assert [message["body"] for message in messages] == [
        "پیام اول",
        "پیام دوم",
        "پاسخ دستیار",
    ]
    assert all("یادداشت محرمانه" not in message["body"] for message in messages)
    assert response.headers["cache-control"] == "no-store"

    after_response = await client.get(
        f"/api/v1/cases/{passenger_case}/messages",
        params={"after": 1},
    )
    assert after_response.status_code == 200
    assert [message["seq_no"] for message in after_response.json()] == [2, 3]


async def test_another_passenger_cannot_read_case_or_messages(
    app: FastAPI,
    client: AsyncClient,
    passenger_case: int,
):
    password = token_urlsafe()
    another_passenger = User(
        username=uuid4().hex,
        display_name="مسافر دیگر",
        role="passenger",
        password_hash=PasswordHasher().hash(password),
    )
    async with app.state.sessions.begin() as db:
        db.add(another_passenger)

    try:
        login = await client.post(
            "/api/v1/auth/login",
            json={"username": another_passenger.username, "password": password},
        )
        assert login.status_code == 200
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]

        detail = await client.get(f"/api/v1/cases/{passenger_case}")
        messages = await client.get(f"/api/v1/cases/{passenger_case}/messages")

        assert detail.status_code == 404
        assert messages.status_code == 404
    finally:
        async with app.state.sessions.begin() as db:
            await db.execute(delete(User).where(User.id == another_passenger.id))
