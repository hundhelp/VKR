import os
import tempfile
from pathlib import Path
from core.integrity import sha256_file

class RestoreService:
    def __init__(self, db, objects_dir: Path):
        self.db = db
        self.objects_dir = Path(objects_dir)

    def restore(self, version_id: str, destination: Path, overwrite: bool = False):
        row = self.db.fetchone(
            """SELECT o.sha256, o.size, o.storage_path
               FROM file_versions v
               JOIN objects o ON o.sha256 = v.object_hash
               WHERE v.version_id = ?""",
            (version_id,)
        )
        if not row:
            raise ValueError(f"Версия не найдена: {version_id}")

        source = Path(row["storage_path"])
        if not source.is_file() or source.stat().st_size != row["size"] or sha256_file(source) != row["sha256"]:
            raise RuntimeError("Объект отсутствует или повреждён; восстановление отменено")

        destination = Path(destination).expanduser().resolve()
        if destination.exists() and not overwrite:
            raise FileExistsError(
                f"Файл уже существует: {destination}. Для перезаписи используйте параметр --overwrite."
            )
        destination.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=".restore_", dir=destination.parent)
        os.close(fd)
        temp_path = Path(temp_name)
        try:
            with source.open("rb") as src, temp_path.open("wb") as dst:
                while True:
                    chunk = src.read(1024 * 1024)
                    if not chunk:
                        break
                    dst.write(chunk)
                dst.flush()
                os.fsync(dst.fileno())
            if temp_path.stat().st_size != row["size"] or sha256_file(temp_path) != row["sha256"]:
                raise RuntimeError("Проверка восстановленного файла не пройдена")
            if destination.exists() and not overwrite:
                raise FileExistsError(f"Файл уже существует: {destination}")
            os.replace(temp_path, destination)
        finally:
            if temp_path.exists():
                temp_path.unlink()
