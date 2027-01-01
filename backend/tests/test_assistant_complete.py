from datetime import UTC, datetime
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.assistant.complete import complete_reply
from app.models import AIRequest, Case, Message, Trip, User, Vehicle


async def test_completed_reply_is_saved_only_once(conn):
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
            chat_version=1,
        )
        db.add(case)
        await db.flush()

        passenger_message = Message(
            case_id=case.id,
            author_id=passenger.id,
            client_message_id=uuid4(),
            seq_no=1,
            sender="passenger",
            body="کیفم را جا گذاشتم.",
            status="complete",
            finished_at=now,
        )
        db.add(passenger_message)
        await db.flush()

        request_id = uuid4()
        job = AIRequest(
            case_id=case.id,
            trigger_message_id=passenger_message.id,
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

        first_id = await complete_reply(
            db,
            case.id,
            request_id,
            "کیف چه رنگی است؟",
        )
        await db.flush()

        second_id = await complete_reply(
            db,
            case.id,
            request_id,
            "این پاسخ نباید دوباره ثبت شود.",
        )
        await db.flush()

        messages = list(
            await db.scalars(
                sa.select(Message).where(Message.case_id == case.id).order_by(Message.seq_no)
            )
        )

        await db.refresh(job)
        await db.refresh(case)

        assert first_id is not None
        assert second_id is None
        assert [message.seq_no for message in messages] == [1, 2]
        assert messages[1].id == first_id
        assert messages[1].sender == "assistant"
        assert messages[1].body == "کیف چه رنگی است؟"
        assert messages[1].status == "complete"
        assert job.status == "succeeded"
        assert job.output_message_id == first_id
        assert job.finished_at is not None
        assert case.chat_version == 2
