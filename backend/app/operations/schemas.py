from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    RootModel,
    StringConstraints,
    field_validator,
)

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
    operator_id: int | None = None
    version: int | None = None


class HandoffBody(RootModel[dict[str, JsonValue]]):
    """Omit the body or send an empty object."""


class RequestOperatorResult(BaseModel):
    case_id: int
    status: Literal["waiting"] = "waiting"


class NoteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    client_note_id: UUID
    body: str = Field(repr=False)

    @field_validator("body")
    @classmethod
    def validate_body(cls, value: str) -> str:
        if not value.strip() or "\x00" in value:
            raise ValueError("Invalid note body")
        return value


class NoteResult(BaseModel):
    id: int
    case_id: int
    author_id: int
    author_name: str
    client_note_id: UUID
    body: str = Field(repr=False)
    created_at: AwareDatetime


class NoteError(BaseModel):
    detail: str
