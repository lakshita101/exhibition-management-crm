"""Singleton scheduler for CRM background work.

Run one or more worker processes safely. PostgreSQL advisory locking elects a
single active scheduler across hosts/dynos. SQLite uses a non-blocking file
lock for local development. Each job gets an independent database transaction
so one failure cannot stop the other schedules.
"""

import logging
import os
import signal
import time
from contextlib import contextmanager

from sqlalchemy import text

from app.config import data_path
from app.database import DATABASE_URL, SessionLocal, engine


LOGGER = logging.getLogger("globesctive.background_worker")
LOCK_KEY = int(os.getenv("BACKGROUND_WORKER_LOCK_KEY", "17012026"))
INTERVAL_SECONDS = max(5, int(os.getenv("BACKGROUND_JOB_INTERVAL_SECONDS", "60")))
LOCK_RETRY_SECONDS = max(5, int(os.getenv("BACKGROUND_LOCK_RETRY_SECONDS", "30")))
_stop = False


def _request_stop(*_args):
    global _stop
    _stop = True


@contextmanager
def scheduler_lock():
    """Yield True only to the process elected as the active scheduler."""
    if DATABASE_URL.startswith("postgresql"):
        connection = engine.connect()
        acquired = bool(connection.execute(
            text("SELECT pg_try_advisory_lock(:lock_key)"), {"lock_key": LOCK_KEY}
        ).scalar())
        try:
            yield acquired
        finally:
            if acquired:
                connection.execute(
                    text("SELECT pg_advisory_unlock(:lock_key)"), {"lock_key": LOCK_KEY}
                )
            connection.close()
        return

    import fcntl

    lock_path = data_path(".background-worker.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("a+")
    acquired = False
    try:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            acquired = True
        except BlockingIOError:
            pass
        yield acquired
    finally:
        if acquired:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()


def _jobs():
    from app.routers import booths, communications, governance, invoices, notifications, reports

    return (
        ("expire booth reservations", booths.expire_reservations),
        ("sync overdue invoices", invoices.sync_overdue),
        ("deliver scheduled notifications", notifications.process_scheduled_notifications),
        ("deliver communication queue", communications.process_communication_queue),
        ("deliver scheduled reports", reports.process_scheduled_reports),
        ("run local database backups", governance.process_automatic_backups),
    )


def run_cycle() -> None:
    for name, job in _jobs():
        db = SessionLocal()
        try:
            job(db)
        except Exception:
            db.rollback()
            LOGGER.exception("Scheduled job failed: %s", name)
        finally:
            db.close()


def run_forever() -> None:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    signal.signal(signal.SIGTERM, _request_stop)
    signal.signal(signal.SIGINT, _request_stop)
    while not _stop:
        with scheduler_lock() as acquired:
            if not acquired:
                LOGGER.info("Another worker owns the scheduler lock; retrying in %ss", LOCK_RETRY_SECONDS)
                time.sleep(LOCK_RETRY_SECONDS)
                continue
            LOGGER.info("Scheduler lock acquired; background jobs are active")
            while not _stop:
                started = time.monotonic()
                run_cycle()
                remaining = max(0, INTERVAL_SECONDS - (time.monotonic() - started))
                end = time.monotonic() + remaining
                while not _stop and time.monotonic() < end:
                    time.sleep(min(1, end - time.monotonic()))


if __name__ == "__main__":
    run_forever()
