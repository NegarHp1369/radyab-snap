from uuid import uuid4

import sqlalchemy as sa
from test_passenger_chat import chat as chat
from test_passenger_chat import report

from app.assistant import service
from app.models import DriverReport, InternalNote, Item, Trip


async def test_http_stream_sends_only_current_public_chat(chat, monkeypatch):
    client, sessions, trip_id, tokens = chat
    received = []
    note_id = uuid4()
    report_code = uuid4().hex
    item_id = None

    async def recording_model(messages):
        received.extend(messages)
        yield "رنگ کلید چه بود؟"

    monkeypatch.setattr(service, "stream_fake_reply", recording_model)

    first_data = report(trip_id)
    first_data["body"] = "کلیدم را در ماشین جا گذاشتم."
    first = await client.post("cases", json=first_data)
    assert first.status_code == 201
    case_id = first.json()["case_id"]

    second_data = report(trip_id)
    second_data["body"] = "پیام پرونده دیگر"
    second = await client.post("cases", json=second_data)
    assert second.status_code == 201

    detail = await client.get(f"cases/{case_id}")
    request_id = detail.json()["reply_request_id"]

    try:
        # Store confidential test data in the real test database.
        async with sessions.begin() as db:
            trip = await db.get(Trip, trip_id)
            assert trip is not None

            item = Item()
            db.add(item)
            await db.flush()
            item_id = item.id

            # The operator's ID comes from the authenticated test account.
            operator_response = await client.get(
                "me",
                headers={"Authorization": tokens[2]},
            )
            assert operator_response.status_code == 200
            operator_id = operator_response.json()["id"]

            db.add(
                InternalNote(
                    case_id=case_id,
                    author_id=operator_id,
                    client_note_id=note_id,
                    body="یادداشت محرمانه",
                )
            )
            db.add(
                DriverReport(
                    tracking_code=report_code,
                    item_id=item_id,
                    vehicle_id=trip.vehicle_id,
                    recorded_by=operator_id,
                    kind="keys",
                    description="گزارش محرمانه راننده",
                    found_location="صندلی عقب",
                    found_at=trip.ended_at,
                    private_mark="نشانه خصوصی",
                )
            )

        response = await client.get(
            f"cases/{case_id}/stream",
            params={"request_id": request_id},
        )

        assert response.status_code == 200
        assert "event: done" in response.text

        # The model sees only the public message of the requested case.
        assert received == ["کلیدم را در ماشین جا گذاشتم."]

        repeated = await client.get(
            f"cases/{case_id}/stream",
            params={"request_id": request_id},
        )
        assert repeated.status_code == 409

    finally:
        # Remove only the extra confidential records created by this test.
        async with sessions.begin() as db:
            await db.execute(sa.delete(InternalNote).where(InternalNote.client_note_id == note_id))
            await db.execute(
                sa.delete(DriverReport).where(DriverReport.tracking_code == report_code)
            )
            if item_id is not None:
                await db.execute(sa.delete(Item).where(Item.id == item_id))
