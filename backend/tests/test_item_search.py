"""Tickets 24, 25, 32 and 33: item search, matches and confirmed merges."""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from secrets import token_urlsafe
from uuid import uuid4

import pytest
from argon2 import PasswordHasher
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import delete, select, text, update

from app.main import create_app
from app.models import (
    Case,
    CaseEvent,
    DriverReport,
    Item,
    Message,
    Reservation,
    Trip,
    User,
    Vehicle,
)
from app.settings import Settings

ITEMS = "/api/v1/items"
START = datetime(2026, 1, 10, 9, tzinfo=UTC)
REPORTS = [
    ("71", 0, "خراش کوچک کنار لولا", 2),
    ("82", 0, "خط باریک روی لولا", 3),
    ("93", 1, "برچسب آبی زیر قاب", 5),
]


@dataclass
class Scenario:
    client: AsyncClient
    operator: dict[str, str] = field(repr=False)
    other_operator: dict[str, str] = field(repr=False)
    passenger: dict[str, str] = field(repr=False)
    operator_id: int
    passenger_id: int
    other_operator_id: int
    second_passenger_id: int
    prefix: str
    first_vehicle: int
    second_vehicle: int
    root_item: int
    merged_item: int
    other_item: int
    codes: dict[str, str]


@pytest.fixture
def app(database_url: str, tmp_path: Path) -> FastAPI:
    settings = Settings(
        _env_file=None, database_url=database_url, preview_only=False, jwt_secret=token_urlsafe(32)
    )
    return create_app(settings, tmp_path)


@pytest.fixture
async def separate_items(app: FastAPI) -> AsyncIterator[Scenario]:
    """Two independent reports in the first car, one in the second car."""
    prefix = uuid4().hex[:8].upper()
    password = token_urlsafe()
    hashed = PasswordHasher().hash(password)
    operator = User(
        username=f"op-{prefix}", display_name="ندا", role="operator", password_hash=hashed
    )
    passenger = User(
        username=f"ps-{prefix}", display_name="سارا", role="passenger", password_hash=hashed
    )
    second_passenger = User(
        username=f"ps2-{prefix}", display_name="مسافر دوم", role="passenger", password_hash=hashed
    )
    other_operator = User(
        username=f"op2-{prefix}", display_name="کارشناس دوم", role="operator", password_hash=hashed
    )
    vehicles = [
        Vehicle(plate=f"ITM-{prefix}-A", model="پژو ۲۰۶", color="سفید"),
        Vehicle(plate=f"ITM-{prefix}-B", model="تیبا", color="نقره‌ای"),
    ]
    codes = {key: f"F{prefix}-{key}" for key, *_ in REPORTS}
    items = [Item(), Item(), Item()]

    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        async with app.state.sessions.begin() as db:
            db.add_all([operator, passenger, second_passenger, other_operator, *vehicles, *items])
            await db.flush()
            for item, (key, vehicle, mark, hour) in zip(items, REPORTS, strict=True):
                db.add(
                    DriverReport(
                        tracking_code=codes[key],
                        item_id=item.id,
                        vehicle_id=vehicles[vehicle].id,
                        recorded_by=operator.id,
                        kind="earbud_case",
                        description="کیس سفید هندزفری",
                        found_location="صندلی عقب",
                        found_at=START + timedelta(hours=hour),
                        private_mark=mark,
                    )
                )

        headers = []
        for user in (operator, passenger, other_operator):
            login = await client.post(
                "/api/v1/auth/login", json={"username": user.username, "password": password}
            )
            assert login.status_code == 200
            headers.append({"Authorization": "Bearer " + login.json()["access_token"]})
        try:
            yield Scenario(
                client=client,
                operator=headers[0],
                passenger=headers[1],
                other_operator=headers[2],
                operator_id=operator.id,
                passenger_id=passenger.id,
                other_operator_id=other_operator.id,
                second_passenger_id=second_passenger.id,
                prefix=prefix,
                first_vehicle=vehicles[0].id,
                second_vehicle=vehicles[1].id,
                root_item=items[0].id,
                merged_item=items[1].id,
                other_item=items[2].id,
                codes=codes,
            )
        finally:
            item_ids = [item.id for item in items]
            passenger_ids = [passenger.id, second_passenger.id]
            trips = select(Trip.id).where(Trip.passenger_id.in_(passenger_ids))
            async with app.state.sessions.begin() as db:
                cases = select(Case.id).where(Case.trip_id.in_(trips))
                await db.execute(delete(Message).where(Message.case_id.in_(cases)))
                await db.execute(delete(CaseEvent).where(CaseEvent.case_id.in_(cases)))
                await db.execute(delete(Reservation).where(Reservation.item_id.in_(item_ids)))
                await db.execute(delete(Case).where(Case.trip_id.in_(trips)))
                await db.execute(delete(Trip).where(Trip.passenger_id.in_(passenger_ids)))
                await db.execute(delete(DriverReport).where(DriverReport.item_id.in_(item_ids)))
                await db.execute(
                    update(Item)
                    .where(Item.id.in_(item_ids))
                    .values(
                        merged_into_id=None,
                        merged_by=None,
                        merged_at=None,
                        merge_reason=None,
                        merge_request_id=None,
                        merge_request_hash=None,
                    )
                )
                await db.execute(delete(Item).where(Item.id.in_(item_ids)))
                await db.execute(delete(Vehicle).where(Vehicle.id.in_([v.id for v in vehicles])))
                user_ids = [operator.id, other_operator.id, *passenger_ids]
                await db.execute(delete(User).where(User.id.in_(user_ids)))


