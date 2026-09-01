"""Baseline the current CRM schema for new deployments.

Revision ID: 20260830_0001
Revises: None
Create Date: 2026-08-30
"""
from alembic import op

from app.database import Base
import app.models  # noqa: F401

revision = "20260830_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # checkfirst makes this baseline safe for a freshly restored current schema.
    Base.metadata.create_all(bind=op.get_bind(), checkfirst=True)


def downgrade() -> None:
    # A baseline downgrade must never destroy a production CRM database.
    raise RuntimeError("The baseline schema cannot be downgraded destructively")
