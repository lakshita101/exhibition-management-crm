from datetime import datetime

from sqlalchemy.orm import Session

from app.models import BoothBooking, DesignRequest, DesignStageHistory, Notification, NotificationPreference, User


def _notification(db: Session, recipient_id: int | None, request: DesignRequest, title: str, message: str, key: str) -> None:
    if not recipient_id or db.query(Notification).filter_by(idempotency_key=key).first():
        return
    preference = db.query(NotificationPreference).filter_by(user_id=recipient_id).first()
    if preference and not preference.in_app_enabled:
        return
    row = Notification(
        notification_type="System Alert",
        title=title,
        message=message,
        recipient_id=recipient_id,
        related_module="Design Request",
        related_record_id=request.id,
        action_url="/designs",
        idempotency_key=key,
    )
    db.add(row)
    db.flush()
    row.notification_code = f"NOTIF-{row.id:06d}"


def ensure_design_request(db: Session, booking, actor_id: int | None = None) -> DesignRequest | None:
    """Create exactly one design project for a confirmed booth booking."""
    existing = db.query(DesignRequest).filter_by(booking_id=booking.id).first()
    if existing:
        return existing
    booth = booking.booth
    # Historical/demo databases can contain orphaned bookings. They are not
    # valid design projects and must never prevent the application starting.
    if booth is None or booking.client is None or booth.exhibition is None:
        return None
    row = DesignRequest(
        client_id=booking.client_id,
        exhibition_id=booth.exhibition_id,
        booth_id=booth.id,
        booking_id=booking.id,
        sales_executive_id=booking.sales_executive_id,
        status="New Request",
        current_stage="New Request",
        required_delivery_date=booth.exhibition.start_date if booth.exhibition else None,
        budget=booking.final_price,
    )
    db.add(row)
    db.flush()
    row.request_code = f"DESIGN-{row.id:06d}"
    db.add(DesignStageHistory(
        design_request_id=row.id,
        stage="New Request",
        status="Completed",
        responsible_user_id=actor_id or booking.sales_executive_id,
        notes="Created automatically from confirmed booth booking",
        completed_at=datetime.utcnow(),
    ))
    _notification(
        db,
        booking.sales_executive_id,
        row,
        f"Design request created: {row.request_code}",
        f"A design request was created for {booking.client.company_name}, booth {booth.booth_number}.",
        f"design-created:{booking.id}:{booking.sales_executive_id}",
    )
    for designer in db.query(User).filter(User.is_active.is_(True), User.role.has(name="Design Team")).all():
        _notification(
            db,
            designer.id,
            row,
            f"New design request: {booking.client.company_name}",
            f"{booth.exhibition.name} · Booth {booth.booth_number} is ready for a design brief and assignment.",
            f"design-created:{booking.id}:{designer.id}",
        )
    return row


def reconcile_confirmed_bookings(db: Session) -> int:
    created = 0
    for booking in db.query(BoothBooking).filter(BoothBooking.status.in_(["Confirmed", "Occupied", "Completed"])).all():
        if not db.query(DesignRequest).filter_by(booking_id=booking.id).first():
            if ensure_design_request(db, booking, booking.sales_executive_id):
                created += 1
    if created:
        db.commit()
    return created
