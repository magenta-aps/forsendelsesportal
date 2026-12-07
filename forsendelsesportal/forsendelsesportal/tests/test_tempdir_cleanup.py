from datetime import timedelta
from pathlib import Path

from django.core.management import call_command
from django.utils import timezone

from forsendelsesportal.tests.base import DocumentBatchTestMixin, TestCase


class TempdirCleanupTest(DocumentBatchTestMixin, TestCase):

    def setUp(self):
        self.history_item = self.documentbatch1.history.first()
        tmp_dir = Path("/tmp")
        self.work_dir = tmp_dir / f"batch_{self.documentbatch1.pk}"
        self.work_dir.mkdir(exist_ok=True)
        self.work_file = self.work_dir / "1234567890.txt"
        self.work_file.write_text("Testdata")

    def tearDown(self):
        if self.work_dir.is_dir():
            for file in self.work_dir.iterdir():
                file.unlink()
            self.work_dir.rmdir()

    def test_cleanup(self):
        self.history_item.history_date = timezone.now() - timedelta(days=7)
        self.history_item.save()
        self.assertTrue(self.work_dir.is_dir())
        self.assertTrue(self.work_file.is_file())
        call_command("tempdir_cleanup", 7)
        self.assertFalse(self.work_dir.is_dir())
        self.assertFalse(self.work_file.is_file())

    def test_not_cleanup(self):
        self.history_item.history_date = timezone.now() - timedelta(days=6)
        self.history_item.save()
        self.assertTrue(self.work_dir.is_dir())
        self.assertTrue(self.work_file.is_file())
        call_command("tempdir_cleanup", 7)
        self.assertTrue(self.work_dir.is_dir())
        self.assertTrue(self.work_file.is_file())

    def test_nonbatch_dir(self):
        other_dir = Path("/tmp") / "foobar"
        other_dir.mkdir()
        try:
            call_command("tempdir_cleanup", 7)
            self.assertTrue(self.work_dir.is_dir())  # not deleted
        finally:
            if other_dir.is_dir():
                other_dir.rmdir()

    def test_batch_non_number(self):
        other_dir = Path("/tmp") / "batch_foo"
        other_dir.mkdir()
        try:
            call_command("tempdir_cleanup", 7)
            self.assertTrue(self.work_dir.is_dir())  # not deleted
        finally:
            if other_dir.is_dir():
                other_dir.rmdir()

    def test_batch_not_exists(self):
        batch_dir = Path("/tmp") / "batch_999"
        batch_dir.mkdir()
        try:
            call_command("tempdir_cleanup", 7)
            self.assertFalse(batch_dir.is_dir())  # deleted
        finally:
            if batch_dir.is_dir():
                batch_dir.rmdir()

    def test_handle_zero(self):
        with self.assertRaises(ValueError):
            call_command("tempdir_cleanup", 0)

    def test_handle_negative(self):
        with self.assertRaises(ValueError):
            call_command("tempdir_cleanup", -1)
