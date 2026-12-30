import os
import re
import secrets
import stat
from pathlib import Path
from uuid import uuid4

import pytest
from argon2 import PasswordHasher
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, text

from app.admin.__main__ import save_account
from app.main import create_app
from app.models import Base, User, Vehicle
from app.settings import Settings

ORIGIN = "https://team.test:9443"
VIEWS = {
    "case": "cases",
    "case-event": "case_events",
    "item": "items",
    "reservation": "reservations",
    "driver-report": "driver_reports",
    "user": "users",
    "trip": "trips",
    "vehicle": "vehicles",
    "message": "messages",
    "internal-note": "internal_notes",
    "ai-request": "ai_requests",
    "chat-summary": "chat_summaries",
}


def test_account_file_preserves_other_settings_and_keeps_only_hashes(tmp_path, monkeypatch):
    monkeypatch.delenv("ADMIN_ACCOUNTS", raising=False)
    env = tmp_path / ".env"
    env.write_text("LLM_MODE=mock\nADMIN_ACCOUNTS='{}'\n", encoding="utf-8")
    password = secrets.token_urlsafe(24)
    save_account(env, "alpha", password)
    save_account(env, "beta", secrets.token_urlsafe(24))
    save_account(env, "beta", None)
    config = Settings(_env_file=env)
    assert set(config.admin_accounts) == {"alpha"}
    assert PasswordHasher().verify(config.admin_accounts["alpha"].get_secret_value(), password)
    content = env.read_text(encoding="utf-8")
    assert password not in content
    assert "LLM_MODE=mock" in content
    info = env.stat()
    if os.name == "nt":
        # Windows chmod controls the read-only attribute, not the file's ACL.
        assert not (info.st_file_attributes & stat.FILE_ATTRIBUTE_READONLY)
    else:
        assert stat.S_IMODE(info.st_mode) == 0o600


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
async def panel(database_url, credentials, tmp_path, request):
    origin = getattr(request, "param", ORIGIN)
    settings = Settings(
        _env_file=None,
        database_url=database_url,
        admin_origin=origin,
        admin_accounts=credentials[1],
        preview_only=False,
    )
    app = create_app(settings, tmp_path)
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url=origin) as client:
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


@pytest.mark.parametrize(
    "panel,account", [(ORIGIN, "dev"), ("http://127.0.0.1:8000", "teammate")], indirect=["panel"]
)
async def test_team_members_can_open_all_create_forms(panel, credentials, account):
    client, _ = panel
    await sign_in(client, credentials[0], account)
    for view in VIEWS:
        page = await client.get(f"/admin/{view}/create")
        assert page.status_code == 200, view
        assert csrf(page.text)


