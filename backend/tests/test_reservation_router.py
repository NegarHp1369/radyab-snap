"""HTTP contract for creating a reservation, independently of the race test."""

from collections.abc import AsyncIterator
from secrets import token_urlsafe
from uuid import uuid4

import pytest
from argon2 import PasswordHasher
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from app.main import create_app
from app.models import User
from app.reservations.schemas import ReserveItemInput, ReserveItemResult
from app.settings import Settings

PATH = "/api/v1/items/8/reservations"
BODY = {"case_id": 14, "reason": "internal evidence", "chat_version": 0}


def test_reservation_contract() -> None:
    payload = ReserveItemInput.model_validate({**BODY, "reason": "  internal evidence  "})
    assert payload.model_dump() == BODY
    assert ReserveItemResult(reservation_id=27).model_dump() == {"reservation_id": 27}

    spec = create_app(Settings(_env_file=None, preview_only=False)).openapi()
    route = spec["paths"]["/api/v1/items/{id}/reservations"]["post"]
    result = route["responses"]["201"]["content"]["application/json"]["schema"]
    assert result["$ref"] == "#/components/schemas/ReserveItemResult"
    assert set(route["responses"]) >= {"401", "403", "404", "409", "422"}


@pytest.fixture
async def client(database_url: str, request: pytest.FixtureRequest) -> AsyncIterator[AsyncClient]:
    app = create_app(Settings(_env_file=None, database_url=database_url, preview_only=False))
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http,
    ):
        role = getattr(request, "param", "operator")
        if role is None:
            yield http
            return
        password = token_urlsafe()
        user = User(
            username=uuid4().hex,
            display_name=role,
            role=role,
            password_hash=PasswordHasher().hash(password),
        )
        async with app.state.sessions.begin() as db:
            db.add(user)
        try:
            login = await http.post(
                "/api/v1/auth/login", json={"username": user.username, "password": password}
            )
            assert login.status_code == 200
            http.headers["Authorization"] = "Bearer " + login.json()["access_token"]
            yield http
        finally:
            async with app.state.sessions.begin() as db:
                await db.execute(delete(User).where(User.id == user.id))


@pytest.mark.parametrize(
    ("client", "status"), [(None, 401), ("passenger", 403)], indirect=["client"]
)
async def test_only_operators_can_reserve(client: AsyncClient, status: int) -> None:
    response = await client.post(PATH, headers={"Idempotency-Key": str(uuid4())}, json=BODY)
    assert response.status_code == status


async def test_invalid_reservation_never_echoes_private_input(client: AsyncClient) -> None:
    headers = {"Idempotency-Key": str(uuid4())}
    for path, supplied_headers, body in [
        (PATH, {}, BODY),
        (PATH, {"Idempotency-Key": "invalid"}, BODY),
        (PATH.replace("/8/", "/0/"), headers, BODY),
        (PATH, headers, {**BODY, "case_id": 0}),
        (PATH, headers, {**BODY, "case_id": True}),
        (PATH, headers, {"case_id": 14, "reason": "internal evidence"}),
        (PATH, headers, {**BODY, "chat_version": -1}),
        (PATH, headers, {**BODY, "reason": " \t "}),
        (PATH, headers, {**BODY, "reason": "private\x00mark"}),
        (PATH, headers, {**BODY, "reserved_by": 2}),
    ]:
        response = await client.post(path, headers=supplied_headers, json=body)
        assert response.status_code == 422
        assert response.json() == {"detail": "Invalid reservation input"}
