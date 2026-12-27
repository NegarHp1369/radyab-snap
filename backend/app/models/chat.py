from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["case_id", "event_id"], ["case_events.case_id", "case_events.id"], ondelete="RESTRICT"
        ),
        sa.CheckConstraint(
            "(status IN ('pending', 'streaming')) = (finished_at IS NULL)", name="ck_messages_1"
        ),
        sa.CheckConstraint("seq_no > 0", name="ck_messages_2"),
        sa.CheckConstraint(
            "(sender IN ('passenger','operator')) = (author_id IS NOT NULL)", name="ck_messages_3"
        ),
        sa.CheckConstraint(
            "(sender IN ('passenger','operator')) = (client_message_id IS NOT NULL)",
            name="ck_messages_4",
        ),
        sa.CheckConstraint("event_id IS NULL OR sender = 'system'", name="ck_messages_5"),
        sa.UniqueConstraint("case_id", "id"),
        sa.UniqueConstraint("case_id", "seq_no"),
        sa.UniqueConstraint("case_id", "author_id", "client_message_id"),
    )
    id: Mapped[int] = mapped_column(sa.BigInteger, sa.Identity(), primary_key=True)
    case_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("cases.id", ondelete="RESTRICT")
    )
    author_id: Mapped[int | None] = mapped_column(
        sa.BigInteger, sa.ForeignKey("users.id", ondelete="RESTRICT")
    )
    event_id: Mapped[int | None] = mapped_column(sa.BigInteger, unique=True)
    client_message_id: Mapped[UUID | None] = mapped_column(sa.Uuid)
    seq_no: Mapped[int] = mapped_column(sa.BigInteger)
    sender: Mapped[str] = mapped_column(
        sa.Enum("passenger", "operator", "assistant", "system", name="sender_kind")
    )
    body: Mapped[str] = mapped_column(sa.Text)
    status: Mapped[str] = mapped_column(
        sa.Enum(
            "pending",
            "streaming",
            "complete",
            "cancelled",
            "interrupted",
            "failed",
            name="message_state",
        )
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.text("now()")
    )
    finished_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))


class AIRequest(Base):
    __tablename__ = "ai_requests"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["case_id", "trigger_message_id"],
            ["messages.case_id", "messages.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["case_id", "output_message_id"],
            ["messages.case_id", "messages.id"],
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "(status IN ('queued', 'streaming')) = (finished_at IS NULL)", name="ck_ai_requests_1"
        ),
        sa.CheckConstraint(
            "status NOT IN ('streaming','succeeded') OR started_at IS NOT NULL",
            name="ck_ai_requests_2",
        ),
        sa.CheckConstraint(
            "attempt_no > 0 AND input_tokens >= 0 AND output_tokens >= 0", name="ck_ai_requests_3"
        ),
        sa.CheckConstraint(
            "(purpose = 'chat' AND trigger_message_id IS NOT NULL) OR (purpose = "
            "'summary' AND trigger_message_id IS NULL AND output_message_id IS NULL AND "
            "input_tokens <= 180)",
            name="ck_ai_requests_4",
        ),
        sa.UniqueConstraint("case_id", "trigger_message_id", "attempt_no"),
        sa.Index(None, "case_id", "started_at"),
        sa.Index(
            "one_live_chat_ai",
            "case_id",
            unique=True,
            postgresql_where=sa.text("purpose = 'chat' AND status IN ('queued', 'streaming')"),
        ),
    )
    id: Mapped[int] = mapped_column(sa.BigInteger, sa.Identity(), primary_key=True)
    case_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("cases.id", ondelete="RESTRICT")
    )
    trigger_message_id: Mapped[int | None] = mapped_column(sa.BigInteger)
    output_message_id: Mapped[int | None] = mapped_column(sa.BigInteger, unique=True)
    request_id: Mapped[UUID] = mapped_column(sa.Uuid, unique=True)
    purpose: Mapped[str] = mapped_column(sa.Enum("chat", "summary", name="request_kind"))
    attempt_no: Mapped[int] = mapped_column(sa.Integer)
    source_chat_version: Mapped[int] = mapped_column(sa.BigInteger)
    status: Mapped[str] = mapped_column(
        sa.Enum(
            "queued",
            "streaming",
            "succeeded",
            "cancelled",
            "interrupted",
            "failed",
            name="request_state",
        )
    )
    model_name: Mapped[str] = mapped_column(sa.Text)
    input_tokens: Mapped[int] = mapped_column(sa.Integer)
    output_tokens: Mapped[int] = mapped_column(sa.Integer, server_default=sa.text("0"))
    enqueued_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.text("now()")
    )
    started_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    first_chunk_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(sa.Text)


class ChatSummary(Base):
    __tablename__ = "chat_summaries"
    __table_args__ = (
        sa.CheckConstraint(
            "edited_text IS NULL OR length(btrim(edited_text)) > 0", name="ck_chat_summaries_1"
        ),
        sa.CheckConstraint(
            "status <> 'edited' OR edited_text IS NOT NULL", name="ck_chat_summaries_2"
        ),
        sa.CheckConstraint("status <> 'draft' OR edited_text IS NULL", name="ck_chat_summaries_3"),
        sa.CheckConstraint("revision >= 0", name="ck_chat_summaries_4"),
        sa.CheckConstraint(
            "(status = 'draft') = (reviewed_by IS NULL) AND (reviewed_by IS NULL) = "
            "(reviewed_at IS NULL)",
            name="ck_chat_summaries_5",
        ),
    )
    ai_request_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("ai_requests.id", ondelete="RESTRICT"), primary_key=True
    )
    model_text: Mapped[str] = mapped_column(sa.Text)
    edited_text: Mapped[str | None] = mapped_column(sa.Text)
    status: Mapped[str] = mapped_column(
        sa.Enum("draft", "edited", "approved", "rejected", name="review_state")
    )
    revision: Mapped[int] = mapped_column(sa.BigInteger, server_default=sa.text("0"))
    reviewed_by: Mapped[int | None] = mapped_column(
        sa.BigInteger, sa.ForeignKey("users.id", ondelete="RESTRICT")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.text("now()")
    )
