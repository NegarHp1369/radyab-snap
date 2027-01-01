"""Tickets 27 and 28: retrying a lost cancellation must target the original reservation."""

import asyncio
from uuid import uuid4

import pytest
from httpx import ReadError, Response
from reservation_scenario import Scenario, active_reservation
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.models import Case, CaseEvent, Item, Message, Reservation

scenario = pytest.fixture(active_reservation)


async def lose_response(response: Response) -> None:
    # HTTPX runs this hook after the ASGI app has finished, before the client gets the reply.
    assert response.status_code == 200
    raise ReadError("Lost cancellation response", request=response.request)


async def test_lost_cancel_replay_leaves_the_new_reservation_active(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    client, operator = scenario.client, scenario.operator
    first, second, original, item = (
        scenario.first,
        scenario.second,
        scenario.original,
        scenario.item,
    )
    case_ids = [first.id, second.id]
    key = uuid4()
    reason = f"private-{uuid4().hex}"

    client.event_hooks["response"].append(lose_response)
    with pytest.raises(ReadError, match="Lost cancellation response"):
        await scenario.cancel(key, reason)
    client.event_hooks["response"].remove(lose_response)

    # A new HTTP request can reserve the same item only after cancellation committed.
    replacement_id = await scenario.reserve_for_second_case()

    replay = await scenario.cancel(key, reason)
    assert replay.status_code == 200
    assert replay.json() == {"reservation_id": original.id, "status": "cancelled"}
    assert replay.headers["Cache-Control"] == "no-store"
    assert reason not in replay.text
    refreshed = await client.get(f"items/{item.id}")
    assert refreshed.json()["active_reservation"] == {
        "reservation_id": replacement_id,
        "case_id": second.id,
        "tracking_code": second.tracking_code,
    }

    # conn uses a separate engine and has not read any rows before the replay.
    reservations = await conn.execute(
        select(
            Reservation.id,
            Reservation.case_id,
            Reservation.status,
            Reservation.ended_by,
            Reservation.cancel_reason,
        )
        .where(Reservation.item_id == item.id)
        .order_by(Reservation.id)
    )
    assert reservations.all() == [
        (original.id, first.id, "cancelled", operator.id, reason),
        (replacement_id, second.id, "active", None, None),
    ]
    events = await conn.execute(
        select(
            CaseEvent.id,
            CaseEvent.case_id,
            CaseEvent.kind,
            CaseEvent.reservation_id,
            CaseEvent.actor_id,
            CaseEvent.request_id,
        )
        .where(CaseEvent.case_id.in_(case_ids))
        .order_by(CaseEvent.id)
    )
    cancellation, replacement = events.all()
    assert cancellation[1:] == (first.id, "cancelled", original.id, operator.id, key)
    assert replacement[1:5] == (second.id, "reserved", replacement_id, operator.id)
    messages = await conn.execute(
        select(Message.case_id, Message.event_id, Message.body)
        .where(Message.case_id.in_(case_ids), Message.sender == "system")
        .order_by(Message.case_id)
    )
    rows = messages.all()
    assert [(row.case_id, row.event_id) for row in rows] == [
        (first.id, cancellation.id),
        (second.id, replacement.id),
    ]
    for row in rows:
        assert row.body.strip() and reason not in row.body and "new claim" not in row.body
    versions = await conn.execute(
        select(Case.id, Case.status, Case.version, Case.chat_version)
        .where(Case.id.in_(case_ids))
        .order_by(Case.id)
    )
    assert versions.all() == [
        (first.id, "in_progress", 1, 1),
        (second.id, "in_progress", 1, 1),
    ]
    assert await conn.scalar(select(Item.version).where(Item.id == item.id)) == 2


async def test_item_detail_recovers_only_the_current_assignees_active_reservation(
    scenario: Scenario,
) -> None:
    s = scenario
    path = f"items/{s.item.id}"
    expected = {
        "reservation_id": s.original.id,
        "case_id": s.first.id,
        "tracking_code": s.first.tracking_code,
    }

    async def detail() -> dict:
        response = await s.client.get(path)
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
        assert s.original.reserve_reason not in response.text
        return response.json()

    other = {"Authorization": s.other_token}
    assert (await detail())["active_reservation"] == expected
    assert (await detail())["active_reservation"] == expected
    assert (await s.client.get(path, headers=other)).json()["active_reservation"] is None
    async with s.sessions.begin() as db:
        await db.execute(update(Case).where(Case.id == s.first.id).values(operator_id=s.other.id))
    assert (await detail())["active_reservation"] is None
    s.client.headers.update(other)
    assert (await detail())["active_reservation"] == expected
    assert (await s.cancel(uuid4())).status_code == 200
    released = await detail()
    assert released["status"] == "available" and released["active_reservation"] is None


async def test_only_current_assignee_can_cancel_or_replay(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    key = uuid4()
    assert (await s.cancel(key, target=2**63 - 1)).status_code == 404

    async def transfer_to(operator_id: int) -> None:
        async with s.sessions.begin() as db:
            await db.execute(
                update(Case).where(Case.id == s.first.id).values(operator_id=operator_id)
            )

    await transfer_to(s.other.id)
    assert (await s.cancel(key)).status_code == 403
    s.client.headers["Authorization"] = s.other_token
    assert (await s.cancel(key)).status_code == 200
    await transfer_to(s.operator.id)
    assert (await s.cancel(key)).status_code == 403
    state = await conn.execute(
        select(
            Reservation.reserved_by,
            Reservation.ended_by,
            Reservation.ended_at >= Reservation.reserved_at,
        ).where(Reservation.id == s.original.id)
    )
    assert state.one() == (s.operator.id, s.other.id, True)


async def test_concurrent_retries_and_key_conflicts_after_reserving_again(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    key = uuid4()
    a, b = await asyncio.gather(s.cancel(key), s.cancel(key, "  private reason  "))
    assert a.status_code == b.status_code == 200
    assert a.json() == b.json() == {"reservation_id": s.original.id, "status": "cancelled"}
    assert (await s.cancel(key, "different reason")).status_code == 409
    detail = await s.client.get(f"items/{s.item.id}")
    assert detail.json()["active_reservation"] is None
    assert (await s.cancel(uuid4())).status_code == 409

    new_id = await s.reserve_for_second_case()
    assert (await s.cancel(key, target=new_id)).status_code == 409
    assert (await s.cancel(key)).json() == a.json()
    assert await conn.scalar(select(Reservation.status).where(Reservation.id == new_id)) == "active"
    assert await conn.scalar(select(Item.version).where(Item.id == s.item.id)) == 2
    for model in (CaseEvent, Message):
        assert (
            await conn.scalar(select(func.count(model.id)).where(model.case_id == s.first.id)) == 1
        )


@pytest.mark.parametrize("ended", ["case", "reservation"])
async def test_no_new_cancellation_after_closure_or_delivery(
    scenario: Scenario, conn: AsyncConnection, ended: str
) -> None:
    s = scenario
    async with s.sessions.begin() as db:
        if ended == "case":
            await db.execute(
                update(Case)
                .where(Case.id == s.first.id)
                .values(status="closed", closed_at=func.now())
            )
        else:
            await db.execute(
                update(Reservation)
                .where(Reservation.id == s.original.id)
                .values(status="delivered", ended_by=s.operator.id, ended_at=func.now())
            )
    assert (await s.client.get(f"items/{s.item.id}")).json()["active_reservation"] is None
    assert (await s.cancel(uuid4())).status_code == 409
    assert await conn.scalar(select(CaseEvent.id).where(CaseEvent.case_id == s.first.id)) is None
    assert await conn.scalar(select(Item.version).where(Item.id == s.item.id)) == 0


async def test_message_failure_rolls_back_cancellation(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    key = uuid4()
    async with s.reject_system_message() as constraint:
        with pytest.raises(IntegrityError, match=constraint):
            await s.cancel(key)

    row = await conn.execute(
        select(
            Reservation.status,
            Reservation.ended_by,
            Reservation.ended_at,
            Reservation.cancel_reason,
        ).where(Reservation.id == s.original.id)
    )
    assert row.one() == ("active", None, None, None)
    assert await conn.scalar(select(CaseEvent.id).where(CaseEvent.case_id == s.first.id)) is None
    assert await conn.scalar(select(Item.version).where(Item.id == s.item.id)) == 0
    state = await conn.execute(select(Case.version, Case.chat_version).where(Case.id == s.first.id))
    assert state.one() == (0, 0)
    assert (await s.cancel(key)).status_code == 200
