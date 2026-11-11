"""Add sales budget estimator records and attachments."""
from alembic import op
import sqlalchemy as sa

revision = "20260927_0005"
down_revision = "20260913_0004"
branch_labels = None
depends_on = None

def upgrade() -> None:
    # See 0004: the baseline is model-backed, so new databases can already
    # contain these tables before this historical revision is reached.
    existing_tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "budget_estimates" not in existing_tables:
        op.create_table("budget_estimates", sa.Column("id",sa.Integer(),primary_key=True),sa.Column("estimate_code",sa.String(40),nullable=False,unique=True),sa.Column("client_id",sa.Integer(),sa.ForeignKey("clients.id")),sa.Column("exhibition_id",sa.Integer(),sa.ForeignKey("exhibitions.id")),sa.Column("event_name",sa.String(160),nullable=False),sa.Column("city",sa.String(80),nullable=False),sa.Column("venue",sa.String(180)),sa.Column("stall_size_sqm",sa.Numeric(10,2),nullable=False),sa.Column("open_sides",sa.Integer(),nullable=False),sa.Column("stall_type",sa.String(30),nullable=False),sa.Column("event_start_date",sa.Date()),sa.Column("event_end_date",sa.Date()),sa.Column("installation_deadline",sa.DateTime()),sa.Column("client_budget",sa.Numeric(14,2)),sa.Column("estimated_cost",sa.Numeric(14,2),nullable=False),sa.Column("recommended_selling_price",sa.Numeric(14,2),nullable=False),sa.Column("expected_gross_margin",sa.Numeric(6,2),nullable=False),sa.Column("budget_status",sa.String(40),nullable=False),sa.Column("ai_provider",sa.String(30)),sa.Column("ai_summary",sa.Text()),sa.Column("created_by",sa.Integer(),sa.ForeignKey("users.id"),nullable=False),sa.Column("created_at",sa.DateTime(),nullable=False),sa.Column("updated_at",sa.DateTime(),nullable=False))
    if "budget_estimate_items" not in existing_tables:
        op.create_table("budget_estimate_items",sa.Column("id",sa.Integer(),primary_key=True),sa.Column("estimate_id",sa.Integer(),sa.ForeignKey("budget_estimates.id"),nullable=False),sa.Column("category",sa.String(80),nullable=False),sa.Column("estimated_cost",sa.Numeric(14,2),nullable=False),sa.Column("notes",sa.Text()))
    if "budget_estimate_attachments" not in existing_tables:
        op.create_table("budget_estimate_attachments",sa.Column("id",sa.Integer(),primary_key=True),sa.Column("estimate_id",sa.Integer(),sa.ForeignKey("budget_estimates.id"),nullable=False),sa.Column("category",sa.String(40),nullable=False),sa.Column("original_name",sa.String(255),nullable=False),sa.Column("stored_name",sa.String(255),nullable=False,unique=True),sa.Column("content_type",sa.String(120),nullable=False),sa.Column("size_bytes",sa.Integer(),nullable=False),sa.Column("uploaded_by",sa.Integer(),sa.ForeignKey("users.id"),nullable=False),sa.Column("created_at",sa.DateTime(),nullable=False))

def downgrade() -> None:
    op.drop_table("budget_estimate_attachments");op.drop_table("budget_estimate_items");op.drop_table("budget_estimates")
