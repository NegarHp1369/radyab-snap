"""PostgreSQL session locks distinguish live streams from abandoned work."""

from uuid import UUID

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
