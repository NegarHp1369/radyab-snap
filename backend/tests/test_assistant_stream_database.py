import json
from datetime import UTC, datetime
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.assistant import stream_events
from app.models import AIRequest, Case, Message, Trip, User, Vehicle
from app.settings import async_url


def parse_event(event: str) -> tuple[str, dict]:
    lines = event.splitlines()
    event_type = lines[0].removeprefix("event: ")
    payload = json.loads(lines[1].removeprefix("data: "))
    return event_type, payload


async def test_model_failure_is_persisted_before_error_event(
    database_url,
    monkeypatch,
):
    engine = create_async_engine(async_url(database_url))
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    request_id = uuid4()
    username = uuid4().hex
    plate = uuid4().hex
    case_code = uuid4().hex
    now = datetime.now(UTC)

    async def failing_reply(sessions, case_id):
        yield "بخش اول پاسخ"
        raise RuntimeError("simulated model failure")

    monkeypatch.setattr(stream_events, "generate_reply", failing_reply)

    try:
        # Commit setup so the stream service can use a separate session.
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
                    status="streaming",
                    model_name="fake",
                    input_tokens=0,
                    started_at=now,
                )
            )

            case_id = case.id

        events = []

        async for raw_event in stream_events.stream_reply_events(
            sessions,
            case_id,
            request_id,
        ):
            event_type, payload = parse_event(raw_event)
            events.append((event_type, payload))

            if event_type == "error":
                # Read through a fresh session after the error event is emitted.
                async with sessions() as db:
                    job = await db.scalar(
                        sa.select(AIRequest).where(AIRequest.request_id == request_id)
                    )

                    assert job is not None
                    assert job.status == "failed"
                    assert job.error_code == "generation_failed"
                    assert job.finished_at is not None

        assert [event_type for event_type, _ in events] == ["delta", "error"]
        assert events[0][1]["text"] == "بخش اول پاسخ"
        assert events[1][1] == {
            "case_id": case_id,
            "request_id": str(request_id),
            "code": "generation_failed",
        }

    finally:
        try:
            # Remove only records created by this test.
            async with sessions.begin() as db:
                case_ids = sa.select(Case.id).where(Case.tracking_code == case_code)
                vehicle_ids = sa.select(Vehicle.id).where(Vehicle.plate == plate)
                trip_ids = sa.select(Trip.id).where(Trip.vehicle_id.in_(vehicle_ids))

                await db.execute(sa.delete(AIRequest).where(AIRequest.case_id.in_(case_ids)))
                await db.execute(sa.delete(Message).where(Message.case_id.in_(case_ids)))
                await db.execute(sa.delete(Case).where(Case.tracking_code == case_code))
                await db.execute(sa.delete(Trip).where(Trip.id.in_(trip_ids)))
                await db.execute(sa.delete(Vehicle).where(Vehicle.plate == plate))
                await db.execute(sa.delete(User).where(User.username == username))
        finally:
            await engine.dispose()
