"""initial_schema

Revision ID: 17b69036388f
Revises:
Create Date: 2026-12-27 23:19:29.044251

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "17b69036388f"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("username", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("role", sa.Enum("passenger", "operator", name="user_role"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("username", name=op.f("uq_users_username")),
    )
    op.create_table(
        "vehicles",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("plate", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("color", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_vehicles")),
        sa.UniqueConstraint("plate", name=op.f("uq_vehicles_plate")),
    )
    op.create_table(
        "items",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("merged_into_id", sa.BigInteger(), nullable=True),
        sa.Column("merged_by", sa.BigInteger(), nullable=True),
        sa.Column("merged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(merged_into_id IS NULL) = (merged_by IS NULL) AND (merged_by IS NULL) = (merged_at IS NULL)",
            name="ck_items_2",
        ),
        sa.CheckConstraint("merged_into_id IS NULL OR merged_into_id <> id", name="ck_items_1"),
        sa.ForeignKeyConstraint(
            ["merged_by"], ["users.id"], name=op.f("fk_items_merged_by_users"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["merged_into_id"],
            ["items.id"],
            name=op.f("fk_items_merged_into_id_items"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_items")),
    )
    op.create_index(op.f("ix_items_merged_into_id"), "items", ["merged_into_id"], unique=False)
    op.create_table(
        "trips",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("passenger_id", sa.BigInteger(), nullable=False),
        sa.Column("vehicle_id", sa.BigInteger(), nullable=False),
        sa.Column("origin", sa.Text(), nullable=False),
        sa.Column("destination", sa.Text(), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["passenger_id"],
            ["users.id"],
            name=op.f("fk_trips_passenger_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["vehicle_id"],
            ["vehicles.id"],
            name=op.f("fk_trips_vehicle_id_vehicles"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_trips")),
    )
    op.create_index(
        op.f("ix_trips_passenger_id_ended_at"), "trips", ["passenger_id", "ended_at"], unique=False
    )
    op.create_index(
        op.f("ix_trips_vehicle_id_ended_at"), "trips", ["vehicle_id", "ended_at"], unique=False
    )
    op.create_table(
        "cases",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("tracking_code", sa.Text(), nullable=False),
        sa.Column("trip_id", sa.BigInteger(), nullable=False),
        sa.Column("operator_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "kind",
            sa.Enum("earbud_case", "wallet", "phone", "bag", "keys", "other", name="item_kind"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum("ai_active", "waiting", "in_progress", "closed", name="case_state"),
            nullable=False,
        ),
        sa.Column("version", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("chat_version", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("close_reason", sa.Text(), nullable=True),
        sa.CheckConstraint("(status = 'closed') = (closed_at IS NOT NULL)", name="ck_cases_3"),
        sa.CheckConstraint(
            "(status IN ('ai_active','waiting') AND operator_id IS NULL) OR (status IN ('in_progress','closed') AND operator_id IS NOT NULL)",
            name="ck_cases_4",
        ),
        sa.CheckConstraint(
            "close_reason IS NULL OR (status = 'closed' AND length(btrim(close_reason)) > 0)",
            name="ck_cases_1",
        ),
        sa.CheckConstraint("version >= 0 AND chat_version >= 0", name="ck_cases_2"),
        sa.ForeignKeyConstraint(
            ["operator_id"],
            ["users.id"],
            name=op.f("fk_cases_operator_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["trip_id"], ["trips.id"], name=op.f("fk_cases_trip_id_trips"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cases")),
        sa.UniqueConstraint("tracking_code", name=op.f("uq_cases_tracking_code")),
    )
    op.create_index(
        op.f("ix_cases_operator_id_status"), "cases", ["operator_id", "status"], unique=False
    )
    op.create_index(op.f("ix_cases_status_kind"), "cases", ["status", "kind"], unique=False)
    op.create_index(op.f("ix_cases_trip_id"), "cases", ["trip_id"], unique=False)
    op.create_table(
        "driver_reports",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("tracking_code", sa.Text(), nullable=False),
        sa.Column("item_id", sa.BigInteger(), nullable=False),
        sa.Column("vehicle_id", sa.BigInteger(), nullable=False),
        sa.Column("recorded_by", sa.BigInteger(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum("earbud_case", "wallet", "phone", "bag", "keys", "other", name="item_kind"),
            nullable=False,
        ),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("found_location", sa.Text(), nullable=False),
        sa.Column("found_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("private_mark", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("length(btrim(private_mark)) > 0", name="ck_driver_reports_1"),
        sa.ForeignKeyConstraint(
            ["item_id"],
            ["items.id"],
            name=op.f("fk_driver_reports_item_id_items"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["recorded_by"],
            ["users.id"],
            name=op.f("fk_driver_reports_recorded_by_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["vehicle_id"],
            ["vehicles.id"],
            name=op.f("fk_driver_reports_vehicle_id_vehicles"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_driver_reports")),
        sa.UniqueConstraint("tracking_code", name=op.f("uq_driver_reports_tracking_code")),
    )
    op.create_index(op.f("ix_driver_reports_item_id"), "driver_reports", ["item_id"], unique=False)
    op.create_index(
        op.f("ix_driver_reports_vehicle_id_kind_found_at"),
        "driver_reports",
        ["vehicle_id", "kind", "found_at"],
        unique=False,
    )
    op.create_table(
        "internal_notes",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("case_id", sa.BigInteger(), nullable=False),
        sa.Column("author_id", sa.BigInteger(), nullable=False),
        sa.Column("client_note_id", sa.Uuid(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["author_id"],
            ["users.id"],
            name=op.f("fk_internal_notes_author_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["case_id"],
            ["cases.id"],
            name=op.f("fk_internal_notes_case_id_cases"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_internal_notes")),
        sa.UniqueConstraint(
            "case_id",
            "author_id",
            "client_note_id",
            name=op.f("uq_internal_notes_case_id_author_id_client_note_id"),
        ),
    )
    op.create_index(
        op.f("ix_internal_notes_case_id_created_at"),
        "internal_notes",
        ["case_id", "created_at"],
        unique=False,
    )
    op.create_table(
        "reservations",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("item_id", sa.BigInteger(), nullable=False),
        sa.Column("case_id", sa.BigInteger(), nullable=False),
        sa.Column("reserved_by", sa.BigInteger(), nullable=False),
        sa.Column(
            "status",
            sa.Enum("active", "cancelled", "delivered", name="reservation_state"),
            nullable=False,
        ),
        sa.Column(
            "reserved_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("reserve_reason", sa.Text(), nullable=False),
        sa.Column("ended_by", sa.BigInteger(), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancel_reason", sa.Text(), nullable=True),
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
        sa.CheckConstraint("length(btrim(reserve_reason)) > 0", name="ck_reservations_1"),
        sa.ForeignKeyConstraint(
            ["case_id"],
            ["cases.id"],
            name=op.f("fk_reservations_case_id_cases"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["ended_by"],
            ["users.id"],
            name=op.f("fk_reservations_ended_by_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["item_id"],
            ["items.id"],
            name=op.f("fk_reservations_item_id_items"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reserved_by"],
            ["users.id"],
            name=op.f("fk_reservations_reserved_by_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reservations")),
        sa.UniqueConstraint("case_id", "id", name=op.f("uq_reservations_case_id_id")),
    )
    op.create_index(
        op.f("ix_reservations_case_id_reserved_at"),
        "reservations",
        ["case_id", "reserved_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_reservations_item_id_reserved_at"),
        "reservations",
        ["item_id", "reserved_at"],
        unique=False,
    )
    op.create_index(
        "one_live_case",
        "reservations",
        ["case_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('active', 'delivered')"),
    )
    op.create_index(
        "one_live_item",
        "reservations",
        ["item_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('active', 'delivered')"),
    )
    op.create_table(
        "case_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("case_id", sa.BigInteger(), nullable=False),
        sa.Column("reservation_id", sa.BigInteger(), nullable=True),
        sa.Column("actor_id", sa.BigInteger(), nullable=False),
        sa.Column("new_operator_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "kind",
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
            ),
            nullable=False,
        ),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("request_hash", sa.Text(), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(kind IN ('accepted','transferred')) = (new_operator_id IS NOT NULL)",
            name="ck_case_events_2",
        ),
        sa.CheckConstraint(
            "(kind IN ('reserved','cancelled','delivered')) = (reservation_id IS NOT NULL)",
            name="ck_case_events_1",
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["users.id"],
            name=op.f("fk_case_events_actor_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["case_id", "reservation_id"],
            ["reservations.case_id", "reservations.id"],
            name=op.f("fk_case_events_case_id_reservation_id_reservations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["case_id"],
            ["cases.id"],
            name=op.f("fk_case_events_case_id_cases"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["new_operator_id"],
            ["users.id"],
            name=op.f("fk_case_events_new_operator_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_case_events")),
        sa.UniqueConstraint(
            "actor_id", "kind", "request_id", name=op.f("uq_case_events_actor_id_kind_request_id")
        ),
        sa.UniqueConstraint("case_id", "id", name=op.f("uq_case_events_case_id_id")),
    )
    op.create_index(
        op.f("ix_case_events_case_id_occurred_at"),
        "case_events",
        ["case_id", "occurred_at"],
        unique=False,
    )
    op.create_index(
        "one_event_per_transition",
        "case_events",
        ["reservation_id", "kind"],
        unique=True,
        postgresql_where=sa.text("reservation_id IS NOT NULL"),
    )
    op.create_table(
        "messages",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("case_id", sa.BigInteger(), nullable=False),
        sa.Column("author_id", sa.BigInteger(), nullable=True),
        sa.Column("event_id", sa.BigInteger(), nullable=True),
        sa.Column("client_message_id", sa.Uuid(), nullable=True),
        sa.Column("seq_no", sa.BigInteger(), nullable=False),
        sa.Column(
            "sender",
            sa.Enum("passenger", "operator", "assistant", "system", name="sender_kind"),
            nullable=False,
        ),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "streaming",
                "complete",
                "cancelled",
                "interrupted",
                "failed",
                name="message_state",
            ),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(sender IN ('passenger','operator')) = (author_id IS NOT NULL)", name="ck_messages_3"
        ),
        sa.CheckConstraint(
            "(sender IN ('passenger','operator')) = (client_message_id IS NOT NULL)",
            name="ck_messages_4",
        ),
        sa.CheckConstraint(
            "(status IN ('pending', 'streaming')) = (finished_at IS NULL)", name="ck_messages_1"
        ),
        sa.CheckConstraint("event_id IS NULL OR sender = 'system'", name="ck_messages_5"),
        sa.CheckConstraint("seq_no > 0", name="ck_messages_2"),
        sa.ForeignKeyConstraint(
            ["author_id"],
            ["users.id"],
            name=op.f("fk_messages_author_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["case_id", "event_id"],
            ["case_events.case_id", "case_events.id"],
            name=op.f("fk_messages_case_id_event_id_case_events"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["case_id"], ["cases.id"], name=op.f("fk_messages_case_id_cases"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_messages")),
        sa.UniqueConstraint(
            "case_id",
            "author_id",
            "client_message_id",
            name=op.f("uq_messages_case_id_author_id_client_message_id"),
        ),
        sa.UniqueConstraint("case_id", "id", name=op.f("uq_messages_case_id_id")),
        sa.UniqueConstraint("case_id", "seq_no", name=op.f("uq_messages_case_id_seq_no")),
        sa.UniqueConstraint("event_id", name=op.f("uq_messages_event_id")),
    )
    op.create_table(
        "ai_requests",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("case_id", sa.BigInteger(), nullable=False),
        sa.Column("trigger_message_id", sa.BigInteger(), nullable=True),
        sa.Column("output_message_id", sa.BigInteger(), nullable=True),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("purpose", sa.Enum("chat", "summary", name="request_kind"), nullable=False),
        sa.Column("attempt_no", sa.Integer(), nullable=False),
        sa.Column("source_chat_version", sa.BigInteger(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "queued",
                "streaming",
                "succeeded",
                "cancelled",
                "interrupted",
                "failed",
                name="request_state",
            ),
            nullable=False,
        ),
        sa.Column("model_name", sa.Text(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "enqueued_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("first_chunk_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "(purpose = 'chat' AND trigger_message_id IS NOT NULL) OR (purpose = 'summary' AND trigger_message_id IS NULL AND output_message_id IS NULL AND input_tokens <= 180)",
            name="ck_ai_requests_4",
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
        sa.ForeignKeyConstraint(
            ["case_id", "output_message_id"],
            ["messages.case_id", "messages.id"],
            name=op.f("fk_ai_requests_case_id_output_message_id_messages"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["case_id", "trigger_message_id"],
            ["messages.case_id", "messages.id"],
            name=op.f("fk_ai_requests_case_id_trigger_message_id_messages"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["case_id"],
            ["cases.id"],
            name=op.f("fk_ai_requests_case_id_cases"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_requests")),
        sa.UniqueConstraint(
            "case_id",
            "trigger_message_id",
            "attempt_no",
            name=op.f("uq_ai_requests_case_id_trigger_message_id_attempt_no"),
        ),
        sa.UniqueConstraint("output_message_id", name=op.f("uq_ai_requests_output_message_id")),
        sa.UniqueConstraint("request_id", name=op.f("uq_ai_requests_request_id")),
    )
    op.create_index(
        op.f("ix_ai_requests_case_id_started_at"),
        "ai_requests",
        ["case_id", "started_at"],
        unique=False,
    )
    op.create_index(
        "one_live_chat_ai",
        "ai_requests",
        ["case_id"],
        unique=True,
        postgresql_where=sa.text("purpose = 'chat' AND status IN ('queued', 'streaming')"),
    )
    op.create_table(
        "chat_summaries",
        sa.Column("ai_request_id", sa.BigInteger(), nullable=False),
        sa.Column("model_text", sa.Text(), nullable=False),
        sa.Column("edited_text", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.Enum("draft", "edited", "approved", "rejected", name="review_state"),
            nullable=False,
        ),
        sa.Column("revision", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("reviewed_by", sa.BigInteger(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(status = 'draft') = (reviewed_by IS NULL) AND (reviewed_by IS NULL) = (reviewed_at IS NULL)",
            name="ck_chat_summaries_5",
        ),
        sa.CheckConstraint("status <> 'draft' OR edited_text IS NULL", name="ck_chat_summaries_3"),
        sa.CheckConstraint(
            "status <> 'edited' OR edited_text IS NOT NULL", name="ck_chat_summaries_2"
        ),
        sa.CheckConstraint(
            "edited_text IS NULL OR length(btrim(edited_text)) > 0", name="ck_chat_summaries_1"
        ),
        sa.CheckConstraint("revision >= 0", name="ck_chat_summaries_4"),
        sa.ForeignKeyConstraint(
            ["ai_request_id"],
            ["ai_requests.id"],
            name=op.f("fk_chat_summaries_ai_request_id_ai_requests"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by"],
            ["users.id"],
            name=op.f("fk_chat_summaries_reviewed_by_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("ai_request_id", name=op.f("pk_chat_summaries")),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("chat_summaries")
    op.drop_index(
        "one_live_chat_ai",
        table_name="ai_requests",
        postgresql_where=sa.text("purpose = 'chat' AND status IN ('queued', 'streaming')"),
    )
    op.drop_index(op.f("ix_ai_requests_case_id_started_at"), table_name="ai_requests")
    op.drop_table("ai_requests")
    op.drop_table("messages")
    op.drop_index(
        "one_event_per_transition",
        table_name="case_events",
        postgresql_where=sa.text("reservation_id IS NOT NULL"),
    )
    op.drop_index(op.f("ix_case_events_case_id_occurred_at"), table_name="case_events")
    op.drop_table("case_events")
    op.drop_index(
        "one_live_item",
        table_name="reservations",
        postgresql_where=sa.text("status IN ('active', 'delivered')"),
    )
    op.drop_index(
        "one_live_case",
        table_name="reservations",
        postgresql_where=sa.text("status IN ('active', 'delivered')"),
    )
    op.drop_index(op.f("ix_reservations_item_id_reserved_at"), table_name="reservations")
    op.drop_index(op.f("ix_reservations_case_id_reserved_at"), table_name="reservations")
    op.drop_table("reservations")
    op.drop_index(op.f("ix_internal_notes_case_id_created_at"), table_name="internal_notes")
    op.drop_table("internal_notes")
    op.drop_index(op.f("ix_driver_reports_vehicle_id_kind_found_at"), table_name="driver_reports")
    op.drop_index(op.f("ix_driver_reports_item_id"), table_name="driver_reports")
    op.drop_table("driver_reports")
    op.drop_index(op.f("ix_cases_trip_id"), table_name="cases")
    op.drop_index(op.f("ix_cases_status_kind"), table_name="cases")
    op.drop_index(op.f("ix_cases_operator_id_status"), table_name="cases")
    op.drop_table("cases")
    op.drop_index(op.f("ix_trips_vehicle_id_ended_at"), table_name="trips")
    op.drop_index(op.f("ix_trips_passenger_id_ended_at"), table_name="trips")
    op.drop_table("trips")
    op.drop_index(op.f("ix_items_merged_into_id"), table_name="items")
    op.drop_table("items")
    op.drop_table("vehicles")
    op.drop_table("users")

    # PostgreSQL keeps named enum types after DROP TABLE.
    op.execute("DROP TYPE user_role")
    op.execute("DROP TYPE case_state")
    op.execute("DROP TYPE item_kind")
    op.execute("DROP TYPE sender_kind")
    op.execute("DROP TYPE message_state")
    op.execute("DROP TYPE request_kind")
    op.execute("DROP TYPE request_state")
    op.execute("DROP TYPE reservation_state")
    op.execute("DROP TYPE event_kind")
    op.execute("DROP TYPE review_state")
