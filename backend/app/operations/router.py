from uuid import UUID

from fastapi import APIRouter, Header
from pydantic import BaseModel

from app.accounts.dependencies import OperatorDep, PassengerDep
from app.db import SessionDep
from app.pending import Pending

from .service import accept_case as accept_case_service
from .service import request_operator as request_operator_service

router = APIRouter(tags=["Operator queue & notes"])


class RequestOperatorResult(BaseModel):
    case_id: int
    status: str


class AcceptCaseResult(BaseModel):
    case_id: int
    status: str
    operator_id: int


@router.get("/cases", status_code=501)
async def list_cases(
    status: str | None = None, mine: bool = False, q: str | None = None
) -> Pending:
    return Pending()


@router.post("/cases/{id}/request-operator", response_model=RequestOperatorResult)
async def request_operator(
    id: int,
    db: SessionDep,
    user: PassengerDep,
    idempotency_key: UUID = Header(alias="Idempotency-Key"),  # noqa: B008
) -> dict:
    return await request_operator_service(db, id, user, idempotency_key)


@router.post("/cases/{id}/accept", response_model=AcceptCaseResult)
async def accept_case(
    id: int,
    db: SessionDep,
    user: OperatorDep,
    idempotency_key: UUID = Header(alias="Idempotency-Key"),  # noqa: B008
) -> dict:
    return await accept_case_service(db, id, user, idempotency_key)


@router.get("/operators", status_code=501)
async def list_operators() -> Pending:
    return Pending()


@router.post("/cases/{id}/transfer", status_code=501)
async def transfer_case(id: int) -> Pending:
    return Pending()


@router.get("/cases/{id}/notes", status_code=501)
async def list_notes(id: int) -> Pending:
    return Pending()


@router.post("/cases/{id}/notes", status_code=501)
async def create_note(id: int) -> Pending:
    return Pending()
