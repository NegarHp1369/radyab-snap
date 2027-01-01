from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Path, Query, Response

from app.accounts.dependencies import CurrentUserDep, PassengerDep
from app.accounts.schemas import AccountError
from app.db import SessionDep
from app.errors import private_validation

from .schemas import (
    CaseDetailResult,
    ChatInput,
    MessageResult,
    OpenCase,
    OpenedCase,
    RetryInput,
    RetryResult,
)
from .service import get_case_detail, list_case_messages, open_case, post_message, retry_message

router = APIRouter(tags=["Cases & messages"])


ERRORS = {code: {"model": AccountError} for code in (401, 403, 404, 409, 422)}
INVALID = "Invalid chat input"


@router.post("/cases", status_code=201, responses=ERRORS)
@private_validation(INVALID)
async def create_case(
    payload: OpenCase,
    user: PassengerDep,
    db: SessionDep,
    response: Response,
    key: Annotated[UUID | None, Header(alias="Idempotency-Key")] = None,
) -> OpenedCase:
    if key is not None and key != payload.client_message_id:
        raise HTTPException(422, INVALID)
    response.headers["Cache-Control"] = "no-store"
    return await open_case(db, user, payload)


@router.get("/cases/{id}", response_model=CaseDetailResult)
async def get_case(
    id: int,
    db: SessionDep,
    user: CurrentUserDep,
    response: Response,
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return await get_case_detail(db, id, user)


@router.get("/cases/{id}/messages", response_model=list[MessageResult])
async def list_messages(
    id: int,
    db: SessionDep,
    user: CurrentUserDep,
    response: Response,
    after: int = Query(default=0, ge=0),
) -> list[MessageResult]:
    response.headers["Cache-Control"] = "no-store"
    return await list_case_messages(db, id, after, user)


@router.post("/cases/{id}/messages", responses=ERRORS)
@private_validation(INVALID)
async def send_message(
    id: Annotated[int, Path(gt=0, lt=2**63)],
    payload: ChatInput,
    user: CurrentUserDep,
    db: SessionDep,
    response: Response,
) -> MessageResult:
    response.headers["Cache-Control"] = "no-store"
    return await post_message(db, id, user, payload)


@router.post("/cases/{id}/messages/{message_id}/retry", status_code=202, responses=ERRORS)
@private_validation(INVALID)
async def retry_reply(
    id: Annotated[int, Path(gt=0, lt=2**63)],
    message_id: Annotated[int, Path(gt=0, lt=2**63)],
    key: Annotated[UUID, Header(alias="Idempotency-Key")],
    user: PassengerDep,
    db: SessionDep,
    response: Response,
    body: RetryInput | None = None,
) -> RetryResult:
    response.headers["Cache-Control"] = "no-store"
    return await retry_message(db, id, message_id, user, key)
