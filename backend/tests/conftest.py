import os

import pytest
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.settings import async_url


@pytest.fixture
def database_url():
    url = os.environ.get(
        "TEST_DATABASE_URL", "postgresql://radyab:radyab@127.0.0.1:5433/radyab_test"
    )
    db = make_url(url)
    if db.host not in ("127.0.0.1", "localhost", "::1", "db") or not (db.database or "").endswith(
        "_test"
    ):
        pytest.fail("Use a local PostgreSQL database with a _test suffix")
    return url


@pytest.fixture
async def conn(database_url):
    """Use a fresh transaction, even if an assertion fails."""
    engine = create_async_engine(async_url(database_url))
    try:
        async with engine.connect() as connection:
            tx = await connection.begin()
            try:
                yield connection
            finally:
                await tx.rollback()
    finally:
        await engine.dispose()
