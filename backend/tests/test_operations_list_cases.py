from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from uuid import uuid4

import pytest
from argon2 import PasswordHasher
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from app.main import create_app
from app.models import Case, Trip, User, Vehicle
from app.settings import Settings

PATH = "/api/v1/cases"
type Queue = tuple[AsyncClient, list[dict[str, str]], list[Case], str]


@pytest.fixture
async def queue(database_url: str) -> AsyncIterator[Queue]:
    app = create_app(
        Settings(
            _env_file=None, database_url=database_url, llm_mode="mock", jwt_secret=token_urlsafe(32)
        )
    )
    prefix = uuid4().hex
    password = token_urlsafe()
    hashed = PasswordHasher().hash(password)
    users = [
        User(username=prefix + name, display_name=name, role=role, password_hash=hashed)
        for name, role in [("A", "operator"), ("B", "operator"), ("P", "passenger")]
    ]
    now = datetime.now(UTC)
    vehicle = Vehicle(plate=prefix, model="test", color="blue")
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        async with app.state.sessions.begin() as db:
            db.add_all([*users, vehicle])
            await db.flush()
            trip = Trip(
                passenger_id=users[2].id,
                vehicle_id=vehicle.id,
                origin="start",
                destination="end",
                ended_at=now,
            )
            db.add(trip)
            await db.flush()
            a, b = users[0].id, users[1].id
            states = [
                ("in_progress", a),
                ("in_progress", b),
                ("waiting", None),
                ("closed", a),
                ("ai_active", None),
            ]
            cases = [
                Case(
                    tracking_code=f"{prefix}-{i}",
                    trip_id=trip.id,
                    kind="wallet",
                    status=status,
                    operator_id=owner,
                    created_at=now if i == 0 else now - timedelta(hours=1),
                    closed_at=now if status == "closed" else None,
                )
                for i, (status, owner) in enumerate(states)
            ]
            db.add_all(cases)
        try:
            headers = []
            for user in users:
                login = await client.post(
                    "/api/v1/auth/login", json={"username": user.username, "password": password}
                )
                assert login.status_code == 200
                headers.append({"Authorization": "Bearer " + login.json()["access_token"]})
            yield client, headers, cases, prefix
        finally:
            async with app.state.sessions.begin() as db:
                await db.execute(delete(Case).where(Case.trip_id == trip.id))
                await db.delete(trip)
                await db.flush()
                await db.delete(vehicle)
                for user in users:
                    await db.delete(user)


async def test_mine_uses_authenticated_operator(queue: Queue) -> None:
    client, headers, cases, _ = queue
    for i in (0, 1):
        response = await client.get(PATH + "?status=in_progress&mine=true", headers=headers[i])
        assert response.status_code == 200
        assert [row["id"] for row in response.json()] == [cases[i].id]


async def test_access_and_validation(queue: Queue) -> None:
    client, headers, _, _ = queue
    assert (await client.get(PATH)).status_code == 401
    assert (await client.get(PATH, headers=headers[2])).status_code == 403
    for query in ("mine=bad", "status=bad", "q=%20", "q=%00", "operator_id=1", "kind=phone"):
        assert (await client.get(PATH + "?" + query, headers=headers[0])).status_code == 422


async def test_search_projection_and_order(queue: Queue) -> None:
    client, headers, cases, prefix = queue

    async def search(**params: str) -> list[dict[str, object]]:
        result = await client.get(PATH, headers=headers[0], params=params)
        assert result.status_code == 200
        assert result.headers["cache-control"] == "no-store"
        return result.json()

    ordered = await search(q=prefix.upper())
    newest, *tied = cases
    assert newest.id < min(case.id for case in tied)
    assert [row["id"] for row in ordered] == [
        newest.id,
        *sorted((case.id for case in tied), reverse=True),
    ]
    assert ordered == await search(q=prefix)
    for i in (2, 3):
        case = cases[i]
        assert await search(status=case.status, q=prefix) == [
            {
                "id": case.id,
                "tracking_code": case.tracking_code,
                "kind": "wallet",
                "status": case.status,
                "assignee": None if i == 2 else "A",
            }
        ]
    assert await search(q=prefix + "%", status="waiting") == []
    assert await search(q=cases[1].tracking_code, status="in_progress", mine="true") == []
    assert await search(q=cases[0].tracking_code, status="in_progress", mine="true") == [ordered[0]]
