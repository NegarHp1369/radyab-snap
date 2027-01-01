"""Ticket 29: an atomic delivery survives both database errors and a lost HTTP response."""

import asyncio
from uuid import UUID, uuid4

import pytest
from httpx import ReadError, Response
from reservation_scenario import Scenario, active_reservation
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.models import Case, CaseEvent, Item, Message, Reservation

scenario = pytest.fixture(active_reservation)


async def test_delivery_rolls_back_when_confirmation_fails(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    key = uuid4()
    async with s.reject_system_message() as constraint:
        with pytest.raises(IntegrityError, match=constraint):
            result = await s.deliver(key)
            pytest.fail(
                f"Expected the confirmation insert to fail, received HTTP {result.status_code}"
            )

    # conn is independent of the API sessions. Nothing from the failed write may be visible.
    reservation = await conn.execute(
        select(
            Reservation.status,
            Reservation.ended_by,
            Reservation.ended_at,
            Reservation.cancel_reason,
        ).where(Reservation.id == s.original.id)
    )
    assert reservation.one() == ("active", None, None, None)
    case = await conn.execute(
        select(
            Case.status, Case.operator_id, Case.closed_at, Case.version, Case.chat_version
        ).where(Case.id == s.first.id)
    )
    assert case.one() == ("in_progress", s.operator.id, None, 0, 0)
    assert await conn.scalar(select(Item.version).where(Item.id == s.item.id)) == 0
    assert await conn.scalar(select(CaseEvent.id).where(CaseEvent.case_id == s.first.id)) is None
    assert await conn.scalar(select(Message.id).where(Message.case_id == s.first.id)) is None

    # A failed transaction must not consume its idempotency key.
    assert (await s.deliver(key)).status_code == 200


async def delivery_snapshot(conn: AsyncConnection, s: Scenario, key: UUID) -> tuple:
    """Check the committed delivery and capture IDs and timestamps to detect rewrites."""
    reservation = (
        await conn.execute(
            select(
                Reservation.status,
                Reservation.ended_by,
                Reservation.ended_at,
                Reservation.reserved_at,
                Reservation.cancel_reason,
            ).where(Reservation.id == s.original.id)
        )
    ).one()
    assert reservation.status == "delivered" and reservation.ended_by == s.operator.id
    assert reservation.ended_at is not None and reservation.ended_at >= reservation.reserved_at
    assert reservation.cancel_reason is None
    case = (
        await conn.execute(
            select(
                Case.status, Case.operator_id, Case.closed_at, Case.version, Case.chat_version
            ).where(Case.id == s.first.id)
        )
    ).one()
    assert case.status == "closed" and case.closed_at is not None
    assert (case.operator_id, case.version, case.chat_version) == (s.operator.id, 1, 1)
    event = (
        await conn.execute(
            select(
                CaseEvent.id,
                CaseEvent.reservation_id,
                CaseEvent.actor_id,
                CaseEvent.request_id,
                CaseEvent.occurred_at,
            ).where(CaseEvent.case_id == s.first.id, CaseEvent.kind == "delivered")
        )
    ).one()
    assert (event.reservation_id, event.actor_id, event.request_id) == (
        s.original.id,
        s.operator.id,
        key,
    )
    message = (
        await conn.execute(
            select(
                Message.id, Message.event_id, Message.seq_no, Message.body, Message.status
            ).where(Message.case_id == s.first.id, Message.sender == "system")
        )
    ).one()
    assert message.event_id == event.id and message.status == "complete"
    assert message.body.strip() and s.original.reserve_reason not in message.body
    item_version = await conn.scalar(select(Item.version).where(Item.id == s.item.id))
    assert item_version == 1
    return reservation, case, event, message, item_version


async def test_lost_delivery_response_replays_without_duplicate_effects(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    key = uuid4()
    receipt = None

    async def lose_success(response: Response) -> None:
        # HTTPX invokes this hook after the ASGI app returns but before the caller gets the result.
        nonlocal receipt
        assert response.status_code == 200
        await response.aread()
        receipt = response.json()
        raise ReadError("Lost delivery response", request=response.request)

    s.client.event_hooks["response"].append(lose_success)
    try:
        with pytest.raises(ReadError, match="Lost delivery response"):
            await s.deliver(key)
    finally:
        s.client.event_hooks["response"].remove(lose_success)

    # A retry must not be the request that performs the original delivery.
    before = await delivery_snapshot(conn, s, key)
    detail = await s.client.get(f"items/{s.item.id}")
    assert detail.status_code == 200
    assert detail.json()["status"] == "delivered" and detail.json()["active_reservation"] is None
    retry = await s.deliver(key)
    assert retry.status_code == 200
    assert retry.json() == receipt == {"reservation_id": s.original.id, "status": "delivered"}
    assert retry.headers["Cache-Control"] == "no-store"

    async with conn.engine.connect() as fresh:
        assert await delivery_snapshot(fresh, s, key) == before

    # Unlike a cancellation, delivery keeps the item unavailable for a second case.
    new_claim = await s.client.post(
        f"items/{s.item.id}/reservations",
        headers={"Idempotency-Key": str(uuid4())},
        json={"case_id": s.second.id, "reason": "new claim", "chat_version": 0},
    )
    assert new_claim.status_code == 409


async def test_delivery_checks_current_assignment_even_on_replay(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    key = uuid4()
    assert (await s.deliver(key, target=2**63 - 1)).status_code == 404

    async def assign(operator_id: int) -> None:
        async with s.sessions.begin() as db:
            await db.execute(
                update(Case).where(Case.id == s.first.id).values(operator_id=operator_id)
            )

    await assign(s.other.id)
    assert (await s.deliver(key)).status_code == 403
    s.client.headers["Authorization"] = s.other_token
    assert (await s.deliver(key)).status_code == 200
    assert (
        await conn.scalar(select(Reservation.ended_by).where(Reservation.id == s.original.id))
        == s.other.id
    )
    await assign(s.operator.id)
    assert (await s.deliver(key)).status_code == 403


async def test_concurrent_delivery_retries_share_one_receipt(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    key = uuid4()
    first, second = await asyncio.gather(
        s.deliver(key),
        s.client.post(
            f"reservations/{s.original.id}/deliver",
            headers={"Idempotency-Key": str(key)},
            json={},
        ),
    )
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json() == {"reservation_id": s.original.id, "status": "delivered"}
    assert (await s.deliver(uuid4())).status_code == 409
    assert (await s.cancel(uuid4())).status_code == 409
    await delivery_snapshot(conn, s, key)


async def test_cancelled_reservation_cannot_deliver_a_replacement(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    assert (await s.cancel(uuid4())).status_code == 200
    new_id = await s.reserve_for_second_case()
    key = uuid4()
    assert (await s.deliver(key)).status_code == 409
    assert (await s.deliver(key, target=new_id)).status_code == 200
    conflict = await s.deliver(key)
    assert conflict.status_code == 409 and conflict.json() == {"detail": "Idempotency key conflict"}
    assert await conn.scalar(select(Case.status).where(Case.id == s.first.id)) == "in_progress"
    assert await conn.scalar(select(Case.status).where(Case.id == s.second.id)) == "closed"


async def test_closed_case_rejects_delivery_even_with_active_reservation(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    async with s.sessions.begin() as db:
        await db.execute(
            update(Case).where(Case.id == s.first.id).values(status="closed", closed_at=func.now())
        )
    assert (await s.deliver(uuid4())).status_code == 409
    assert (
        await conn.scalar(select(Reservation.status).where(Reservation.id == s.original.id))
        == "active"
    )
    assert await conn.scalar(select(CaseEvent.id).where(CaseEvent.case_id == s.first.id)) is None


async def test_cancellation_and_delivery_have_only_one_winner(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    delivery, cancellation = await asyncio.gather(s.deliver(uuid4()), s.cancel(uuid4()))
    assert sorted([delivery.status_code, cancellation.status_code]) == [200, 409]
    expected = "delivered" if delivery.status_code == 200 else "cancelled"
    case_status = "closed" if expected == "delivered" else "in_progress"
    assert await conn.scalar(select(Case.status).where(Case.id == s.first.id)) == case_status
    assert (
        await conn.scalar(select(Reservation.status).where(Reservation.id == s.original.id))
        == expected
    )
    events = await conn.execute(select(CaseEvent.kind).where(CaseEvent.case_id == s.first.id))
    assert events.scalars().all() == [expected]
    assert (
        await conn.scalar(select(func.count(Message.id)).where(Message.case_id == s.first.id)) == 1
    )
