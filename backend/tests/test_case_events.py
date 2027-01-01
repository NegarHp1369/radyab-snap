"""Ticket 26: operator-only history of committed operations on one case."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from reservation_scenario import Scenario, active_reservation
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.models import Case, CaseEvent, Trip, User

scenario = pytest.fixture(active_reservation)


async def test_even_the_case_owner_cannot_read_internal_history(scenario: Scenario) -> None:
    s = scenario
    reason = f"private-{uuid4().hex}"
    assert (await s.cancel(uuid4(), reason)).status_code == 200
    path = f"cases/{s.first.id}/events"
    s.client.headers["Authorization"] = await s.login_passenger(s.first.id)
    assert (await s.client.get(f"cases/{s.first.id}")).status_code == 200
    denied = await s.client.get(path)
    assert denied.status_code == 403
    assert reason not in denied.text


async def test_history_requires_login(scenario: Scenario) -> None:
    del scenario.client.headers["Authorization"]
    response = await scenario.client.get(f"cases/{scenario.first.id}/events")
    assert response.status_code == 401


async def test_history_keeps_event_roles_when_accounts_change_roles(scenario: Scenario) -> None:
    s = scenario
    case_id = s.second.id
    async with s.sessions.begin() as db:
        await db.execute(
            update(Case).where(Case.id == case_id).values(status="ai_active", operator_id=None)
        )
    requested = await s.client.post(
        f"cases/{case_id}/request-operator",
        headers={
            "Authorization": await s.login_passenger(case_id),
            "Idempotency-Key": str(uuid4()),
        },
    )
    assert requested.status_code == 200
    accepted = await s.client.post(
        f"cases/{case_id}/accept", headers={"Idempotency-Key": str(uuid4())}
    )
    assert accepted.status_code == 200
    path = f"cases/{case_id}/events"
    original = await s.client.get(path)
    assert original.status_code == 200
    request, acceptance = original.json()
    assert request["kind"] == "operator_requested" and request["actor"]["role"] == "passenger"
    assert acceptance["kind"] == "accepted" and acceptance["actor"]["role"] == "operator"
    assert acceptance["new_operator"] == acceptance["actor"]

    async with s.sessions.begin() as db:
        await db.execute(update(User).where(User.id == s.operator.id).values(role="passenger"))
        await db.execute(
            update(User).where(User.id == request["actor"]["id"]).values(role="operator")
        )
    assert (await s.client.get(path)).status_code == 401
    reread = await s.client.get(path, headers={"Authorization": s.other_token})
    assert reread.status_code == 200 and reread.json() == original.json()


@pytest.mark.parametrize(("case_id", "status"), [(0, 422), (2**63, 422), (2**63 - 1, 404)])
async def test_invalid_and_unknown_cases_are_not_empty_histories(
    scenario: Scenario, case_id: int, status: int
) -> None:
    response = await scenario.client.get(f"cases/{case_id}/events")
    assert response.status_code == status


async def test_rolled_back_operation_leaves_an_empty_history(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    async with s.reject_system_message() as constraint:
        with pytest.raises(IntegrityError, match=constraint):
            await s.deliver(uuid4())
    assert await conn.scalar(select(CaseEvent.id).where(CaseEvent.case_id == s.first.id)) is None
    response = await s.client.get(f"cases/{s.first.id}/events")
    assert response.status_code == 200
    assert response.json() == []


async def test_history_survives_retries_and_keeps_each_reason_on_its_own_event(
    scenario: Scenario, conn: AsyncConnection
) -> None:
    s = scenario
    # Free the same item on a different case. Its cancellation must never appear here.
    foreign_reason = f"other-case-{uuid4().hex}"
    assert (await s.cancel(uuid4(), foreign_reason)).status_code == 200
    case_id = s.second.id
    reserve_reason, cancel_reason, close_reason = (uuid4().hex for _ in range(3))
    reserved = await s.client.post(
        f"items/{s.item.id}/reservations",
        headers={"Idempotency-Key": str(uuid4())},
        json={"case_id": case_id, "chat_version": 0, "reason": reserve_reason},
    )
    assert reserved.status_code == 201
    reservation_id = reserved.json()["reservation_id"]
    cancel_key, close_key = uuid4(), uuid4()
    for _ in range(2):
        assert (await s.cancel(cancel_key, cancel_reason, target=reservation_id)).status_code == 200
        closed = await s.client.post(
            f"cases/{case_id}/close",
            headers={"Idempotency-Key": str(close_key)},
            json={"reason": close_reason},
        )
        assert closed.status_code == 200

    events = (
        await conn.execute(
            select(CaseEvent.id, CaseEvent.occurred_at)
            .where(CaseEvent.case_id == case_id)
            .order_by(CaseEvent.occurred_at, CaseEvent.id)
        )
    ).all()
    assert len(events) == 3
    path = f"cases/{case_id}/events"
    response = await s.client.get(path)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert foreign_reason not in response.text
    history = response.json()
    assert [(row["kind"], row["reservation_id"], row["reason"]) for row in history] == [
        ("reserved", reservation_id, reserve_reason),
        ("cancelled", reservation_id, cancel_reason),
        ("closed", None, close_reason),
    ]
    for row, event in zip(history, events, strict=True):
        assert row["id"] == event.id and row["case_id"] == case_id
        assert datetime.fromisoformat(row["occurred_at"]) == event.occurred_at
        assert row["actor"] == {
            "id": s.operator.id,
            "display_name": s.operator.display_name,
            "role": "operator",
        }
        assert row["new_operator"] is None
        assert "request_id" not in row and "request_hash" not in row

    # A new request with another operator's session reads the same committed history.
    reread = await s.client.get(path, headers={"Authorization": s.other_token})
    assert reread.status_code == 200 and reread.json() == history


async def test_reserving_again_on_the_same_case_keeps_reasons_separate(
    scenario: Scenario,
) -> None:
    s = scenario
    assert (await s.cancel(uuid4(), "first cancellation")).status_code == 200
    created = await s.client.post(
        f"items/{s.item.id}/reservations",
        headers={"Idempotency-Key": str(uuid4())},
        json={"case_id": s.first.id, "chat_version": 1, "reason": "second claim"},
    )
    assert created.status_code == 201
    second_id = created.json()["reservation_id"]
    assert (await s.cancel(uuid4(), "second cancellation", target=second_id)).status_code == 200

    history = await s.client.get(f"cases/{s.first.id}/events")
    assert history.status_code == 200
    assert [(e["kind"], e["reservation_id"], e["reason"]) for e in history.json()] == [
        ("cancelled", s.original.id, "first cancellation"),
        ("reserved", second_id, "second claim"),
        ("cancelled", second_id, "second cancellation"),
    ]


async def test_closure_lists_its_cancellation_first_even_when_replayed(scenario: Scenario) -> None:
    s = scenario
    key, reason = uuid4(), uuid4().hex
    for _ in range(2):
        response = await s.client.post(
            f"cases/{s.first.id}/close",
            headers={"Idempotency-Key": str(key)},
            json={"reason": reason},
        )
        assert response.status_code == 200
    history = await s.client.get(f"cases/{s.first.id}/events")
    assert history.status_code == 200
    assert [(e["kind"], e["reservation_id"], e["reason"]) for e in history.json()] == [
        ("cancelled", s.original.id, reason),
        ("closed", None, reason),
    ]


async def test_delivery_does_not_reuse_the_original_reservation_reason(scenario: Scenario) -> None:
    s = scenario
    assert (await s.deliver(uuid4())).status_code == 200
    response = await s.client.get(f"cases/{s.first.id}/events")
    assert response.status_code == 200
    (delivery,) = response.json()
    assert delivery["kind"] == "delivered" and delivery["reservation_id"] == s.original.id
    assert delivery["reason"] is None and s.original.reserve_reason not in response.text


async def test_history_orders_events_by_time_then_id_and_keeps_transfer_participants(
    scenario: Scenario,
) -> None:
    s = scenario
    case_id = s.second.id
    start = datetime(2026, 1, 1, tzinfo=UTC)
    destination = "Second operator"
    async with s.sessions.begin() as db:
        await db.execute(update(User).where(User.id == s.other.id).values(display_name=destination))
        passenger = await db.scalar(
            select(User).join(Trip, Trip.passenger_id == User.id).where(Trip.id == s.second.trip_id)
        )
        assert passenger is not None
        # Ticket 31 owns the transfer write. Seed the read side with a tied timestamp
        # and a late insert, so sorting by timestamp alone or ID alone is insufficient.
        for kind, actor, assignee, offset in [
            ("operator_requested", passenger.id, None, 1),
            ("opened", passenger.id, None, 0),
            ("accepted", s.operator.id, s.operator.id, 2),
            ("transferred", s.operator.id, s.other.id, 2),
        ]:
            db.add(
                CaseEvent(
                    case_id=case_id,
                    actor_id=actor,
                    new_operator_id=assignee,
                    kind=kind,
                    occurred_at=start + timedelta(seconds=offset),
                    request_id=uuid4(),
                    request_hash=uuid4().hex,
                )
            )
            await db.flush()
        await db.execute(update(Case).where(Case.id == case_id).values(operator_id=s.other.id))

    response = await s.client.get(
        f"cases/{case_id}/events", headers={"Authorization": s.other_token}
    )
    assert response.status_code == 200
    rows = response.json()
    assert [row["kind"] for row in rows] == [
        "opened",
        "operator_requested",
        "accepted",
        "transferred",
    ]
    assert rows[0]["actor"]["role"] == "passenger"
    assert rows[0]["actor"]["id"] == passenger.id
    assert rows[2]["new_operator"]["id"] == s.operator.id
    assert rows[3]["actor"]["id"] == s.operator.id
    assert rows[3]["new_operator"]["id"] == s.other.id
    assert rows[3]["actor"]["display_name"] == s.operator.display_name
    assert rows[3]["new_operator"]["display_name"] == destination
    assert all(row["reason"] is None and row["reservation_id"] is None for row in rows)
