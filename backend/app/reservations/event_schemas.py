from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from app.accounts.schemas import Identity

RecordId = Annotated[int, Field(gt=0, lt=2**63)]


class CaseEventResult(BaseModel):
    """One operator-only history entry. Request keys and fingerprints stay internal."""

    model_config = ConfigDict(hide_input_in_errors=True)

    id: RecordId
    case_id: RecordId
    kind: Literal[
        "opened",
        "operator_requested",
        "accepted",
        "transferred",
        "reserved",
        "cancelled",
        "delivered",
        "closed",
    ]
    occurred_at: AwareDatetime
    actor: Identity
    new_operator: Identity | None
    reservation_id: RecordId | None
    reason: str | None = Field(min_length=1, repr=False)

    @model_validator(mode="after")
    def check_event_fields(self) -> Self:
        assignment = self.kind in ("accepted", "transferred")
        reservation = self.kind in ("reserved", "cancelled", "delivered")
        if assignment != (self.new_operator is not None):
            raise ValueError("Only assignment events have a new operator")
        if self.new_operator is not None and self.new_operator.role != "operator":
            raise ValueError("The assignee must be an operator")
        if reservation != (self.reservation_id is not None):
            raise ValueError("Reservation ID does not match event kind")
        if self.reason is not None and self.kind not in ("reserved", "cancelled", "closed"):
            raise ValueError("Unexpected internal reason for this event")
        return self
