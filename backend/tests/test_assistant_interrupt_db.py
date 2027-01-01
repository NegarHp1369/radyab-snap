from datetime import UTC, datetime
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.assistant import stream_events
from app.models import AIRequest, Case, Message, Trip, User, Vehicle


async def test_interrupted_request_stops_later_chunk(conn, monkeypatch):
    now = datetime.now(UTC)

    async with AsyncSession(bind=conn, expire_on_commit=False) as db:
        user = User(
            username=uuid4().hex,
            display_name="Test",
            role="passenger",
            password_hash="test",
        )
        car = Vehicle(plate=uuid4().hex, model="Test", color="White")
        db.add_all([user, car])
        await db.flush()

        trip = Trip(
            passenger_id=user.id,
            vehicle_id=car.id,
            origin="A",
            destination="B",
            ended_at=now,
        )
        db.add(trip)
        await db.flush()

        case = Case(
            tracking_code=uuid4().hex,
            trip_id=trip.id,
            kind="bag",
            status="ai_active",
            chat_version=1,
        )
        db.add(case)
        await db.flush()

        message = Message(
            case_id=case.id,
            author_id=user.id,
            client_message_id=uuid4(),
            seq_no=1,
            sender="passenger",
            body="کیفم را جا گذاشتم.",
            status="complete",
            finished_at=now,
        )
        db.add(message)
        await db.flush()

        request_id = uuid4()
        job = AIRequest(
            case_id=case.id,
            trigger_message_id=message.id,
            request_id=request_id,
            purpose="chat",
            attempt_no=1,
            source_chat_version=1,
            status="streaming",
            model_name="fake",
            input_tokens=0,
            started_at=now,
        )
        db.add(job)
        await db.flush()

        async def fake_reply(sessions, case_id):
            yield "بخش اول"
            yield "بخش دیررس"

        monkeypatch.setattr(stream_events, "generate_reply", fake_reply)

        sessions = async_sessionmaker(bind=conn, expire_on_commit=False)
        stream = stream_events.stream_reply_events(sessions, case.id, request_id)

        first = await anext(stream)

        # Simulate the request being interrupted before the next chunk.
        await db.execute(
            sa.update(AIRequest)
            .where(AIRequest.request_id == request_id)
            .values(status="interrupted", finished_at=now)
        )

        remaining = [event async for event in stream]

    assert "event: delta" in first
    assert "بخش اول" in first
    assert len(remaining) == 1
    assert "event: error" in remaining[0]
    assert "بخش دیررس" not in remaining[0]
    assert "event: done" not in remaining[0]
