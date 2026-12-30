from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Path, Query, Response
from pydantic import BaseModel

from app.accounts.dependencies import OperatorDep, PassengerDep
from app.accounts.schemas import AccountError
from app.db import SessionDep
from app.errors import private_validation
from app.pending import Pending

from .accept import INVALID_INPUT, AcceptBody, AcceptError, AcceptResult
from .accept import accept_case as claim_case
from .schemas import CaseFilters, CaseSummary, NoteCreate, NoteError, NoteResult
from .service import create_note as create_note_service
from .service import find_cases
from .service import list_notes as list_notes_service
from .service import request_operator as request_operator_service

CaseId = Annotated[int, Path(gt=0, lt=2**63)]
INVALID_NOTE_INPUT = "Invalid note input"
NOTE_ERRORS = {
    401: {"model": NoteError, "description": "Invalid session"},
    403: {"model": NoteError, "description": "Operators only"},
    404: {"model": NoteError, "description": "Case not found"},
    422: {"model": NoteError, "description": INVALID_NOTE_INPUT},
}

router = APIRouter(tags=["Operator queue & notes"])


class RequestOperatorResult(BaseModel):
    case_id: int
    status: str


@router.get("/cases", responses={401: {"model": AccountError}, 403: {"model": AccountError}})
async def list_cases(
    filters: Annotated[CaseFilters, Query()],
    operator: OperatorDep,
    db: SessionDep,
    response: Response,
) -> list[CaseSummary]:
    response.headers["Cache-Control"] = "no-store"
    return await find_cases(db, operator, filters)


@router.post("/cases/{id}/request-operator", response_model=RequestOperatorResult)
async def request_operator(
    id: int,
    db: SessionDep,
    user: PassengerDep,
    idempotency_key: UUID = Header(alias="Idempotency-Key"),  # noqa: B008
) -> dict:
    return await request_operator_service(db, id, user, idempotency_key)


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


@router.get("/cases/{id}/notes", responses=NOTE_ERRORS)
@private_validation(INVALID_NOTE_INPUT)
async def list_notes(
    id: CaseId, operator: OperatorDep, db: SessionDep, response: Response
) -> list[NoteResult]:
    response.headers["Cache-Control"] = "no-store"
    return await list_notes_service(db, operator, id)


@router.post(
    "/cases/{id}/notes",
    responses={
        **NOTE_ERRORS,
        409: {"model": NoteError, "description": "Note identifier already used"},
        503: {"model": NoteError, "description": "Could not store note"},
    },
)
@private_validation(INVALID_NOTE_INPUT)
async def create_note(
    id: CaseId, payload: NoteCreate, operator: OperatorDep, db: SessionDep, response: Response
) -> NoteResult:
    response.headers["Cache-Control"] = "no-store"
    return await create_note_service(db, operator, id, payload)
