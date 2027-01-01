"""Ticket 30: close an assigned case without indicating a successful delivery."""

import asyncio
from uuid import UUID, uuid4

import pytest
from httpx import Response
from reservation_scenario import Scenario, active_reservation
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.models import Case, CaseEvent, Item, Message, Reservation
from app.reservations.transitions import PUBLIC_MESSAGES

scenario = pytest.fixture(active_reservation)


async def close_case(s: Scenario, case_id: int, key: UUID, reason: str) -> Response:
    return await s.client.post(
        f"cases/{case_id}/close",
        headers={"Idempotency-Key": str(key)},
        json={"reason": reason},
    )


async def assert_still_open(conn: AsyncConnection, s: Scenario) -> None:
    case = await conn.execute(
        select(
            Case.status, Case.closed_at, Case.close_reason, Case.version, Case.chat_version
        ).where(Case.id == s.first.id)
    )
    assert case.one() == ("in_progress", None, None, 0, 0)
    reservation = await conn.execute(
        select(
            Reservation.status,
            Reservation.ended_at,
            Reservation.ended_by,
            Reservation.cancel_reason,
        ).where(Reservation.id == s.original.id)
    )
    assert reservation.one() == ("active", None, None, None)
    assert await conn.scalar(select(Item.version).where(Item.id == s.item.id)) == 0
    assert await conn.scalar(select(CaseEvent.id).where(CaseEvent.case_id == s.first.id)) is None
    assert await conn.scalar(select(Message.id).where(Message.case_id == s.first.id)) is None