async def test_lists_and_direct_write_routes_are_guarded(panel, credentials):
    client, _ = panel
    assert (await sign_in(client, credentials[0])).status_code == 302
    token = csrf((await client.get("/admin/login")).text)
    for view in VIEWS:
        path = f"/admin/{view}"
        listing = await client.get(path + "/list")
        assert listing.status_code == 200, view
        assert "revoked_sessions" not in listing.text
        assert (await client.get(path + "/export/csv")).status_code == 403
        assert path + "/create" in listing.text
        assert (await client.post(path + "/create", data={"save": "Save"})).status_code == 403
        assert (await client.post(path + "/import", data={"csrf_token": token})).status_code == 403
        assert "X-CSRF-Token" in listing.text
    assert (await client.get("/admin/case/list?status=waiting")).status_code == 200
    assert (await client.get("/admin/case/list?status=invalid")).status_code == 400
    assert (await client.get("/admin/user/list?role=passenger")).status_code == 200
    for view in ["case", "reservation", "user"]:
        response = await client.post(
            f"/admin/{view}/edit/1",
            data={"status": "closed", "role": "operator", "csrf_token": "invalid"},
        )
        assert response.status_code == 403
        response = await client.request(
            "DELETE", f"/admin/{view}/delete?pks=1", data={"csrf_token": "invalid"}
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
        edit = await client.get(path + "/edit/1")
        assert edit.status_code == 200 and "secret-hash" not in edit.text
        assert 'name="id"' not in edit.text
        add = await client.get(path + "/create")
        assert add.status_code == 200 and 'name="id"' in add.text
        changed = await client.post(
            path + "/edit/1",
            data={
                "label": "updated-label",
                "password_hash": "bad",
                "id": "8",
                "csrf_token": csrf(edit.text),
                "save": "Save",
            },
        )
        assert changed.status_code == 302
        async with sessions() as session:
            assert (await session.execute(text("SELECT * FROM team_labels"))).one() == (
                1,
                "updated-label",
                "secret-hash",
            )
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


async def test_vehicle_edits_require_csrf_and_do_not_disclose_the_plate(panel, credentials):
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
        data = {"model": " 207 ", "color": "blue", "plate": "", "save": "Save"}
        assert (await client.post(url, data=data)).status_code == 403
        data["csrf_token"] = csrf(page.text)
        assert (await client.post(url, data=data)).is_redirect
        async with sessions() as session:
            edited = await session.get(Vehicle, car.id)
            assert (edited.model, edited.color, edited.plate) == ("207", "blue", plate)
    finally:
        async with sessions.begin() as session:
            await session.execute(delete(Vehicle).where(Vehicle.id == car.id))


async def test_crud_on_all_project_tables_and_atomic_delete(panel, credentials):
    client, sessions = panel
    await sign_in(client, credentials[0], "teammate")
    token = csrf((await client.get("/admin/vehicle/create")).text)
    headers = {"X-CSRF-Token": token}
    suffix = secrets.token_hex(5)
    timestamp = "2026-01-02 12:00:00"
    created = []

    async def create(view, **values):
        response = await client.post(
            f"/admin/{view}/create",
            data={
                "csrf_token": token,
                "save": "Save and continue editing",
                **values,
            },
        )
        assert response.status_code == 302, view
        url = response.headers["location"]
        assert f"/admin/{view}/edit/" in url
        pk = int(url.rsplit("/", 1)[1])
        created.append((view, pk))
        page = await client.get(url)
        assert page.status_code == 200 and csrf(page.text) == token
        assert 'name="password_hash"' not in page.text and 'name="id"' not in page.text
        return pk

    async def remove(view, ids):
        return await client.delete(f"/admin/{view}/delete?pks={ids}", headers=headers)

    try:
        passenger = await create(
            "user",
            username="p-" + suffix,
            password=secrets.token_urlsafe(),
            display_name="Test passenger",
            role="passenger",
            is_active="y",
        )
        operator = await create(
            "user",
            username="o-" + suffix,
            password=secrets.token_urlsafe(),
            display_name="Test operator",
            role="operator",
            is_active="y",
        )
        vehicle = await create("vehicle", plate="test-" + suffix, model="206", color="blue")
        spare = await create("vehicle", plate="spare-" + suffix, model="207", color="white")
        trip = await create(
            "trip",
            passenger_id=passenger,
            vehicle_id=vehicle,
            origin="start",
            destination="end",
            ended_at=timestamp,
        )
        case = await create(
            "case",
            trip_id=trip,
            tracking_code="c-" + suffix,
            kind="wallet",
            status="in_progress",
            operator_id=operator,
        )
        item = await create("item", version="0")
        await create(
            "driver-report",
            tracking_code="d-" + suffix,
            item_id=item,
            vehicle_id=vehicle,
            recorded_by=operator,
            kind="wallet",
            description="wallet",
            found_location="back seat",
            found_at=timestamp,
            private_mark="private",
        )
        reservation = await create(
            "reservation",
            item_id=item,
            case_id=case,
            reserved_by=operator,
            status="active",
            reserve_reason="matches",
        )
        await create(
            "case-event",
            case_id=case,
            reservation_id=reservation,
            actor_id=operator,
            kind="reserved",
            request_id=str(uuid4()),
            request_hash="test",
        )
        await create(
            "message",
            case_id=case,
            author_id=passenger,
            client_message_id=str(uuid4()),
            seq_no=1,
            sender="passenger",
            body="private message",
            status="complete",
            finished_at=timestamp,
        )
        await create(
            "internal-note",
            case_id=case,
            author_id=operator,
            client_note_id=str(uuid4()),
            body="private note",
        )
        job = await create(
            "ai-request",
            case_id=case,
            request_id=str(uuid4()),
            purpose="summary",
            attempt_no=1,
            source_chat_version=0,
            status="succeeded",
            model_name="mock",
            input_tokens=5,
            output_tokens=2,
            enqueued_at=timestamp,
            started_at=timestamp,
            finished_at=timestamp,
        )
        summary = await create(
            "chat-summary", ai_request_id=job, model_text="hidden summary", status="draft"
        )
        assert summary == job and {view for view, pk in created} == set(VIEWS)
        page = await client.get(f"/admin/chat-summary/edit/{job}")
        assert 'name="ai_request_id"' not in page.text and "hidden summary" not in page.text

        # A foreign-key conflict on the second vehicle must leave the first one intact.
        denied = await remove("vehicle", f"{spare},{vehicle}")
        assert denied.status_code == 409 and "still in use" in denied.text
        assert "DELETE FROM" not in denied.text
        async with sessions() as session:
            assert await session.get(Vehicle, spare) is not None
        for view, pk in reversed(created):
            response = await remove(view, pk)
            assert response.status_code == 200, view
            assert response.headers["HX-Redirect"] == f"{ORIGIN}/admin/{view}/list"
            assert (await client.get(f"/admin/{view}/details/{pk}")).status_code == 404
    finally:
        async with sessions.begin() as session:
            for view, pk in reversed(created):
                table = Base.metadata.tables[VIEWS[view]]
                await session.execute(delete(table).where(next(iter(table.primary_key)) == pk))


async def test_user_password_write_only_and_duplicate_errors_are_safe(panel, credentials):
    client, sessions = panel
    await sign_in(client, credentials[0])
    token = csrf((await client.get("/admin/user/create")).text)
    account = "test-" + secrets.token_hex(5)
    password = secrets.token_urlsafe(16)
    data = {
        "username": account,
        "display_name": "Test",
        "role": "operator",
        "is_active": "y",
        "password": password,
        "csrf_token": token,
        "save": "Save and continue editing",
    }
    response = await client.post("/admin/user/create", data=data)
    assert response.status_code == 302
    url = response.headers["location"]
    pk = int(url.rsplit("/", 1)[1])
    try:
        async with sessions() as session:
            stored = (await session.get(User, pk)).password_hash
            assert PasswordHasher().verify(stored, password)
        duplicate = await client.post("/admin/user/create", data=data)
        assert duplicate.status_code == 400 and "unique value" in duplicate.text
        for page in [duplicate, await client.get(url)]:
            assert all(
                value not in page.text
                for value in (password, stored, "password_hash", "INSERT INTO")
            )
        update = dict(data, display_name="Changed", password="", password_hash="bad", id="9999")
        assert (await client.post(url, data=update)).status_code == 302
        async with sessions() as session:
            user = await session.get(User, pk)
            assert user.password_hash == stored and user.display_name == "Changed"
    finally:
        async with sessions.begin() as session:
            await session.execute(delete(User).where(User.id == pk))
