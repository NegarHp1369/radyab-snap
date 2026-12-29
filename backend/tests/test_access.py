from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from secrets import token_urlsafe
from time import time
from uuid import uuid4

import jwt
import pytest
from argon2 import PasswordHasher
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, update

from app.accounts.dependencies import OperatorDep, PassengerDep
from app.db import SessionDep
from app.main import create_app
from app.models import Trip, User, Vehicle
from app.settings import Settings

ME = "/api/v1/me"
TRIPS = "/api/v1/trips"


@pytest.fixture
def app(database_url: str, tmp_path: Path) -> FastAPI:
    settings = Settings(
        _env_file=None, database_url=database_url, preview_only=False, jwt_secret=token_urlsafe(32)
    )
    api = create_app(settings, tmp_path)

    # Probe shared dependencies without implementing other teams' routes.
    @api.get("/test/passenger")
    async def passenger(user: PassengerDep, db: SessionDep) -> int:
        async with db.begin():
            return user.id

    @api.get("/test/operator")
    async def operator(user: OperatorDep) -> int:
        return user.id

    return api


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        yield client


@pytest.fixture
async def account(
    app: FastAPI, client: AsyncClient, request: pytest.FixtureRequest
) -> AsyncIterator[User]:
    password = token_urlsafe()
    user = User(
        username=uuid4().hex,
        display_name="آزمایشی",
        role=getattr(request, "param", "passenger"),
        password_hash=PasswordHasher().hash(password),
    )
    async with app.state.sessions.begin() as db:
        db.add(user)
    try:
        result = await client.post(
            "/api/v1/auth/login", json={"username": user.username, "password": password}
        )
        assert result.status_code == 200
        client.headers["Authorization"] = "Bearer " + result.json()["access_token"]
        yield user
    finally:
        async with app.state.sessions.begin() as db:
            await db.execute(delete(User).where(User.id == user.id))


@pytest.mark.parametrize("header", [None, "Basic invalid", "Bearer invalid"])
async def test_me_requires_bearer_token(client: AsyncClient, header: str | None) -> None:
    response = await client.get(ME, headers={"Authorization": header} if header else {})
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json() == {"detail": "Invalid authentication credentials"}


async def test_only_own_trips_even_in_shared_car(
    app: FastAPI, client: AsyncClient, account: User
) -> None:
    other = User(
        username=uuid4().hex,
        display_name="مسافر دوم",
        role="passenger",
        password_hash=account.password_hash,
    )
    car = Vehicle(plate=uuid4().hex, model="پژو ۲۰۶", color="سفید")
    async with app.state.sessions.begin() as db:
        db.add_all([other, car])
        await db.flush()
        own = Trip(
            passenger_id=account.id,
            vehicle_id=car.id,
            origin="آزادی",
            destination="ونک",
            ended_at=datetime(2026, 1, 10, 10, tzinfo=UTC),
        )
        hidden = Trip(
            passenger_id=other.id,
            vehicle_id=car.id,
            origin="ونک",
            destination="تجریش",
            ended_at=datetime(2026, 1, 10, 11, tzinfo=UTC),
        )
        older = Trip(
            passenger_id=account.id,
            vehicle_id=car.id,
            origin="ونک",
            destination="آزادی",
            ended_at=datetime(2026, 1, 9, 9, tzinfo=UTC),
        )
        db.add_all([own, hidden, older])
    try:
        response = await client.get(TRIPS, params={"passenger_id": other.id})
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        trips = response.json()
        assert [trip["id"] for trip in trips] == [own.id, older.id]
        assert trips[0] == {
            "id": own.id,
            "origin": "آزادی",
            "destination": "ونک",
            "ended_at": "2026-01-10T10:00:00Z",
            "vehicle": {"plate": car.plate, "model": "پژو ۲۰۶", "color": "سفید"},
        }
    finally:
        async with app.state.sessions.begin() as db:
            await db.execute(delete(Trip).where(Trip.vehicle_id == car.id))
            await db.execute(delete(Vehicle).where(Vehicle.id == car.id))
            await db.execute(delete(User).where(User.id == other.id))


async def test_anonymous_cannot_list_trips(client: AsyncClient) -> None:
    assert (await client.get(TRIPS)).status_code == 401


@pytest.mark.parametrize("account", ["operator"], indirect=True)
async def test_operator_cannot_list_trips(client: AsyncClient, account: User) -> None:
    assert (await client.get(TRIPS)).status_code == 403


async def test_passenger_without_trips(client: AsyncClient, account: User) -> None:
    response = await client.get(TRIPS)
    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.parametrize("account", ["passenger", "operator"], indirect=True)
async def test_current_account_and_role_checks(client: AsyncClient, account: User) -> None:
    response = await client.get(ME, params={"id": account.id + 1, "role": "operator"})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "id": account.id,
        "display_name": account.display_name,
        "role": account.role,
    }
    own = await client.get(f"/test/{account.role}")
    assert own.status_code == 200
    assert own.json() == account.id
    opposite = "operator" if account.role == "passenger" else "passenger"
    denied = await client.get(f"/test/{opposite}")
    assert denied.status_code == 403
    assert denied.json() == {"detail": "Forbidden"}


@pytest.mark.parametrize("change", ["deactivate", "delete", "role"])
async def test_existing_token_rechecks_account(
    client: AsyncClient, app: FastAPI, account: User, change: str
) -> None:
    async with app.state.sessions.begin() as db:
        if change == "delete":
            await db.execute(delete(User).where(User.id == account.id))
        else:
            values = {"is_active": False} if change == "deactivate" else {"role": "operator"}
            await db.execute(update(User).where(User.id == account.id).values(**values))
    assert (await client.get(ME)).status_code == 401
    assert (await client.get("/test/passenger")).status_code == 401


async def test_invalid_sessions(client: AsyncClient, app: FastAPI, account: User) -> None:
    now = int(time())
    key = app.state.settings.jwt_secret.get_secret_value()
    claims = {
        "sub": str(account.id),
        "role": account.role,
        "iat": now - 60,
        "exp": now + 60,
        "jti": uuid4().hex,
    }
    for payload, signing_key in [
        (claims, token_urlsafe(32)),
        ({**claims, "exp": now - 1}, key),
        ({k: v for k, v in claims.items() if k != "exp"}, key),
        ({**claims, "sub": "invalid"}, key),
    ]:
        token = jwt.encode(payload, signing_key, algorithm="HS256")
        result = await client.get(ME, headers={"Authorization": f"Bearer {token}"})
        assert result.status_code == 401
        assert result.json() == {"detail": "Invalid authentication credentials"}
