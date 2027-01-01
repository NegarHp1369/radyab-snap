from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.assistant import service
from app.assistant.context import load_public_messages
from app.models import Case, DriverReport, InternalNote, Item, Message, Trip, User, Vehicle


async def test_context_contains_only_public_messages_from_requested_case(conn, monkeypatch):
    now = datetime.now(UTC)

    async with AsyncSession(bind=conn, expire_on_commit=False) as db:
        passenger = User(
            username=uuid4().hex,
            display_name="مسافر آزمایشی",
            role="passenger",
            password_hash="test-hash",
        )
        operator = User(
            username=uuid4().hex,
            display_name="کارشناس آزمایشی",
            role="operator",
            password_hash="test-hash",
        )
        vehicle = Vehicle(
            plate=uuid4().hex,
            model="خودروی آزمایشی",
            color="سفید",
        )
        db.add_all([passenger, operator, vehicle])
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
        other_case = Case(
            tracking_code=uuid4().hex,
            trip_id=trip.id,
            kind="keys",
            status="ai_active",
        )
        item = Item()
        db.add_all([case, other_case, item])
        await db.flush()

        db.add_all(
            [
                Message(
                    case_id=case.id,
                    author_id=passenger.id,
                    client_message_id=uuid4(),
                    seq_no=2,
                    sender="passenger",
                    body="کیف من آبی بود.",
                    status="complete",
                    finished_at=now,
                ),
                Message(
                    case_id=case.id,
                    author_id=passenger.id,
                    client_message_id=uuid4(),
                    seq_no=1,
                    sender="passenger",
                    body="کیفم را جا گذاشتم.",
                    status="complete",
                    finished_at=now,
                ),
                Message(
                    case_id=other_case.id,
                    author_id=passenger.id,
                    client_message_id=uuid4(),
                    seq_no=1,
                    sender="passenger",
                    body="پیام پرونده دیگر",
                    status="complete",
                    finished_at=now,
                ),
                Message(
                    case_id=case.id,
                    seq_no=3,
                    sender="assistant",
                    body="پاسخ ناتمام دستیار",
                    status="streaming",
                    finished_at=None,
                ),
                InternalNote(
                    case_id=case.id,
                    author_id=operator.id,
                    client_note_id=uuid4(),
                    body="یادداشت محرمانه",
                ),
                DriverReport(
                    tracking_code=uuid4().hex,
                    item_id=item.id,
                    vehicle_id=vehicle.id,
                    recorded_by=operator.id,
                    kind="bag",
                    description="گزارش محرمانه راننده",
                    found_location="صندلی عقب",
                    found_at=now,
                    private_mark="نشانه خصوصی",
                ),
            ]
        )
        await db.flush()

        messages = await load_public_messages(db, case.id)
        received_messages = []

        async def recording_model(messages):
            received_messages.extend(messages)
            yield "پاسخ آزمایشی"

        monkeypatch.setattr(service, "stream_fake_reply", recording_model)

        sessions = async_sessionmaker(bind=conn, expire_on_commit=False)
        chunks = [chunk async for chunk in service.generate_reply(sessions, case.id)]

    assert messages == [
        "کیفم را جا گذاشتم.",
        "کیف من آبی بود.",
    ]
    assert received_messages == messages
    assert chunks == ["پاسخ آزمایشی"]


async def test_selected_messages_are_sent_to_fake_model(monkeypatch):
    selected_messages = ["کیفم را جا گذاشتم.", "رنگ آن آبی است."]
    received_messages = []

    async def fake_load_messages(db, case_id):
        assert case_id == 42
        return selected_messages

    async def recording_model(messages):
        received_messages.extend(messages)
        yield "پاسخ آزمایشی"

    monkeypatch.setattr(service, "load_public_messages", fake_load_messages)
    monkeypatch.setattr(service, "stream_fake_reply", recording_model)

    sessions = async_sessionmaker()
    chunks = [chunk async for chunk in service.generate_reply(sessions, 42)]

    assert received_messages == selected_messages
    assert chunks == ["پاسخ آزمایشی"]
