from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Path, Query, Response

from app.accounts.dependencies import OperatorDep, PassengerDep
from app.accounts.schemas import AccountError
from app.db import SessionDep
from app.errors import private_validation

from .accept import INVALID_INPUT, AcceptBody, AcceptError, AcceptResult
from .accept import accept_case as claim_case
from .schemas import (
    CaseFilters,
    CaseSummary,
    HandoffBody,
    NoteCreate,
    NoteError,
    NoteResult,
    RequestOperatorResult,
)
from .service import create_note as create_note_service
from .service import find_cases
from .service import list_notes as list_notes_service
from .service import request_operator as request_operator_service
from .transfer import TransferInput, TransferResult, TransferTarget, eligible_operators
from .transfer import transfer_case as transfer_case_service

CaseId = Annotated[int, Path(gt=0, lt=2**63)]
INVALID_NOTE_INPUT = "Invalid note input"
NOTE_ERRORS = {
    401: {"model": NoteError, "description": "Invalid session"},
    403: {"model": NoteError, "description": "Operators only"},
    404: {"model": NoteError, "description": "Case not found"},
    422: {"model": NoteError, "description": INVALID_NOTE_INPUT},
}

router = APIRouter(tags=["Operator queue & notes"])


@router.get(
    "/cases",
    responses={
        200: {
            "headers": {
                "Case-Snapshot": {
                    "description": "PostgreSQL snapshot for the versioned case list",
                    "schema": {"type": "string"},
                },
            },
        },
        401: {"model": AccountError},
        403: {"model": AccountError},
    },
    response_model_exclude_unset=True,
)
async def list_cases(
    filters: Annotated[CaseFilters, Query()],
    operator: OperatorDep,
    db: SessionDep,
    response: Response,
    prefer: Annotated[str, Header()] = "",
) -> list[CaseSummary]:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Vary"] = "Prefer"
    include_version = "include-case-version" in {
        preference.strip().lower() for preference in prefer.split(",")
    }
    rows, snapshot = await find_cases(db, operator, filters, include_version=include_version)
    if snapshot is not None:
        response.headers["Preference-Applied"] = "include-case-version"
        response.headers["Case-Snapshot"] = snapshot
    return rows


@router.post(
    "/cases/{id}/request-operator",
    responses={code: {"model": AccountError} for code in (401, 403, 404, 409, 422)},
)
@private_validation("Invalid operator request")
async def request_operator(
    id: Annotated[int, Path(gt=0, lt=2**63)],
    db: SessionDep,
    user: PassengerDep,
    response: Response,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    body: HandoffBody | None = None,
) -> RequestOperatorResult:
    response.headers["Cache-Control"] = "no-store"
    return await request_operator_service(db, id, user, idempotency_key, body)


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


@router.get("/operators", responses={401: {"model": AccountError}, 403: {"model": AccountError}})
async def list_operators(
    operator: OperatorDep, db: SessionDep, response: Response
) -> list[TransferTarget]:
    response.headers["Cache-Control"] = "no-store"
    return await eligible_operators(db, operator)


@router.post(
    "/cases/{id}/transfer",
    responses={code: {"model": AccountError} for code in (401, 403, 404, 409, 422)},
)
@private_validation("Invalid transfer input")
async def transfer_case(
    id: CaseId,
    operator: OperatorDep,
    db: SessionDep,
    response: Response,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    payload: TransferInput,
) -> TransferResult:
    response.headers["Cache-Control"] = "no-store"
    return await transfer_case_service(db, operator, id, idempotency_key, payload)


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
