from fastapi import APIRouter

from app.pending import Pending

router = APIRouter(tags=["Found items"])


@router.get("/vehicles", status_code=501)
async def list_vehicles() -> Pending:
    return Pending()


@router.post("/driver-reports", status_code=501)
async def create_driver_report() -> Pending:
    return Pending()


@router.patch("/driver-reports/{id}", status_code=501)
async def update_driver_report(id: int) -> Pending:
    return Pending()


@router.get("/items", status_code=501)
async def list_items(
    tracking_code: str | None = None,
    vehicle_id: int | None = None,
    kind: str | None = None,
    status: str | None = None,
) -> Pending:
    return Pending()


@router.get("/items/{id}", status_code=501)
async def get_item(id: int) -> Pending:
    return Pending()


@router.get("/items/{id}/matches", status_code=501)
async def list_matches(id: int) -> Pending:
    return Pending()


@router.post("/items/{id}/merge", status_code=501)
async def merge_item(id: int) -> Pending:
    return Pending()
