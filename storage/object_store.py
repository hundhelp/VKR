import os
import tempfile
from pathlib import Path
from core.integrity import sha256_file

class ObjectStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def path_for(self, digest: str) -> Path:
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError("Некорректный SHA-256")
        return self.root / digest[:2] / f"{digest}.blob"

    def put_file(self, source: Path, expected_hash: str, expected_signature=None) -> Path:
        destination = self.path_for(expected_hash)
        destination.parent.mkdir(parents=True, exist_ok=True)

        if destination.exists():
            if sha256_file(destination) != expected_hash:
                raise RuntimeError(f"Повреждён существующий объект: {destination}")
            return destination

        fd, temp_name = tempfile.mkstemp(prefix=".incoming_", dir=destination.parent)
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

            if expected_signature is not None:
                info = source.stat()
                current = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
                if current != expected_signature:
                    raise RuntimeError(f"Файл изменился во время резервного копирования: {source}")
            if sha256_file(temp_path) != expected_hash:
                raise RuntimeError(f"Контрольная сумма изменилась при копировании: {source}")

            # Если два процесса сохраняют один объект одновременно, уже готовый
            # объект не перезаписывается до проверки его контрольной суммы.
            if destination.exists():
                if sha256_file(destination) != expected_hash:
                    raise RuntimeError(f"Повреждён существующий объект: {destination}")
            else:
                os.replace(temp_path, destination)
        finally:
            if temp_path.exists():
                temp_path.unlink()
        return destination

    def verify(self, digest: str) -> bool:
        path = self.path_for(digest)
        return path.is_file() and sha256_file(path) == digest

    def remove_temporary_files(self):
        removed = 0
        for path in self.root.rglob(".incoming_*"):
            if path.is_file():
                path.unlink()
                removed += 1
        return removed
