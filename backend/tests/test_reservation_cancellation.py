"""Tickets 27 and 28: retrying a lost cancellation must target the original reservation."""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from secrets import token_urlsafe
from uuid import UUID, uuid4

import pytest
from argon2 import PasswordHasher
from httpx import ASGITransport, AsyncClient, ReadError, Response
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, async_sessionmaker

from app.main import create_app
from app.models import Case, CaseEvent, Item, Message, Reservation, Trip, User, Vehicle
from app.settings import Settings


async def lose_response(response: Response) -> None:
    # HTTPX runs this hook after the ASGI app has finished, before the client gets the reply.
    assert response.status_code == 200
    raise ReadError("Lost cancellation response", request=response.request)


@dataclass
class Scenario:
    sessions: async_sessionmaker[AsyncSession]
    client: AsyncClient
    operator: User
    other: User
    other_token: str = field(repr=False)
    item: Item
    first: Case
    second: Case
    original: Reservation

    async def cancel(
        self, key: UUID, reason: str = "private reason", *, target: int | None = None
    ) -> Response:
        return await self.client.post(
            f"reservations/{target if target is not None else self.original.id}/cancel",
            headers={"Idempotency-Key": str(key)},
            json={"reason": reason},
        )

    async def reserve_for_second_case(self) -> int:
        created = await self.client.post(
            f"items/{self.item.id}/reservations",
            headers={"Idempotency-Key": str(uuid4())},
            json={"case_id": self.second.id, "reason": "new claim", "chat_version": 0},
        )
        assert created.status_code == 201
        return created.json()["reservation_id"]


@pytest.fixture
async def scenario(database_url: str) -> AsyncIterator[Scenario]:
    app = create_app(Settings(_env_file=None, database_url=database_url, llm_mode="mock"))
    password = token_urlsafe()
    hashed = PasswordHasher().hash(password)

    def account(role: str) -> User:
        return User(username=uuid4().hex, display_name=role, role=role, password_hash=hashed)

    operator, other = account("operator"), account("operator")
    passengers = [account("passenger"), account("passenger")]
    vehicle = Vehicle(plate=uuid4().hex, model="test", color="blue")
    item = Item()
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test/api/v1/") as client,
    ):
        sessions = app.state.sessions
        async with sessions.begin() as db:
            db.add_all([operator, other, *passengers, vehicle, item])
            await db.flush()
            trips = [
                Trip(
                    passenger_id=user.id,
                    vehicle_id=vehicle.id,
                    origin="A",
                    destination="B",
                    ended_at=datetime.now(UTC),
                )
                for user in passengers
            ]
            db.add_all(trips)
            await db.flush()
            # The same operator owns both cases, so an ownership check cannot mask a wrong ID.
            first, second = [
                Case(
                    trip_id=trip.id,
                    tracking_code=uuid4().hex,
                    operator_id=operator.id,
                    kind="keys",
                    status="in_progress",
                )
                for trip in trips
            ]
            db.add_all([first, second])
            await db.flush()
            original = Reservation(
                item_id=item.id,
                case_id=first.id,
                reserved_by=operator.id,
                status="active",
                reserve_reason="first claim",
            )
            db.add(original)

        case_ids = [first.id, second.id]

        async def login(user: User) -> str:
            response = await client.post(
                "auth/login", json={"username": user.username, "password": password}
            )
            assert response.status_code == 200
            return "Bearer " + response.json()["access_token"]

        try:
            other_token = await login(other)
            client.headers["Authorization"] = await login(operator)
            yield Scenario(
                sessions, client, operator, other, other_token, item, first, second, original
            )
        finally:
            async with sessions.begin() as db:
                for model in (Message, CaseEvent, Reservation):
                    await db.execute(delete(model).where(model.case_id.in_(case_ids)))
                await db.execute(delete(Case).where(Case.id.in_(case_ids)))
                await db.execute(delete(Trip).where(Trip.vehicle_id == vehicle.id))
                await db.delete(item)
                await db.delete(vehicle)
                user_ids = [operator.id, other.id, *(user.id for user in passengers)]
                await db.execute(delete(User).where(User.id.in_(user_ids)))


