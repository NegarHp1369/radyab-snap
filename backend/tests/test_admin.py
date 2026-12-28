import re
import secrets
from pathlib import Path

import pytest
from argon2 import PasswordHasher
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, text

from app.admin.__main__ import save_account
from app.main import create_app
from app.models import User, Vehicle
from app.settings import Settings

ORIGIN = "https://team.test:9443"
VIEWS = [
    "case",
    "case-event",
    "item",
    "reservation",
    "driver-report",
    "user",
    "trip",
    "vehicle",
    "message",
    "internal-note",
    "ai-request",
    "chat-summary",
]


def test_account_file_preserves_other_settings_and_keeps_only_hashes(tmp_path, monkeypatch):
    monkeypatch.delenv("ADMIN_ACCOUNTS", raising=False)
    env = tmp_path / ".env"
    env.write_text("LLM_MODE=mock\nADMIN_ACCOUNTS='{}'\n")
    password = secrets.token_urlsafe(24)
    save_account(env, "alpha", password)
    save_account(env, "beta", secrets.token_urlsafe(24))
    save_account(env, "beta", None)
    config = Settings(_env_file=env)
    assert set(config.admin_accounts) == {"alpha"}
    assert PasswordHasher().verify(config.admin_accounts["alpha"].get_secret_value(), password)
    assert password not in env.read_text()
    assert "LLM_MODE=mock" in env.read_text()
    assert env.stat().st_mode & 0o777 == 0o600


def test_public_http_origin_is_not_allowed(credentials, tmp_path):
    config = Settings(
        _env_file=None,
        admin_origin="http://team.test",
        admin_accounts=credentials[1],
        preview_only=False,
    )
    with pytest.raises(ValueError, match="HTTPS"):
        create_app(config, tmp_path)


@pytest.fixture(scope="module")
def credentials():
    password = secrets.token_urlsafe(24)
    encoded = PasswordHasher(time_cost=1, memory_cost=8192).hash(password)
    return password, {"dev": encoded, "teammate": encoded}


@pytest.fixture
async def panel(database_url, credentials, tmp_path):
    settings = Settings(
        _env_file=None,
        database_url=database_url,
        admin_origin=ORIGIN,
        admin_accounts=credentials[1],
        preview_only=False,
    )
    app = create_app(settings, tmp_path)
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url=ORIGIN) as client:
            yield client, app.state.sessions


def csrf(html):
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match
    return match[1]


async def sign_in(client, password, name="dev"):
    login = await client.get("/admin/login")
    assert login.status_code == 200
    data = {"username": name, "password": password, "csrf_token": csrf(login.text)}
    return await client.post("/admin/login", data=data)


@pytest.mark.parametrize("preview", [False, True])
async def test_admin_is_closed_without_credentials_even_with_spa(tmp_path: Path, preview):
    (tmp_path / "index.html").write_text("app shell")
    app = create_app(Settings(_env_file=None, admin_accounts={}, preview_only=preview), tmp_path)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as client:
        for path in ["/admin", "/admin/", "/admin/login", "/admin/user/list"]:
            assert (await client.get(path)).status_code == 404


async def test_preview_remains_closed_even_with_admin_credentials(tmp_path, credentials):
    config = Settings(
        _env_file=None, preview_only=True, admin_origin=ORIGIN, admin_accounts=credentials[1]
    )
    app = create_app(config, tmp_path)
    async with AsyncClient(transport=ASGITransport(app=app), base_url=ORIGIN) as client:
        assert (await client.get("/admin/login")).status_code == 404


