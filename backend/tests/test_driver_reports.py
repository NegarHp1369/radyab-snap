from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from secrets import token_urlsafe
from uuid import uuid4

import pytest
from argon2 import PasswordHasher
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.main import create_app
from app.models import DriverReport, Item, User, Vehicle
from app.settings import Settings

VEHICLES = "/api/v1/vehicles"
DRIVER_REPORTS = "/api/v1/driver-reports"


@pytest.fixture
def app(database_url: str, tmp_path: Path) -> FastAPI:
    settings = Settings(
        _env_file=None, database_url=database_url, preview_only=False, jwt_secret=token_urlsafe(32)
    )
    return create_app(settings, tmp_path)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        yield client


async def _create_user_and_token(app: FastAPI, client: AsyncClient, role: str) -> tuple[User, str]:
    password = token_urlsafe()
    user = User(
        username=uuid4().hex,
        display_name="آزمایشی",
        role=role,
        password_hash=PasswordHasher().hash(password),
    )
    async with app.state.sessions.begin() as db:
        db.add(user)
    response = await client.post(
        "/api/v1/auth/login", json={"username": user.username, "password": password}
    )
    assert response.status_code == 200
    return user, response.json()["access_token"]


@pytest.fixture
async def operator(app: FastAPI, client: AsyncClient) -> AsyncIterator[tuple[User, str]]:
    user, token = await _create_user_and_token(app, client, "operator")
    try:
        yield user, token
    finally:
        async with app.state.sessions.begin() as db:
            report_items = select(DriverReport.item_id).where(DriverReport.recorded_by == user.id)
            item_ids = list(await db.scalars(report_items))
            await db.execute(delete(DriverReport).where(DriverReport.recorded_by == user.id))
            if item_ids:
                await db.execute(delete(Item).where(Item.id.in_(item_ids)))
            await db.execute(delete(User).where(User.id == user.id))


@pytest.fixture
async def passenger(app: FastAPI, client: AsyncClient) -> AsyncIterator[tuple[User, str]]:
    user, token = await _create_user_and_token(app, client, "passenger")
    try:
        yield user, token
    finally:
        async with app.state.sessions.begin() as db:
            await db.execute(delete(User).where(User.id == user.id))


@pytest.fixture
async def two_vehicles(app: FastAPI) -> AsyncIterator[tuple[Vehicle, Vehicle]]:
    prefix = uuid4().hex[:6].upper()
    first = Vehicle(plate=f"TST-{prefix}-A", model="پژو ۲۰۶", color="سفید")
    second = Vehicle(plate=f"TST-{prefix}-B", model="تیبا", color="نقره‌ای")
    async with app.state.sessions.begin() as db:
        db.add_all([second, first])
    try:
        yield first, second
    finally:
        async with app.state.sessions.begin() as db:
            vehicle_ids = [first.id, second.id]
            item_ids = list(
                await db.scalars(
                    select(DriverReport.item_id).where(DriverReport.vehicle_id.in_(vehicle_ids))
                )
            )
            await db.execute(delete(DriverReport).where(DriverReport.vehicle_id.in_(vehicle_ids)))
            if item_ids:
                await db.execute(delete(Item).where(Item.id.in_(item_ids)))
            await db.execute(delete(Vehicle).where(Vehicle.id.in_(vehicle_ids)))


async def test_anonymous_and_passenger_cannot_access_vehicles_or_create_reports(
    client: AsyncClient,
    passenger: tuple[User, str],
    two_vehicles: tuple[Vehicle, Vehicle],
) -> None:
    _, passenger_token = passenger
    first, _ = two_vehicles
    payload = {
        "vehicle_id": first.id,
        "kind": "earbud_case",
        "description": "کیس سفید هندزفری",
        "found_location": "صندلی عقب",
        "found_at": "2026-01-10T11:10:00Z",
        "private_mark": "خراش ریز کنار لولا",
    }

    assert (await client.get(VEHICLES)).status_code == 401
    assert (await client.post(DRIVER_REPORTS, json=payload)).status_code == 401

    headers = {"Authorization": f"Bearer {passenger_token}"}
    assert (await client.get(VEHICLES, headers=headers)).status_code == 403
    assert (await client.post(DRIVER_REPORTS, json=payload, headers=headers)).status_code == 403


