from datetime import UTC, datetime
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.assistant.lifecycle import mark_reply_failed
from app.models import AIRequest, Case, Message, Trip, User, Vehicle


async def test_failed_reply_is_finished_only_once(conn):
    now = datetime.now(UTC)

    async with AsyncSession(bind=conn, expire_on_commit=False) as db:
        passenger = User(
            username=uuid4().hex,
            display_name="مسافر آزمایشی",
            role="passenger",
            password_hash="test-hash",
        )
        vehicle = Vehicle(
            plate=uuid4().hex,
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
            tracking_code=uuid4().hex,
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

        first_update = await mark_reply_failed(db, case.id, request_id)
        second_update = await mark_reply_failed(db, case.id, request_id)

        result = await db.execute(
            sa.select(
                AIRequest.status,
                AIRequest.error_code,
                AIRequest.finished_at,
            ).where(AIRequest.request_id == request_id)
        )
        status, error_code, finished_at = result.one()

    assert first_update is True
    assert second_update is False
    assert status == "failed"
    assert error_code == "generation_failed"
    assert finished_at is not None
