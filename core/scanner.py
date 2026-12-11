from pathlib import Path
from core.integrity import sha256_file

def scan_path(source: Path):
    source = source.expanduser().resolve()
    if not source.exists():
        raise FileNotFoundError(source)

    if source.is_file():
        yield source.parent, source, source.name, source.stat().st_size, sha256_file(source)
        return

    for path in sorted(source.rglob("*")):
        if path.is_file() and not path.is_symlink():
            relative = path.relative_to(source).as_posix()
            stat_before = path.stat()
            digest = sha256_file(path)
            stat_after = path.stat()
            if (stat_before.st_size, stat_before.st_mtime_ns) != (stat_after.st_size, stat_after.st_mtime_ns):
                raise RuntimeError(f"Файл изменился во время чтения: {path}")
            yield source, path, relative, stat_after.st_size, digest