async def test_passenger_cannot_update_driver_report(
    client: AsyncClient,
    operator: tuple[User, str],
    passenger: tuple[User, str],
    two_vehicles: tuple[Vehicle, Vehicle],
) -> None:
    _, operator_token = operator
    _, passenger_token = passenger
    first, _ = two_vehicles
    created = await client.post(
        DRIVER_REPORTS,
        headers={"Authorization": f"Bearer {operator_token}"},
        json={
            "vehicle_id": first.id,
            "kind": "earbud_case",
            "description": "شرح اولیه",
            "found_location": "صندلی عقب",
            "found_at": "2026-01-10T11:10:00Z",
            "private_mark": "نشانهٔ محرمانه",
        },
    )
    assert created.status_code == 201

    response = await client.patch(
        f"{DRIVER_REPORTS}/{created.json()['id']}",
        headers={"Authorization": f"Bearer {passenger_token}"},
        json={
            "vehicle_id": first.id,
            "kind": "wallet",
            "description": "تغییر غیرمجاز",
            "found_location": "صندوق عقب",
            "found_at": "2026-01-10T12:10:00Z",
        },
    )
    assert response.status_code == 403
    assert response.json() == {"detail": "Forbidden"}
    assert "نشانهٔ محرمانه" not in response.text


async def test_operator_updates_report_without_changing_identity_or_exposing_private_mark(
    app: FastAPI,
    client: AsyncClient,
    operator: tuple[User, str],
    two_vehicles: tuple[Vehicle, Vehicle],
) -> None:
    user, token = operator
    first, second = two_vehicles
    headers = {"Authorization": f"Bearer {token}"}
    created = await client.post(
        DRIVER_REPORTS,
        headers=headers,
        json={
            "vehicle_id": first.id,
            "kind": "earbud_case",
            "description": "شرح اولیه",
            "found_location": "صندلی عقب",
            "found_at": "2026-01-10T11:10:00Z",
            "private_mark": "نشانهٔ محرمانه",
        },
    )
    assert created.status_code == 201
    original = created.json()
    response = await client.patch(
        f"{DRIVER_REPORTS}/{original['id']}",
        headers=headers,
        json={
            "vehicle_id": second.id,
            "kind": "wallet",
            "description": "کیف پول قهوه‌ای",
            "found_location": "صندوق عقب",
            "found_at": "2026-01-10T12:10:00Z",
        },
    )

    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    updated = response.json()
    assert updated["tracking_code"] == original["tracking_code"]
    assert updated["item_id"] == original["item_id"]
    assert updated["id"] == original["id"]
    assert updated["created_at"] == original["created_at"]
    assert updated["vehicle_id"] == second.id
    assert updated["kind"] == "wallet"
    assert updated["description"] == "کیف پول قهوه‌ای"
    assert updated["found_location"] == "صندوق عقب"
    assert "private_mark" not in updated
    assert "نشانهٔ محرمانه" not in response.text
    assert datetime.fromisoformat(updated["updated_at"]) >= datetime.fromisoformat(
        original["updated_at"]
    )

    async with app.state.sessions.begin() as db:
        report = await db.get(DriverReport, original["id"])
        assert report is not None
        assert report.private_mark == "نشانهٔ محرمانه"
        assert report.recorded_by == user.id


