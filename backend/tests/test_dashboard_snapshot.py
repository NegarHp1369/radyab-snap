from uuid import uuid4

from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from test_operations_accept import WaitingCase, client, headers, login
from test_operations_accept import app as app
from test_operations_accept import observer as observer
from test_operations_accept import operator as operator
from test_operations_accept import password as password
from test_operations_accept import waiting as waiting
from test_operations_transfer import assigned as assigned


async def test_dashboard_snapshot_records_visibility_of_the_transfer_even_for_an_empty_list(
    app: FastAPI,
    assigned: str,
    waiting: WaitingCase,
    operator: AsyncClient,
    observer: AsyncEngine,
    password: SecretStr,
) -> None:
    _, successor = waiting.operators
    mine = "/api/v1/cases?status=in_progress&mine=true"
    prefer = {"Prefer": "include-case-version"}
    async with client(app) as other:
        await login(other, successor, password)
        empty = await other.get(mine, headers=prefer)
        assert empty.status_code == 200 and empty.json() == []
        old_snapshot = empty.headers["case-snapshot"]
        original = await operator.get(mine, headers=prefer)
        [original_row] = original.json()
        receipt = await operator.post(
            f"{assigned}/transfer",
            headers=headers(uuid4()),
            json={"operator_id": successor.id, "version": original_row["version"]},
        )
        assert receipt.status_code == 200
        fresh = await other.get(mine, headers=prefer)
        assert fresh.status_code == 200
        [row] = fresh.json()
        assert (row["operator_id"], row["version"]) == (successor.id, original_row["version"] + 1)
        former = await operator.get(mine, headers=prefer)
        assert former.status_code == 200 and former.json() == []
        legacy = await other.get(mine)
        assert "case-snapshot" not in legacy.headers
        assert set(legacy.json()[0]) == {"id", "tracking_code", "kind", "status", "assignee"}

    async with observer.connect() as db:
        xid = await db.scalar(
            text("SELECT xmin::text FROM case_events WHERE case_id = :id AND kind = 'transferred'"),
            {"id": waiting.id},
        )
        visible = text("""
            SELECT pg_visible_in_snapshot(CAST(CAST(:xid AS text) AS xid8),
                                          CAST(CAST(:snapshot AS text) AS pg_snapshot))
        """)
        assert xid is not None
        assert not await db.scalar(visible, {"xid": xid, "snapshot": old_snapshot})
        assert await db.scalar(visible, {"xid": xid, "snapshot": fresh.headers["case-snapshot"]})
        assert await db.scalar(visible, {"xid": xid, "snapshot": former.headers["case-snapshot"]})
