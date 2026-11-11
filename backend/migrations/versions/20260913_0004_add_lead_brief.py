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
    # The baseline revision builds from the current ORM metadata for a fresh
    # deployment.  Guard every operation so that this revision also works when
    # those current-model columns were created by the baseline already.
    inspector = sa.inspect(op.get_bind())
    attachment_columns = {column["name"] for column in inspector.get_columns("lead_attachments")}
    lead_columns = {column["name"] for column in inspector.get_columns("leads")}

    if "category" not in attachment_columns:
        op.add_column("lead_attachments", sa.Column("category", sa.String(length=40), nullable=False, server_default="Lead Document"))
    if "brief_json" not in lead_columns:
        op.add_column("leads", sa.Column("brief_json", sa.Text(), nullable=True))
    if "brief_attachment_id" not in lead_columns:
        op.add_column("leads", sa.Column("brief_attachment_id", sa.Integer(), nullable=True))

    foreign_keys = inspector.get_foreign_keys("leads")
    has_brief_attachment_fk = any(
        foreign_key.get("constrained_columns") == ["brief_attachment_id"]
        and foreign_key.get("referred_table") == "lead_attachments"
        for foreign_key in foreign_keys
    )
    if not has_brief_attachment_fk:
        op.create_foreign_key("fk_leads_brief_attachment", "leads", "lead_attachments", ["brief_attachment_id"], ["id"])


def downgrade() -> None:
    op.drop_constraint("fk_leads_brief_attachment", "leads", type_="foreignkey")
    op.drop_column("leads", "brief_attachment_id")
    op.drop_column("leads", "brief_json")
    op.drop_column("lead_attachments", "category")
