"""Tickets 14 and 15: two assigned operators compete for one found item."""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from uuid import UUID, uuid4

import pytest
from argon2 import PasswordHasher
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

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


@dataclass
class Attempt:
    client: AsyncClient = field(repr=False)
    operator_id: int
    case_id: int
    key: UUID = field(default_factory=uuid4)
    reason: str = field(default_factory=lambda: f"internal-{uuid4().hex}")
    chat_version: int = 1

    async def reserve(self, item_id: int) -> Response:
        return await self.client.post(
            f"/api/v1/items/{item_id}/reservations",
            headers={"Idempotency-Key": str(self.key)},
            json={
                "case_id": self.case_id,
                "reason": self.reason,
                "chat_version": self.chat_version,
            },
        )


@pytest.fixture
async def app(database_url: str) -> AsyncIterator[FastAPI]:
    api = create_app(Settings(_env_file=None, database_url=database_url, llm_mode="mock"))
    async with api.router.lifespan_context(api):
        yield api


@pytest.fixture
def other_item() -> Item:
    return Item()


@pytest.fixture
async def contenders(app: FastAPI, other_item: Item) -> AsyncIterator[tuple[int, Attempt, Attempt]]:
    password = token_urlsafe()
    hashed = PasswordHasher().hash(password)

    def account(role: str) -> User:
        return User(username=uuid4().hex, display_name=role, role=role, password_hash=hashed)

    operators = [account("operator"), account("operator")]
    passengers = [account("passenger"), account("passenger")]
    car = Vehicle(plate=uuid4().hex, model="test", color="blue")
    item = Item()
    now = datetime.now(UTC)
    cases = []
    async with app.state.sessions.begin() as db:
        db.add_all([*operators, *passengers, car, item, other_item])
        await db.flush()
        db.add(
            DriverReport(
                item_id=item.id,
                vehicle_id=car.id,
                recorded_by=operators[0].id,
                tracking_code=uuid4().hex,
                kind="earbud_case",
                description="case",
                found_location="rear seat",
                found_at=now,
                private_mark="private-mark",
            )
        )
        for i, passenger in enumerate(passengers):
            trip = Trip(
                passenger_id=passenger.id,
                vehicle_id=car.id,
                origin="A",
                destination="B",
                ended_at=now - timedelta(minutes=30 - i * 10),
            )
            db.add(trip)
            await db.flush()
            case = Case(
                trip_id=trip.id,
                tracking_code=uuid4().hex,
                kind="earbud_case",
                status="in_progress",
                operator_id=operators[i].id,
                version=2,
                chat_version=1,
            )
            db.add(case)
            await db.flush()
            cases.append(case)
            db.add(
                Message(
                    case_id=case.id,
                    author_id=passenger.id,
                    sender="passenger",
                    seq_no=1,
                    client_message_id=uuid4(),
                    body="lost case",
                    status="complete",
                    finished_at=now,
                )
            )

    async def login(client: AsyncClient, i: int) -> Attempt:
        response = await client.post(
            "/api/v1/auth/login", json={"username": operators[i].username, "password": password}
        )
        assert response.status_code == 200
        client.headers["Authorization"] = "Bearer " + response.json()["access_token"]
        return Attempt(client, operators[i].id, cases[i].id)

    try:
        async with (
            AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as a,
            AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as b,
        ):
            yield item.id, await login(a, 0), await login(b, 1)
    finally:
        ids = [case.id for case in cases]
        async with app.state.sessions.begin() as db:
            for model in (Message, CaseEvent, Reservation):
                await db.execute(delete(model).where(model.case_id.in_(ids)))
            await db.execute(delete(Case).where(Case.id.in_(ids)))
            await db.execute(delete(Trip).where(Trip.vehicle_id == car.id))
            await db.execute(delete(DriverReport).where(DriverReport.item_id == item.id))
            await db.execute(delete(Item).where(Item.id == other_item.id))
            await db.execute(delete(Item).where(Item.id == item.id))
            await db.execute(delete(Vehicle).where(Vehicle.id == car.id))
            accounts = [user.id for user in operators + passengers]
            await db.execute(delete(User).where(User.id.in_(accounts)))


# A second writer can be waiting behind the first. Count only this gate's blocking chain.
WAITERS = text("""
    WITH RECURSIVE blocked(pid) AS (
        SELECT pg_backend_pid()
        UNION
        SELECT locks.pid FROM pg_locks AS locks
        JOIN blocked ON blocked.pid = ANY(pg_blocking_pids(locks.pid))
        WHERE NOT locks.granted
    )
    SELECT count(*) FROM blocked WHERE pid <> pg_backend_pid()
""")


