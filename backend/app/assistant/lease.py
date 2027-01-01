"""PostgreSQL session locks distinguish live streams from abandoned work."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

import anyio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession


def lease_key(request_id: UUID) -> int:
    return int.from_bytes(request_id.bytes[:8], "big", signed=True)


async def acquire_lease(connection: AsyncConnection, request_id: UUID) -> bool:
    acquired = await connection.scalar(
        sa.text("SELECT pg_try_advisory_lock(:key)"), {"key": lease_key(request_id)}
    )
    await connection.commit()
    return bool(acquired)


async def release_lease(connection: AsyncConnection, request_id: UUID) -> None:
    released = await connection.scalar(
        sa.text("SELECT pg_advisory_unlock(:key)"), {"key": lease_key(request_id)}
    )
    await connection.commit()
    if not released:
        await connection.invalidate()


async def acquire_recovery_lock(db: AsyncSession, request_id: UUID) -> bool:
    return bool(
        await db.scalar(
            sa.text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": lease_key(request_id)}
        )
    )


_CASE_GATE_NAMESPACE = 1380009027


async def transition_gate(db: AsyncSession, case_id: int) -> None:
    """Serialize handoff or cancellation with publication for this case."""
    await db.execute(
        sa.text("SELECT pg_advisory_xact_lock(:ns, hashint8(CAST(:case_id AS bigint)))"),
        {"ns": _CASE_GATE_NAMESPACE, "case_id": case_id},
    )


@asynccontextmanager
async def publication_gate(connection: AsyncConnection | None, case_id: int) -> AsyncIterator[None]:
    """Hold a session lock across ASGI publication, without an open SQL transaction."""
    if connection is None:
        yield
        return
    params = {"ns": _CASE_GATE_NAMESPACE, "case_id": case_id}
    try:
        await connection.execute(
            sa.text("SELECT pg_advisory_lock(:ns, hashint8(CAST(:case_id AS bigint)))"), params
        )
        await connection.commit()
        yield
    finally:
        with anyio.CancelScope(shield=True):
            try:
                released = await connection.scalar(
                    sa.text("SELECT pg_advisory_unlock(:ns, hashint8(CAST(:case_id AS bigint)))"),
                    params,
                )
                await connection.commit()
                if not released:
                    await connection.invalidate()
            except BaseException:
                await connection.invalidate()
                raise
