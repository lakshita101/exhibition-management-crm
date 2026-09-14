"""Add the sales-owned lead brief and its generated file reference.

Revision ID: 20260913_0004
Revises: 20260902_0003
"""
from alembic import op
import sqlalchemy as sa


revision = "20260913_0004"
down_revision = "20260902_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("lead_attachments", sa.Column("category", sa.String(length=40), nullable=False, server_default="Lead Document"))
    op.add_column("leads", sa.Column("brief_json", sa.Text(), nullable=True))
    op.add_column("leads", sa.Column("brief_attachment_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_leads_brief_attachment", "leads", "lead_attachments", ["brief_attachment_id"], ["id"])


def downgrade() -> None:
    op.drop_constraint("fk_leads_brief_attachment", "leads", type_="foreignkey")
    op.drop_column("leads", "brief_attachment_id")
    op.drop_column("leads", "brief_json")
    op.drop_column("lead_attachments", "category")
