import tempfile
import unittest
from pathlib import Path
from storage.database import Database
from core.backup import BackupService
from core.device import get_or_create_device

class BackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.source = self.base / "work"
        self.source.mkdir()
        self.file = self.source / "note.txt"
        self.file.write_text("first", encoding="utf-8")
        self.db = Database(self.base / "meta.db")
        self.db.initialize()
        self.device = get_or_create_device(self.db)
        self.service = BackupService(self.db, self.base / "objects", self.device)

    def test_backup_creates_version_and_deduplicates_unchanged_file(self):
        first = self.service.backup_path(self.source)
        second = self.service.backup_path(self.source)
        self.assertEqual(first["new_versions"], 1)
        self.assertEqual(second["new_versions"], 0)
        self.assertEqual(second["unchanged"], 1)
        self.file.write_text("second", encoding="utf-8")
        third = self.service.backup_path(self.source)
        self.assertEqual(third["new_versions"], 1)
        self.assertEqual(len(self.service.history(self.file)), 2)

    def test_operation_status_is_completed(self):
        self.service.backup_path(self.source)
        operation = self.db.fetchone("SELECT status, finished_at FROM operations ORDER BY created_at DESC LIMIT 1")
        self.assertEqual(operation["status"], "completed")
        self.assertIsNotNone(operation["finished_at"])

    def test_verify_storage_reports_good_object(self):
        self.service.backup_path(self.source)
        result = self.service.verify_storage()
        self.assertEqual(result["total"], 1)
        self.assertEqual(len(result["good"]), 1)
        self.assertEqual(result["damaged"], [])

    def test_symlink_file_is_not_backed_up(self):
        target = self.source / "target.txt"
        target.write_text("target", encoding="utf-8")
        link = self.source / "link.txt"
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("Создание символических ссылок недоступно")
        result = self.service.backup_path(self.source)
        self.assertEqual(result["files"], 2)  # исходный note.txt и target.txt

if __name__ == "__main__":
    unittest.main()
