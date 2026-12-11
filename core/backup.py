import json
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
        source = source.expanduser()
        if source.is_symlink():
            raise ValueError(f"Резервное копирование символической ссылки не поддерживается: {source}")
        source = source.resolve()
        if not source.exists():
            raise FileNotFoundError(source)
        root_path = source.parent if source.is_file() else source
        root_path_str = str(root_path)
        operation_id = str(uuid.uuid4())
        started = utc_now()
        self.db.execute(
            "INSERT INTO operations(operation_id, operation_type, status, details, created_at) VALUES (?, ?, ?, ?, ?)",
            (operation_id, "backup", "running", json.dumps({"source": str(source)}, ensure_ascii=False), started)
        )
        files_count = new_versions = unchanged = 0
        try:
            with self.db.transaction() as connection:
                root = connection.execute(
                    "SELECT root_id FROM sync_roots WHERE source_path = ?", (root_path_str,)
                ).fetchone()
                if root:
                    root_id = root["root_id"]
                else:
                    root_id = str(uuid.uuid4())
                    connection.execute(
                        "INSERT INTO sync_roots(root_id, source_path, created_at) VALUES (?, ?, ?)",
                        (root_id, root_path_str, utc_now())
                    )

            for _, file_path, relative, size, digest, signature in scan_path(source):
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

                object_path = self.store.put_file(file_path, digest, signature)
                now = utc_now()
                version_id = str(uuid.uuid4())
                # Метаданные одного файла фиксируются одной транзакцией.
                with self.db.transaction() as connection:
                    if not file_row:
                        connection.execute(
                            "INSERT INTO files(file_id, root_id, relative_path, created_at) VALUES (?, ?, ?, ?)",
                            (file_id, root_id, relative, now)
                        )
                    connection.execute(
                        "INSERT OR IGNORE INTO objects(sha256, size, storage_path, created_at) VALUES (?, ?, ?, ?)",
                        (digest, size, str(object_path), now)
                    )
                    connection.execute(
                        """INSERT INTO file_versions
                           (version_id, file_id, object_hash, device_id, size, created_at)
                           VALUES (?, ?, ?, ?, ?, ?)""",
                        (version_id, file_id, digest, self.device_id, size, now)
                    )
                new_versions += 1

            finished = utc_now()
            details = {"source": str(source), "files": files_count,
                       "new_versions": new_versions, "unchanged": unchanged}
            self.db.execute(
                "UPDATE operations SET status = ?, details = ?, finished_at = ? WHERE operation_id = ?",
                ("completed", json.dumps(details, ensure_ascii=False), finished, operation_id)
            )
            return {"files": files_count, "new_versions": new_versions, "unchanged": unchanged}
        except Exception as exc:
            details = {"source": str(source), "error": str(exc)}
            self.db.execute(
                "UPDATE operations SET status = ?, details = ?, finished_at = ? WHERE operation_id = ?",
                ("failed", json.dumps(details, ensure_ascii=False), utc_now(), operation_id)
            )
            raise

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

    def verify_storage(self):
        rows = self.db.fetchall("SELECT sha256, size, storage_path FROM objects ORDER BY sha256")
        good, damaged, missing = [], [], []
        from core.integrity import sha256_file
        for row in rows:
            path = Path(row["storage_path"])
            if not path.is_file():
                missing.append(row["sha256"])
            elif path.stat().st_size != row["size"] or sha256_file(path) != row["sha256"]:
                damaged.append(row["sha256"])
            else:
                good.append(row["sha256"])
        return {"total": len(rows), "good": good, "damaged": damaged, "missing": missing}

    def cleanup_orphans(self):
        referenced = {row["sha256"] for row in self.db.fetchall("SELECT sha256 FROM objects")}
        removed = 0
        for path in self.store.root.rglob("*.blob"):
            if path.stem not in referenced:
                path.unlink()
                removed += 1
        temp_removed = self.store.remove_temporary_files()
        return {"orphan_objects_removed": removed, "temporary_files_removed": temp_removed}

