"""Refresh the SQLAdmin menu from PostgreSQL after team authentication."""

import asyncio

from sqladmin import Admin
from sqladmin.authorization import AllowAllAuthorizationBackend
from sqlalchemy import Connection, MetaData, Table, text
from starlette.requests import Request

from .views import register_views

# One catalog query per authenticated page. Only reflect on a schema change.
# Ignore migration bookkeeping and child partitions already included in their parent.
SCHEMA = text("""
    SELECT c.oid, c.relname, a.attnum, a.attname, a.atttypid, a.atttypmod,
           a.attnotnull, pk.conkey,
           ARRAY(SELECT enumlabel FROM pg_enum WHERE enumtypid = a.atttypid
                 ORDER BY enumsortorder) AS labels
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    LEFT JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
    LEFT JOIN pg_constraint pk ON pk.conrelid = c.oid AND pk.contype = 'p'
    WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') AND NOT c.relispartition
      AND c.relname NOT IN ('alembic_version', 'revoked_sessions')
      AND has_table_privilege(c.oid, 'SELECT')
    ORDER BY c.relname, a.attnum
""")


def reflect_tables(connection: Connection, names: list[str]) -> list[Table]:
    metadata = MetaData()
    if names:
        metadata.reflect(bind=connection, schema="public", only=names, resolve_fks=False)
    return list(metadata.tables.values())


class TeamCatalog(AllowAllAuthorizationBackend):
    """SQLAdmin runs load after authentication and before looking up the requested view."""

    def setup(self, admin: Admin) -> None:
        self.admin = admin
        self.lock = asyncio.Lock()
        self.signature = None

    async def load(self, request: Request) -> None:
        async with self.lock:
            async with self.admin.session_maker() as session:
                signature = (await session.execute(SCHEMA)).all()
                if signature == self.signature:
                    return
                names = list(dict.fromkeys(row.relname for row in signature))
                connection = await session.connection()
                tables = await connection.run_sync(reflect_tables, names)
            register_views(self.admin, tables)
            self.signature = signature