@pytest.fixture
async def scenario(app: FastAPI, separate_items: Scenario) -> Scenario:
    async with app.state.sessions.begin() as db:
        await db.execute(
            update(Item)
            .where(Item.id == separate_items.merged_item)
            .values(
                merged_into_id=separate_items.root_item,
                merged_by=separate_items.operator_id,
                merged_at=START + timedelta(hours=6),
            )
        )
    return separate_items


async def _reserve(
    app: FastAPI,
    scenario: Scenario,
    item_id: int,
    status: str = "active",
    *,
    cancel_reason: str | None = None,
) -> None:
    """Reservations belong to ticket 14. Create one directly for the status filter tests."""
    ended = status in ("cancelled", "delivered")
    reserved_at = datetime.now(UTC) - timedelta(minutes=10)
    ended_at = reserved_at + timedelta(minutes=5) if ended else None
    async with app.state.sessions.begin() as db:
        trip = Trip(
            passenger_id=scenario.passenger_id,
            vehicle_id=scenario.first_vehicle,
            origin="آزادی",
            destination="ونک",
            ended_at=START + timedelta(hours=2),
        )
        db.add(trip)
        await db.flush()
        case = Case(
            tracking_code=f"C{uuid4().hex[:8].upper()}",
            trip_id=trip.id,
            kind="earbud_case",
            status="closed" if status == "delivered" else "in_progress",
            operator_id=scenario.operator_id,
            closed_at=ended_at if status == "delivered" else None,
        )
        db.add(case)
        await db.flush()
        db.add(
            Reservation(
                item_id=item_id,
                case_id=case.id,
                reserved_by=scenario.operator_id,
                status=status,
                reserved_at=reserved_at,
                reserve_reason="تطبیق نشانه با توضیح مسافر",
                ended_by=scenario.operator_id if ended else None,
                ended_at=ended_at,
                cancel_reason=cancel_reason,
            )
        )


@pytest.fixture
async def claims(app: FastAPI, separate_items: Scenario) -> tuple[int, int]:
    data = separate_items
    async with app.state.sessions.begin() as db:
        for suffix, code in data.codes.items():
            await db.execute(
                update(DriverReport)
                .where(DriverReport.tracking_code == code)
                .values(tracking_code=f"F-{suffix}")
            )
            data.codes[suffix] = f"F-{suffix}"
        cases = []
        for passenger in (data.passenger_id, data.second_passenger_id):
            trip = Trip(
                passenger_id=passenger,
                vehicle_id=data.first_vehicle,
                origin="A",
                destination="B",
                ended_at=START,
            )
            db.add(trip)
            await db.flush()
            cases.append(
                Case(
                    trip_id=trip.id,
                    tracking_code=uuid4().hex,
                    kind="earbud_case",
                    status="in_progress",
                    operator_id=data.operator_id,
                )
            )
        db.add_all(cases)
        await db.flush()
        return cases[0].id, cases[1].id


