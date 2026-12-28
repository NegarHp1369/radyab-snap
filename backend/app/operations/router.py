from fastapi import APIRouter

from app.pending import Pending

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


@router.get("/cases/{id}/notes", status_code=501)
async def list_notes(id: int) -> Pending:
    return Pending()


@router.post("/cases/{id}/notes", status_code=501)
async def create_note(id: int) -> Pending:
    return Pending()
