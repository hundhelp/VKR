import os
import stat
from pathlib import Path
from core.integrity import sha256_file


def _signature(file_stat):
    return (file_stat.st_dev, file_stat.st_ino, file_stat.st_size, file_stat.st_mtime_ns)


def scan_path(source: Path):
    """Yield regular files only; symbolic links are deliberately not followed."""
    source = source.expanduser()
    if source.is_symlink():
        raise ValueError(f"Резервное копирование символической ссылки не поддерживается: {source}")
    source = source.resolve()
    if not source.exists():
        raise FileNotFoundError(source)

    if source.is_file():
        before = source.stat()
        if not stat.S_ISREG(before.st_mode):
            raise ValueError(f"Это не обычный файл: {source}")
        digest = sha256_file(source)
        after = source.stat()
        if _signature(before) != _signature(after):
            raise RuntimeError(f"Файл изменился во время чтения: {source}")
        yield source.parent, source, source.name, after.st_size, digest, _signature(after)
        return

    if not source.is_dir():
        raise ValueError(f"Путь не является файлом или каталогом: {source}")

    for current, dirs, filenames in os.walk(source, followlinks=False):
        current_path = Path(current)
        # Не заходим в каталоги-ссылки и скрытые системные точки монтирования.
        dirs[:] = sorted(d for d in dirs if not (current_path / d).is_symlink())
        for filename in sorted(filenames):
            path = current_path / filename
            if path.is_symlink():
                continue
            before = path.stat()
            if not stat.S_ISREG(before.st_mode):
                continue
            digest = sha256_file(path)
            after = path.stat()
            if _signature(before) != _signature(after):
                raise RuntimeError(f"Файл изменился во время чтения: {path}")
            relative = path.relative_to(source).as_posix()
            yield source, path, relative, after.st_size, digest, _signature(after)