async def reserve(data: Scenario, item: int, case: int) -> Response:
    return await data.client.post(
        f"{ITEMS}/{item}/reservations",
        headers={**data.operator, "Idempotency-Key": str(uuid4())},
        json={"case_id": case, "chat_version": 0, "reason": "تطبیق مشخصات"},
    )


async def merge(data: Scenario, source: int, target: int, key: str = "") -> Response:
    return await data.client.post(
        f"{ITEMS}/{source}/merge",
        headers={**data.operator, "Idempotency-Key": key or str(uuid4())},
        json={"target_item_id": target, "reason": "تأیید راننده"},
    )


async def check_codes(app: FastAPI, data: Scenario, reservation_id: int) -> None:
    results = []
    for code in ("F-71", "F-82", "F-93"):
        response = await data.client.get(
            ITEMS, params={"tracking_code": code}, headers=data.operator
        )
        assert response.status_code == 200
        [item] = response.json()
        results.append(item)
    first, second, third = results
    assert first == second
    assert (first["id"], first["status"]) == (data.root_item, "reserved")
    assert [row["tracking_code"] for row in first["reports"]] == ["F-71", "F-82"]
    assert (third["item_ids"], third["status"]) == ([data.other_item], "available")
    for item_id in (data.root_item, data.merged_item):
        detail = await data.client.get(f"{ITEMS}/{item_id}", headers=data.operator)
        assert detail.json()["active_reservation"]["reservation_id"] == reservation_id
        assert "تأیید راننده" not in detail.text
    async with app.state.sessions.begin() as db:
        rows = await db.execute(
            select(DriverReport.tracking_code, Item.id, Item.merged_into_id)
            .join(Item, Item.id == DriverReport.item_id)
            .where(DriverReport.tracking_code.in_(data.codes.values()))
            .order_by(DriverReport.tracking_code)
        )
        assert rows.all() == [
            ("F-71", data.root_item, None),
            ("F-82", data.merged_item, data.root_item),
            ("F-93", data.other_item, None),
        ]
        merged = await db.get(Item, data.merged_item)
        assert merged.merged_by == data.operator_id and merged.merged_at
        assert merged.merge_reason == "تأیید راننده"
        live = await db.execute(
            select(Reservation.id, Reservation.item_id).where(
                Reservation.item_id.in_([data.root_item, data.merged_item, data.other_item]),
                Reservation.status != "cancelled",
            )
        )
        assert live.all() == [(reservation_id, data.root_item)]


async def test_merge_conflicting_reservations(
    app: FastAPI, separate_items: Scenario, claims: tuple[int, int]
) -> None:
    data = separate_items
    first = await reserve(data, data.root_item, claims[0])
    second = await reserve(data, data.merged_item, claims[1])
    assert first.status_code == second.status_code == 201

    async def snapshot() -> list:
        async with app.state.sessions.begin() as db:
            return [
                (
                    await db.execute(select(model.__table__).where(condition).order_by(model.id))
                ).all()
                for model, condition in (
                    (Item, Item.id.in_([data.root_item, data.merged_item, data.other_item])),
                    (DriverReport, DriverReport.tracking_code.in_(data.codes.values())),
                    (Reservation, Reservation.case_id.in_(claims)),
                    (Case, Case.id.in_(claims)),
                    (CaseEvent, CaseEvent.case_id.in_(claims)),
                    (Message, Message.case_id.in_(claims)),
                )
            ]

    before = await snapshot()
    key = str(uuid4())
    response = await merge(data, data.root_item, data.merged_item, key)
    assert response.status_code == 409
    assert response.json() == {"detail": "Both items have active reservations"}
    assert await snapshot() == before
    cancelled = second.json()["reservation_id"]
    url = f"/api/v1/reservations/{cancelled}/cancel"
    for headers, status in ((data.other_operator, 403), (data.operator, 200)):
        result = await data.client.post(
            url, headers={**headers, "Idempotency-Key": str(uuid4())}, json={"reason": "رفع تعارض"}
        )
        assert result.status_code == status
    success = await merge(data, data.root_item, data.merged_item, key)
    assert success.status_code == 200
    assert success.json() == {"root_item_id": data.root_item, "merged_item_id": data.merged_item}
    after = await snapshot()
    assert (await merge(data, data.root_item, data.merged_item, key)).json() == success.json()
    assert (await merge(data, data.merged_item, data.root_item, key)).status_code == 409
    assert await snapshot() == after
    async with app.state.sessions.begin() as db:
        row = await db.get(Reservation, cancelled)
        assert (row.item_id, row.status, row.cancel_reason) == (
            data.merged_item,
            "cancelled",
            "رفع تعارض",
        )
    await check_codes(app, data, first.json()["reservation_id"])