async def test_team_login_is_scoped_and_logout_revokes_the_cookie(panel, credentials):
    client, _ = panel
    private = "/admin/user/list"
    response = await client.get(private)
    assert response.status_code == 302
    assert response.headers["location"] == ORIGIN + "/admin/login"
    assert (await client.post("/admin/login", data={"username": "dev"})).status_code == 403
    for role in ["passenger", "operator"]:
        assert (await sign_in(client, credentials[0], role)).status_code == 400
    assert (await sign_in(client, "wrong")).status_code == 400
    login = await sign_in(client, credentials[0])
    assert login.status_code == 302
    cookie = login.headers["set-cookie"].lower()
    assert all(
        flag in cookie
        for flag in ["httponly", "secure", "samesite=strict", "path=/admin", "max-age=1800"]
    )
    assert credentials[0] not in cookie
    saved_cookie = client.cookies["radyab_admin"]
    home = await client.get("/admin", follow_redirects=True)
    assert home.url.path == "/admin/case/list"
    assert "no-store" in home.headers["cache-control"]
    assert (await client.get("/admin/logout")).status_code == 302
    replay = await client.get(private, headers={"cookie": f"radyab_admin={saved_cookie}"})
    assert replay.status_code == 302


async def test_login_throttle_is_per_team_account(panel, credentials):
    client, _ = panel
    for _ in range(6):
        assert (await sign_in(client, "wrong")).status_code == 400
    assert (await sign_in(client, credentials[0])).status_code == 429
    assert (await sign_in(client, credentials[0], "teammate")).status_code == 302


async def test_origin_and_proxy_scheme_are_enforced(panel):
    client, _ = panel
    assert (await client.get("/admin/login", headers={"host": "other.test"})).status_code == 404
    cross_site = {"sec-fetch-site": "cross-site"}
    assert (await client.get("/admin/login", headers=cross_site)).status_code == 200
    assert (await client.post("/admin/login", headers=cross_site)).status_code == 403
    assert (await client.get("/admin/logout", headers=cross_site)).status_code == 403
    url = "http://team.test:9443/admin/login"
    assert (await client.get(url)).status_code == 403
    login = await client.get(url, headers={"x-forwarded-proto": "https"})
    assert f'action="{ORIGIN}/admin/login"' in login.text


async def test_lists_and_direct_write_routes_are_guarded(panel, credentials):
    client, _ = panel
    assert (await sign_in(client, credentials[0])).status_code == 302
    token = csrf((await client.get("/admin/login")).text)
    for view in VIEWS:
        path = f"/admin/{view}"
        listing = await client.get(path + "/list")
        assert listing.status_code == 200, view
        assert (await client.get(path + "/export/csv")).status_code == 403
        assert (await client.get(path + "/create")).status_code == 403
        assert (await client.post(path + "/import", data={"csrf_token": token})).status_code == 403
        if view != "vehicle":
            assert (await client.get(path + "/edit/1")).status_code == 403
    assert (await client.get("/admin/case/list?status=waiting")).status_code == 200
    assert (await client.get("/admin/case/list?status=invalid")).status_code == 400
    assert (await client.get("/admin/user/list?role=passenger")).status_code == 200
    for view in ["case", "reservation", "user"]:
        response = await client.post(
            f"/admin/{view}/edit/1",
            data={"status": "closed", "role": "operator", "csrf_token": token},
        )
        assert response.status_code == 403
        response = await client.request(
            "DELETE", f"/admin/{view}/delete?pks=1", data={"csrf_token": token}
        )
        assert response.status_code == 403


async def test_committed_rows_are_visible_but_password_hash_is_not(panel, credentials):
    client, sessions = panel
    await sign_in(client, credentials[0])
    name = "demo-" + secrets.token_hex(6)
    assert name not in (await client.get("/admin/user/list")).text
    async with sessions.begin() as session:
        user = User(
            username=name, display_name="Test", role="passenger", password_hash="hidden-test-value"
        )
        session.add(user)
    try:
        for path in [f"list?search={name}", f"details/{user.id}"]:
            response = await client.get("/admin/user/" + path)
            assert response.status_code == 200 and name in response.text
            assert "hidden-test-value" not in response.text and "password_hash" not in response.text
        assert (await client.get("/admin/user/list?sortBy=password_hash")).status_code == 400
    finally:
        async with sessions.begin() as session:
            await session.execute(delete(User).where(User.id == user.id))