async def test_lost_cancel_replay_leaves_the_new_reservation_active(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    client, operator = scenario.client, scenario.operator
    first, second, original, item = (
        scenario.first,
        scenario.second,
        scenario.original,
        scenario.item,
    )
    case_ids = [first.id, second.id]
    key = uuid4()
    reason = f"private-{uuid4().hex}"

    client.event_hooks["response"].append(lose_response)
    with pytest.raises(ReadError, match="Lost cancellation response"):
        await scenario.cancel(key, reason)
    client.event_hooks["response"].remove(lose_response)

    # A new HTTP request can reserve the same item only after cancellation committed.
    replacement_id = await scenario.reserve_for_second_case()

    replay = await scenario.cancel(key, reason)
    assert replay.status_code == 200
    assert replay.json() == {"reservation_id": original.id, "status": "cancelled"}
    assert replay.headers["Cache-Control"] == "no-store"
    assert reason not in replay.text
    refreshed = await client.get(f"items/{item.id}")
    assert refreshed.json()["active_reservation"] == {
        "reservation_id": replacement_id,
        "case_id": second.id,
        "tracking_code": second.tracking_code,
    }

    # conn uses a separate engine and has not read any rows before the replay.
    reservations = await conn.execute(
        select(
            Reservation.id,
            Reservation.case_id,
            Reservation.status,
            Reservation.ended_by,
            Reservation.cancel_reason,
        )
        .where(Reservation.item_id == item.id)
        .order_by(Reservation.id)
    )
    assert reservations.all() == [
        (original.id, first.id, "cancelled", operator.id, reason),
        (replacement_id, second.id, "active", None, None),
    ]
    events = await conn.execute(
        select(
            CaseEvent.id,
            CaseEvent.case_id,
            CaseEvent.kind,
            CaseEvent.reservation_id,
            CaseEvent.actor_id,
            CaseEvent.request_id,
        )
        .where(CaseEvent.case_id.in_(case_ids))
        .order_by(CaseEvent.id)
    )
    cancellation, replacement = events.all()
    assert cancellation[1:] == (first.id, "cancelled", original.id, operator.id, key)
    assert replacement[1:5] == (second.id, "reserved", replacement_id, operator.id)
    messages = await conn.execute(
        select(Message.case_id, Message.event_id, Message.body)
        .where(Message.case_id.in_(case_ids), Message.sender == "system")
        .order_by(Message.case_id)
    )
    rows = messages.all()
    assert [(row.case_id, row.event_id) for row in rows] == [
        (first.id, cancellation.id),
        (second.id, replacement.id),
    ]
    for row in rows:
        assert row.body.strip() and reason not in row.body and "new claim" not in row.body
    versions = await conn.execute(
        select(Case.id, Case.status, Case.version, Case.chat_version)
        .where(Case.id.in_(case_ids))
        .order_by(Case.id)
    )
    assert versions.all() == [
        (first.id, "in_progress", 1, 1),
        (second.id, "in_progress", 1, 1),
    ]
    assert await conn.scalar(select(Item.version).where(Item.id == item.id)) == 2


async def test_item_detail_recovers_only_the_current_assignees_active_reservation(
    scenario: Scenario,
) -> None:
    s = scenario
    path = f"items/{s.item.id}"
    expected = {
        "reservation_id": s.original.id,
        "case_id": s.first.id,
        "tracking_code": s.first.tracking_code,
    }

    async def detail() -> dict:
        response = await s.client.get(path)
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
        assert s.original.reserve_reason not in response.text
        return response.json()

    other = {"Authorization": s.other_token}
    assert (await detail())["active_reservation"] == expected
    assert (await detail())["active_reservation"] == expected
    assert (await s.client.get(path, headers=other)).json()["active_reservation"] is None
    async with s.sessions.begin() as db:
        await db.execute(update(Case).where(Case.id == s.first.id).values(operator_id=s.other.id))
    assert (await detail())["active_reservation"] is None
    s.client.headers.update(other)
    assert (await detail())["active_reservation"] == expected
    assert (await s.cancel(uuid4())).status_code == 200
    released = await detail()
    assert released["status"] == "available" and released["active_reservation"] is None


async def test_only_current_assignee_can_cancel_or_replay(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    key = uuid4()
    assert (await s.cancel(key, target=2**63 - 1)).status_code == 404

    async def transfer_to(operator_id: int) -> None:
        async with s.sessions.begin() as db:
            await db.execute(
                update(Case).where(Case.id == s.first.id).values(operator_id=operator_id)
            )

    await transfer_to(s.other.id)
    assert (await s.cancel(key)).status_code == 403
    s.client.headers["Authorization"] = s.other_token
    assert (await s.cancel(key)).status_code == 200
    await transfer_to(s.operator.id)
    assert (await s.cancel(key)).status_code == 403
    state = await conn.execute(
        select(
            Reservation.reserved_by,
            Reservation.ended_by,
            Reservation.ended_at >= Reservation.reserved_at,
        ).where(Reservation.id == s.original.id)
    )
    assert state.one() == (s.operator.id, s.other.id, True)


async def test_concurrent_retries_and_key_conflicts_after_reserving_again(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    key = uuid4()
    a, b = await asyncio.gather(s.cancel(key), s.cancel(key, "  private reason  "))
    assert a.status_code == b.status_code == 200
    assert a.json() == b.json() == {"reservation_id": s.original.id, "status": "cancelled"}
    assert (await s.cancel(key, "different reason")).status_code == 409
    detail = await s.client.get(f"items/{s.item.id}")
    assert detail.json()["active_reservation"] is None
    assert (await s.cancel(uuid4())).status_code == 409

    new_id = await s.reserve_for_second_case()
    assert (await s.cancel(key, target=new_id)).status_code == 409
    assert (await s.cancel(key)).json() == a.json()
    assert await conn.scalar(select(Reservation.status).where(Reservation.id == new_id)) == "active"
    assert await conn.scalar(select(Item.version).where(Item.id == s.item.id)) == 2
    for model in (CaseEvent, Message):
        assert (
            await conn.scalar(select(func.count(model.id)).where(model.case_id == s.first.id)) == 1
        )


@pytest.mark.parametrize("ended", ["case", "reservation"])
async def test_no_new_cancellation_after_closure_or_delivery(
    scenario: Scenario, conn: AsyncConnection, ended: str
) -> None:
    s = scenario
    async with s.sessions.begin() as db:
        if ended == "case":
            await db.execute(
                update(Case)
                .where(Case.id == s.first.id)
                .values(status="closed", closed_at=func.now())
            )
        else:
            await db.execute(
                update(Reservation)
                .where(Reservation.id == s.original.id)
                .values(status="delivered", ended_by=s.operator.id, ended_at=func.now())
            )
    assert (await s.client.get(f"items/{s.item.id}")).json()["active_reservation"] is None
    assert (await s.cancel(uuid4())).status_code == 409
    assert await conn.scalar(select(CaseEvent.id).where(CaseEvent.case_id == s.first.id)) is None
    assert await conn.scalar(select(Item.version).where(Item.id == s.item.id)) == 0


async def test_message_failure_rolls_back_cancellation(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    key = uuid4()
    constraint = f"reject_cancellation_message_{s.first.id}"
    async with s.sessions.begin() as db:
        await db.execute(
            text(
                f"ALTER TABLE messages ADD CONSTRAINT {constraint} "
                f"CHECK (case_id <> {s.first.id} OR sender <> 'system') NOT VALID"
            )
        )
    try:
        with pytest.raises(IntegrityError, match=constraint):
            await s.cancel(key)
    finally:
        async with s.sessions.begin() as db:
            await db.execute(text(f"ALTER TABLE messages DROP CONSTRAINT {constraint}"))

    row = await conn.execute(
        select(
            Reservation.status,
            Reservation.ended_by,
            Reservation.ended_at,
            Reservation.cancel_reason,
        ).where(Reservation.id == s.original.id)
    )
    assert row.one() == ("active", None, None, None)
    assert await conn.scalar(select(CaseEvent.id).where(CaseEvent.case_id == s.first.id)) is None
    assert await conn.scalar(select(Item.version).where(Item.id == s.item.id)) == 0
    state = await conn.execute(select(Case.version, Case.chat_version).where(Case.id == s.first.id))
    assert state.one() == (0, 0)
    assert (await s.cancel(key)).status_code == 200
