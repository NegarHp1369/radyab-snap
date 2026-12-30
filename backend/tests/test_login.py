from collections.abc import AsyncIterator
from secrets import token_urlsafe
from time import time
from uuid import uuid4

import jwt
import pytest
from argon2 import PasswordHasher
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import delete

from app.main import create_app
from app.models import User
from app.settings import Settings

LOGIN = "/api/v1/auth/login"
LOGOUT = "/api/v1/auth/logout"
type LoginClient = tuple[AsyncClient, User, str, Settings]


def test_login_documents_error_bodies() -> None:
    schema = create_app(Settings(_env_file=None, preview_only=False)).openapi()
    responses = schema["paths"][LOGIN]["post"]["responses"]
    for status in ("401", "422"):
        body = responses[status]["content"]["application/json"]["schema"]
        model = schema["components"]["schemas"][body["$ref"].split("/")[-1]]
        assert model["required"] == ["detail"]
        assert model["properties"]["detail"]["type"] == "string"


@pytest.fixture
async def login_client(
    database_url: str, request: pytest.FixtureRequest
) -> AsyncIterator[LoginClient]:
    settings = Settings(
        _env_file=None, database_url=database_url, preview_only=False, jwt_secret=token_urlsafe(32)
    )
    app = create_app(settings)
    password = token_urlsafe()
    role, active = getattr(request, "param", ("passenger", True))
    user = User(
        username=uuid4().hex,
        display_name="سارا",
        role=role,
        is_active=active,
        password_hash=PasswordHasher().hash(password),
    )
    async with app.router.lifespan_context(app):
        async with app.state.sessions.begin() as db:
            db.add(user)
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                yield client, user, password, settings
        finally:
            async with app.state.sessions.begin() as db:
                await db.execute(delete(User).where(User.id == user.id))


async def test_wrong_password(login_client: LoginClient) -> None:
    client, user, _, _ = login_client
    response = await client.post(
        LOGIN, json={"username": user.username, "password": token_urlsafe()}
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid credentials"}


@pytest.mark.parametrize("login_client", [("passenger", False)], indirect=True)
async def test_disabled_and_unknown_accounts(login_client: LoginClient) -> None:
    client, user, password, _ = login_client
    for username in (user.username, uuid4().hex):
        response = await client.post(LOGIN, json={"username": username, "password": password})
        assert response.status_code == 401
        assert response.json() == {"detail": "Invalid credentials"}


@pytest.mark.parametrize("login_client", [("passenger", True), ("operator", True)], indirect=True)
async def test_login_returns_signed_identity(login_client: LoginClient) -> None:
    client, user, password, settings = login_client
    before = int(time())
    response = await client.post(LOGIN, json={"username": user.username, "password": password})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    data = response.json()
    token = data.pop("access_token")
    assert data == {
        "user": {"id": user.id, "role": user.role, "display_name": user.display_name},
        "token_type": "bearer",
        "expires_in": 1800,
    }
    claims = jwt.decode(token, settings.jwt_secret.get_secret_value(), algorithms=["HS256"])
    assert set(claims) == {"sub", "role", "iat", "exp", "jti"}
    assert claims["sub"] == str(user.id)
    assert claims["role"] == user.role
    assert before <= claims["iat"] <= int(time())
    assert claims["exp"] - claims["iat"] == data["expires_in"]


async def test_invalid_input_never_echoes_password(login_client: LoginClient) -> None:
    client, _, password, _ = login_client
    response = await client.post(LOGIN, json={"password": password})
    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid login input"}


def test_signing_key_configuration() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, jwt_secret="short")
    assert len(Settings(_env_file=None, jwt_secret="").jwt_secret.get_secret_value()) >= 32


@pytest.mark.parametrize("login_client", [("passenger", True), ("operator", True)], indirect=True)
async def test_logout_only_ends_current_session(login_client: LoginClient) -> None:
    client, user, password, settings = login_client

    async def sign_in() -> dict[str, str]:
        response = await client.post(LOGIN, json={"username": user.username, "password": password})
        assert response.status_code == 200
        return {"Authorization": "Bearer " + response.json()["access_token"]}

    current, other = await sign_in(), await sign_in()
    assert (await client.post(LOGOUT)).status_code == 401
    result = await client.post(LOGOUT, headers=current)
    assert result.status_code == 200
    assert result.headers["cache-control"] == "no-store"
    assert result.json() == {"status": "ok"}
    assert (await client.get("/api/v1/me", headers=current)).status_code == 401
    assert (await client.get("/api/v1/trips", headers=current)).status_code == 401
    assert (await client.post(LOGOUT, headers=current)).status_code == 401
    assert (await client.get("/api/v1/me", headers=other)).status_code == 200
    restarted = create_app(settings)
    async with (
        restarted.router.lifespan_context(restarted),
        AsyncClient(transport=ASGITransport(app=restarted), base_url="http://test") as second,
    ):
        assert (await second.get("/api/v1/me", headers=current)).status_code == 401
        assert (await second.get("/api/v1/me", headers=other)).status_code == 200
