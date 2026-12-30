from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Path, Response

from app.accounts.dependencies import OperatorDep
from app.db import SessionDep
from app.errors import private_validation
from app.pending import Pending

from .accept import INVALID_INPUT, AcceptBody, AcceptError, AcceptResult
from .accept import accept_case as claim_case

router = APIRouter(tags=["Operator queue & notes"])


@router.get("/cases", status_code=501)
async def list_cases(
    status: str | None = None, mine: bool = False, q: str | None = None
) -> Pending:
    return Pending()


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
