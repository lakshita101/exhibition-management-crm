import unittest

from app.background_worker import scheduler_lock


class BackgroundWorkerLockTests(unittest.TestCase):
    def test_only_one_local_scheduler_lock_is_active(self):
        with scheduler_lock() as first:
            self.assertTrue(first)
            with scheduler_lock() as second:
                self.assertFalse(second)


if __name__ == "__main__":
    unittest.main()
