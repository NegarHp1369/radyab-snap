from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.pending import Pending

from .schemas import LoginInput, LoginResult
from .service import authenticate

router = APIRouter(tags=["Accounts & trips"])


@router.post(
    "/auth/login",
    responses={
        401: {"description": "Invalid credentials"},
        422: {"description": "Invalid login input"},
    },
)
async def login(
    credentials: LoginInput,
    request: Request,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_session)],
) -> LoginResult:
    response.headers["Cache-Control"] = "no-store"
    return await authenticate(db, request.app.state.settings, credentials)


@router.post("/auth/logout", status_code=501)
async def logout() -> Pending:
    return Pending()


@router.get("/me", status_code=501)
async def current_user() -> Pending:
    return Pending()


@router.get("/trips", status_code=501)
async def list_trips() -> Pending:
    return Pending()