async def test_merge_rejects_reservation_from_old_page(
    app: FastAPI, separate_items: Scenario, claims: tuple[int, int]
) -> None:
    data = separate_items
    first = await reserve(data, data.root_item, claims[0])
    assert first.status_code == 201
    page = await data.client.get(f"{ITEMS}/{data.merged_item}", headers=data.operator)
    assert page.json()["status"] == "available"
    assert (await merge(data, data.merged_item, data.root_item)).status_code == 200
    stale = await reserve(data, page.json()["id"], claims[1])
    assert stale.status_code == 409 and stale.json()["detail"] == "Item has been merged"
    await check_codes(app, data, first.json()["reservation_id"])


async def test_merge_racing_reservation_keeps_only_one_claim(
    app: FastAPI, separate_items: Scenario, claims: tuple[int, int]
) -> None:
    data = separate_items
    first = await reserve(data, data.root_item, claims[0])
    assert first.status_code == 201
    async with asyncio.timeout(10), asyncio.TaskGroup() as group:
        async with app.state.sessions.begin() as gate:
            await gate.execute(select(Item.id).where(Item.id == data.merged_item).with_for_update())
            merging = group.create_task(merge(data, data.merged_item, data.root_item))
            blocked = text(
                "SELECT EXISTS (SELECT FROM pg_locks "
                "WHERE NOT granted AND pg_backend_pid() = ANY(pg_blocking_pids(pid)))"
            )
            while not await gate.scalar(blocked):
                if merging.done():
                    pytest.fail("Merge did not wait for the locked item")
            reserving = group.create_task(reserve(data, data.merged_item, claims[1]))
            while not await gate.scalar(
                text(
                    "SELECT EXISTS (SELECT FROM pg_locks waiter JOIN pg_locks blocker "
                    "ON blocker.pid = ANY(pg_blocking_pids(waiter.pid)) "
                    "WHERE NOT waiter.granted AND NOT blocker.granted "
                    "AND pg_backend_pid() = ANY(pg_blocking_pids(blocker.pid)))"
                )
            ):
                if reserving.done():
                    pytest.fail("Reservation did not wait behind the merge")
    assert merging.result().status_code == 200
    assert reserving.result().status_code == 409
    await check_codes(app, data, first.json()["reservation_id"])


@pytest.mark.parametrize("conflict", [False, True])
async def test_merge_protects_delivered_item(
    app: FastAPI, separate_items: Scenario, conflict: bool
) -> None:
    data = separate_items
    await _reserve(app, data, data.root_item, "delivered")
    if conflict:
        await _reserve(app, data, data.merged_item)
    response = await merge(data, data.root_item, data.merged_item)
    if conflict:
        assert response.status_code == 409 and response.json()["detail"] == "Conflicting delivery"
    else:
        assert response.status_code == 200
        assert response.json()["root_item_id"] == data.root_item
        detail = await data.client.get(f"{ITEMS}/{data.merged_item}", headers=data.operator)
        assert detail.json()["status"] == "delivered"


async def test_merge_requires_operator_and_distinct_roots(separate_items: Scenario) -> None:
    data = separate_items
    url = f"{ITEMS}/{data.merged_item}/merge"
    for headers, status in (({}, 401), (data.passenger, 403), (data.operator, 422)):
        response = await data.client.post(
            url,
            headers={**headers, "Idempotency-Key": str(uuid4())},
            json={"target_item_id": data.root_item, "reason": " " if status == 422 else "private"},
        )
        assert response.status_code == status
    assert (await merge(data, data.root_item, data.root_item)).status_code == 409
    assert (await merge(data, data.root_item, data.other_item)).status_code == 409
    assert (await merge(data, data.root_item, 2**62)).status_code == 404
    responses = await asyncio.gather(
        merge(data, data.merged_item, data.root_item), merge(data, data.root_item, data.merged_item)
    )
    assert sorted(response.status_code for response in responses) == [200, 409]
    assert (await merge(data, data.root_item, data.merged_item)).status_code == 409


