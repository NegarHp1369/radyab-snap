from typing import Literal

from pydantic import AwareDatetime, BaseModel

from app.accounts.schemas import Identity


class CaseDetailResult(BaseModel):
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
