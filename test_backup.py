import tempfile
import unittest
from pathlib import Path
from storage.database import Database
from core.backup import BackupService
from core.device import get_or_create_device

class BackupTests(unittest.TestCase):
    def test_backup_creates_version_and_deduplicates_unchanged_file(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            source = base / "work"
            source.mkdir()
            file = source / "note.txt"
            file.write_text("first", encoding="utf-8")

            db = Database(base / "meta.db")
            db.initialize()
            device = get_or_create_device(db)
            service = BackupService(db, base / "objects", device)

            first = service.backup_path(source)
            second = service.backup_path(source)

            self.assertEqual(first["new_versions"], 1)
            self.assertEqual(second["new_versions"], 0)
            self.assertEqual(second["unchanged"], 1)

            file.write_text("second", encoding="utf-8")
            third = service.backup_path(source)
            self.assertEqual(third["new_versions"], 1)
            self.assertEqual(len(service.history(file)), 2)

if __name__ == "__main__":
    unittest.main()
