import asyncio
from datetime import UTC, datetime
from secrets import token_urlsafe
from uuid import uuid4

import pytest
from argon2 import PasswordHasher
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.main import create_app
from app.models import AIRequest, Case, CaseEvent, Message, Trip, User, Vehicle
from app.settings import Settings


@pytest.fixture
async def chat(database_url, tmp_path):
    app = create_app(
        Settings(
            _env_file=None,
            database_url=database_url,
            preview_only=False,
            jwt_secret=token_urlsafe(),
        ),
        tmp_path,
    )
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test/api/v1/") as client,
    ):
        password = token_urlsafe()
        hashed = PasswordHasher().hash(password)
        users = [
            User(username=uuid4().hex, display_name=role, role=role, password_hash=hashed)
            for role in ("passenger", "passenger", "operator")
        ]
        car = Vehicle(plate=uuid4().hex, model="A", color="B")
        sessions = app.state.sessions
        async with sessions.begin() as db:
            db.add_all([*users, car])
            await db.flush()
            trips = [
                Trip(
                    passenger_id=u.id,
                    vehicle_id=car.id,
                    origin="A",
                    destination="B",
                    ended_at=datetime.now(UTC),
                )
                for u in users[:2]
            ]
            db.add_all(trips)
        try:
            tokens = []
            for user in users:
                login = await client.post(
                    "auth/login", json={"username": user.username, "password": password}
                )
                tokens.append("Bearer " + login.json()["access_token"])
            client.headers["Authorization"] = tokens[0]
            yield client, sessions, trips[0].id, tokens
        finally:
            async with sessions.begin() as db:
                ids = select(Case.id).where(Case.trip_id.in_([t.id for t in trips]))
                for model in (AIRequest, Message, CaseEvent):
                    await db.execute(delete(model).where(model.case_id.in_(ids)))
                await db.execute(delete(Case).where(Case.id.in_(ids)))
                await db.execute(delete(Trip).where(Trip.vehicle_id == car.id))
                await db.delete(car)
                await db.execute(delete(User).where(User.id.in_([u.id for u in users])))


def report(trip_id):
    return dict(trip_id=trip_id, kind="keys", body="کلید", client_message_id=str(uuid4()))


async def test_open_case_requires_trip_owner_and_is_atomic(chat):
    client, sessions, trip, tokens = chat
    data = report(trip)
    for token, expected in zip(tokens[1:], (404, 403), strict=True):
        denied = await client.post("cases", json=data, headers={"Authorization": token})
        assert denied.status_code == expected
    assert (await client.post("cases", json={**data, "body": " "})).status_code == 422
    first, repeat = await asyncio.gather(*(client.post("cases", json=data) for _ in range(2)))
    assert first.status_code == repeat.status_code == 201
    assert first.json() == repeat.json()
    assert (await client.post("cases", json={**data, "kind": "wallet"})).status_code == 409
    async with sessions() as db:
        case = (await db.scalars(select(Case).where(Case.trip_id == trip))).one()
        assert first.json() == dict(
            case_id=case.id, tracking_code=case.tracking_code, version=1, chat_version=1
        )
        assert (case.status, case.version, case.chat_version) == ("ai_active", 1, 1)
        event = (await db.scalars(select(CaseEvent).where(CaseEvent.case_id == case.id))).one()
        assert event.kind == "opened"
        message = (await db.scalars(select(Message).where(Message.case_id == case.id))).one()
        assert (message.seq_no, message.body, message.author_id) == (
            1,
            data["body"],
            event.actor_id,
        )


async def test_message_replay_creates_one_job_even_when_concurrent(chat):
    client, sessions, trip, tokens = chat
    case_id = (await client.post("cases", json=report(trip))).json()["case_id"]
    path = f"cases/{case_id}/messages"
    data = {"client_message_id": str(uuid4()), "body": "جا کلیدی سفید"}
    assert (
        await client.post(path, json=data, headers={"Authorization": tokens[1]})
    ).status_code == 404
    async with sessions.begin() as db:
        first = (await db.scalars(select(AIRequest).where(AIRequest.case_id == case_id))).one()
        first.status = "interrupted"
        first.finished_at = datetime.now(UTC)
    a, b = await asyncio.gather(*(client.post(path, json=data) for _ in range(2)))
    assert a.status_code == b.status_code == 200
    assert a.json() == b.json()
    assert a.json()["seq_no"] == 2
    assert (await client.post(path, json={**data, "body": "changed"})).status_code == 409
    async with sessions() as db:
        case = await db.get(Case, case_id)
        jobs = list(
            await db.scalars(
                select(AIRequest).where(AIRequest.case_id == case_id).order_by(AIRequest.id)
            )
        )
        assert len(jobs) == 2
        assert jobs[-1].trigger_message_id == a.json()["id"]
        assert jobs[-1].status == "queued"
        assert jobs[-1].source_chat_version == case.chat_version == 2
        assert len(list(await db.scalars(select(Message).where(Message.case_id == case_id)))) == 2
