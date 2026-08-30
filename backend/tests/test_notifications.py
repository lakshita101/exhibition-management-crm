import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import NotificationDeliveryAttempt, Role, User
from app.routers.notifications import create_notification, preference, suppress_legacy_notification_emails


class NotificationDeliveryTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        role = Role(name="Sales Executive")
        self.db.add(role)
        self.db.flush()
        self.user = User(name="Sales", email="sales@example.com", password_hash="x", role_id=role.id)
        self.db.add(self.user)
        self.db.flush()

    def tearDown(self):
        self.db.close()

    def test_internal_notification_does_not_queue_email(self):
        create_notification(self.db, self.user.id, "New Lead Assigned", "Lead assigned", "A lead was assigned")
        self.db.flush()
        self.assertEqual(self.db.query(NotificationDeliveryAttempt).count(), 0)

    def test_email_delivery_requires_explicit_opt_in(self):
        preference(self.db, self.user.id).email_enabled = True
        create_notification(self.db, self.user.id, "System Alert", "Essential alert", "Explicit email",
                            deliver_email=True)
        self.db.flush()
        self.assertEqual(self.db.query(NotificationDeliveryAttempt).count(), 1)

    def test_old_pending_notification_email_is_suppressed(self):
        preference(self.db, self.user.id).email_enabled = True
        notification = create_notification(self.db, self.user.id, "System Alert", "Old alert", "Old queued email",
                                           deliver_email=True)
        self.db.flush()
        attempt = self.db.query(NotificationDeliveryAttempt).filter_by(notification_id=notification.id).one()
        suppress_legacy_notification_emails(self.db)
        self.db.refresh(attempt)
        self.assertEqual(attempt.status, "Suppressed")


if __name__ == "__main__":
    unittest.main()
