"""Shared authentication and role checks for business routes."""

from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.db import SessionDep

from .schemas import Identity
from .service import require_role, resolve_identity

BearerDep = Annotated[
    HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False, bearerFormat="JWT"))
]


async def get_current_user(request: Request, db: SessionDep, bearer: BearerDep) -> Identity:
    return await resolve_identity(
        db, request.app.state.settings, bearer.credentials if bearer else None
    )


CurrentUserDep = Annotated[Identity, Depends(get_current_user)]


async def require_passenger(user: CurrentUserDep) -> Identity:
    return require_role(user, "passenger")


async def require_operator(user: CurrentUserDep) -> Identity:
    return require_role(user, "operator")


PassengerDep = Annotated[Identity, Depends(require_passenger)]
OperatorDep = Annotated[Identity, Depends(require_operator)]
