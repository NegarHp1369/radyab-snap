import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.accounts.schemas import Identity
from app.assistant.claim import claim_reply
from app.models import AIRequest, Case, Message, Trip, User, Vehicle
from app.settings import async_url


async def test_two_sessions_cannot_claim_the_same_reply(database_url):
    engine = create_async_engine(async_url(database_url), pool_size=3)
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    request_id = uuid4()
    username = uuid4().hex
    plate = uuid4().hex
    case_code = uuid4().hex
    now = datetime.now(UTC)

    try:
        # Commit the setup so both independent sessions can see the same data.
        async with sessions.begin() as db:
            passenger = User(
                username=username,
                display_name="مسافر آزمایشی",
                role="passenger",
                password_hash="test-hash",
            )
            vehicle = Vehicle(
                plate=plate,
                model="خودروی آزمایشی",
                color="سفید",
            )
            db.add_all([passenger, vehicle])
            await db.flush()

            trip = Trip(
                passenger_id=passenger.id,
                vehicle_id=vehicle.id,
                origin="مبدأ",
                destination="مقصد",
                ended_at=now,
            )
            db.add(trip)
            await db.flush()

            case = Case(
                tracking_code=case_code,
                trip_id=trip.id,
                kind="bag",
                status="ai_active",
            )
            db.add(case)
            await db.flush()

            message = Message(
                case_id=case.id,
                author_id=passenger.id,
                client_message_id=uuid4(),
                seq_no=1,
                sender="passenger",
                body="کیفم را جا گذاشتم.",
                status="complete",
                finished_at=now,
            )
            db.add(message)
            await db.flush()

            db.add(
                AIRequest(
                    case_id=case.id,
                    trigger_message_id=message.id,
                    request_id=request_id,
                    purpose="chat",
                    attempt_no=1,
                    source_chat_version=1,
                    status="queued",
                    model_name="pending",
                    input_tokens=0,
                )
            )

            case_id = case.id
            identity = Identity(
                id=passenger.id,
                display_name=passenger.display_name,
                role="passenger",
            )

        start = asyncio.Event()

        async def attempt_claim():
            # Each attempt creates its own session and transaction.
            async with sessions() as db:
                await start.wait()
                try:
                    async with db.begin():
                        await claim_reply(db, case_id, request_id, identity)
                    return "claimed"
                except HTTPException as error:
                    return error.status_code

        first = asyncio.create_task(attempt_claim())
        second = asyncio.create_task(attempt_claim())

        start.set()
        results = await asyncio.wait_for(
            asyncio.gather(first, second),
            timeout=10,
        )

        assert results.count("claimed") == 1
        assert results.count(409) == 1

        async with sessions() as db:
            job = await db.scalar(sa.select(AIRequest).where(AIRequest.request_id == request_id))

            assert job is not None
            assert job.status == "streaming"
            assert job.started_at is not None

    finally:
        # Delete only the records created by this test.
        async with sessions.begin() as db:
            case_id_query = sa.select(Case.id).where(Case.tracking_code == case_code)
            trip_id_query = sa.select(Trip.id).where(
                Trip.vehicle_id.in_(sa.select(Vehicle.id).where(Vehicle.plate == plate))
            )

            await db.execute(sa.delete(AIRequest).where(AIRequest.case_id.in_(case_id_query)))
            await db.execute(sa.delete(Message).where(Message.case_id.in_(case_id_query)))
            await db.execute(sa.delete(Case).where(Case.tracking_code == case_code))
            await db.execute(sa.delete(Trip).where(Trip.id.in_(trip_id_query)))
            await db.execute(sa.delete(Vehicle).where(Vehicle.plate == plate))
            await db.execute(sa.delete(User).where(User.username == username))

        await engine.dispose()
