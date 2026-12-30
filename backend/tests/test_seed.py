import pytest
from argon2 import PasswordHasher
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.seed import local_database, seed
from app.settings import Settings


async def test_seed_twice_keeps_original_rows(conn: AsyncConnection) -> None:
    assert await seed(conn, "synthetic-test")
    hashes = dict((await conn.execute(text("SELECT username, password_hash FROM users"))).all())
    assert not await seed(conn, "different-test")
    assert hashes == dict(
        (await conn.execute(text("SELECT username, password_hash FROM users"))).all()
    )
    assert len(set(hashes.values())) == 4
    assert PasswordHasher().verify(hashes["passenger1"], "synthetic-test")
    for table, expected in {
        "users": 4,
        "vehicles": 2,
        "trips": 5,
        "cases": 5,
        "messages": 5,
        "items": 3,
        "driver_reports": 3,
    }.items():
        assert await conn.scalar(text(f"SELECT count(*) FROM {table}")) == expected


async def test_scenarios_and_reset(conn: AsyncConnection) -> None:
    await seed(conn, "synthetic-test")
    claims = (
        await conn.execute(
            text("""
        SELECT count(distinct t.passenger_id), count(distinct t.vehicle_id)
        FROM cases c JOIN trips t ON c.trip_id = t.id WHERE c.kind = 'earbud_case'
    """)
        )
    ).one()
    assert claims == (2, 1)
    assert await conn.scalar(text("SELECT count(*) FROM cases WHERE status='ai_active'")) == 4
    assert (
        await conn.scalar(
            text("""
        SELECT username FROM users JOIN cases ON users.id=operator_id WHERE tracking_code='C-05'
    """)
        )
        == "operator1"
    )
    reports = dict(
        (await conn.execute(text("SELECT tracking_code, vehicle_id FROM driver_reports"))).all()
    )
    assert reports["F-71"] == reports["F-82"] != reports["F-93"]
    await conn.execute(text("UPDATE messages SET body='changed'"))
    assert await seed(conn, "new-demo", reset=True)
    assert await conn.scalar(text("SELECT count(*) FROM messages WHERE body != 'changed'")) == 5
    assert PasswordHasher().verify(
        await conn.scalar(text("SELECT password_hash FROM users LIMIT 1")), "new-demo"
    )


@pytest.mark.parametrize("reset", [False, True])
async def test_protect_unrelated_data(conn: AsyncConnection, reset: bool) -> None:
    await conn.execute(
        text("INSERT INTO vehicles (plate,model,color) VALUES ('other','car','red')")
    )
    with pytest.raises(ValueError, match="unknown"):
        await seed(conn, "synthetic-test", reset=reset)
    assert await conn.scalar(text("SELECT plate FROM vehicles")) == "other"


@pytest.mark.parametrize(
    "target",
    [
        "db.example.invalid/radyab",
        "localhost/radyab_test",
        "localhost/radyab?host=other",
    ],
)
def test_refuse_unsafe_targets(target: str) -> None:
    with pytest.raises(ValueError, match="local"):
        local_database(Settings(database_url=f"postgresql://{target}", preview_only=False))


def test_refuse_preview() -> None:
    with pytest.raises(ValueError, match="local"):
        local_database(Settings(database_url="postgresql://localhost/radyab", preview_only=True))
