from fastapi import APIRouter, Request, Response

from app.db import SessionDep
from app.errors import private_validation
from app.pending import Pending

from .dependencies import CurrentUserDep
from .schemas import AccountError, Identity, LoginInput, LoginResult
from .service import authenticate

router = APIRouter(tags=["Accounts & trips"])
INVALID_LOGIN_INPUT = "Invalid login input"


@router.post(
    "/auth/login",
    responses={
        401: {"model": AccountError, "description": "Invalid credentials"},
        422: {"model": AccountError, "description": INVALID_LOGIN_INPUT},
    },
)
@private_validation(INVALID_LOGIN_INPUT)
async def login(
    credentials: LoginInput,
    request: Request,
    response: Response,
    db: SessionDep,
) -> LoginResult:
    response.headers["Cache-Control"] = "no-store"
    return await authenticate(db, request.app.state.settings, credentials)


@router.post("/auth/logout", status_code=501)
async def logout() -> Pending:
    return Pending()


@router.get("/me", responses={401: {"model": AccountError, "description": "Invalid session"}})
async def current_user(user: CurrentUserDep, response: Response) -> Identity:
    response.headers["Cache-Control"] = "no-store"
    return user


@router.get("/trips", status_code=501)
async def list_trips() -> Pending:
    return Pending()