async def test_schema_changes_appear_in_the_same_session(panel, credentials):
    client, sessions = panel
    await sign_in(client, credentials[0])
    listing = "/admin/vehicle/list"
    path = "/admin/team-labels"
    before = await client.get(listing)
    assert before.status_code == 200 and path not in before.text
    async with sessions.begin() as session:
        await session.execute(text("ALTER TABLE vehicles ADD COLUMN fleet_code text"))
        await session.execute(
            text("CREATE TABLE team_labels (id int PRIMARY KEY, label text, password_hash text)")
        )
        await session.execute(
            text("INSERT INTO team_labels VALUES (1, 'blue-label', 'secret-hash')")
        )
    try:
        changed = await client.get(listing)
        assert path + "/list" in changed.text
        assert "fleet_code" in changed.text
        for suffix in ["/list", "/details/1"]:
            page = await client.get(path + suffix)
            assert page.status_code == 200 and "blue-label" in page.text
            assert "password_hash" not in page.text and "secret-hash" not in page.text
        async with sessions.begin() as session:
            await session.execute(
                text("ALTER TABLE team_labels ADD COLUMN priority text DEFAULT 'urgent-case'")
            )
        for suffix in ["/list", "/details/1"]:
            page = await client.get(path + suffix)
            assert page.status_code == 200 and "urgent-case" in page.text
        async with sessions.begin() as session:
            await session.execute(text("ALTER TABLE team_labels DROP COLUMN priority"))
        updated = await client.get(path + "/list")
        assert updated.status_code == 200 and "urgent-case" not in updated.text
        assert (await client.get(path + "/edit/1")).status_code == 403
        assert (await client.get(path + "/create")).status_code == 403
        assert (await client.get(path + "/export/csv")).status_code == 403
        assert not hasattr(Vehicle, "fleet_code")
    finally:
        async with sessions.begin() as session:
            await session.execute(text("DROP TABLE team_labels"))
            await session.execute(text("ALTER TABLE vehicles DROP COLUMN fleet_code"))
    after = await client.get(listing)
    assert after.status_code == 200 and path not in after.text and "fleet_code" not in after.text
    assert (await client.get(path + "/list")).status_code == 404


async def test_table_without_primary_key_keeps_duplicate_rows(panel, credentials):
    client, sessions = panel
    await sign_in(client, credentials[0])
    async with sessions.begin() as session:
        await session.execute(text("CREATE TABLE team_samples (tag text)"))
        await session.execute(text("INSERT INTO team_samples VALUES ('same-tag'), ('same-tag')"))
    try:
        page = await client.get("/admin/team-samples/list")
        assert page.status_code == 200 and page.text.count("same-tag") == 2
        assert "/team-samples/details/" not in page.text
        assert (await client.get("/admin/team-samples/edit/1")).status_code == 403
        async with sessions.begin() as session:
            await session.execute(text("ALTER TABLE team_samples ADD COLUMN token text"))
            await session.execute(text("DELETE FROM team_samples"))
            await session.execute(text("ALTER TABLE team_samples ADD PRIMARY KEY (token)"))
            await session.execute(text("INSERT INTO team_samples VALUES ('visible', 'secret-key')"))
        page = await client.get("/admin/team-samples/list")
        assert "visible" in page.text and "secret-key" not in page.text
        assert "/team-samples/details/" not in page.text
    finally:
        async with sessions.begin() as session:
            await session.execute(text("DROP TABLE team_samples"))


async def test_only_vehicle_model_and_color_are_editable_with_csrf(panel, credentials):
    client, sessions = panel
    await sign_in(client, credentials[0])
    plate = "test-" + secrets.token_hex(6)
    async with sessions.begin() as session:
        car = Vehicle(plate=plate, model="206", color="white")
        session.add(car)
    try:
        url = f"/admin/vehicle/edit/{car.id}"
        page = await client.get(url)
        assert page.status_code == 200 and plate not in page.text
        data = {"model": " 207 ", "color": "blue", "plate": "not-allowed", "save": "Save"}
        assert (await client.post(url, data=data)).status_code == 403
        data["csrf_token"] = csrf(page.text)
        assert (await client.post(url, data=data)).is_redirect
        async with sessions() as session:
            edited = await session.get(Vehicle, car.id)
            assert (edited.model, edited.color, edited.plate) == ("207", "blue", plate)
    finally:
        async with sessions.begin() as session:
            await session.execute(delete(Vehicle).where(Vehicle.id == car.id))
