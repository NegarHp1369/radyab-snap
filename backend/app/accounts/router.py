from fastapi import APIRouter, Request, Response

from app.db import SessionDep
from app.errors import private_validation

from .dependencies import BearerDep, CurrentUserDep, PassengerDep
from .schemas import AccountError, Identity, LoginInput, LoginResult, LogoutResult, TripResult
from .service import authenticate, passenger_trips, revoke_session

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


@router.post(
    "/auth/logout", responses={401: {"model": AccountError, "description": "Invalid session"}}
)
async def logout(
    request: Request, response: Response, db: SessionDep, bearer: BearerDep
) -> LogoutResult:
    await revoke_session(db, request.app.state.settings, bearer.credentials if bearer else None)
    response.headers["Cache-Control"] = "no-store"
    return LogoutResult()


@router.get("/me", responses={401: {"model": AccountError, "description": "Invalid session"}})
async def current_user(user: CurrentUserDep, response: Response) -> Identity:
    response.headers["Cache-Control"] = "no-store"
    return user


@router.get(
    "/trips",
    responses={
        401: {"model": AccountError, "description": "Invalid session"},
        403: {"model": AccountError, "description": "Passengers only"},
    },
)
async def list_trips(
    passenger: PassengerDep, db: SessionDep, response: Response
) -> list[TripResult]:
    response.headers["Cache-Control"] = "no-store"
    return await passenger_trips(db, passenger)