async def test_operator_lists_vehicles_ordered_by_plate(
    client: AsyncClient,
    operator: tuple[User, str],
    two_vehicles: tuple[Vehicle, Vehicle],
) -> None:
    _, token = operator
    first, second = two_vehicles
    response = await client.get(VEHICLES, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    rows = response.json()
    found = [row for row in rows if row["id"] in {first.id, second.id}]
    assert found == [
        {"id": first.id, "plate": first.plate, "model": first.model, "color": first.color},
        {"id": second.id, "plate": second.plate, "model": second.model, "color": second.color},
    ]


async def test_operator_creates_three_independent_reports_including_similar_ones(
    app: FastAPI,
    client: AsyncClient,
    operator: tuple[User, str],
    two_vehicles: tuple[Vehicle, Vehicle],
) -> None:
    user, token = operator
    first, second = two_vehicles
    headers = {"Authorization": f"Bearer {token}"}
    similar_payload = {
        "vehicle_id": first.id,
        "kind": "earbud_case",
        "description": "کیس سفید هندزفری",
        "found_location": "صندلی عقب",
        "found_at": "2026-01-10T11:10:00Z",
        "private_mark": "  خراش کوچک کنار لولا  ",
    }
    third_payload = {
        "vehicle_id": second.id,
        "kind": "wallet",
        "description": "کیف پول چرم قهوه‌ای",
        "found_location": "زیر صندلی جلو",
        "found_at": "2026-01-10T14:20:00+03:30",
        "private_mark": "برچسب آبی داخل جیب",
    }

    r1 = await client.post(DRIVER_REPORTS, json=similar_payload, headers=headers)
    r2 = await client.post(DRIVER_REPORTS, json=similar_payload, headers=headers)
    r3 = await client.post(DRIVER_REPORTS, json=third_payload, headers=headers)

    assert [r1.status_code, r2.status_code, r3.status_code] == [201, 201, 201]
    assert r1.headers["cache-control"] == "no-store"

    b1, b2, b3 = r1.json(), r2.json(), r3.json()
    assert len({b1["id"], b2["id"], b3["id"]}) == 3
    assert len({b1["item_id"], b2["item_id"], b3["item_id"]}) == 3
    assert len({b1["tracking_code"], b2["tracking_code"], b3["tracking_code"]}) == 3
    assert all(
        code.startswith("F-")
        for code in [b1["tracking_code"], b2["tracking_code"], b3["tracking_code"]]
    )
    assert b1["recorded_by"] == user.id
    assert b1["private_mark"] == "خراش کوچک کنار لولا"
    assert b1["vehicle"] == {
        "id": first.id,
        "plate": first.plate,
        "model": first.model,
        "color": first.color,
    }
    assert b3["vehicle"]["id"] == second.id
    assert datetime.fromisoformat(b3["found_at"]).tzinfo is not None

    async with app.state.sessions.begin() as db:
        items = list(
            await db.scalars(
                select(Item).where(Item.id.in_([b1["item_id"], b2["item_id"], b3["item_id"]]))
            )
        )
        assert len(items) == 3
        assert all(item.merged_into_id is None for item in items)


@pytest.mark.parametrize(
    "override",
    [
        {"private_mark": "   "},
        {"private_mark": ""},
        {"description": "   "},
        {"found_location": "   "},
        {"found_at": "2026-01-10T11:10:00"},
        {"kind": "laptop"},
        {"extra_field": "unexpected"},
    ],
)
async def test_invalid_report_returns_fixed_422_without_echoing_private_mark(
    client: AsyncClient,
    operator: tuple[User, str],
    two_vehicles: tuple[Vehicle, Vehicle],
    override: dict[str, object],
) -> None:
    _, token = operator
    first, _ = two_vehicles
    secret_mark = "SECRET-MARK-NEVER-ECHO"
    payload: dict[str, object] = {
        "vehicle_id": first.id,
        "kind": "earbud_case",
        "description": "کیس سفید",
        "found_location": "صندلی عقب",
        "found_at": datetime(2026, 1, 10, 11, 10, tzinfo=UTC).isoformat(),
        "private_mark": secret_mark,
    }
    payload.update(override)

    response = await client.post(
        DRIVER_REPORTS, json=payload, headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid driver report input"}
    assert secret_mark not in response.text


async def test_missing_vehicle_returns_404_and_creates_no_orphan_item(
    app: FastAPI,
    client: AsyncClient,
    operator: tuple[User, str],
) -> None:
    _, token = operator
    async with app.state.sessions.begin() as db:
        before_items = set(await db.scalars(select(Item.id)))
    response = await client.post(
        DRIVER_REPORTS,
        json={
            "vehicle_id": 999999999,
            "kind": "keys",
            "description": "دسته‌کلید",
            "found_location": "کف خودرو",
            "found_at": "2026-01-10T11:10:00Z",
            "private_mark": "آویز سبز",
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 404
    assert response.json() == {"detail": "Vehicle not found"}
    async with app.state.sessions.begin() as db:
        after_items = set(await db.scalars(select(Item.id)))
    assert after_items == before_items