async def test_anonymous_and_passenger_cannot_search_or_read_items(scenario: Scenario) -> None:
    client = scenario.client
    detail = f"{ITEMS}/{scenario.root_item}"
    assert (await client.get(ITEMS)).status_code == 401
    assert (await client.get(detail)).status_code == 401

    for url in (ITEMS, detail, f"{ITEMS}?tracking_code={scenario.codes['71']}"):
        response = await client.get(url, headers=scenario.passenger)
        assert response.status_code == 403
        assert response.json() == {"detail": "Forbidden"}
        assert "لولا" not in response.text
        assert scenario.codes["71"] not in response.text


async def test_matches_require_operator(scenario: Scenario) -> None:
    url = f"{ITEMS}/{scenario.root_item}/matches"
    response = await scenario.client.get(url, headers=scenario.passenger)
    assert response.status_code == 403
    assert response.json() == {"detail": "Forbidden"}
    assert (await scenario.client.get(url)).status_code == 401


async def test_matches_compare_trips_with_each_report_once_per_case(
    app: FastAPI, scenario: Scenario
) -> None:
    async with app.state.sessions.begin() as db:
        for name, hour, kind in [
            ("first", 1, "earbud_case"),
            ("second", 3, "earbud_case"),
            ("later", 4, "earbud_case"),
            ("wallet", 1, "wallet"),
        ]:
            trip = Trip(
                passenger_id=(
                    scenario.second_passenger_id if name == "second" else scenario.passenger_id
                ),
                vehicle_id=scenario.first_vehicle,
                origin="آزادی",
                destination="ونک",
                ended_at=START + timedelta(hours=hour),
            )
            db.add(trip)
            await db.flush()
            case = Case(
                trip_id=trip.id,
                tracking_code=f"{scenario.prefix}-{name}",
                kind=kind,
                status="ai_active",
            )
            db.add(case)
            await db.flush()
            db.add(
                Message(
                    case_id=case.id,
                    author_id=trip.passenger_id,
                    client_message_id=uuid4(),
                    seq_no=1,
                    sender="passenger",
                    body=f"گزارش مسافر {name}",
                    status="complete",
                    finished_at=START + timedelta(hours=hour),
                )
            )

    async def matches(item_id: int) -> list[dict]:
        response = await scenario.client.get(
            f"{ITEMS}/{item_id}/matches", headers=scenario.operator
        )
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert "private_mark" not in response.text
        assert "لولا" not in response.text
        return response.json()

    results = await matches(scenario.root_item)
    assert await matches(scenario.merged_item) == results
    assert await matches(scenario.other_item) == []
    second, first = results
    assert second["tracking_code"] == f"{scenario.prefix}-second"
    assert second["report_codes"] == [scenario.codes["82"]]
    assert first["report_codes"] == [scenario.codes["71"], scenario.codes["82"]]
    assert first["passenger_text"] == "گزارش مسافر first"
    assert first["vehicle"]["id"] == scenario.first_vehicle
    assert datetime.fromisoformat(first["trip_ended_at"]) == START + timedelta(hours=1)
    assert "خودرو" in first["reason"] and "سفر" in first["reason"]

    async with app.state.sessions.begin() as db:
        await db.execute(
            update(DriverReport)
            .where(DriverReport.tracking_code == scenario.codes["82"])
            .values(kind="phone")
        )
    [remaining] = await matches(scenario.merged_item)
    assert remaining["report_codes"] == [scenario.codes["71"]]

    async with app.state.sessions.begin() as db:
        await db.execute(
            update(Case)
            .where(Case.id == remaining["case_id"])
            .values(status="in_progress", operator_id=scenario.operator_id)
        )
    assert await matches(scenario.root_item) == [remaining]
    async with app.state.sessions.begin() as db:
        await db.execute(
            update(Case)
            .where(Case.id == remaining["case_id"])
            .values(operator_id=scenario.other_operator_id)
        )
    assert await matches(scenario.root_item) == [remaining]
    async with app.state.sessions.begin() as db:
        await db.execute(
            update(Case)
            .where(Case.id == remaining["case_id"])
            .values(status="closed", closed_at=datetime.now(UTC))
        )
    assert await matches(scenario.root_item) == []


