from fastapi import APIRouter, Query, Response

from app.accounts.dependencies import CurrentUserDep
from app.db import SessionDep
from app.pending import Pending

from .schemas import CaseDetailResult, MessageResult
from .service import get_case_detail, list_case_messages

router = APIRouter(tags=["Cases & messages"])


@router.post("/cases", status_code=501)
async def create_case() -> Pending:
    return Pending()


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
