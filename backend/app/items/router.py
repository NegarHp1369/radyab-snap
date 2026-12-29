from fastapi import APIRouter, Response

from app.accounts.dependencies import OperatorDep
from app.db import SessionDep
from app.errors import private_validation
from app.pending import Pending

from .schemas import DriverReportCreate, DriverReportResult, ItemError, VehicleResult
from .service import create_driver_report as record_driver_report
from .service import list_vehicles as fetch_vehicles

router = APIRouter(tags=["Found items"])
INVALID_DRIVER_REPORT_INPUT = "Invalid driver report input"


@router.get(
    "/vehicles",
    responses={
        401: {"model": ItemError, "description": "Invalid session"},
        403: {"model": ItemError, "description": "Operators only"},
    },
)
async def list_vehicles(
    operator: OperatorDep, db: SessionDep, response: Response
) -> list[VehicleResult]:
    del operator
    response.headers["Cache-Control"] = "no-store"
    return await fetch_vehicles(db)


@router.post(
    "/driver-reports",
    status_code=201,
    responses={
        401: {"model": ItemError, "description": "Invalid session"},
        403: {"model": ItemError, "description": "Operators only"},
        404: {"model": ItemError, "description": "Vehicle not found"},
        409: {"model": ItemError, "description": "Tracking code conflict"},
        422: {"model": ItemError, "description": INVALID_DRIVER_REPORT_INPUT},
    },
)
@private_validation(INVALID_DRIVER_REPORT_INPUT)
async def create_driver_report(
    payload: DriverReportCreate,
    operator: OperatorDep,
    db: SessionDep,
    response: Response,
) -> DriverReportResult:
    response.headers["Cache-Control"] = "no-store"
    return await record_driver_report(db, operator, payload)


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
