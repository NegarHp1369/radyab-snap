from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, JsonValue, RootModel, StringConstraints

type CaseStatus = Literal["waiting", "in_progress", "closed", "ai_active"]


class CaseFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: CaseStatus | None = None
    mine: bool = False
    q: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=1, pattern=r"^[^\x00]+$")
        ]
        | None
    ) = None


class CaseSummary(BaseModel):
    id: int
    tracking_code: str
    kind: str
    status: CaseStatus
    assignee: str | None


class HandoffBody(RootModel[dict[str, JsonValue]]):
    """Omit the body or send an empty object."""


class RequestOperatorResult(BaseModel):
    case_id: int
    status: Literal["waiting"] = "waiting"
