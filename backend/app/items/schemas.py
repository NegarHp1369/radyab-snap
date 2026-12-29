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