async def race(
    app: FastAPI, item_id: int, a: Attempt, b: Attempt, second_id: int | None = None
) -> list[Response]:
    # Do not release the items until both requests are inside PostgreSQL.
    second_id = second_id or item_id
    async with asyncio.timeout(10), asyncio.TaskGroup() as group:
        async with app.state.sessions.begin() as gate:
            await gate.execute(
                select(Item.id).where(Item.id.in_([item_id, second_id])).with_for_update()
            )
            first = group.create_task(a.reserve(item_id))
            second = group.create_task(b.reserve(second_id))
            waiting = 0
            while not first.done() and not second.done():
                waiting = await gate.scalar(WAITERS)
                if waiting == 2:
                    break
                await asyncio.sleep(0.01)

    responses = [first.result(), second.result()]
    assert waiting == 2, f"Requests did not overlap in PostgreSQL: {responses}"
    return responses


async def test_only_one_case_can_reserve_the_same_item(
    app: FastAPI, contenders: tuple[int, Attempt, Attempt], conn: AsyncConnection
) -> None:
    item_id, a, b = contenders
    responses = await race(app, item_id, a, b)
    statuses = [response.status_code for response in responses]
    assert sorted(statuses) == [201, 409]
    i = statuses.index(201)
    winner, loser = (a, b) if i == 0 else (b, a)
    reservation_id = responses[i].json()["reservation_id"]
    ids = [a.case_id, b.case_id]

    # conn belongs to a separate engine, outside the FastAPI session pool.
    reservations = await conn.execute(
        select(
            Reservation.id,
            Reservation.case_id,
            Reservation.reserved_by,
            Reservation.status,
            Reservation.reserve_reason,
        ).where(Reservation.item_id == item_id)
    )
    assert reservations.all() == [
        (reservation_id, winner.case_id, winner.operator_id, "active", winner.reason)
    ]
    events = await conn.execute(
        select(
            CaseEvent.id,
            CaseEvent.case_id,
            CaseEvent.kind,
            CaseEvent.reservation_id,
            CaseEvent.actor_id,
            CaseEvent.request_id,
        ).where(CaseEvent.case_id.in_(ids))
    )
    event_id, *event = events.one()
    assert event == [winner.case_id, "reserved", reservation_id, winner.operator_id, winner.key]
    messages = await conn.execute(
        select(
            Message.case_id, Message.event_id, Message.sender, Message.status, Message.body
        ).where(Message.case_id.in_(ids), Message.seq_no > 1)
    )
    case_id, linked_event, sender, status, body = messages.one()
    assert (case_id, linked_event, sender, status) == (
        winner.case_id,
        event_id,
        "system",
        "complete",
    )
    assert body.strip() and all(value not in body for value in (a.reason, b.reason, "private-mark"))
    for attempt, versions in [(winner, (3, 2)), (loser, (2, 1))]:
        state = await conn.execute(
            select(Case.status, Case.operator_id, Case.version, Case.chat_version).where(
                Case.id == attempt.case_id
            )
        )
        assert state.one() == ("in_progress", attempt.operator_id, *versions)


async def test_parallel_retries_and_lost_response_have_one_effect(
    app: FastAPI, contenders: tuple[int, Attempt, Attempt], conn: AsyncConnection
) -> None:
    item_id, a, _ = contenders
    first, second = await race(app, item_id, a, a)
    retry = await replace(a, reason=f"  {a.reason}  ").reserve(item_id)
    for response in (first, second, retry):
        assert response.status_code == 201
        assert response.headers["cache-control"] == "no-store"
        assert response.json() == first.json()
    ids = await conn.scalars(select(Reservation.id).where(Reservation.case_id == a.case_id))
    assert first.json() == {"reservation_id": ids.one()}
    assert (await replace(a, reason="changed").reserve(item_id)).status_code == 409
    assert (await a.reserve(2**63 - 1)).status_code == 409
    state = await conn.execute(select(Case.version, Case.chat_version).where(Case.id == a.case_id))
    assert state.one() == (3, 2)
    assert await conn.scalar(select(Item.version).where(Item.id == item_id)) == 1
    assert (
        await conn.scalar(select(func.count(CaseEvent.id)).where(CaseEvent.case_id == a.case_id))
        == 1
    )
    messages = await conn.execute(
        select(Message.seq_no, Message.sender)
        .where(Message.case_id == a.case_id)
        .order_by(Message.seq_no)
    )
    assert messages.all() == [(1, "passenger"), (2, "system")]


async def test_replay_requires_current_assignment_and_active_account(
    app: FastAPI, contenders: tuple[int, Attempt, Attempt]
) -> None:
    item_id, a, b = contenders
    assert (await a.reserve(item_id)).status_code == 201
    async with app.state.sessions.begin() as db:
        await db.execute(update(Case).where(Case.id == a.case_id).values(operator_id=b.operator_id))
    assert (await a.reserve(item_id)).status_code == 403
    assert (await replace(a, key=uuid4(), chat_version=2).reserve(item_id)).status_code == 403
    async with app.state.sessions.begin() as db:
        await db.execute(update(User).where(User.id == a.operator_id).values(is_active=False))
    assert (await a.reserve(item_id)).status_code == 401


