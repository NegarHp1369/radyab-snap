from pydantic import BaseModel, ConfigDict, Field


class ReserveItemInput(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, str_strip_whitespace=True, hide_input_in_errors=True
    )

    case_id: int = Field(gt=0, lt=2**63)
    reason: str = Field(min_length=1, pattern=r"^[^\x00]+$", repr=False)
    chat_version: int = Field(ge=0, lt=2**63)


class ReserveItemResult(BaseModel):
    reservation_id: int = Field(gt=0, lt=2**63)


class ReservationError(BaseModel):
    detail: str
