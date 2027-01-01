from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Header, Path, Response

from app.accounts.dependencies import OperatorDep
from app.db import SessionDep
from app.errors import private_validation

from .cancel_schemas import CancellationError, CancelReservationInput, CancelReservationResult
from .cancellation import cancel_reservation as cancel_reservation_service
from .closure import close_case as close_case_service
from .closure_schemas import CloseCaseInput, CloseCaseResult
from .delivery import deliver_item as deliver_item_service
from .delivery_schemas import DeliverItemInput, DeliverItemResult
from .event_schemas import CaseEventResult
from .events import list_case_events as list_case_events_service
from .schemas import ReservationError, ReserveItemInput, ReserveItemResult
from .service import reserve_item as reserve_item_service

router = APIRouter(tags=["Reservations & delivery"])
INVALID_INPUT = "Invalid reservation input"
INVALID_CANCELLATION_INPUT = "Invalid cancellation input"
INVALID_DELIVERY_INPUT = "Invalid delivery input"
INVALID_CLOSURE_INPUT = "Invalid case closure input"
INVALID_CASE_ID = "Invalid case ID"


@router.post(
    "/items/{id}/reservations",
    status_code=201,
    responses={
        401: {"model": ReservationError, "description": "Invalid session"},
        403: {"model": ReservationError, "description": "Assigned operator required"},
        404: {"model": ReservationError, "description": "Item or case not found"},
        409: {"model": ReservationError, "description": "State, version or idempotency conflict"},
        422: {"model": ReservationError, "description": INVALID_INPUT},
    },
)
@private_validation(INVALID_INPUT)
async def reserve_item(
    id: Annotated[int, Path(gt=0, lt=2**63)],
    payload: ReserveItemInput,
    operator: OperatorDep,
    db: SessionDep,
    response: Response,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> ReserveItemResult:
    response.headers["Cache-Control"] = "no-store"
    return await reserve_item_service(db, operator, id, idempotency_key, payload)


@router.post(
    "/reservations/{id}/cancel",
    status_code=200,
    responses={
        401: {"model": CancellationError, "description": "Invalid session"},
        403: {"model": CancellationError, "description": "Assigned operator required"},
        404: {"model": CancellationError, "description": "Reservation not found"},
        409: {"model": CancellationError, "description": "State or idempotency conflict"},
        422: {"model": CancellationError, "description": INVALID_CANCELLATION_INPUT},
    },
)
@private_validation(INVALID_CANCELLATION_INPUT)
async def cancel_reservation(
    id: Annotated[int, Path(gt=0, lt=2**63)],
    payload: CancelReservationInput,
    operator: OperatorDep,
    db: SessionDep,
    response: Response,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> CancelReservationResult:
    response.headers["Cache-Control"] = "no-store"
    return await cancel_reservation_service(db, operator, id, idempotency_key, payload)


@router.post(
    "/reservations/{id}/deliver",
    status_code=200,
    responses={
        401: {"model": ReservationError, "description": "Invalid session"},
        403: {"model": ReservationError, "description": "Assigned operator required"},
        404: {"model": ReservationError, "description": "Reservation not found"},
        409: {"model": ReservationError, "description": "State or idempotency conflict"},
        422: {"model": ReservationError, "description": INVALID_DELIVERY_INPUT},
    },
)
@private_validation(INVALID_DELIVERY_INPUT)
async def deliver_item(
    id: Annotated[int, Path(gt=0, lt=2**63)],
    payload: Annotated[DeliverItemInput, Body(default_factory=DeliverItemInput)],
    operator: OperatorDep,
    db: SessionDep,
    response: Response,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> DeliverItemResult:
    response.headers["Cache-Control"] = "no-store"
    return await deliver_item_service(db, operator, id, idempotency_key, payload)


@router.post(
    "/cases/{id}/close",
    status_code=200,
    responses={
        401: {"model": ReservationError, "description": "Invalid session"},
        403: {"model": ReservationError, "description": "Assigned operator required"},
        404: {"model": ReservationError, "description": "Case not found"},
        409: {"model": ReservationError, "description": "State or idempotency conflict"},
        422: {"model": ReservationError, "description": INVALID_CLOSURE_INPUT},
    },
)
@private_validation(INVALID_CLOSURE_INPUT)
async def close_case(
    id: Annotated[int, Path(gt=0, lt=2**63)],
    payload: CloseCaseInput,
    operator: OperatorDep,
    db: SessionDep,
    response: Response,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> CloseCaseResult:
    response.headers["Cache-Control"] = "no-store"
    return await close_case_service(db, operator, id, idempotency_key, payload)


@router.get(
    "/cases/{id}/events",
    responses={
        401: {"model": ReservationError, "description": "Invalid session"},
        403: {"model": ReservationError, "description": "Operators only"},
        404: {"model": ReservationError, "description": "Case not found"},
        422: {"model": ReservationError, "description": INVALID_CASE_ID},
    },
)
@private_validation(INVALID_CASE_ID)
async def list_case_events(
    id: Annotated[int, Path(gt=0, lt=2**63)],
    operator: OperatorDep,
    db: SessionDep,
    response: Response,
) -> list[CaseEventResult]:
    response.headers["Cache-Control"] = "no-store"
    return await list_case_events_service(db, operator, id)