async def test_both_operators_can_compare_claims_after_acceptance(
    app: FastAPI, scenario: Scenario
) -> None:
    claims: dict[int, str] = {}
    async with app.state.sessions.begin() as db:
        for hour, passenger_id in enumerate(
            (scenario.passenger_id, scenario.second_passenger_id), start=1
        ):
            trip = Trip(
                passenger_id=passenger_id,
                vehicle_id=scenario.first_vehicle,
                origin="آزادی",
                destination="ونک",
                ended_at=START + timedelta(hours=hour),
            )
            db.add(trip)
            await db.flush()
            case = Case(
                trip_id=trip.id,
                tracking_code=f"{scenario.prefix}-{hour}",
                kind="earbud_case",
                status="waiting",
                chat_version=1,
            )
            db.add(case)
            await db.flush()
            claims[case.id] = f"گزارش مسافر {hour}"
            db.add(
                Message(
                    case_id=case.id,
                    author_id=passenger_id,
                    client_message_id=uuid4(),
                    seq_no=1,
                    sender="passenger",
                    body=claims[case.id],
                    status="complete",
                    finished_at=trip.ended_at,
                )
            )

    first, second = claims
    assignments = [(scenario.operator, first), (scenario.other_operator, second)]
    for headers, case_id in assignments:
        accepted = await scenario.client.post(
            f"/api/v1/cases/{case_id}/accept",
            headers={**headers, "Idempotency-Key": str(uuid4())},
        )
        assert accepted.status_code == 200
        follow_up = await scenario.client.post(
            f"/api/v1/cases/{case_id}/messages",
            headers=headers,
            json={"client_message_id": str(uuid4()), "body": "پاسخ بعدی کارشناس"},
        )
        assert follow_up.status_code == 200

    for headers, own_id in assignments:
        response = await scenario.client.get(
            f"{ITEMS}/{scenario.root_item}/matches", headers=headers
        )
        assert response.status_code == 200
        matches = response.json()
        assert len(matches) == 2
        assert {row["case_id"]: row["passenger_text"] for row in matches} == claims
        assert "پاسخ بعدی کارشناس" not in response.text
        other_id = second if own_id == first else first
        messages = f"/api/v1/cases/{other_id}/messages"
        assert (await scenario.client.get(messages, headers=headers)).status_code == 404
        reply = await scenario.client.post(
            messages, headers=headers, json={"client_message_id": str(uuid4()), "body": "پاسخ"}
        )
        assert reply.status_code == 404


async def test_matches_unknown_item_returns_404(scenario: Scenario) -> None:
    response = await scenario.client.get(f"{ITEMS}/{2**63 - 1}/matches", headers=scenario.operator)
    assert response.status_code == 404


async def test_merged_codes_return_one_root_with_both_reports(scenario: Scenario) -> None:
    client, codes = scenario.client, scenario.codes
    bodies = []
    for key in ("71", "82"):
        response = await client.get(
            ITEMS, params={"tracking_code": codes[key].lower()}, headers=scenario.operator
        )
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        bodies.append(response.json())

    assert bodies[0] == bodies[1]
    [item] = bodies[0]
    assert item["id"] == scenario.root_item
    assert item["status"] == "available"
    assert item["item_ids"] == sorted([scenario.root_item, scenario.merged_item])
    assert [report["tracking_code"] for report in item["reports"]] == [codes["71"], codes["82"]]
    assert [report["item_id"] for report in item["reports"]] == [
        scenario.root_item,
        scenario.merged_item,
    ]
    assert item["reports"][0]["vehicle"]["id"] == scenario.first_vehicle
    # The search list never carries the driver's private mark.
    assert all("private_mark" not in report for report in item["reports"])
    assert "لولا" not in str(bodies)


async def test_second_vehicle_code_stays_independent(scenario: Scenario) -> None:
    response = await scenario.client.get(
        ITEMS, params={"tracking_code": scenario.codes["93"]}, headers=scenario.operator
    )
    assert response.status_code == 200
    [item] = response.json()
    assert item["id"] == scenario.other_item
    assert item["item_ids"] == [scenario.other_item]
    assert [report["tracking_code"] for report in item["reports"]] == [scenario.codes["93"]]
    assert item["reports"][0]["vehicle"]["id"] == scenario.second_vehicle


