"""Remove references to booth records that no longer exist.

Revision ID: 20260902_0003
Revises: 20260901_0002
Create Date: 2026-09-02

Financial records are preserved: quotations have only their invalid booth link
cleared, invoices have only their invalid booking link cleared, and only booking
rows whose required booth is missing are removed.
"""
from alembic import op


revision = "20260902_0003"
down_revision = "20260901_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()

    connection.exec_driver_sql(
        """
        UPDATE client_quotations
        SET booth_id = NULL
        WHERE booth_id IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM booths WHERE booths.id = client_quotations.booth_id)
        """
    )
    connection.exec_driver_sql(
        """
        UPDATE client_quotations
        SET booth_booking_id = NULL
        WHERE booth_booking_id IN (
            SELECT booth_bookings.id FROM booth_bookings
            WHERE NOT EXISTS (SELECT 1 FROM booths WHERE booths.id = booth_bookings.booth_id)
        )
        """
    )
    connection.exec_driver_sql(
        """
        UPDATE invoices
        SET booth_booking_id = NULL
        WHERE booth_booking_id IN (
            SELECT booth_bookings.id FROM booth_bookings
            WHERE NOT EXISTS (SELECT 1 FROM booths WHERE booths.id = booth_bookings.booth_id)
        )
        """
    )
    connection.exec_driver_sql(
        """
        UPDATE design_requests
        SET booking_id = NULL
        WHERE booking_id IN (
            SELECT booth_bookings.id FROM booth_bookings
            WHERE NOT EXISTS (SELECT 1 FROM booths WHERE booths.id = booth_bookings.booth_id)
        )
        """
    )
    connection.exec_driver_sql(
        """
        DELETE FROM booth_bookings
        WHERE NOT EXISTS (SELECT 1 FROM booths WHERE booths.id = booth_bookings.booth_id)
        """
    )


def downgrade() -> None:
    # Invalid relationships cannot be reconstructed safely. The pre-migration
    # database backup is the recovery path for this one-way data repair.
    pass
