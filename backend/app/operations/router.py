from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.accounts.dependencies import OperatorDep
from app.accounts.schemas import AccountError
from app.db import SessionDep
from app.pending import Pending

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


@router.post("/cases/{id}/accept", status_code=501)
async def accept_case(id: int) -> Pending:
    return Pending()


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
