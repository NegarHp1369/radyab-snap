from typing import Annotated

from fastapi import APIRouter, Path, Response

from app.accounts.dependencies import OperatorDep
from app.db import SessionDep
from app.errors import private_validation
from app.pending import Pending

from . import service
from .schemas import NoteCreate, NoteError, NoteResult

CaseId = Annotated[int, Path(gt=0, lt=2**63)]
INVALID_NOTE_INPUT = "Invalid note input"
NOTE_ERRORS = {
    401: {"model": NoteError, "description": "Invalid session"},
    403: {"model": NoteError, "description": "Operators only"},
    404: {"model": NoteError, "description": "Case not found"},
    422: {"model": NoteError, "description": INVALID_NOTE_INPUT},
}

router = APIRouter(tags=["Operator queue & notes"])


@router.get("/cases", status_code=501)
async def list_cases(
    status: str | None = None, mine: bool = False, q: str | None = None
) -> Pending:
    return Pending()


@router.post("/cases/{id}/request-operator", status_code=501)
async def request_operator(id: int) -> Pending:
    return Pending()


@router.post("/cases/{id}/accept", status_code=501)
async def accept_case(id: int) -> Pending:
    return Pending()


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
    return await service.list_notes(db, operator, id)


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
    return await service.create_note(db, operator, id, payload)
