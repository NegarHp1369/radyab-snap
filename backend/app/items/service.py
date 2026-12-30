from secrets import token_hex

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.schemas import Identity
from app.models import DriverReport, Item, Vehicle

from .schemas import DriverReportCreate, DriverReportResult, VehicleResult

TRACKING_CODE_ATTEMPTS = 5


def _generate_tracking_code() -> str:
    return f"F-{token_hex(4).upper()}"


def _is_unique_violation(exc: IntegrityError) -> bool:
    orig = exc.orig
    if orig is None:
        return False
    return (
        getattr(orig, "sqlstate", None) == "23505"
        or getattr(getattr(orig, "__cause__", None), "sqlstate", None) == "23505"
    )


async def list_vehicles(db: AsyncSession) -> list[VehicleResult]:
    statement = select(Vehicle.id, Vehicle.plate, Vehicle.model, Vehicle.color).order_by(
        Vehicle.plate.asc(), Vehicle.id.asc()
    )
    async with db.begin():
        rows = (await db.execute(statement)).all()
    return [
        VehicleResult(id=row.id, plate=row.plate, model=row.model, color=row.color) for row in rows
    ]


async def create_driver_report(
    db: AsyncSession, operator: Identity, payload: DriverReportCreate
) -> DriverReportResult:
    async with db.begin():
        vehicle_row = (
            await db.execute(
                select(Vehicle.id, Vehicle.plate, Vehicle.model, Vehicle.color).where(
                    Vehicle.id == payload.vehicle_id
                )
            )
        ).one_or_none()
        if vehicle_row is None:
            raise HTTPException(404, "Vehicle not found")

        item = Item()
        db.add(item)
        await db.flush()

        report: DriverReport | None = None
        for _ in range(TRACKING_CODE_ATTEMPTS):
            candidate = DriverReport(
                tracking_code=_generate_tracking_code(),
                item_id=item.id,
                vehicle_id=vehicle_row.id,
                recorded_by=operator.id,
                kind=payload.kind,
                description=payload.description,
                found_location=payload.found_location,
                found_at=payload.found_at,
                private_mark=payload.private_mark,
            )
            try:
                async with db.begin_nested():
                    db.add(candidate)
                    await db.flush()
            except IntegrityError as exc:
                if _is_unique_violation(exc):
                    continue
                raise
            report = candidate
            break

        if report is None:
            raise HTTPException(409, "Could not allocate a unique tracking code")

    return DriverReportResult(
        id=report.id,
        tracking_code=report.tracking_code,
        item_id=report.item_id,
        vehicle_id=report.vehicle_id,
        recorded_by=report.recorded_by,
        kind=report.kind,
        description=report.description,
        found_location=report.found_location,
        found_at=report.found_at,
        private_mark=report.private_mark,
        created_at=report.created_at,
        updated_at=report.updated_at,
        vehicle=VehicleResult(
            id=vehicle_row.id,
            plate=vehicle_row.plate,
            model=vehicle_row.model,
            color=vehicle_row.color,
        ),
    )
