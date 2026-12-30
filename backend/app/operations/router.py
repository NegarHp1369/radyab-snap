from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Path, Query, Response

from app.accounts.dependencies import OperatorDep
from app.accounts.schemas import AccountError
from app.db import SessionDep
from app.errors import private_validation
from app.pending import Pending

from .accept import INVALID_INPUT, AcceptBody, AcceptError, AcceptResult
from .accept import accept_case as claim_case
from .schemas import CaseFilters, CaseSummary
from .service import find_cases

router = APIRouter(tags=["Operator queue & notes"])


@router.get("/cases", responses={401: {"model": AccountError}, 403: {"model": AccountError}})
async def list_cases(
    filters: Annotated[CaseFilters, Query()],
    operator: OperatorDep,
    db: SessionDep,
    response: Response,
) -> list[CaseSummary]:
    response.headers["Cache-Control"] = "no-store"
    return await find_cases(db, operator, filters)


@router.post("/cases/{id}/request-operator", status_code=501)
async def request_operator(id: int) -> Pending:
    return Pending()


@router.post(
    "/cases/{id}/accept",
    responses={
        401: {"model": AcceptError, "description": "Invalid session"},
        403: {"model": AcceptError, "description": "Forbidden"},
        404: {"model": AcceptError, "description": "Case not found"},
        409: {"model": AcceptError, "description": "Case or idempotency key conflict"},
        422: {"model": AcceptError, "description": INVALID_INPUT},
    },
)
@private_validation(INVALID_INPUT)
async def accept_case(
    id: Annotated[int, Path(gt=0, lt=2**63)],
    operator: OperatorDep,
    db: SessionDep,
    response: Response,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    body: AcceptBody | None = None,
) -> AcceptResult:
    response.headers["Cache-Control"] = "no-store"
    return await claim_case(db, operator, id, idempotency_key, body)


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
