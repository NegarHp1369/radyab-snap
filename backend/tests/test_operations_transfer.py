"""T09 exercises the real transfer, reply, notes and reservation endpoints together."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from time import perf_counter_ns
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from pydantic import SecretStr
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine
from test_operations_accept import WaitingCase, client, headers, login
from test_operations_accept import app as app
from test_operations_accept import observer as observer
from test_operations_accept import operator as operator
from test_operations_accept import password as password
from test_operations_accept import waiting as waiting
from test_operations_replies import message, wait_for_writers
from test_operations_replies import passenger as passenger

from app.models import Case, CaseEvent, InternalNote, Item, Message, Reservation, User


@pytest.fixture
async def assigned(operator: AsyncClient, waiting: WaitingCase) -> str:
    assert (await operator.post(waiting.path, headers=headers(uuid4()))).status_code == 200
    return f"/api/v1/cases/{waiting.id}"


@pytest.fixture
async def item(app: FastAPI, waiting: WaitingCase) -> AsyncIterator[int]:
    async with app.state.sessions.begin() as db:
        resource = Item()
        db.add(resource)
    try:
        yield resource.id
    finally:
        async with app.state.sessions.begin() as db:
            for model in (Message, CaseEvent, InternalNote, Reservation):
                await db.execute(delete(model).where(model.case_id == waiting.id))
            await db.execute(delete(Item).where(Item.id == resource.id))


async def snapshot(observer: AsyncEngine, case_id: int):
    # Compare complete committed rows, including historical owners, timestamps and IDs.
    async with observer.connect() as db:
        case = (await db.execute(select(Case).where(Case.id == case_id))).one()
        rows = {}
        for model in (Message, CaseEvent, InternalNote, Reservation):
            rows[model] = (
                await db.execute(select(model).where(model.case_id == case_id).order_by(model.id))
            ).all()
        return case, rows


async def test_transfer_with_reservation_revokes_writes_but_preserves_notes(
    app: FastAPI,
    waiting: WaitingCase,
    assigned: str,
    item: int,
    operator: AsyncClient,
    passenger: AsyncClient,
    password: SecretStr,
    observer: AsyncEngine,
) -> None:
    a, b = waiting.operators
    messages = f"{assigned}/messages"
    notes = f"{assigned}/notes"
    transfer = f"{assigned}/transfer"
    reply = message("Recorded before transfer")
    assert (await operator.post(messages, json=reply)).status_code == 200
    note = {"client_note_id": str(uuid4()), "body": "confidential"}
    assert (await operator.post(notes, json=note)).status_code == 200
    reserve = f"/api/v1/items/{item}/reservations"
    body = {"case_id": waiting.id, "reason": "verified", "chat_version": 3}
    reserve_key = headers(uuid4())
    reserved = await operator.post(reserve, json=body, headers=reserve_key)
    assert reserved.status_code == 201
    reservation_id = reserved.json()["reservation_id"]
    cancel = f"/api/v1/reservations/{reservation_id}/cancel"
    history = (await passenger.get(f"{messages}?after=0")).json()
    before, original = await snapshot(observer, waiting.id)
    assert len(history) == len(original[Message]) == 2
    assert len(original[InternalNote]) == 1
    assert [row.kind for row in original[CaseEvent]] == ["accepted", "reserved"]
    (reservation,) = original[Reservation]
    assert (reservation.id, reservation.status, reservation.reserved_by) == (
        reservation_id,
        "active",
        a.id,
    )

    key = uuid4()
    payload = {"operator_id": b.id, "version": before.version}
    result = await operator.post(transfer, json=payload, headers=headers(key))
    assert result.status_code == 200
    assert result.json() == {"case_id": waiting.id, "operator_id": b.id, "status": "in_progress"}
    after, stored = await snapshot(observer, waiting.id)
    assert (after.status, after.operator_id, after.version, after.chat_version) == (
        "in_progress",
        b.id,
        before.version + 1,
        before.chat_version,
    )
    for model in (Message, InternalNote, Reservation):
        assert stored[model] == original[model]
    assert stored[CaseEvent][:-1] == original[CaseEvent]
    event = stored[CaseEvent][-1]
    assert (event.kind, event.actor_id, event.new_operator_id, event.request_id) == (
        "transferred",
        a.id,
        b.id,
        key,
    )
    assert event.reservation_id is None and event.request_hash

    # Same authenticated client, including replays of previously successful writes.
    assert (await operator.get("/api/v1/me")).status_code == 200
    for attempt in (message("Rejected"), reply):
        assert (await operator.post(messages, json=attempt)).status_code == 404
    assert (await operator.post(reserve, json=body, headers=reserve_key)).status_code == 403
    fresh = {**body, "chat_version": after.chat_version}
    assert (await operator.post(reserve, json=fresh, headers=headers(uuid4()))).status_code == 403
    reason = {"reason": "checked"}
    assert (await operator.post(cancel, json=reason, headers=headers(uuid4()))).status_code == 403
    again = {**payload, "version": after.version}
    assert (await operator.post(transfer, json=again, headers=headers(uuid4()))).status_code == 403
    assert await snapshot(observer, waiting.id) == (after, stored)
    assert (await passenger.get(f"{messages}?after=0")).json() == history
    note["client_note_id"] = str(uuid4())
    assert (await operator.post(notes, json=note)).status_code == 200

    async with client(app) as successor:
        await login(successor, b, password)
        assert len((await successor.get(notes)).json()) == 2
        assert (await successor.post(messages, json=message("From B"))).status_code == 200
        assert (
            await successor.post(cancel, json=reason, headers=headers(uuid4()))
        ).status_code == 200
    public = (await passenger.get(f"{messages}?after=0")).json()
    assert public[:2] == history
    assert [row["sender"] for row in public] == ["operator", "system", "operator", "system"]
    assert public[2]["body"] == "From B"
    _, final = await snapshot(observer, waiting.id)
    assert final[Reservation][0].ended_by == b.id
    assert final[Message][2].author_id == b.id


async def test_targets_and_transfer_access(
    app: FastAPI,
    waiting: WaitingCase,
    assigned: str,
    operator: AsyncClient,
    passenger: AsyncClient,
    password: SecretStr,
    observer: AsyncEngine,
) -> None:
    a, b = waiting.operators
    before = await snapshot(observer, waiting.id)
    path = f"{assigned}/transfer"
    targets = "/api/v1/operators"
    payload = {"operator_id": b.id, "version": 6}
    async with client(app) as http:
        for actor, expected in ((http, 401), (passenger, 403)):
            assert (await actor.get(targets)).status_code == expected
            denied = await actor.post(path, json=payload, headers=headers(uuid4()))
            assert denied.status_code == expected
        await login(http, b, password)
        denied = await http.post(
            path, json={**payload, "operator_id": a.id}, headers=headers(uuid4())
        )
        assert denied.status_code == 403
    listed = await operator.get(targets)
    assert listed.status_code == 200 and listed.headers["cache-control"] == "no-store"
    assert {"id": b.id, "display_name": b.display_name} in listed.json()
    assert all(set(user) == {"id", "display_name"} for user in listed.json())
    assert not {a.id, waiting.passenger.id}.intersection(user["id"] for user in listed.json())
    async with observer.begin() as db:
        await db.execute(update(User).where(User.id == b.id).values(is_active=False))
    assert b.id not in [user["id"] for user in (await operator.get(targets)).json()]
    missing = 2**63 - 1
    for target in (b.id, a.id, waiting.passenger.id, missing):
        invalid = await operator.post(
            path, json={**payload, "operator_id": target}, headers=headers(uuid4())
        )
        assert invalid.status_code == 422
        assert invalid.json() == {"detail": "Invalid transfer target"}
    for body, key in (
        (payload, {}),
        (payload, {"Idempotency-Key": "invalid"}),
        ({"operator_id": a.id}, headers(uuid4())),
        ({**payload, "actor_id": a.id}, headers(uuid4())),
        ({**payload, "operator_id": True}, headers(uuid4())),
        ({**payload, "version": -1}, headers(uuid4())),
    ):
        invalid = await operator.post(path, json=body, headers=key)
        assert invalid.status_code == 422
        assert invalid.json() == {"detail": "Invalid transfer input"}
    absent = await operator.post(
        f"/api/v1/cases/{missing}/transfer", json=payload, headers=headers(uuid4())
    )
    assert absent.status_code == 404
    assert await snapshot(observer, waiting.id) == before


@pytest.mark.parametrize("state", ["waiting", "closed", "stale"])
async def test_invalid_state_does_not_change_case(
    state: str,
    waiting: WaitingCase,
    operator: AsyncClient,
    observer: AsyncEngine,
) -> None:
    if state != "waiting":
        assert (await operator.post(waiting.path, headers=headers(uuid4()))).status_code == 200
    if state == "closed":
        async with observer.begin() as db:
            await db.execute(
                update(Case)
                .where(Case.id == waiting.id)
                .values(status="closed", closed_at=datetime.now(UTC))
            )
    before = await snapshot(observer, waiting.id)
    result = await operator.post(
        f"/api/v1/cases/{waiting.id}/transfer",
        headers=headers(uuid4()),
        json={"operator_id": waiting.operators[1].id, "version": 6 if state == "closed" else 5},
    )
    assert result.status_code == 409
    assert await snapshot(observer, waiting.id) == before


async def test_receipt_is_bound_to_actor_and_input_and_cannot_reverse_a_later_assignment(
    app: FastAPI,
    waiting: WaitingCase,
    assigned: str,
    password: SecretStr,
    operator: AsyncClient,
    observer: AsyncEngine,
) -> None:
    a, b = waiting.operators
    path = f"{assigned}/transfer"
    key = headers(uuid4())
    payload = {"operator_id": b.id, "version": 6}
    original = await operator.post(path, json=payload, headers=key)
    assert original.status_code == 200 and original.headers["cache-control"] == "no-store"
    stored = await snapshot(observer, waiting.id)
    retry = await operator.post(path, json={"version": 6, "operator_id": b.id}, headers=key)
    assert retry.status_code == 200 and retry.json() == original.json()
    for change in ({"operator_id": a.id}, {"version": 7}):
        conflict = await operator.post(path, json={**payload, **change}, headers=key)
        assert conflict.status_code == 409
    other = await operator.post(f"/api/v1/cases/{2**63 - 1}/transfer", json=payload, headers=key)
    assert other.status_code == 409
    assert await snapshot(observer, waiting.id) == stored
    async with client(app) as successor:
        await login(successor, b, password)
        back = await successor.post(path, json={"operator_id": a.id, "version": 7}, headers=key)
        assert back.status_code == 200
    returned = await snapshot(observer, waiting.id)
    assert (returned[0].operator_id, returned[0].version) == (a.id, 8)
    assert (await operator.post(path, json=payload, headers=key)).json() == original.json()
    assert (await operator.post(path, json=payload, headers=headers(uuid4()))).status_code == 409
    async with observer.begin() as db:
        await db.execute(update(User).where(User.id == a.id).values(is_active=False))
    assert (await operator.post(path, json=payload, headers=key)).status_code == 401
    assert await snapshot(observer, waiting.id) == returned


async def test_event_failure_rolls_back_assignment_and_version(
    waiting: WaitingCase,
    assigned: str,
    operator: AsyncClient,
    observer: AsyncEngine,
) -> None:
    before = await snapshot(observer, waiting.id)
    constraint = f"reject_transfer_{waiting.id}"
    async with observer.begin() as db:
        await db.exec_driver_sql(
            f"ALTER TABLE case_events ADD CONSTRAINT {constraint} "
            f"CHECK (case_id <> {waiting.id} OR kind <> 'transferred') NOT VALID"
        )
    payload = {"operator_id": waiting.operators[1].id, "version": 6}
    key = headers(uuid4())
    try:
        with pytest.raises(IntegrityError, match=constraint):
            await operator.post(f"{assigned}/transfer", json=payload, headers=key)
        assert await snapshot(observer, waiting.id) == before
    finally:
        async with observer.begin() as db:
            await db.exec_driver_sql(f"ALTER TABLE case_events DROP CONSTRAINT {constraint}")
    result = await operator.post(f"{assigned}/transfer", json=payload, headers=key)
    assert result.status_code == 200


type Write = tuple[str, dict[str, int | str], dict[str, str]]


async def overlap(
    app: FastAPI,
    observer: AsyncEngine,
    waiting: WaitingCase,
    password: SecretStr,
    operator: AsyncClient,
    first: Write,
    second: Write,
) -> tuple[Response, Response]:
    sent: list[int] = []
    received: list[int] = []

    async def post(http: AsyncClient, request: Write) -> Response:
        path, body, key = request
        sent.append(perf_counter_ns())
        response = await http.post(path, json=body, headers=key)
        received.append(perf_counter_ns())
        return response

    async with client(app) as other:
        await login(other, waiting.operators[0], password)
        async with asyncio.timeout(10), asyncio.TaskGroup() as group:
            async with observer.begin() as gate:
                await gate.execute(select(Case.id).where(Case.id == waiting.id).with_for_update())
                one = group.create_task(post(operator, first))
                await wait_for_writers(gate, 1)
                two = group.create_task(post(other, second))
                await wait_for_writers(gate, 2)
    assert max(sent) < min(received)
    return one.result(), two.result()


@pytest.mark.parametrize("retry", [True, False], ids=["retry", "different_recipient"])
async def test_competing_transfers(
    app: FastAPI,
    observer: AsyncEngine,
    waiting: WaitingCase,
    password: SecretStr,
    operator: AsyncClient,
    assigned: str,
    retry: bool,
) -> None:
    a, b = waiting.operators
    c = User(
        username=uuid4().hex, display_name="Third", role="operator", password_hash=a.password_hash
    )
    async with app.state.sessions.begin() as db:
        db.add(c)
    try:
        path = f"{assigned}/transfer"
        first = (path, {"operator_id": b.id, "version": 6}, headers(uuid4()))
        second = first if retry else (path, {"operator_id": c.id, "version": 6}, headers(uuid4()))
        one, two = await overlap(app, observer, waiting, password, operator, first, second)
        assert one.status_code == 200
        assert two.status_code == (200 if retry else 403)
        if retry:
            assert one.json() == two.json()
        case, rows = await snapshot(observer, waiting.id)
        assert (case.operator_id, case.version, case.chat_version) == (b.id, 7, 2)
        assert [row.kind for row in rows[CaseEvent]] == ["accepted", "transferred"]
        assert rows[CaseEvent][-1].new_operator_id == b.id
        assert not rows[Message]
    finally:
        async with app.state.sessions.begin() as db:
            await db.execute(delete(CaseEvent).where(CaseEvent.case_id == waiting.id))
            await db.execute(delete(Case).where(Case.id == waiting.id))
            await db.execute(delete(User).where(User.id == c.id))


@pytest.mark.parametrize("transfer_first", [True, False], ids=["transfer_first", "write_first"])
@pytest.mark.parametrize("action", ["reply", "reserve", "cancel"])
async def test_writes_serialize_with_transfer(
    app: FastAPI,
    observer: AsyncEngine,
    waiting: WaitingCase,
    password: SecretStr,
    operator: AsyncClient,
    passenger: AsyncClient,
    assigned: str,
    item: int,
    transfer_first: bool,
    action: str,
) -> None:
    a, b = waiting.operators
    reserve = f"/api/v1/items/{item}/reservations"
    messages = f"{assigned}/messages"
    body = {"case_id": waiting.id, "reason": "verified", "chat_version": 2}
    write: Write
    if action == "cancel":
        reserved = await operator.post(reserve, json=body, headers=headers(uuid4()))
        assert reserved.status_code == 201
        cancel = f"/api/v1/reservations/{reserved.json()['reservation_id']}/cancel"
        write = (cancel, {"reason": "resolved"}, headers(uuid4()))
    elif action == "reserve":
        write = (reserve, body, headers(uuid4()))
    else:
        write = (messages, message("Before transfer"), {})
    before, initial = await snapshot(observer, waiting.id)
    transfer: Write = (
        f"{assigned}/transfer",
        {"operator_id": b.id, "version": before.version},
        headers(uuid4()),
    )
    ordered = (transfer, write) if transfer_first else (write, transfer)
    responses = await overlap(app, observer, waiting, password, operator, *ordered)
    moved, written = responses if transfer_first else reversed(responses)
    # A reply only advances chat_version. A reservation change makes the transfer stale.
    successful = transfer_first or action == "reply"
    assert moved.status_code == (200 if successful else 409)
    denied = 404 if action == "reply" else 403
    permitted = 201 if action == "reserve" else 200
    assert written.status_code == (denied if transfer_first else permitted)
    case, rows = await snapshot(observer, waiting.id)
    assert (case.operator_id, case.status, case.version) == (
        b.id if successful else a.id,
        "in_progress",
        before.version + 1,
    )
    assert case.chat_version == before.chat_version + (not transfer_first)
    assert rows[CaseEvent][:-1] == initial[CaseEvent]
    assert rows[CaseEvent][-1].kind == (
        "transferred" if successful else "reserved" if action == "reserve" else "cancelled"
    )
    public = (await passenger.get(f"{messages}?after=0")).json()
    assert len(public) == len(rows[Message]) == len(initial[Message]) + (not transfer_first)
    if transfer_first:
        assert rows[Message] == initial[Message]
        assert rows[Reservation] == initial[Reservation]
    elif action == "reply":
        assert rows[Message][-1].author_id == a.id
        assert public[-1]["body"] == "Before transfer"
    else:
        (reservation,) = rows[Reservation]
        assert reservation.status == ("active" if action == "reserve" else "cancelled")
        assert reservation.reserved_by == a.id
