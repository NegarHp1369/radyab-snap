from fastapi import APIRouter

from app.pending import Pending

router = APIRouter(tags=["Reservations & delivery"])


@router.post("/items/{id}/reservations", status_code=501)
async def reserve_item(id: int) -> Pending:
    return Pending()


@router.post("/reservations/{id}/cancel", status_code=501)
async def cancel_reservation(id: int) -> Pending:
    return Pending()


@router.post("/reservations/{id}/deliver", status_code=501)
async def deliver_item(id: int) -> Pending:
    return Pending()


@router.post("/cases/{id}/close", status_code=501)
async def close_case(id: int) -> Pending:
    return Pending()


@router.get("/cases/{id}/events", status_code=501)
async def list_case_events(id: int) -> Pending:
    return Pending()
