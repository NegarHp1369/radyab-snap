from secrets import token_urlsafe
from time import time
from uuid import uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.models import User
from app.settings import Settings

from .schemas import Identity, LoginInput, LoginResult

TOKEN_SECONDS = 1800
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
        algorithm="HS256",
    )
    return LoginResult(
        access_token=token,
        expires_in=TOKEN_SECONDS,
        user=Identity(id=account.id, display_name=account.display_name, role=account.role),
    )
