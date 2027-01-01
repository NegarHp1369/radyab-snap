"""Keep merge decisions and replay keys on the original item."""

import sqlalchemy as sa
from alembic import op

revision = "8c65ce1bf7a2"
down_revision = "74dbfb30c035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("items", sa.Column("merge_reason", sa.Text()))
    op.add_column("items", sa.Column("merge_request_id", sa.Uuid()))
    op.add_column("items", sa.Column("merge_request_hash", sa.Text()))
    op.create_unique_constraint(
        "one_item_merge_per_request", "items", ["merged_by", "merge_request_id"]
    )
    op.create_check_constraint(
        "ck_items_merge_request",
        "items",
        "(merge_reason IS NULL AND merge_request_id IS NULL AND merge_request_hash IS NULL)"
        " OR (merged_by IS NOT NULL AND merge_reason IS NOT NULL AND "
        "length(btrim(merge_reason)) > 0 AND merge_request_id IS NOT NULL "
        "AND merge_request_hash IS NOT NULL)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_items_merge_request", "items", type_="check")
    op.drop_constraint("one_item_merge_per_request", "items", type_="unique")
    op.drop_column("items", "merge_request_hash")
    op.drop_column("items", "merge_request_id")
    op.drop_column("items", "merge_reason")
