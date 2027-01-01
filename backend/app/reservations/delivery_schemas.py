from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DeliverItemInput(BaseModel):
    """Delivery takes no editable fields. The reservation ID comes from the URL."""

    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class DeliverItemResult(BaseModel):
    reservation_id: int = Field(gt=0, lt=2**63)
    status: Literal["delivered"] = "delivered"
