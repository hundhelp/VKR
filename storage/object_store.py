import os
import tempfile
from pathlib import Path
from core.integrity import sha256_file

class ObjectStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def path_for(self, digest: str) -> Path:
        return self.root / digest[:2] / f"{digest}.blob"

    def put_file(self, source: Path, expected_hash: str) -> Path:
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
                while chunk := src.read(1024 * 1024):
                    dst.write(chunk)
                dst.flush()
                os.fsync(dst.fileno())

            if sha256_file(temp_path) != expected_hash:
                raise RuntimeError(f"Контрольная сумма изменилась при копировании: {source}")

            os.replace(temp_path, destination)
        finally:
            if temp_path.exists():
                temp_path.unlink()
        return destination
