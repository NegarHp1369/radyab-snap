from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class CloseCaseInput(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, str_strip_whitespace=True, hide_input_in_errors=True
    )

    reason: str = Field(min_length=1, pattern=r"^[^\x00]+$", repr=False)


class CloseCaseResult(BaseModel):
    case_id: int = Field(gt=0, lt=2**63)
    status: Literal["closed"] = "closed"
    cancelled_reservation_id: int | None = Field(default=None, gt=0, lt=2**63)
