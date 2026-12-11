import uuid
from pathlib import Path
from datetime import datetime, timezone
from core.scanner import scan_path
from storage.object_store import ObjectStore

def utc_now():
    return datetime.now(timezone.utc).isoformat()

class BackupService:
    def __init__(self, db, objects_dir: Path, device_id: str):
        self.db = db
        self.store = ObjectStore(objects_dir)
        self.device_id = device_id

    def backup_path(self, source: Path):
        source = source.expanduser().resolve()
        files_count = new_versions = unchanged = 0

        if source.is_file():
            root_path = source.parent
        else:
            root_path = source

        root = self.db.fetchone("SELECT root_id FROM sync_roots WHERE source_path = ?", (str(root_path),))
        if root:
            root_id = root["root_id"]
        else:
            root_id = str(uuid.uuid4())
            self.db.execute(
                "INSERT INTO sync_roots(root_id, source_path, created_at) VALUES (?, ?, ?)",
                (root_id, str(root_path), utc_now())
            )

        for _, file_path, relative, size, digest in scan_path(source):
            files_count += 1
            file_row = self.db.fetchone(
                "SELECT file_id FROM files WHERE root_id = ? AND relative_path = ?",
                (root_id, relative)
            )
            if file_row:
                file_id = file_row["file_id"]
                latest = self.db.fetchone(
                    "SELECT object_hash FROM file_versions WHERE file_id = ? ORDER BY created_at DESC LIMIT 1",
                    (file_id,)
                )
                if latest and latest["object_hash"] == digest:
                    unchanged += 1
                    continue
            else:
                file_id = str(uuid.uuid4())
                self.db.execute(
                    "INSERT INTO files(file_id, root_id, relative_path, created_at) VALUES (?, ?, ?, ?)",
                    (file_id, root_id, relative, utc_now())
                )

            object_path = self.store.put_file(file_path, digest)
            self.db.execute(
                "INSERT OR IGNORE INTO objects(sha256, size, storage_path, created_at) VALUES (?, ?, ?, ?)",
                (digest, size, str(object_path), utc_now())
            )
            version_id = str(uuid.uuid4())
            self.db.execute(
                """INSERT INTO file_versions
                   (version_id, file_id, object_hash, device_id, size, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (version_id, file_id, digest, self.device_id, size, utc_now())
            )
            new_versions += 1

        return {"files": files_count, "new_versions": new_versions, "unchanged": unchanged}

    def history(self, source_file: Path):
        source_file = source_file.expanduser().resolve()
        root_path = str(source_file.parent)
        relative = source_file.name
        return self.db.fetchall(
            """SELECT v.version_id, v.created_at, v.size, v.object_hash AS sha256
               FROM file_versions v
               JOIN files f ON f.file_id = v.file_id
               JOIN sync_roots r ON r.root_id = f.root_id
               WHERE r.source_path = ? AND f.relative_path = ?
               ORDER BY v.created_at DESC""",
            (root_path, relative)
        )