async def test_old_chat_wrong_owner_missing_or_closed_case_cannot_reserve(
    app: FastAPI, contenders: tuple[int, Attempt, Attempt], conn: AsyncConnection
) -> None:
    item_id, a, b = contenders
    assert (await replace(a, chat_version=0).reserve(item_id)).status_code == 409
    assert (await replace(a, case_id=b.case_id).reserve(item_id)).status_code == 403
    assert (await replace(a, case_id=2**63 - 1).reserve(item_id)).status_code == 404
    assert (await a.reserve(2**63 - 1)).status_code == 404
    async with app.state.sessions.begin() as db:
        await db.execute(
            update(Case).where(Case.id == a.case_id).values(status="closed", closed_at=func.now())
        )
    assert (await a.reserve(item_id)).status_code == 409
    assert await conn.scalar(select(Reservation.id).where(Reservation.item_id == item_id)) is None
    assert await conn.scalar(select(Item.version).where(Item.id == item_id)) == 0


async def test_stale_merged_id_and_second_item_for_same_case_are_rejected(
    app: FastAPI, contenders: tuple[int, Attempt, Attempt], other_item: Item
) -> None:
    item_id, a, b = contenders
    assert (await a.reserve(item_id)).status_code == 201
    assert (await replace(a, key=uuid4(), chat_version=2).reserve(other_item.id)).status_code == 409
    async with app.state.sessions.begin() as db:
        await db.execute(
            update(Item)
            .where(Item.id == other_item.id)
            .values(merged_into_id=item_id, merged_by=a.operator_id, merged_at=func.now())
        )
    assert (await b.reserve(other_item.id)).status_code == 409


async def test_concurrent_key_reuse_across_cases_rolls_back_losing_reservation(
    app: FastAPI, contenders: tuple[int, Attempt, Attempt], other_item: Item, conn: AsyncConnection
) -> None:
    item_id, a, b = contenders
    async with app.state.sessions.begin() as db:
        await db.execute(update(Case).where(Case.id == b.case_id).values(operator_id=a.operator_id))
    other_attempt = replace(a, case_id=b.case_id)
    responses = await race(app, item_id, a, other_attempt, other_item.id)
    statuses = [r.status_code for r in responses]
    assert sorted(statuses) == [201, 409]
    assert responses[statuses.index(409)].json() == {"detail": "Idempotency key conflict"}
    winner = statuses.index(201)
    case_ids = [a.case_id, b.case_id]
    reservations = await conn.execute(
        select(Reservation.case_id, Reservation.item_id).where(Reservation.case_id.in_(case_ids))
    )
    assert reservations.one() == (case_ids[winner], [item_id, other_item.id][winner])
    assert (
        await conn.scalar(select(func.count(CaseEvent.id)).where(CaseEvent.case_id.in_(case_ids)))
        == 1
    )


@pytest.mark.parametrize(("status", "expected"), [("delivered", 409), ("cancelled", 201)])
async def test_only_cancellation_releases_an_item(
    app: FastAPI, contenders: tuple[int, Attempt, Attempt], status: str, expected: int
) -> None:
    item_id, a, b = contenders
    assert (await a.reserve(item_id)).status_code == 201
    async with app.state.sessions.begin() as db:
        await db.execute(
            update(Reservation)
            .where(Reservation.item_id == item_id)
            .values(
                status=status,
                ended_at=func.now(),
                ended_by=a.operator_id,
                cancel_reason="released" if status == "cancelled" else None,
            )
        )
    assert (await b.reserve(item_id)).status_code == expected


async def test_system_message_failure_rolls_back_the_reservation(
    app: FastAPI, contenders: tuple[int, Attempt, Attempt], conn: AsyncConnection
) -> None:
    item_id, a, _ = contenders
    # Fail only this case's system message, after both reservation and event were inserted.
    constraint = f"reject_reservation_message_{a.case_id}"
    async with app.state.sessions.begin() as db:
        await db.execute(
            text(
                f"ALTER TABLE messages ADD CONSTRAINT {constraint} "
                f"CHECK (case_id <> {a.case_id} OR sender <> 'system') NOT VALID"
            )
        )
    try:
        with pytest.raises(IntegrityError, match=constraint):
            await a.reserve(item_id)
    finally:
        async with app.state.sessions.begin() as db:
            await db.execute(text(f"ALTER TABLE messages DROP CONSTRAINT {constraint}"))

    assert await conn.scalar(select(Reservation.id).where(Reservation.item_id == item_id)) is None
    assert await conn.scalar(select(CaseEvent.id).where(CaseEvent.case_id == a.case_id)) is None
    assert await conn.scalar(select(Item.version).where(Item.id == item_id)) == 0
    state = await conn.execute(select(Case.version, Case.chat_version).where(Case.id == a.case_id))
    assert state.one() == (2, 1)
    assert (await a.reserve(item_id)).status_code == 201
