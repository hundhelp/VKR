import tempfile
import unittest
from pathlib import Path
from storage.database import Database
from core.backup import BackupService
from core.restore import RestoreService
from core.device import get_or_create_device

class RestoreTests(unittest.TestCase):
    def test_restore_previous_version(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            source = base / "work"
            source.mkdir()
            file = source / "note.txt"
            file.write_text("first", encoding="utf-8")

            db = Database(base / "meta.db")
            db.initialize()
            device = get_or_create_device(db)
            backup = BackupService(db, base / "objects", device)
            backup.backup_path(source)
            file.write_text("second", encoding="utf-8")
            backup.backup_path(source)

            versions = backup.history(file)
            restore = RestoreService(db, base / "objects")
            target = base / "restored.txt"
            restore.restore(versions[-1]["version_id"], target)
            self.assertEqual(target.read_text(encoding="utf-8"), "first")

if __name__ == "__main__":
    unittest.main()