async def test_report_edit_refreshes_search_and_matches_without_changing_reservation(
    app: FastAPI, scenario: Scenario
) -> None:
    await _reserve(app, scenario, scenario.root_item)
    async with app.state.sessions.begin() as db:
        report_id = await db.scalar(
            select(DriverReport.id).where(DriverReport.tracking_code == scenario.codes["71"])
        )
    trip = Trip(
        passenger_id=scenario.passenger_id,
        vehicle_id=scenario.second_vehicle,
        origin="آزادی",
        destination="ونک",
        ended_at=START + timedelta(hours=4),
    )
    async with app.state.sessions.begin() as db:
        db.add(trip)
        await db.flush()
        case = Case(
            tracking_code=f"{scenario.prefix}-updated-match",
            trip_id=trip.id,
            kind="phone",
            status="waiting",
        )
        db.add(case)
        await db.flush()
        db.add(
            Message(
                case_id=case.id,
                author_id=scenario.passenger_id,
                client_message_id=uuid4(),
                seq_no=1,
                sender="passenger",
                body="گوشی مشکی با قاب ترک‌خورده",
                status="complete",
                finished_at=trip.ended_at,
            )
        )

    response = await scenario.client.patch(
        f"/api/v1/driver-reports/{report_id}",
        headers=scenario.operator,
        json={
            "vehicle_id": scenario.second_vehicle,
            "kind": "phone",
            "description": "گوشی مشکی با قاب ترک‌خورده",
            "found_location": "صندوق عقب",
            "found_at": (START + timedelta(hours=5)).isoformat(),
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["tracking_code"] == scenario.codes["71"]
    assert "private_mark" not in response.json()

    searched = await scenario.client.get(
        ITEMS,
        params={"tracking_code": scenario.codes["71"]},
        headers=scenario.operator,
    )
    assert searched.status_code == 200
    report = next(
        row for row in searched.json()[0]["reports"] if row["tracking_code"] == scenario.codes["71"]
    )
    assert report["kind"] == "phone"
    assert report["vehicle"]["id"] == scenario.second_vehicle
    assert "private_mark" not in report
    assert "خراش کوچک کنار لولا" not in searched.text

    matches = await scenario.client.get(
        f"{ITEMS}/{scenario.root_item}/matches", headers=scenario.operator
    )
    assert matches.status_code == 200
    assert [row["tracking_code"] for row in matches.json()] == [f"{scenario.prefix}-updated-match"]
    assert "private_mark" not in matches.text
    assert "خراش کوچک کنار لولا" not in matches.text

    reserved = await scenario.client.get(
        ITEMS,
        params={"tracking_code": scenario.codes["82"], "status": "reserved"},
        headers=scenario.operator,
    )
    assert reserved.status_code == 200
    assert [item["id"] for item in reserved.json()] == [scenario.root_item]


async def test_filters_by_vehicle_kind_and_reservation_status(
    app: FastAPI, scenario: Scenario
) -> None:
    client, headers = scenario.client, scenario.operator

    async def ids(**params: object) -> list[int]:
        response = await client.get(ITEMS, params=params, headers=headers)
        assert response.status_code == 200, response.text
        return [item["id"] for item in response.json()]

    assert await ids(vehicle_id=scenario.first_vehicle) == [scenario.root_item]
    assert await ids(vehicle_id=scenario.second_vehicle) == [scenario.other_item]
    assert await ids(vehicle_id=scenario.first_vehicle, kind="earbud_case") == [scenario.root_item]
    assert await ids(vehicle_id=scenario.first_vehicle, kind="wallet") == []
    # Newest report first: F-93 was found after F-71/F-82.
    assert await ids(tracking_code=scenario.prefix) == [scenario.other_item, scenario.root_item]

    await _reserve(app, scenario, scenario.root_item)
    assert await ids(tracking_code=scenario.prefix, status="reserved") == [scenario.root_item]
    assert await ids(tracking_code=scenario.prefix, status="available") == [scenario.other_item]
    assert await ids(tracking_code=scenario.prefix, status="delivered") == []

    # Both merged codes report the root's reservation status.
    response = await client.get(
        ITEMS, params={"tracking_code": scenario.codes["82"]}, headers=headers
    )
    assert [item["status"] for item in response.json()] == ["reserved"]


async def test_no_match_returns_empty_list_and_wildcards_are_literal(scenario: Scenario) -> None:
    for params in (
        {"tracking_code": f"NONE-{scenario.prefix}"},
        {"tracking_code": "%"},
        {"tracking_code": "_"},
        {"vehicle_id": 2**62},
    ):
        response = await scenario.client.get(ITEMS, params=params, headers=scenario.operator)
        assert response.status_code == 200
        assert response.json() == []


@pytest.mark.parametrize(
    "query",
    [
        "status=lost",
        "kind=laptop",
        "vehicle_id=0",
        "vehicle_id=abc",
        "tracking_code=",
        "tracking_code=%20%20",
        "unknown=1",
    ],
)
async def test_invalid_filters_return_422(scenario: Scenario, query: str) -> None:
    response = await scenario.client.get(f"{ITEMS}?{query}", headers=scenario.operator)
    assert response.status_code == 422


async def test_detail_resolves_merged_id_to_root_with_private_marks(scenario: Scenario) -> None:
    for item_id in (scenario.root_item, scenario.merged_item):
        response = await scenario.client.get(f"{ITEMS}/{item_id}", headers=scenario.operator)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        item = response.json()
        assert item["id"] == scenario.root_item
        assert item["status"] == "available"
        assert item["item_ids"] == sorted([scenario.root_item, scenario.merged_item])
        assert [report["private_mark"] for report in item["reports"]] == [
            "خراش کوچک کنار لولا",
            "خط باریک روی لولا",
        ]


async def test_detail_of_unknown_item_returns_404(scenario: Scenario) -> None:
    response = await scenario.client.get(f"{ITEMS}/{2**62}", headers=scenario.operator)
    assert response.status_code == 404
    assert response.json() == {"detail": "Item not found"}


async def test_cancelled_reservation_stays_available_and_delivered_matches(
    app: FastAPI, scenario: Scenario
) -> None:
    client, headers = scenario.client, scenario.operator
    await _reserve(
        app,
        scenario,
        scenario.root_item,
        status="cancelled",
        cancel_reason="مورد تطبیق نداشت",
    )
    available = await client.get(
        ITEMS,
        params={"tracking_code": scenario.codes["71"], "status": "available"},
        headers=headers,
    )
    assert available.status_code == 200
    assert [item["id"] for item in available.json()] == [scenario.root_item]

    await _reserve(app, scenario, scenario.other_item, status="delivered")
    delivered = await client.get(
        ITEMS,
        params={"tracking_code": scenario.prefix, "status": "delivered"},
        headers=headers,
    )
    assert delivered.status_code == 200
    assert [item["id"] for item in delivered.json()] == [scenario.other_item]


async def test_multi_level_merge_chain_resolves_to_root(app: FastAPI, scenario: Scenario) -> None:
    chain_code = f"F{scenario.prefix}-99"
    chain_item = Item(
        merged_into_id=scenario.merged_item,
        merged_by=scenario.operator_id,
        merged_at=START + timedelta(hours=7),
    )
    async with app.state.sessions.begin() as db:
        db.add(chain_item)
        await db.flush()
        db.add(
            DriverReport(
                tracking_code=chain_code,
                item_id=chain_item.id,
                vehicle_id=scenario.first_vehicle,
                recorded_by=scenario.operator_id,
                kind="earbud_case",
                description="گزارش سوم",
                found_location="صندوق عقب",
                found_at=START + timedelta(hours=4),
                private_mark="فرورفتگی کوچک",
            )
        )
    try:
        response = await scenario.client.get(
            ITEMS, params={"tracking_code": chain_code}, headers=scenario.operator
        )
        assert response.status_code == 200
        [item] = response.json()
        assert item["id"] == scenario.root_item
        assert item["item_ids"] == sorted([scenario.root_item, scenario.merged_item, chain_item.id])
        assert [report["tracking_code"] for report in item["reports"]] == [
            scenario.codes["71"],
            scenario.codes["82"],
            chain_code,
        ]
        detail = await scenario.client.get(f"{ITEMS}/{chain_item.id}", headers=scenario.operator)
        assert detail.status_code == 200
        assert detail.json()["id"] == scenario.root_item
    finally:
        async with app.state.sessions.begin() as db:
            await db.execute(delete(DriverReport).where(DriverReport.item_id == chain_item.id))
            await db.execute(delete(Item).where(Item.id == chain_item.id))
