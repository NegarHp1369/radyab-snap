from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from app.accounts.schemas import Identity


class CaseDetailResult(BaseModel):
    retry_message_id: int | None = None
    reply_request_id: UUID | None = None
    case_id: int
    tracking_code: str
    kind: str
    status: Literal["ai_active", "waiting", "in_progress", "closed"]
    operator: Identity | None
    version: int
    chat_version: int


class MessageResult(BaseModel):
    id: int
    seq_no: int
    sender: Literal["passenger", "operator", "assistant", "system"]
    body: str
    status: Literal["pending", "streaming", "complete", "cancelled", "interrupted", "failed"]
    created_at: AwareDatetime
    finished_at: AwareDatetime | None


class ChatInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_message_id: UUID
    body: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, pattern=r"^[^\x00]+$")
    ]


class OpenCase(ChatInput):
    trip_id: int = Field(gt=0, lt=2**63)
    kind: Literal["earbud_case", "wallet", "phone", "bag", "keys", "other"]


class OpenedCase(BaseModel):
    case_id: int
    tracking_code: str
    version: int = 1
    chat_version: int = 1


class RetryResult(BaseModel):
    request_id: UUID
    attempt_no: int
    message_id: int


class RetryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
