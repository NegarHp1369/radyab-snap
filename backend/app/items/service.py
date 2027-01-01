from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from secrets import token_hex

from fastapi import HTTPException
from sqlalchemy import CTE, Row, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.accounts.schemas import Identity
from app.models import Case, DriverReport, Item, Message, Reservation, Trip, Vehicle

from .schemas import (
    ActiveReservation,
    DriverReportCreate,
    DriverReportResult,
    DriverReportUpdate,
    DriverReportUpdateResult,
    ItemDetail,
    ItemFilters,
    ItemMatch,
    ItemReport,
    ItemReportDetail,
    ItemStatus,
    ItemSummary,
    VehicleResult,
)

TRACKING_CODE_ATTEMPTS = 5
# Several reads must agree on merges and reservations. Nothing is written.
READ_SNAPSHOT = text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")


@dataclass
class _ItemGroup:
    """A root item with every item merged into it, directly or through a chain."""

    root_id: int
    item_ids: list[int] = field(default_factory=list)
    reports: list[Row] = field(default_factory=list)
    live: set[str] = field(default_factory=set)

    @property
    def status(self) -> ItemStatus:
        if "delivered" in self.live:
            return "delivered"
        return "reserved" if "active" in self.live else "available"

    @property
    def latest(self) -> datetime | None:
        return max((report.found_at for report in self.reports), default=None)


def _item_tree() -> CTE:
    """Map each item to its root. Walking down from roots never enters a merge cycle."""
    tree = (
        select(Item.id, Item.id.label("root_id"))
        .where(Item.merged_into_id.is_(None))
        .cte("item_tree", recursive=True)
    )
    child = aliased(Item)
    return tree.union_all(
        select(child.id, tree.c.root_id).join(tree, child.merged_into_id == tree.c.id)
    )


def _report_fields(report: Row) -> dict[str, object]:
    return {
        "id": report.id,
        "tracking_code": report.tracking_code,
        "item_id": report.item_id,
        "kind": report.kind,
        "description": report.description,
        "found_location": report.found_location,
        "found_at": report.found_at,
        "created_at": report.created_at,
        "vehicle": VehicleResult(
            id=report.vehicle_id, plate=report.plate, model=report.model, color=report.color
        ),
    }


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


async def update_driver_report(
    db: AsyncSession, report_id: int, payload: DriverReportUpdate
) -> DriverReportUpdateResult:
    async with db.begin():
        report = await db.scalar(
            select(DriverReport).where(DriverReport.id == report_id).with_for_update()
        )
        if report is None:
            raise HTTPException(404, "Driver report not found")
        vehicle = await db.scalar(select(Vehicle).where(Vehicle.id == payload.vehicle_id))
        if vehicle is None:
            raise HTTPException(404, "Vehicle not found")

        report.vehicle_id = payload.vehicle_id
        report.kind = payload.kind
        report.description = payload.description
        report.found_location = payload.found_location
        report.found_at = payload.found_at
        report.updated_at = datetime.now(UTC)
        await db.flush()

        result = DriverReportUpdateResult(
            id=report.id,
            tracking_code=report.tracking_code,
            item_id=report.item_id,
            vehicle_id=report.vehicle_id,
            kind=report.kind,
            description=report.description,
            found_location=report.found_location,
            found_at=report.found_at,
            created_at=report.created_at,
            updated_at=report.updated_at,
            vehicle=VehicleResult(
                id=vehicle.id, plate=vehicle.plate, model=vehicle.model, color=vehicle.color
            ),
        )
    return result


async def _load_groups(db: AsyncSession, tree: CTE, root_ids: Sequence[int]) -> list[_ItemGroup]:
    """Load members, reports and live reservations of each root, newest report first."""
    if not root_ids:
        return []
    groups = {root_id: _ItemGroup(root_id) for root_id in root_ids}
    members = await db.execute(
        select(tree.c.id, tree.c.root_id).where(tree.c.root_id.in_(root_ids)).order_by(tree.c.id)
    )
    owner: dict[int, _ItemGroup] = {}
    for member in members:
        owner[member.id] = groups[member.root_id]
        groups[member.root_id].item_ids.append(member.id)

    reports = await db.execute(
        select(
            DriverReport.id,
            DriverReport.tracking_code,
            DriverReport.item_id,
            DriverReport.kind,
            DriverReport.description,
            DriverReport.found_location,
            DriverReport.found_at,
            DriverReport.created_at,
            DriverReport.private_mark,
            Vehicle.id.label("vehicle_id"),
            Vehicle.plate,
            Vehicle.model,
            Vehicle.color,
        )
        .join(Vehicle, Vehicle.id == DriverReport.vehicle_id)
        .where(DriverReport.item_id.in_(owner))
        .order_by(DriverReport.found_at, DriverReport.id)
    )
    for report in reports:
        owner[report.item_id].reports.append(report)

    # Cancelled reservations stay on their original item as history and do not change status.
    live = await db.execute(
        select(Reservation.item_id, Reservation.status).where(
            Reservation.item_id.in_(owner), Reservation.status.in_(("active", "delivered"))
        )
    )
    for reservation in live:
        owner[reservation.item_id].live.add(reservation.status)

    return sorted(
        groups.values(),
        key=lambda group: (group.latest is not None, group.latest, group.root_id),
        reverse=True,
    )


