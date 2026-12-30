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
                ids = select(Case.id).where(
                    Case.trip_id.in_(select(Trip.id).where(Trip.vehicle_id == car.id))
                )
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


async def test_owner_sees_operator_and_ordered_public_history_after_acceptance(chat):
    client, _, trip, tokens = chat
    case_id = (await client.post("cases", json=report(trip))).json()["case_id"]
    path = f"cases/{case_id}"
    assert (
        await client.post(path + "/request-operator", headers={"Idempotency-Key": str(uuid4())})
    ).status_code == 200
    auth = {"Authorization": tokens[2], "Idempotency-Key": str(uuid4())}
    accepted = await client.post(path + "/accept", headers=auth)
    assert accepted.status_code == 200
    detail = await client.get(path)
    assert detail.json()["operator"] == dict(
        id=accepted.json()["operator_id"], display_name="operator", role="operator"
    )
    assert detail.json()["status"] == "in_progress"
    sent = await client.post(
        path + "/messages", headers=auth, json={"body": "پاسخ", "client_message_id": str(uuid4())}
    )
    assert sent.status_code == 200
    history = await client.get(path + "/messages?after=0")
    assert [m["body"] for m in history.json()] == ["کلید", "پاسخ"]
    assert (await client.get(path + "/messages?after=1")).json() == [sent.json()]


async def test_handoff_replay_and_new_key_before_and_after_claim(chat):
    client, sessions, trip, tokens = chat
    case_id = (await client.post("cases", json=report(trip))).json()["case_id"]
    url = f"cases/{case_id}/request-operator"
    headers = {"Idempotency-Key": str(uuid4())}
    first = await client.post(url, headers=headers)
    assert first.status_code == 200
    duplicate = await client.post(url, headers={"Idempotency-Key": str(uuid4())})
    assert duplicate.status_code == 409
    accepted = await client.post(
        f"cases/{case_id}/accept",
        headers={"Authorization": tokens[2], "Idempotency-Key": str(uuid4())},
    )
    assert accepted.status_code == 200
    replay = await client.post(url, headers=headers)
    assert replay.status_code == 200
    assert first.json() == replay.json() == {"case_id": case_id, "status": "waiting"}
    assert (await client.post(url, headers={"Idempotency-Key": str(uuid4())})).status_code == 409
    async with sessions() as db:
        case = await db.get(Case, case_id)
        assert (case.version, case.chat_version) == (3, 1)  # opened, requested, accepted
        assert (case.status, case.operator_id) == ("in_progress", accepted.json()["operator_id"])
        events = await db.scalars(
            select(CaseEvent.kind).where(CaseEvent.case_id == case_id).order_by(CaseEvent.id)
        )
        assert list(events) == ["opened", "operator_requested", "accepted"]


async def test_handoff_hides_ownership_and_rejects_changed_input(chat):
    client, _, trip, tokens = chat
    case_id = (await client.post("cases", json=report(trip))).json()["case_id"]
    path = f"cases/{case_id}/request-operator"
    key = {"Idempotency-Key": str(uuid4())}
    foreign = {**key, "Authorization": tokens[1]}
    unknown = await client.post(f"cases/{2**62}/request-operator", headers=foreign)
    private = await client.post(path, headers=foreign)
    assert unknown.status_code == private.status_code == 404
    assert unknown.json() == private.json()
    assert (await client.post(path, headers={**key, "Authorization": tokens[2]})).status_code == 403
    invalid = {"status": "closed"}
    assert (await client.post(path, headers=key, json=invalid)).status_code == 422
    first = await client.post(path, headers=key)
    assert first.status_code == 200
    assert first.headers["cache-control"] == "no-store"
    assert (await client.post(path, headers=key, json=invalid)).status_code == 409


async def test_concurrent_handoffs_on_different_trips_share_only_one_key(chat):
    client, sessions, trip, _ = chat
    async with sessions.begin() as db:
        original = await db.get(Trip, trip)
        other = Trip(
            passenger_id=original.passenger_id,
            vehicle_id=original.vehicle_id,
            origin="B",
            destination="C",
            ended_at=datetime.now(UTC),
        )
        db.add(other)
    ids = [(await client.post("cases", json=report(t))).json()["case_id"] for t in (trip, other.id)]
    key = {"Idempotency-Key": str(uuid4())}
    responses = await asyncio.gather(
        *(client.post(f"cases/{i}/request-operator", headers=key) for i in ids)
    )
    assert sorted(r.status_code for r in responses) == [200, 409]
    async with sessions() as db:
        for i, r in zip(ids, responses, strict=True):
            case = await db.get(Case, i)
            job = await db.scalar(select(AIRequest).where(AIRequest.case_id == i))
            assert (case.status, case.version, job.status) == (
                ("waiting", 2, "interrupted")
                if r.status_code == 200
                else ("ai_active", 1, "queued")
            )


@pytest.mark.parametrize("state", ["interrupted", "cancelled", "failed", "succeeded"])
async def test_retry_attaches_one_new_attempt_to_original_message(chat, state):
    client, sessions, trip, tokens = chat
    case_id = (await client.post("cases", json=report(trip))).json()["case_id"]
    path = f"cases/{case_id}"
    message = (await client.get(path + "/messages")).json()[0]
    url = f"{path}/messages/{message['id']}/retry"
    key = str(uuid4())
    headers = {"Idempotency-Key": key}
    assert (await client.post(url, headers=headers)).status_code == 409
    async with sessions.begin() as db:
        job = await db.scalar(select(AIRequest).where(AIRequest.case_id == case_id))
        job.status = state
        job.started_at = job.finished_at = datetime.now(UTC)
    assert (
        await client.post(url, headers={**headers, "Authorization": tokens[1]})
    ).status_code == 404
    assert (
        await client.post(url, headers={**headers, "Authorization": tokens[2]})
    ).status_code == 403
    detail = (await client.get(path)).json()
    if state == "succeeded":
        assert detail["retry_message_id"] is None
        assert (await client.post(url, headers=headers)).status_code == 409
        return
    assert detail["retry_message_id"] == message["id"]
    first, again = await asyncio.gather(*(client.post(url, headers=headers) for _ in range(2)))
    assert first.status_code == again.status_code == 202
    assert (
        first.json()
        == again.json()
        == {"request_id": key, "attempt_no": 2, "message_id": message["id"]}
    )
    assert (await client.get(path + "/messages")).json() == [message]
    assert (await client.get(path)).json()["retry_message_id"] is None
    async with sessions() as db:
        jobs = list(
            await db.scalars(
                select(AIRequest).where(AIRequest.case_id == case_id).order_by(AIRequest.id)
            )
        )
        assert [j.status for j in jobs] == [state, "queued"]
        assert all(j.trigger_message_id == message["id"] for j in jobs)
        assert (await db.get(Case, case_id)).chat_version == 1
