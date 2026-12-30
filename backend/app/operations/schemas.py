from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator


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
