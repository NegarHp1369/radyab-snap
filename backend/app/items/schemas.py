from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

type ItemKind = Literal["earbud_case", "wallet", "phone", "bag", "keys", "other"]

DescriptionText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]
LocationText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]
PrivateMarkText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
]


class ItemError(BaseModel):
    detail: str


class MergeItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_item_id: int = Field(strict=True, gt=0, lt=2**63)
    reason: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=2000, pattern=r"^[^\x00]+$"
        ),
    ]


class MergeItemResult(BaseModel):
    root_item_id: int
    merged_item_id: int


class VehicleResult(BaseModel):
    id: int
    plate: str
    model: str
    color: str


class DriverReportCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vehicle_id: int = Field(gt=0)
    kind: ItemKind
    description: DescriptionText
    found_location: LocationText
    found_at: AwareDatetime
    private_mark: PrivateMarkText


class DriverReportUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vehicle_id: int = Field(gt=0, lt=2**63)
    kind: ItemKind
    description: DescriptionText
    found_location: LocationText
    found_at: AwareDatetime


class DriverReportUpdateResult(BaseModel):
    id: int
    tracking_code: str
    item_id: int
    vehicle_id: int
    kind: ItemKind
    description: str
    found_location: str
    found_at: AwareDatetime
    created_at: AwareDatetime
    updated_at: AwareDatetime
    vehicle: VehicleResult


type ItemStatus = Literal["available", "reserved", "delivered"]

TrackingCodeQuery = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=64, pattern=r"^[^\x00]+$"),
]


class ItemFilters(BaseModel):
    """Report filters match one report of the item. Status comes from the item's reservations."""

    model_config = ConfigDict(extra="forbid")

    tracking_code: TrackingCodeQuery | None = None
    vehicle_id: int | None = Field(default=None, gt=0, lt=2**63)
    kind: ItemKind | None = None
    status: ItemStatus | None = None


class ItemReport(BaseModel):
    """A driver report without the private mark, safe for search results."""

    id: int
    tracking_code: str
    item_id: int
    kind: ItemKind
    description: str
    found_location: str
    found_at: AwareDatetime
    created_at: AwareDatetime
    vehicle: VehicleResult


class ItemReportDetail(ItemReport):
    private_mark: str


class ItemSummary(BaseModel):
    id: int = Field(description="Root item ID after following merges")
    status: ItemStatus
    item_ids: list[int] = Field(description="Root and every item merged into it")
    reports: list[ItemReport]


class ActiveReservation(BaseModel):
    """Only the current operator of an in-progress case may see its cancellation target."""

    reservation_id: int
    case_id: int
    tracking_code: str


class ItemDetail(BaseModel):
    id: int
    status: ItemStatus
    item_ids: list[int]
    reports: list[ItemReportDetail]
    active_reservation: ActiveReservation | None


class ItemMatch(BaseModel):
    case_id: int
    tracking_code: str
    kind: ItemKind
    vehicle: VehicleResult
    trip_ended_at: AwareDatetime
    passenger_text: str
    report_codes: list[str]
    reason: str


class DriverReportResult(BaseModel):
    id: int
    tracking_code: str
    item_id: int
    vehicle_id: int
    recorded_by: int
    kind: ItemKind
    description: str
    found_location: str
    found_at: AwareDatetime
    private_mark: str
    created_at: AwareDatetime
    updated_at: AwareDatetime
    vehicle: VehicleResult
