import asyncio
from uuid import uuid4

from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import func, insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine
from test_operations_accept import WaitingCase, client, headers, login
from test_operations_accept import app as app
from test_operations_accept import observer as observer
from test_operations_accept import operator as operator
from test_operations_accept import password as password
from test_operations_accept import waiting as waiting
from test_operations_transfer import assigned as assigned

from app.models import Case, Message

MINE = "/api/v1/cases?status=in_progress&mine=true"
PREFER = {"Prefer": "include-case-version"}


async def test_versioned_mine_matches_committed_transfer_without_changing_legacy_list(
    app: FastAPI,
    assigned: str,
    waiting: WaitingCase,
    operator: AsyncClient,
    observer: AsyncEngine,
    password: SecretStr,
) -> None:
    a, b = waiting.operators
    legacy = await operator.get(MINE)
    assert legacy.status_code == 200
    [row] = legacy.json()
    assert set(row) == {"id", "tracking_code", "kind", "status", "assignee"}

    start = await operator.get(MINE, headers=PREFER)
    assert start.status_code == 200
    assert start.json() == [{**row, "operator_id": a.id, "version": 6}]
    assert start.headers["preference-applied"] == "include-case-version"

    async with client(app) as successor:
        await login(successor, b, password)
        assert (await successor.get(MINE, headers=PREFER)).json() == []
        result = await operator.post(
            f"{assigned}/transfer",
            headers=headers(uuid4()),
            json={"operator_id": b.id, "version": start.json()[0]["version"]},
        )
        assert result.status_code == 200
        assert (await operator.get(MINE, headers=PREFER)).json() == []
        fresh = await successor.get(MINE, headers=PREFER)
        assert fresh.status_code == 200
        assert fresh.json() == [
            {**row, "assignee": b.display_name, "operator_id": b.id, "version": 7}
        ]
    async with observer.connect() as db:
        current = await db.execute(
            select(Case.operator_id, Case.version, Case.chat_version).where(Case.id == waiting.id)
        )
        assert current.one() == (b.id, 7, 2)


async def test_a_read_spanning_transfer_cannot_return_post_transfer_messages(
    app: FastAPI,
    assigned: str,
    waiting: WaitingCase,
    operator: AsyncClient,
    observer: AsyncEngine,
    password: SecretStr,
) -> None:
    path = f"{assigned}/messages?after=0"
    _, successor_account = waiting.operators
    assert (await operator.get(path)).json() == []

    # Hold the message read itself. PostgreSQL confirms the HTTP request reached
    # the lock before the transfer commits. The original case has no messages.
    blocked = text("""
        SELECT EXISTS (
            SELECT 1 FROM pg_locks AS reader
            WHERE reader.relation = 'messages'::regclass
              AND NOT reader.granted
              AND pg_backend_pid() = ANY(pg_blocking_pids(reader.pid))
        )
    """)
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        async with observer.begin() as gate:
            await gate.exec_driver_sql("LOCK TABLE messages IN ACCESS EXCLUSIVE MODE")
            old_read = tasks.create_task(operator.get(path))
            for _ in range(500):
                if await gate.scalar(blocked):
                    break
                await asyncio.sleep(0.01)
            else:
                raise AssertionError("The first HTTP read did not reach the message lock")
            transfer = await operator.post(
                f"{assigned}/transfer",
                headers=headers(uuid4()),
                json={"operator_id": successor_account.id, "version": 6},
            )
            assert transfer.status_code == 200
            await gate.execute(
                insert(Message).values(
                    case_id=waiting.id,
                    author_id=successor_account.id,
                    client_message_id=uuid4(),
                    seq_no=1,
                    sender="operator",
                    body="Committed after transfer",
                    status="complete",
                    finished_at=func.now(),
                )
            )
            await gate.execute(
                update(Case).where(Case.id == waiting.id).values(chat_version=Case.chat_version + 1)
            )

    old = old_read.result()
    assert old.status_code == 404 or (old.status_code == 200 and old.json() == [])
    assert (await operator.get(path)).status_code == 404
    async with client(app) as successor:
        await login(successor, successor_account, password)
        public = await successor.get(path)
        assert public.status_code == 200
        assert [(item["seq_no"], item["body"]) for item in public.json()] == [
            (1, "Committed after transfer")
        ]
        assert (await successor.get(f"{assigned}/messages?after=1")).json() == []
