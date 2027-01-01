from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class Item(Base):
    __tablename__ = "items"
    __table_args__ = (
        sa.CheckConstraint("merged_into_id IS NULL OR merged_into_id <> id", name="ck_items_1"),
        sa.CheckConstraint(
            "(merged_into_id IS NULL) = (merged_by IS NULL) AND (merged_by IS NULL) = "
            "(merged_at IS NULL)",
            name="ck_items_2",
        ),
        sa.Index(None, "merged_into_id"),
        sa.UniqueConstraint("merged_by", "merge_request_id", name="one_item_merge_per_request"),
        sa.CheckConstraint(
            "(merge_reason IS NULL AND merge_request_id IS NULL AND merge_request_hash IS NULL)"
            " OR (merged_by IS NOT NULL AND merge_reason IS NOT NULL AND "
            "length(btrim(merge_reason)) > 0 AND merge_request_id IS NOT NULL "
            "AND merge_request_hash IS NOT NULL)",
            name="ck_items_merge_request",
        ),
    )
    id: Mapped[int] = mapped_column(sa.BigInteger, sa.Identity(), primary_key=True)
    merged_into_id: Mapped[int | None] = mapped_column(
        sa.BigInteger, sa.ForeignKey("items.id", ondelete="RESTRICT")
    )
    merged_by: Mapped[int | None] = mapped_column(
        sa.BigInteger, sa.ForeignKey("users.id", ondelete="RESTRICT")
    )
    merged_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    merge_reason: Mapped[str | None] = mapped_column(sa.Text)
    merge_request_id: Mapped[UUID | None] = mapped_column(sa.Uuid)
    merge_request_hash: Mapped[str | None] = mapped_column(sa.Text)
    version: Mapped[int] = mapped_column(sa.BigInteger, server_default=sa.text("0"))
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.text("now()")
    )


class DriverReport(Base):
    __tablename__ = "driver_reports"
    __table_args__ = (
        sa.CheckConstraint("length(btrim(private_mark)) > 0", name="ck_driver_reports_1"),
        sa.Index(None, "vehicle_id", "kind", "found_at"),
        sa.Index(None, "item_id"),
    )
    id: Mapped[int] = mapped_column(sa.BigInteger, sa.Identity(), primary_key=True)
    tracking_code: Mapped[str] = mapped_column(sa.Text, unique=True)
    item_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("items.id", ondelete="RESTRICT")
    )
    vehicle_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("vehicles.id", ondelete="RESTRICT")
    )
    recorded_by: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("users.id", ondelete="RESTRICT")
    )
    kind: Mapped[str] = mapped_column(
        sa.Enum("earbud_case", "wallet", "phone", "bag", "keys", "other", name="item_kind")
    )
    description: Mapped[str] = mapped_column(sa.Text)
    found_location: Mapped[str] = mapped_column(sa.Text)
    found_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    private_mark: Mapped[str] = mapped_column(sa.Text)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.text("now()")
    )


class Reservation(Base):
    __tablename__ = "reservations"
    __table_args__ = (
        sa.CheckConstraint("length(btrim(reserve_reason)) > 0", name="ck_reservations_1"),
        sa.CheckConstraint(
            "(status = 'active') = (ended_at IS NULL) AND (ended_at IS NULL) = (ended_by IS NULL)",
            name="ck_reservations_2",
        ),
        sa.CheckConstraint(
            "(status = 'cancelled') = (cancel_reason IS NOT NULL)", name="ck_reservations_3"
        ),
        sa.CheckConstraint(
            "cancel_reason IS NULL OR length(btrim(cancel_reason)) > 0", name="ck_reservations_4"
        ),
        sa.CheckConstraint("ended_at IS NULL OR ended_at >= reserved_at", name="ck_reservations_5"),
        sa.UniqueConstraint("case_id", "id"),
        sa.Index(None, "item_id", "reserved_at"),
        sa.Index(None, "case_id", "reserved_at"),
        sa.Index(
            "one_live_item",
            "item_id",
            unique=True,
            postgresql_where=sa.text("status IN ('active', 'delivered')"),
        ),
        sa.Index(
            "one_live_case",
            "case_id",
            unique=True,
            postgresql_where=sa.text("status IN ('active', 'delivered')"),
        ),
    )
    id: Mapped[int] = mapped_column(sa.BigInteger, sa.Identity(), primary_key=True)
    item_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("items.id", ondelete="RESTRICT")
    )
    case_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("cases.id", ondelete="RESTRICT")
    )
    reserved_by: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("users.id", ondelete="RESTRICT")
    )
    status: Mapped[str] = mapped_column(
        sa.Enum("active", "cancelled", "delivered", name="reservation_state")
    )
    reserved_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.text("now()")
    )
    reserve_reason: Mapped[str] = mapped_column(sa.Text)
    ended_by: Mapped[int | None] = mapped_column(
        sa.BigInteger, sa.ForeignKey("users.id", ondelete="RESTRICT")
    )
    ended_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(sa.Text)
