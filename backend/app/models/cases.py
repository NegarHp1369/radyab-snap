from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class Case(Base):
    __tablename__ = "cases"
    __table_args__ = (
        sa.CheckConstraint(
            "close_reason IS NULL OR (status = 'closed' AND length(btrim(close_reason)) > 0)",
            name="ck_cases_1",
        ),
        sa.CheckConstraint("version >= 0 AND chat_version >= 0", name="ck_cases_2"),
        sa.CheckConstraint("(status = 'closed') = (closed_at IS NOT NULL)", name="ck_cases_3"),
        sa.CheckConstraint(
            "(status IN ('ai_active','waiting') AND operator_id IS NULL) OR (status IN "
            "('in_progress','closed') AND operator_id IS NOT NULL)",
            name="ck_cases_4",
        ),
        sa.Index(None, "operator_id", "status"),
        sa.Index(None, "status", "kind"),
        sa.Index(None, "trip_id"),
    )
    id: Mapped[int] = mapped_column(sa.BigInteger, sa.Identity(), primary_key=True)
    tracking_code: Mapped[str] = mapped_column(sa.Text, unique=True)
    trip_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("trips.id", ondelete="RESTRICT")
    )
    operator_id: Mapped[int | None] = mapped_column(
        sa.BigInteger, sa.ForeignKey("users.id", ondelete="RESTRICT")
    )
    kind: Mapped[str] = mapped_column(
        sa.Enum("earbud_case", "wallet", "phone", "bag", "keys", "other", name="item_kind")
    )
    status: Mapped[str] = mapped_column(
        sa.Enum("ai_active", "waiting", "in_progress", "closed", name="case_state")
    )
    version: Mapped[int] = mapped_column(sa.BigInteger, server_default=sa.text("0"))
    chat_version: Mapped[int] = mapped_column(sa.BigInteger, server_default=sa.text("0"))
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.text("now()")
    )
    closed_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    close_reason: Mapped[str | None] = mapped_column(sa.Text)


class CaseEvent(Base):
    __tablename__ = "case_events"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["case_id", "reservation_id"],
            ["reservations.case_id", "reservations.id"],
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "(kind IN ('reserved','cancelled','delivered')) = (reservation_id IS NOT NULL)",
            name="ck_case_events_1",
        ),
        sa.CheckConstraint(
            "(kind IN ('accepted','transferred')) = (new_operator_id IS NOT NULL)",
            name="ck_case_events_2",
        ),
        sa.UniqueConstraint("case_id", "id"),
        sa.UniqueConstraint("actor_id", "kind", "request_id"),
        sa.Index(None, "case_id", "occurred_at"),
        sa.Index(
            "one_event_per_transition",
            "reservation_id",
            "kind",
            unique=True,
            postgresql_where=sa.text("reservation_id IS NOT NULL"),
        ),
    )
    id: Mapped[int] = mapped_column(sa.BigInteger, sa.Identity(), primary_key=True)
    case_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("cases.id", ondelete="RESTRICT")
    )
    reservation_id: Mapped[int | None] = mapped_column(sa.BigInteger)
    actor_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("users.id", ondelete="RESTRICT")
    )
    new_operator_id: Mapped[int | None] = mapped_column(
        sa.BigInteger, sa.ForeignKey("users.id", ondelete="RESTRICT")
    )
    kind: Mapped[str] = mapped_column(
        sa.Enum(
            "opened",
            "operator_requested",
            "accepted",
            "transferred",
            "reserved",
            "cancelled",
            "delivered",
            "closed",
            name="event_kind",
        )
    )
    request_id: Mapped[UUID] = mapped_column(sa.Uuid)
    request_hash: Mapped[str] = mapped_column(sa.Text)
    occurred_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.text("now()")
    )


class InternalNote(Base):
    __tablename__ = "internal_notes"
    __table_args__ = (
        sa.UniqueConstraint("case_id", "author_id", "client_note_id"),
        sa.Index(None, "case_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(sa.BigInteger, sa.Identity(), primary_key=True)
    case_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("cases.id", ondelete="RESTRICT")
    )
    author_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("users.id", ondelete="RESTRICT")
    )
    client_note_id: Mapped[UUID] = mapped_column(sa.Uuid)
    body: Mapped[str] = mapped_column(sa.Text)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.text("now()")
    )
