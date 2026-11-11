"""Allow complete quotation email delivery results.

Revision ID: 20260901_0002
Revises: 20260830_0001
Create Date: 2026-09-01
"""
from alembic import op
import sqlalchemy as sa


revision = "20260901_0002"
down_revision = "20260830_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A new database is bootstrapped from current ORM metadata by the baseline,
    # where this field is already VARCHAR(255). Keep the historical migration
    # meaningful for older schemas without issuing a duplicate alteration.
    column = next(
        item for item in sa.inspect(op.get_bind()).get_columns("quotation_delivery_logs")
        if item["name"] == "delivery_status"
    )
    if getattr(column["type"], "length", None) is None or column["type"].length < 255:
        op.alter_column(
            "quotation_delivery_logs",
            "delivery_status",
            existing_type=sa.String(length=40),
            type_=sa.String(length=255),
            existing_nullable=False,
        )


def downgrade() -> None:
    raise RuntimeError("Delivery statuses cannot be safely truncated during downgrade")
