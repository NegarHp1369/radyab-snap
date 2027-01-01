from datetime import UTC, datetime
from uuid import uuid4

import pytest
import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.schemas import Identity
from app.assistant.claim import claim_reply
from app.models import AIRequest, Case, Message, Trip, User, Vehicle


async def test_claim_changes_queued_to_streaming_only_once(conn):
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
            status="queued",
            model_name="pending",
            input_tokens=0,
        )
        db.add(job)
        await db.flush()

        user = Identity(
            id=passenger.id,
            display_name=passenger.display_name,
            role="passenger",
        )

        await claim_reply(db, case.id, request_id, user)

        result = await db.execute(
            sa.select(AIRequest.status, AIRequest.started_at).where(
                AIRequest.request_id == request_id
            )
        )
        status, started_at = result.one()

        assert status == "streaming"
        assert started_at is not None

        # A second claim of the same request must not succeed.
        with pytest.raises(HTTPException) as error:
            await claim_reply(db, case.id, request_id, user)

        assert error.value.status_code == 409