async def search_items(db: AsyncSession, filters: ItemFilters) -> list[ItemSummary]:
    """Report filters match any report of a merged group. Results never carry private marks."""
    async with db.begin():
        await db.execute(READ_SNAPSHOT)
        tree = _item_tree()
        statement = (
            select(tree.c.root_id).join(DriverReport, DriverReport.item_id == tree.c.id).distinct()
        )
        if filters.tracking_code:
            statement = statement.where(
                DriverReport.tracking_code.icontains(filters.tracking_code, autoescape=True)
            )
        if filters.vehicle_id is not None:
            statement = statement.where(DriverReport.vehicle_id == filters.vehicle_id)
        if filters.kind:
            statement = statement.where(DriverReport.kind == filters.kind)
        groups = await _load_groups(db, tree, list(await db.scalars(statement)))
    return [
        ItemSummary(
            id=group.root_id,
            status=group.status,
            item_ids=group.item_ids,
            reports=[ItemReport(**_report_fields(report)) for report in group.reports],
        )
        for group in groups
        if filters.status is None or group.status == filters.status
    ]


async def _root_id(db: AsyncSession, tree: CTE, item_id: int) -> int:
    root_id = await db.scalar(select(tree.c.root_id).where(tree.c.id == item_id))
    if root_id is None:
        raise HTTPException(404, "Item not found")
    return root_id


async def match_cases(db: AsyncSession, item_id: int) -> list[ItemMatch]:
    """Compare opening reports across assignees without granting access to the chat."""
    async with db.begin():
        await db.execute(READ_SNAPSHOT)
        tree = _item_tree()
        root_id = await _root_id(db, tree, item_id)
        delay = DriverReport.found_at - Trip.ended_at
        rows = await db.execute(
            select(
                Case.id.label("case_id"),
                Case.tracking_code,
                Case.kind,
                Vehicle.id.label("vehicle_id"),
                Vehicle.plate,
                Vehicle.model,
                Vehicle.color,
                Trip.ended_at,
                Message.body,
                DriverReport.tracking_code.label("report_code"),
                delay.label("delay"),
            )
            .select_from(tree)
            .join(DriverReport, DriverReport.item_id == tree.c.id)
            .join(Vehicle, Vehicle.id == DriverReport.vehicle_id)
            .join(Trip, Trip.vehicle_id == Vehicle.id)
            .join(Case, Case.trip_id == Trip.id)
            .join(Message, Message.case_id == Case.id)
            .where(
                tree.c.root_id == root_id,
                Trip.ended_at <= DriverReport.found_at,
                Case.kind == DriverReport.kind,
                Case.status != "closed",
                Message.seq_no == 1,
                Message.sender == "passenger",
                Message.author_id == Trip.passenger_id,
                Message.status == "complete",
            )
            .order_by(delay, Case.id, DriverReport.id)
        )

    matches: dict[int, ItemMatch] = {}
    for row in rows:
        if row.case_id not in matches:
            minutes = int(row.delay.total_seconds() // 60)
            elapsed = f"{minutes} دقیقه" if minutes else "کمتر از یک دقیقه"
            matches[row.case_id] = ItemMatch(
                case_id=row.case_id,
                tracking_code=row.tracking_code,
                kind=row.kind,
                vehicle=VehicleResult(
                    id=row.vehicle_id, plate=row.plate, model=row.model, color=row.color
                ),
                trip_ended_at=row.ended_at,
                passenger_text=row.body,
                report_codes=[],
                reason=(
                    f"خودرو و نوع وسیله یکسان‌اند. فاصلهٔ پایان سفر تا نزدیک‌ترین "
                    f"زمان پیدایش: {elapsed}."
                ),
            )
        matches[row.case_id].report_codes.append(row.report_code)
    return list(matches.values())


async def get_item(db: AsyncSession, item_id: int, operator_id: int) -> ItemDetail:
    """Resolve any merged ID to its root item and return every report of that root."""
    async with db.begin():
        await db.execute(READ_SNAPSHOT)
        tree = _item_tree()
        root_id = await _root_id(db, tree, item_id)
        [group] = await _load_groups(db, tree, [root_id])
        active = None
        if group.status == "reserved":
            # Read the target and the item status in the same snapshot. A transfer
            # changes who may cancel without rewriting the original reserved_by.
            row = await db.execute(
                select(
                    Reservation.id.label("reservation_id"), Reservation.case_id, Case.tracking_code
                )
                .join(Case, Case.id == Reservation.case_id)
                .where(
                    Reservation.item_id == root_id,
                    Reservation.status == "active",
                    Case.operator_id == operator_id,
                    Case.status == "in_progress",
                )
            )
            if target := row.mappings().one_or_none():
                active = ActiveReservation.model_validate(target)
    return ItemDetail(
        id=group.root_id,
        status=group.status,
        item_ids=group.item_ids,
        active_reservation=active,
        reports=[
            ItemReportDetail(**_report_fields(report), private_mark=report.private_mark)
            for report in group.reports
        ],
    )
