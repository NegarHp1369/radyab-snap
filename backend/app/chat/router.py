from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Response

from app.accounts.dependencies import CurrentUserDep, PassengerDep
from app.accounts.schemas import AccountError
from app.db import SessionDep
from app.errors import private_validation
from app.pending import Pending

from .schemas import CaseDetailResult, MessageResult, OpenCase, OpenedCase
from .service import get_case_detail, list_case_messages, open_case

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
) -> list[dict]:
    response.headers["Cache-Control"] = "no-store"
    return await list_case_messages(db, id, after, user)


@router.post("/cases/{id}/messages", status_code=501)
async def send_message(id: int) -> Pending:
    return Pending()


@router.post("/cases/{id}/messages/{message_id}/retry", status_code=501)
async def retry_reply(id: int, message_id: int) -> Pending:
    return Pending()