async def test_close_rolls_back_cancellation_when_history_fails(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    key = uuid4()
    constraint = f"reject_closure_{s.first.id}"
    async with s.sessions.begin() as db:
        await db.execute(
            text(
                f"ALTER TABLE case_events ADD CONSTRAINT {constraint} "
                f"CHECK (case_id <> {s.first.id} OR kind <> 'closed') NOT VALID"
            )
        )
    try:
        with pytest.raises(IntegrityError, match=constraint):
            response = await close_case(s, s.first.id, key, "no match")
            pytest.fail(f"Expected the closure event to fail, got HTTP {response.status_code}")
    finally:
        async with s.sessions.begin() as db:
            await db.execute(text(f"ALTER TABLE case_events DROP CONSTRAINT {constraint}"))

    await assert_still_open(conn, s)
    # A rollback must also release the idempotency key.
    assert (await close_case(s, s.first.id, key, "no match")).status_code == 200


@pytest.mark.parametrize("reserved", [False, True], ids=["without-reservation", "with-reservation"])
async def test_close_without_delivery_is_private_and_replay_safe(
    scenario: Scenario, conn: AsyncConnection, reserved: bool
) -> None:
    s = scenario
    case_id = s.first.id if reserved else s.second.id
    key = uuid4()
    reason = f"private-{uuid4().hex}"
    result = await close_case(s, case_id, key, f"  {reason}  ")
    assert result.status_code == 200
    assert result.headers["Cache-Control"] == "no-store"
    assert result.json() == {
        "case_id": case_id,
        "status": "closed",
        "cancelled_reservation_id": s.original.id if reserved else None,
    }

    if reserved:
        reservation = await conn.execute(
            select(
                Reservation.status,
                Reservation.ended_by,
                Reservation.ended_at >= Reservation.reserved_at,
                Reservation.cancel_reason,
            ).where(Reservation.id == s.original.id)
        )
        state, ended_by, valid_time, cancel_reason = reservation.one()
        assert (state, ended_by, valid_time) == ("cancelled", s.operator.id, True)
        assert cancel_reason == reason
        item = await s.client.get(f"items/{s.item.id}")
        assert item.status_code == 200
        assert item.json()["status"] == "available" and item.json()["active_reservation"] is None
        replacement = await s.reserve_for_second_case()

    replay = await close_case(s, case_id, key, reason)
    assert replay.status_code == 200 and replay.json() == result.json()
    assert (await close_case(s, case_id, key, "different reason")).status_code == 409
    assert (await close_case(s, case_id, uuid4(), reason)).status_code == 409

    case = await conn.execute(
        select(
            Case.status, Case.closed_at, Case.close_reason, Case.operator_id, Case.version
        ).where(Case.id == case_id)
    )
    status, closed_at, saved_reason, operator, version = case.one()
    assert status == "closed" and closed_at is not None
    assert (saved_reason, operator, version) == (reason, s.operator.id, 1)
    events = await conn.execute(
        select(CaseEvent.kind, CaseEvent.reservation_id, CaseEvent.actor_id).where(
            CaseEvent.case_id == case_id
        )
    )
    expected = [("closed", None, s.operator.id)]
    if reserved:
        expected.append(("cancelled", s.original.id, s.operator.id))
        assert (
            await conn.scalar(select(Reservation.status).where(Reservation.id == replacement))
            == "active"
        )
    else:
        # Closing the second case must leave the first case's reservation untouched.
        await assert_still_open(conn, s)
    assert sorted(events.all()) == sorted(expected)

    headers = {"Authorization": await s.login_passenger(case_id)}
    detail = await s.client.get(f"cases/{case_id}", headers=headers)
    messages = await s.client.get(f"cases/{case_id}/messages?after=0", headers=headers)
    assert detail.status_code == messages.status_code == 200
    assert detail.json()["status"] == "closed"
    assert reason not in detail.text and reason not in messages.text
    assert all(PUBLIC_MESSAGES["delivered"] not in row["body"] for row in messages.json())
    assert messages.json() == [] and detail.json()["chat_version"] == 0


async def test_previous_assignee_cannot_close_or_release_the_item(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    async with s.sessions.begin() as db:
        await db.execute(update(Case).where(Case.id == s.first.id).values(operator_id=s.other.id))
    assert (await close_case(s, s.first.id, uuid4(), "no match")).status_code == 403
    await assert_still_open(conn, s)
    s.client.headers["Authorization"] = s.other_token
    assert (await close_case(s, s.first.id, uuid4(), "no match")).status_code == 200


async def test_passenger_can_read_but_cannot_close_own_case(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    s.client.headers["Authorization"] = await s.login_passenger(s.first.id)
    assert (await s.client.get(f"cases/{s.first.id}")).status_code == 200
    assert (await close_case(s, s.first.id, uuid4(), "no match")).status_code == 403
    await assert_still_open(conn, s)


async def test_blank_reason_cannot_close_or_release_the_item(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    for reason in ("", "  \t\n "):
        assert (await close_case(s, s.first.id, uuid4(), reason)).status_code == 422
    await assert_still_open(conn, s)


async def test_concurrent_closures_share_one_receipt_and_recheck_access(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    key = uuid4()
    assert (await close_case(s, 2**63 - 1, key, "no match")).status_code == 404
    a, b = await asyncio.gather(
        close_case(s, s.first.id, key, "no match"),
        close_case(s, s.first.id, key, "  no match  "),
    )
    assert a.status_code == b.status_code == 200
    assert a.json() == b.json() and a.json()["cancelled_reservation_id"] == s.original.id
    events = (
        await conn.execute(
            select(CaseEvent.kind, CaseEvent.request_id, CaseEvent.request_hash).where(
                CaseEvent.case_id == s.first.id
            )
        )
    ).all()
    assert sorted(row.kind for row in events) == ["cancelled", "closed"]
    assert {row.request_id for row in events} == {key}
    assert len({row.request_hash for row in events}) == 1
    assert await conn.scalar(select(Item.version).where(Item.id == s.item.id)) == 1
    assert await conn.scalar(select(Case.version).where(Case.id == s.first.id)) == 1

    async with s.sessions.begin() as db:
        await db.execute(update(Case).where(Case.id == s.first.id).values(operator_id=s.other.id))
    assert (await close_case(s, s.first.id, key, "no match")).status_code == 403


async def test_close_replay_does_not_claim_a_prior_standalone_cancellation(
    scenario: Scenario,
) -> None:
    s = scenario
    # Keys are scoped by actor and event kind. Only the closure's own events belong together.
    key = uuid4()
    assert (await s.cancel(key, "no match")).status_code == 200
    for _ in range(2):
        result = await close_case(s, s.first.id, key, "no match")
        assert result.status_code == 200
        assert result.json()["cancelled_reservation_id"] is None


async def test_one_closure_key_cannot_close_two_cases(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    key = uuid4()
    a, b = await asyncio.gather(
        close_case(s, s.first.id, key, "no match"),
        close_case(s, s.second.id, key, "no match"),
    )
    assert sorted([a.status_code, b.status_code]) == [200, 409]
    if a.status_code == 409:
        await assert_still_open(conn, s)
    else:
        assert await conn.scalar(select(Case.status).where(Case.id == s.second.id)) == "in_progress"
        assert (
            await conn.scalar(select(CaseEvent.id).where(CaseEvent.case_id == s.second.id)) is None
        )


async def test_close_and_delivery_cannot_both_win(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    close, deliver = await asyncio.gather(
        close_case(s, s.first.id, uuid4(), "no match"), s.deliver(uuid4())
    )
    assert sorted([close.status_code, deliver.status_code]) == [200, 409]
    closed_without_delivery = close.status_code == 200
    case = await conn.execute(
        select(Case.status, Case.close_reason, Case.version).where(Case.id == s.first.id)
    )
    assert case.one() == ("closed", "no match" if closed_without_delivery else None, 1)
    events = await conn.scalars(select(CaseEvent.kind).where(CaseEvent.case_id == s.first.id))
    assert sorted(events) == (["cancelled", "closed"] if closed_without_delivery else ["delivered"])
    reservation = await conn.scalar(
        select(Reservation.status).where(Reservation.id == s.original.id)
    )
    assert reservation == ("cancelled" if closed_without_delivery else "delivered")
