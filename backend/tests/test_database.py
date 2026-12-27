import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError


async def test_migrations_created_business_tables(conn):
    expected = {
        "users",
        "vehicles",
        "trips",
        "cases",
        "messages",
        "internal_notes",
        "items",
        "driver_reports",
        "reservations",
        "case_events",
        "ai_requests",
        "chat_summaries",
    }
    tables = await conn.run_sync(lambda sync: inspect(sync).get_table_names())
    assert expected <= set(tables)
    indexes = await conn.scalars(text("SELECT indexname FROM pg_indexes WHERE schemaname='public'"))
    assert {
        "one_live_item",
        "one_live_case",
        "one_event_per_transition",
        "one_live_chat_ai",
    } <= set(indexes)


@pytest.mark.parametrize("state", ["active", "delivered"])
async def test_same_item_cannot_be_allocated_twice(conn, state):
    async def insert(table, fields, values):
        return await conn.scalar(
            text(f"INSERT INTO {table} ({fields}) VALUES ({values}) RETURNING id")
        )

    person = await insert(
        "users",
        "username, password_hash, display_name, role",
        "'test-passenger', 'unused', 'Passenger', 'passenger'",
    )
    agent = await insert(
        "users",
        "username, password_hash, display_name, role",
        "'test-agent', 'unused', 'Operator', 'operator'",
    )
    car = await insert("vehicles", "plate, model, color", "'test-car', '206', 'white'")
    trip = await insert(
        "trips",
        "passenger_id, vehicle_id, origin, destination, ended_at",
        f"{person}, {car}, 'A', 'B', now()",
    )
    cases = [
        await insert(
            "cases",
            "trip_id, tracking_code, kind, status, operator_id",
            f"{trip}, 'test-{i}', 'earbud_case', 'in_progress', {agent}",
        )
        for i in (1, 2)
    ]
    item = await conn.scalar(text("INSERT INTO items DEFAULT VALUES RETURNING id"))
    statement = text("""
      INSERT INTO reservations (item_id, case_id, reserved_by, status, reserve_reason)
      VALUES (:item, :case, :agent, 'active', 'matches private mark') RETURNING id
    """)
    params = {"item": item, "case": cases[0], "agent": agent}
    rid = await conn.scalar(statement, params)
    if state == "delivered":
        await conn.execute(
            text(
                "UPDATE reservations SET status='delivered', ended_at=now(), "
                "ended_by=:agent WHERE id=:rid"
            ),
            {"rid": rid, "agent": agent},
        )
    with pytest.raises(IntegrityError, match="one_live_item"):
        async with conn.begin_nested():
            await conn.scalar(statement, {**params, "case": cases[1]})
