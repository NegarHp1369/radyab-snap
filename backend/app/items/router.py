from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Path, Query, Response

from app.accounts.dependencies import OperatorDep
from app.db import SessionDep
from app.errors import private_validation

from .merge import merge_items
from .schemas import (
    DriverReportCreate,
    DriverReportResult,
    DriverReportUpdate,
    DriverReportUpdateResult,
    ItemDetail,
    ItemError,
    ItemFilters,
    ItemMatch,
    ItemSummary,
    MergeItemInput,
    MergeItemResult,
    VehicleResult,
)
from .service import create_driver_report as record_driver_report
from .service import get_item as fetch_item
from .service import list_vehicles as fetch_vehicles
from .service import match_cases, search_items
from .service import update_driver_report as revise_driver_report

router = APIRouter(tags=["Found items"])
INVALID_DRIVER_REPORT_INPUT = "Invalid driver report input"
INVALID_MERGE_INPUT = "Invalid merge input"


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


@router.patch(
    "/driver-reports/{id}",
    responses={
        401: {"model": ItemError, "description": "Invalid session"},
        403: {"model": ItemError, "description": "Operators only"},
        404: {"model": ItemError, "description": "Report or vehicle not found"},
        422: {"model": ItemError, "description": INVALID_DRIVER_REPORT_INPUT},
    },
)
@private_validation(INVALID_DRIVER_REPORT_INPUT)
async def update_driver_report(
    id: Annotated[int, Path(gt=0, lt=2**63)],
    payload: DriverReportUpdate,
    operator: OperatorDep,
    db: SessionDep,
    response: Response,
) -> DriverReportUpdateResult:
    del operator
    response.headers["Cache-Control"] = "no-store"
    return await revise_driver_report(db, id, payload)


@router.get(
    "/items",
    responses={
        401: {"model": ItemError, "description": "Invalid session"},
        403: {"model": ItemError, "description": "Operators only"},
    },
)
async def list_items(
    filters: Annotated[ItemFilters, Query()],
    operator: OperatorDep,
    db: SessionDep,
    response: Response,
) -> list[ItemSummary]:
    del operator
    response.headers["Cache-Control"] = "no-store"
    return await search_items(db, filters)


@router.get(
    "/items/{id}",
    responses={
        401: {"model": ItemError, "description": "Invalid session"},
        403: {"model": ItemError, "description": "Operators only"},
        404: {"model": ItemError, "description": "Item not found"},
    },
)
async def get_item(
    id: Annotated[int, Path(gt=0, lt=2**63)],
    operator: OperatorDep,
    db: SessionDep,
    response: Response,
) -> ItemDetail:
    response.headers["Cache-Control"] = "no-store"
    return await fetch_item(db, id, operator.id)


@router.get(
    "/items/{id}/matches",
    responses={
        401: {"model": ItemError, "description": "Invalid session"},
        403: {"model": ItemError, "description": "Operators only"},
        404: {"model": ItemError, "description": "Item not found"},
    },
)
async def list_matches(
    id: Annotated[int, Path(gt=0, lt=2**63)],
    operator: OperatorDep,
    db: SessionDep,
    response: Response,
) -> list[ItemMatch]:
    del operator
    response.headers["Cache-Control"] = "no-store"
    return await match_cases(db, id)


@router.post(
    "/items/{id}/merge",
    responses={
        401: {"model": ItemError, "description": "Invalid session"},
        403: {"model": ItemError, "description": "Operators only"},
        404: {"model": ItemError, "description": "Item not found"},
        409: {"model": ItemError, "description": "Item, reservation or request conflict"},
        422: {"model": ItemError, "description": INVALID_MERGE_INPUT},
    },
)
@private_validation(INVALID_MERGE_INPUT)
async def merge_item(
    id: Annotated[int, Path(gt=0, lt=2**63)],
    payload: MergeItemInput,
    operator: OperatorDep,
    db: SessionDep,
    response: Response,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> MergeItemResult:
    response.headers["Cache-Control"] = "no-store"
    return await merge_items(db, operator, id, idempotency_key, payload)
