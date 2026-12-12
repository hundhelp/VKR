"""Файловая общая точка обмена для USB-носителя или общего каталога.

Формат рассчитан на последовательную работу одного компьютера с USB-точкой
обмена. Атомарное создание каталога .writer-lock защищает от двух писателей.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path


SCHEMA_VERSION = 1


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + f".{uuid.uuid4().hex}.tmp")
    try:
        with temp.open("w", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, ensure_ascii=False, sort_keys=True, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


class ExchangeLock:
    """Межпроцессная блокировка через атомарный mkdir (работает на Windows/Linux)."""
    def __init__(self, path: Path, timeout: float = 15.0):
        self.path = path
        self.timeout = timeout
        self.owned = False

    def __enter__(self):
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                self.path.mkdir()
                self.owned = True
                atomic_write_json(self.path / "owner.json", {
                    "pid": os.getpid(), "created_at": utc_now()
                })
                return self
            except FileExistsError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(
                        f"Точка обмена занята (есть {self.path}). "
                        "Проверьте, не выполняется ли другая операция."
                    )
                time.sleep(0.1)

    def __exit__(self, exc_type, exc, tb):
        if self.owned:
            shutil.rmtree(self.path, ignore_errors=True)


class ExchangeStore:
    def __init__(self, root: Path):
        self.root = Path(root).expanduser().resolve()
        self.manifest_path = self.root / "exchange.json"
        self.journal_dir = self.root / "journal"
        self.devices_dir = self.root / "devices"
        self.objects_dir = self.root / "objects"
        self.lock_path = self.root / ".writer-lock"

    def initialize(self) -> dict:
        self.root.mkdir(parents=True, exist_ok=True)
        for directory in (self.journal_dir, self.devices_dir, self.objects_dir):
            directory.mkdir(parents=True, exist_ok=True)
        with ExchangeLock(self.lock_path):
            if self.manifest_path.exists():
                manifest = self._read_manifest()
                return manifest
            manifest = {
                "schema_version": SCHEMA_VERSION,
                "exchange_id": str(uuid.uuid4()),
                "created_at": utc_now(),
                "next_sequence": 1,
            }
            atomic_write_json(self.manifest_path, manifest)
            return manifest

    def _read_manifest(self) -> dict:
        if not self.manifest_path.is_file():
            raise FileNotFoundError(
                f"Точка обмена не инициализирована: {self.root}. "
                "Сначала выполните init-exchange."
            )
        try:
            manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Файл exchange.json повреждён: {exc}") from exc
        if manifest.get("schema_version") != SCHEMA_VERSION:
            raise RuntimeError("Неподдерживаемая версия формата точки обмена")
        return manifest

    @property
    def exchange_id(self) -> str:
        return self._read_manifest()["exchange_id"]

    def register_device(self, device_id: str, name: str) -> None:
        self._read_manifest()
        safe_id = str(uuid.UUID(device_id))
        record = {
            "device_id": safe_id,
            "name": name,
            "registered_at": utc_now(),
        }
        target = self.devices_dir / f"{safe_id}.json"
        with ExchangeLock(self.lock_path):
            if target.exists():
                old = json.loads(target.read_text(encoding="utf-8"))
                # Не затираем дату регистрации при повторном обращении.
                record["registered_at"] = old.get("registered_at", record["registered_at"])
            atomic_write_json(target, record)

    def _store_object(self, source: Path, digest: str, size: int) -> Path:
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError("Некорректный SHA-256 объекта")
        destination = self.objects_dir / digest[:2] / f"{digest}.blob"
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            if destination.stat().st_size != size or sha256_file(destination) != digest:
                raise RuntimeError(f"Объект точки обмена повреждён: {digest}")
            return destination
        temp = destination.with_name(destination.name + f".{uuid.uuid4().hex}.tmp")
        try:
            with Path(source).open("rb") as src, temp.open("wb") as out:
                shutil.copyfileobj(src, out, 1024 * 1024)
                out.flush()
                os.fsync(out.fileno())
            if temp.stat().st_size != size or sha256_file(temp) != digest:
                raise RuntimeError(f"Проверка объекта при публикации не пройдена: {digest}")
            os.replace(temp, destination)
        finally:
            if temp.exists():
                temp.unlink()
        return destination

    def publish(self, event: dict, object_source: Path) -> dict:
        self._read_manifest()
        required = ("event_id", "device_id", "version_id", "root_id",
                    "source_path", "relative_path", "object_hash", "size", "created_at")
        missing = [key for key in required if key not in event]
        if missing:
            raise ValueError("В событии отсутствуют поля: " + ", ".join(missing))
        event_id = str(uuid.UUID(event["event_id"]))
        device_id = str(uuid.UUID(event["device_id"]))
        if not (event["relative_path"] and not Path(event["relative_path"]).is_absolute()
                and ".." not in Path(event["relative_path"]).parts):
            raise ValueError("Недопустимый относительный путь в событии")
        if int(event["size"]) < 0:
            raise ValueError("Размер объекта не может быть отрицательным")

        # Сначала гарантируем наличие проверенного объекта, затем публикуем событие.
        with ExchangeLock(self.lock_path):
            event_path = self._find_event(event_id)
            if event_path:
                existing = json.loads(event_path.read_text(encoding="utf-8"))
                if existing["object_hash"] != event["object_hash"]:
                    raise RuntimeError("event_id уже использован для другого содержимого")
                return existing

            self._store_object(Path(object_source), event["object_hash"], int(event["size"]))
            manifest = self._read_manifest()
            shared_root_id = event.get("shared_root_id")
            if not shared_root_id:
                raise ValueError("В событии отсутствует shared_root_id")
            # Находим последнюю опубликованную ревизию того же логического файла.
            current_head = None
            for journal_file in self.journal_dir.glob("*.json"):
                try:
                    candidate = json.loads(journal_file.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    raise RuntimeError(f"Повреждён файл журнала: {journal_file.name}") from exc
                if (candidate.get("shared_root_id") == shared_root_id
                        and candidate.get("relative_path") == event["relative_path"]):
                    if current_head is None or int(candidate["sequence"]) > int(current_head["sequence"]):
                        current_head = candidate
            base_revision = event.get("base_revision")
            conflict = bool(current_head and base_revision != current_head.get("version_id"))
            # Журнал является источником истины: если процесс завершился после
            # записи события, но до обновления exchange.json, номер не повторяется.
            existing_sequences = []
            for journal_file in self.journal_dir.glob("*.json"):
                try:
                    existing_sequences.append(int(journal_file.stem))
                except ValueError as exc:
                    raise RuntimeError(
                        f"Некорректное имя файла журнала: {journal_file.name}"
                    ) from exc
            sequence = max(int(manifest["next_sequence"]),
                           (max(existing_sequences) + 1) if existing_sequences else 1)
            record = dict(event)
            record.update({
                "event_id": event_id,
                "device_id": device_id,
                "exchange_id": manifest["exchange_id"],
                "sequence": sequence,
                "published_at": utc_now(),
                "event_type": "file_version",
                "shared_root_id": shared_root_id,
                "base_revision": base_revision,
                "conflict": conflict,
                "conflict_with": current_head.get("version_id") if conflict and current_head else None,
                "conflict_device_id": current_head.get("device_id") if conflict and current_head else None,
            })
            target = self.journal_dir / f"{sequence:020d}.json"
            atomic_write_json(target, record)
            manifest["next_sequence"] = sequence + 1
            atomic_write_json(self.manifest_path, manifest)
            return record

    def _find_event(self, event_id: str):
        for path in self.journal_dir.glob("*.json"):
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                raise RuntimeError(f"Повреждён файл журнала: {path.name}")
            if record.get("event_id") == event_id:
                return path
        return None

    def events_after(self, sequence: int) -> list[dict]:
        self._read_manifest()
        events = []
        for path in sorted(self.journal_dir.glob("*.json")):
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise RuntimeError(f"Повреждён файл журнала {path.name}: {exc}") from exc
            if int(record.get("sequence", -1)) > sequence:
                events.append(record)
        events.sort(key=lambda item: int(item["sequence"]))
        expected = sequence + 1
        for event in events:
            if int(event["sequence"]) != expected:
                raise RuntimeError(f"Нарушена последовательность журнала: ожидалось {expected}")
            expected += 1
        return events

    def object_path(self, digest: str) -> Path:
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError("Некорректный SHA-256")
        return self.objects_dir / digest[:2] / f"{digest}.blob"

    def verify(self) -> dict:
        self._read_manifest()
        good, damaged, missing = [], [], []
        for path in self.journal_dir.glob("*.json"):
            try:
                event = json.loads(path.read_text(encoding="utf-8"))
                digest = event["object_hash"]
                obj = self.object_path(digest)
                if not obj.is_file():
                    missing.append(digest)
                elif obj.stat().st_size != int(event["size"]) or sha256_file(obj) != digest:
                    damaged.append(digest)
                else:
                    good.append(digest)
            except Exception:
                damaged.append(path.name)
        return {"events": len(list(self.journal_dir.glob("*.json"))),
                "good_objects": len(set(good)), "damaged": sorted(set(damaged)),
                "missing": sorted(set(missing))}
