"""Create the local development scenario in a single transaction."""

import argparse
import asyncio
from datetime import UTC, datetime, timedelta
from getpass import getpass
from uuid import uuid4

from argon2 import PasswordHasher
from sqlalchemy import insert, select, text
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from app.models import Case, DriverReport, Item, Message, Trip, User, Vehicle
from app.settings import Settings, async_url

ACCOUNTS = {
    "passenger1": ("سارا", "passenger"),
    "passenger2": ("امیر", "passenger"),
    "operator1": ("ندا", "operator"),
    "operator2": ("آرمان", "operator"),
}
VEHICLES = {"DEMO-01": ("پژو ۲۰۶", "سفید"), "DEMO-02": ("تیبا", "نقره‌ای")}
START = datetime(2026, 1, 10, 9, tzinfo=UTC)


def local_database(settings: Settings) -> URL:
    url = async_url(settings.database_url)
    if (
        settings.preview_only
        or url.host not in {"127.0.0.1", "localhost", "::1"}
        or url.database != "radyab"
        or url.query
    ):
        raise ValueError("Only the local radyab development database is allowed")
    return url


async def seed(conn: AsyncConnection, password: str, *, reset: bool = False) -> bool:
    """Caller owns the transaction. Serialize initialisation and reset."""
    if not password.strip():
        raise ValueError("A non-empty demo password is required")
    await conn.execute(text("LOCK TABLE users, vehicles, items IN SHARE ROW EXCLUSIVE MODE"))
    users = set(await conn.scalars(select(User.username)))
    plates = set(await conn.scalars(select(Vehicle.plate)))
    if users or plates or reset or await conn.scalar(select(Item.id).limit(1)):
        if users != ACCOUNTS.keys() or plates != VEHICLES.keys():
            raise ValueError("Refusing to change a database with unknown accounts or vehicles")
        if not reset:
            return False
        await conn.execute(
            text("""
            TRUNCATE chat_summaries, ai_requests, messages, case_events, internal_notes,
                     reservations, driver_reports, items, cases, trips, vehicles, users
            RESTART IDENTITY
        """)
        )

    hasher = PasswordHasher()
    ids = {}
    for username, (name, role) in ACCOUNTS.items():
        ids[username] = await conn.scalar(
            insert(User).returning(User.id),
            dict(
                username=username, display_name=name, role=role, password_hash=hasher.hash(password)
            ),
        )
    first, second = [
        await conn.scalar(
            insert(Vehicle).returning(Vehicle.id), dict(plate=plate, model=model, color=color)
        )
        for plate, (model, color) in VEHICLES.items()
    ]
    # Four independent AI chats and one assigned case for the operator panel.
    trips = [
        ("passenger1", first, "آزادی", "ونک", "earbud_case", "کیس سفید هندزفری‌ام جا مانده."),
        ("passenger2", first, "ونک", "تجریش", "earbud_case", "کیس هندزفری را روی صندلی جا گذاشتم."),
        ("passenger1", second, "انقلاب", "ولیعصر", "wallet", "کیف پولم در ماشین مانده."),
        ("passenger2", second, "ولیعصر", "هفت تیر", "phone", "گوشی‌ام را پیدا نمی‌کنم."),
        ("passenger1", second, "هفت تیر", "مطهری", "keys", "دسته‌کلیدم در خودرو جا مانده."),
    ]
    for number, (account, car, origin, destination, kind, body) in enumerate(trips, 1):
        passenger = ids[account]
        trip = await conn.scalar(
            insert(Trip).returning(Trip.id),
            dict(
                passenger_id=passenger,
                vehicle_id=car,
                origin=origin,
                destination=destination,
                ended_at=START + timedelta(hours=number),
            ),
        )
        assigned = number == 5
        case = await conn.scalar(
            insert(Case).returning(Case.id),
            dict(
                trip_id=trip,
                tracking_code=f"C-{number:02}",
                kind=kind,
                chat_version=1,
                status="in_progress" if assigned else "ai_active",
                operator_id=ids["operator1"] if assigned else None,
            ),
        )
        await conn.execute(
            insert(Message).values(finished_at=text("now()")),
            dict(
                case_id=case,
                author_id=passenger,
                sender="passenger",
                seq_no=1,
                client_message_id=uuid4(),
                body=body,
                status="complete",
            ),
        )

    # Start before the merge so the team can exercise F-71 + F-82.
    for code, car, mark, hour in [
        ("F-71", first, "خراش کوچک کنار لولا", 2),
        ("F-82", first, "خط باریک روی لولا", 2),
        ("F-93", second, "برچسب آبی زیر قاب", 5),
    ]:
        item = await conn.scalar(insert(Item).returning(Item.id))
        await conn.execute(
            insert(DriverReport),
            dict(
                tracking_code=code,
                item_id=item,
                vehicle_id=car,
                recorded_by=ids["operator1"],
                kind="earbud_case",
                description="کیس سفید هندزفری",
                found_location="صندلی عقب",
                found_at=START + timedelta(hours=hour, minutes=10),
                private_mark=mark,
            ),
        )
    return True


async def run(url: URL, password: str, reset: bool) -> None:
    engine = create_async_engine(url, hide_parameters=True)
    try:
        async with engine.begin() as conn:
            changed = await seed(conn, password, reset=reset)
    finally:
        await engine.dispose()
    print("Demo data created." if changed else "Already seeded. No changes made.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reset", action="store_true", help="Replace all local demo data")
    args = parser.parse_args()
    url = local_database(Settings())
    if args.reset and input("Replace ALL data in local radyab? Type RESET: ") != "RESET":
        raise SystemExit("Reset cancelled")
    password = getpass("Local demo password for all four accounts: ")
    asyncio.run(run(url, password, args.reset))


if __name__ == "__main__":
    main()
