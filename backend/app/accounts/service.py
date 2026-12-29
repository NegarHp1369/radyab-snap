from datetime import UTC, datetime
from secrets import token_urlsafe
from time import time
from uuid import UUID, uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import HTTPException
from sqlalchemy import delete, exists, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.models import RevokedSession, Trip, User, Vehicle
from app.settings import Settings

from .schemas import Identity, LoginInput, LoginResult, Role, TripResult, TripVehicle

TOKEN_SECONDS = 1800
TOKEN_ALGORITHM = "HS256"
_hasher = PasswordHasher()
# Unknown users still go through the same expensive verification step.
_dummy_hash = _hasher.hash(token_urlsafe())


async def authenticate(
    db: AsyncSession, settings: Settings, credentials: LoginInput
) -> LoginResult:
    async with db.begin():
        account = (
            await db.execute(
                select(
                    User.id, User.display_name, User.role, User.password_hash, User.is_active
                ).where(User.username == credentials.username)
            )
        ).one_or_none()

    password_hash = account.password_hash if account else _dummy_hash
    try:
        await run_in_threadpool(
            _hasher.verify, password_hash, credentials.password.get_secret_value()
        )
    except (VerificationError, InvalidHashError):
        raise HTTPException(401, "Invalid credentials") from None
    if not account or not account.is_active:
        raise HTTPException(401, "Invalid credentials")

    now = int(time())
    token = jwt.encode(
        {
            "sub": str(account.id),
            "role": account.role,
            "iat": now,
            "exp": now + TOKEN_SECONDS,
            "jti": uuid4().hex,
        },
        settings.jwt_secret.get_secret_value(),
        algorithm=TOKEN_ALGORITHM,
    )
    return LoginResult(
        access_token=token,
        expires_in=TOKEN_SECONDS,
        user=Identity(id=account.id, display_name=account.display_name, role=account.role),
    )


def invalid_credentials() -> HTTPException:
    return HTTPException(
        401, "Invalid authentication credentials", headers={"WWW-Authenticate": "Bearer"}
    )


async def _active_session(
    db: AsyncSession, settings: Settings, token: str | None
) -> tuple[Identity, UUID, datetime]:
    if not token:
        raise invalid_credentials()
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=[TOKEN_ALGORITHM],
            options={"require": ["sub", "role", "iat", "exp", "jti"]},
        )
        user_id = int(claims["sub"])
        jti = UUID(str(claims["jti"]))
        expires_at = datetime.fromtimestamp(claims["exp"], UTC)
    except (jwt.InvalidTokenError, ValueError, TypeError, OverflowError, OSError):
        raise invalid_credentials() from None
    if not 0 < user_id < 2**63 or str(user_id) != claims["sub"]:
        raise invalid_credentials()

    row = (
        await db.execute(
            select(User.id, User.display_name, User.role).where(
                User.id == user_id,
                User.is_active.is_(True),
                ~exists().where(RevokedSession.jti == jti),
            )
        )
    ).one_or_none()
    if row is None or row.role != claims["role"]:
        raise invalid_credentials()
    return Identity(id=row.id, display_name=row.display_name, role=row.role), jti, expires_at


async def resolve_identity(db: AsyncSession, settings: Settings, token: str | None) -> Identity:
    async with db.begin():
        user, _, _ = await _active_session(db, settings, token)
    return user


async def revoke_session(db: AsyncSession, settings: Settings, token: str | None) -> None:
    async with db.begin():
        _, jti, expires_at = await _active_session(db, settings, token)
        await db.execute(
            delete(RevokedSession).where(RevokedSession.expires_at <= datetime.now(UTC))
        )
        await db.execute(
            insert(RevokedSession).values(jti=jti, expires_at=expires_at).on_conflict_do_nothing()
        )


def require_role(user: Identity, role: Role) -> Identity:
    if user.role != role:
        raise HTTPException(403, "Forbidden")
    return user


async def passenger_trips(db: AsyncSession, passenger: Identity) -> list[TripResult]:
    statement = (
        select(
            Trip.id,
            Trip.origin,
            Trip.destination,
            Trip.ended_at,
            Vehicle.plate,
            Vehicle.model,
            Vehicle.color,
        )
        .join(Vehicle, Vehicle.id == Trip.vehicle_id)
        .where(Trip.passenger_id == passenger.id)
        .order_by(Trip.ended_at.desc(), Trip.id.desc())
    )
    async with db.begin():
        rows = (await db.execute(statement)).all()
    return [
        TripResult(
            id=row.id,
            origin=row.origin,
            destination=row.destination,
            ended_at=row.ended_at,
            vehicle=TripVehicle(plate=row.plate, model=row.model, color=row.color),
        )
        for row in rows
    ]
