"""Two assigned cases, only the first of which has an active reservation."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from secrets import token_urlsafe
from uuid import UUID, uuid4

from argon2 import PasswordHasher
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.main import create_app
from app.models import Case, CaseEvent, Item, Message, Reservation, Trip, User, Vehicle
from app.settings import Settings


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
    login_passenger: Callable[[int], Awaitable[str]] = field(repr=False)

    async def cancel(
        self, key: UUID, reason: str = "private reason", *, target: int | None = None
    ) -> Response:
        return await self.client.post(
            f"reservations/{target if target is not None else self.original.id}/cancel",
            headers={"Idempotency-Key": str(key)},
            json={"reason": reason},
        )

    async def deliver(self, key: UUID, *, target: int | None = None) -> Response:
        return await self.client.post(
            f"reservations/{target if target is not None else self.original.id}/deliver",
            headers={"Idempotency-Key": str(key)},
        )

    @asynccontextmanager
    async def reject_system_message(self) -> AsyncIterator[str]:
        """Have PostgreSQL reject only the system message for this test's case."""
        constraint = f"reject_system_message_{self.first.id}"
        async with self.sessions.begin() as db:
            await db.execute(
                text(
                    f"ALTER TABLE messages ADD CONSTRAINT {constraint} "
                    f"CHECK (case_id <> {self.first.id} OR sender <> 'system') NOT VALID"
                )
            )
        try:
            yield constraint
        finally:
            async with self.sessions.begin() as db:
                await db.execute(text(f"ALTER TABLE messages DROP CONSTRAINT {constraint}"))

    async def reserve_for_second_case(self) -> int:
        created = await self.client.post(
            f"items/{self.item.id}/reservations",
            headers={"Idempotency-Key": str(uuid4())},
            json={"case_id": self.second.id, "reason": "new claim", "chat_version": 0},
        )
        assert created.status_code == 201
        return created.json()["reservation_id"]


async def active_reservation(database_url: str) -> AsyncIterator[Scenario]:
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

        async def login_passenger(case_id: int) -> str:
            return await login(passengers[case_ids.index(case_id)])

        try:
            other_token = await login(other)
            client.headers["Authorization"] = await login(operator)
            yield Scenario(
                sessions,
                client,
                operator,
                other,
                other_token,
                item,
                first,
                second,
                original,
                login_passenger=login_passenger,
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
