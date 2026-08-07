"""Idempotent mock data for Module 6 – Booth & Stall Management."""

import json
from datetime import datetime, timedelta
from decimal import Decimal

from app.database import SessionLocal
from app.models import (Booth, BoothAuditLog, BoothBooking, BoothCategory, Client,
                        ClientQuotation, Exhibition, Invoice, User)
from app.routers.booths import pricing, seed_categories


BOOTH_TYPES = [
    "Shell Scheme Booth", "Bare Space Booth", "Premium Booth", "Corner Booth",
    "Island Booth", "Pavilion Booth", "Outdoor Booth", "Custom Designed Booth",
]
STATES = ["Available", "Available", "Reserved", "Payment Pending", "Confirmed", "Occupied", "Completed", "Cancelled"]


def seed():
    db = SessionLocal()
    try:
        seed_categories(db)
        categories = {row.name: row for row in db.query(BoothCategory).all()}
        exhibitions = db.query(Exhibition).filter(Exhibition.name != "abc").order_by(Exhibition.id).limit(4).all()
        clients = db.query(Client).filter(Client.is_archived.is_(False)).order_by(Client.id).all()
        executives = {row.id: row for row in db.query(User).filter(User.role.has(name="Sales Executive"), User.is_active.is_(True)).all()}
        fallback_executive = next(iter(executives.values()), None)
        if not exhibitions or not clients or not fallback_executive:
            raise RuntimeError("Seed requires exhibitions, clients, and an active Sales Executive")

        created_booths = created_bookings = 0
        for exhibition_index, exhibition in enumerate(exhibitions):
            hall = exhibition.hall_number or f"H{exhibition_index + 1}"
            for position in range(1, 9):
                booth_number = f"M-{exhibition_index + 1}{position:02d}"
                existing = db.query(Booth).filter_by(exhibition_id=exhibition.id, hall_number=hall, booth_number=booth_number).first()
                if existing:
                    continue
                category = categories[BOOTH_TYPES[(position - 1) % len(BOOTH_TYPES)]]
                width = Decimal(str(3 + (position % 3)))
                length = Decimal(str(3 + ((position + 1) % 3)))
                area = width * length
                rate = Decimal(str(180 + exhibition_index * 25 + position * 15))
                discount = Decimal(str(50 * (position % 3)))
                total, gst, final = pricing(area, rate, discount, Decimal("18"))
                state = STATES[(position - 1) % len(STATES)]
                booth = Booth(
                    exhibition_id=exhibition.id, hall_number=hall, booth_number=booth_number,
                    category_id=category.id, area=area, width=width, length=length,
                    price_per_sqm=rate, total_price=total, gst_rate=Decimal("18"),
                    gst_amount=gst, discount=discount, final_price=final,
                    availability_status="Available" if state == "Available" else "Booked" if state in {"Confirmed", "Occupied"} else state,
                    booking_status=state, is_published=True, is_archived=False,
                )
                db.add(booth); db.flush(); booth.booth_code = f"BOOTH-{booth.id:06d}"
                db.add(BoothAuditLog(booth_id=booth.id, actor_id=fallback_executive.id, action="mock_inventory_created", details=json.dumps({"category": category.name, "state": state})))
                created_booths += 1

                if state != "Available":
                    client = clients[(exhibition_index * 8 + position - 1) % len(clients)]
                    executive = executives.get(client.assigned_to) or fallback_executive
                    now = datetime.now()
                    expires = now + timedelta(hours=24 + position)
                    booking_status = state
                    confirmed_at = now - timedelta(days=1) if state in {"Confirmed", "Occupied", "Completed"} else None
                    cancelled_at = now - timedelta(hours=2) if state == "Cancelled" else None
                    booking = BoothBooking(
                        booth_id=booth.id, client_id=client.id, sales_executive_id=executive.id,
                        status=booking_status, reserved_at=now - timedelta(hours=position),
                        expires_at=expires if state in {"Reserved", "Payment Pending"} else None,
                        confirmed_at=confirmed_at, cancelled_at=cancelled_at,
                        total_price=total, gst_amount=gst, discount=discount, final_price=final,
                        notes=f"Mock {state.lower()} booking for {exhibition.name}",
                    )
                    db.add(booking); db.flush(); booking.booking_code = f"BOOTH-BOOK-{booking.id:06d}"
                    quotation = ClientQuotation(
                        client_id=client.id, quotation_number=f"QT-BOOTH-{booking.id:06d}",
                        amount=final, status="Accepted" if state in {"Confirmed", "Occupied", "Completed"} else "Sent",
                        booth_booking_id=booking.id,
                    )
                    db.add(quotation); db.flush()
                    paid = final if state in {"Confirmed", "Occupied", "Completed"} else final / 2 if state == "Payment Pending" else Decimal("0")
                    invoice = Invoice(
                        invoice_number=f"INV-BOOTH-{booking.id:06d}", client_id=client.id,
                        exhibition=exhibition.name, amount=final, paid_amount=paid,
                        status="Paid" if paid == final else "Pending", due_at=expires,
                        booth_booking_id=booking.id,
                    )
                    db.add(invoice); db.flush(); booking.quotation_id = quotation.id; booking.invoice_id = invoice.id
                    booth.assigned_client_id = None if state == "Cancelled" else client.id
                    booth.sales_executive_id = None if state == "Cancelled" else executive.id
                    booth.reservation_expires_at = expires if state in {"Reserved", "Payment Pending"} else None
                    db.add(BoothAuditLog(booth_id=booth.id, actor_id=executive.id, action=f"mock_{state.lower().replace(' ', '_')}", details=json.dumps({"booking": booking.booking_code, "client": client.company_name})))
                    created_bookings += 1
        db.commit()
        print(f"Created {created_booths} mock booths and {created_bookings} linked bookings.")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    seed()
