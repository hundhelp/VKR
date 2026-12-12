import argparse
from pathlib import Path
from core.backup import BackupService
from core.restore import RestoreService
from storage.database import Database
from core.device import get_or_create_device
from core.exchange import ExchangeStore
from core.exchange_service import ExchangeService
from config import DATA_DIR, DB_PATH, OBJECTS_DIR


def main():
    parser = argparse.ArgumentParser(description="SyncBackup — резервное копирование автономных рабочих мест")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="Инициализация локального хранилища")

    backup_parser = sub.add_parser("backup", help="Создать резервную копию каталога или файла")
    backup_parser.add_argument("path", type=Path, help="Путь к каталогу или файлу")

    history_parser = sub.add_parser("history", help="Показать историю резервных копий файла")
    history_parser.add_argument("path", type=Path, help="Путь к файлу")

    restore_parser = sub.add_parser("restore", help="Восстановить версию файла")
    restore_parser.add_argument("version_id", help="UUID версии")
    restore_parser.add_argument("destination", type=Path, help="Путь для восстановления")
    restore_parser.add_argument("--overwrite", action="store_true", help="Разрешить перезапись существующего файла")

    sub.add_parser("verify", help="Проверить целостность всех резервных объектов")
    sub.add_parser("cleanup", help="Удалить неиспользуемые объекты и временные файлы")

    init_exchange = sub.add_parser("init-exchange", help="Создать общую точку обмена")
    init_exchange.add_argument("path", type=Path, help="Каталог обмена (например, USB:\\SyncBackupExchange)")

    for command, help_text in (
        ("publish", "Опубликовать новые локальные версии в точку обмена"),
        ("pull", "Получить новые события из точки обмена"),
        ("exchange-status", "Показать состояние точки обмена и локальный курсор"),
        ("verify-exchange", "Проверить журнал и объекты точки обмена"),
    ):
        cmd = sub.add_parser(command, help=help_text)
        cmd.add_argument("path", type=Path, help="Путь к каталогу общей точки обмена")
        if command == "publish":
            cmd.add_argument("source_path", type=Path,
                             help="Локальный каталог, ранее добавленный командой backup")
            cmd.add_argument("--share-name", default=None,
                             help="Общее имя папки на всех компьютерах (по умолчанию имя каталога)")

    conflicts_parser = sub.add_parser("conflicts", help="Показать обнаруженные конфликты")
    conflicts_parser.add_argument("path", type=Path, help="Путь к общей точке обмена")

    args = parser.parse_args()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    OBJECTS_DIR.mkdir(parents=True, exist_ok=True)
    db = Database(DB_PATH)
    db.initialize()
    device_id = get_or_create_device(db)

    try:
        if args.command == "init":
            print("SyncBackup инициализирован.")
            print(f"ID рабочего места: {device_id}")
            print(f"Локальное хранилище: {DATA_DIR}")
        elif args.command == "backup":
            result = BackupService(db, OBJECTS_DIR, device_id).backup_path(args.path)
            print(f"Обработано файлов: {result['files']}")
            print(f"Создано новых версий: {result['new_versions']}")
            print(f"Без изменений: {result['unchanged']}")
        elif args.command == "history":
            for item in BackupService(db, OBJECTS_DIR, device_id).history(args.path):
                print(f"{item['version_id']} | {item['created_at']} | {item['sha256']} | {item['size']} байт")
        elif args.command == "restore":
            RestoreService(db, OBJECTS_DIR).restore(args.version_id, args.destination, args.overwrite)
            print(f"Версия восстановлена: {args.destination}")
        elif args.command == "verify":
            result = BackupService(db, OBJECTS_DIR, device_id).verify_storage()
            print(f"Всего объектов: {result['total']}")
            print(f"Исправных: {len(result['good'])}")
            print(f"Повреждённых: {len(result['damaged'])}")
            print(f"Отсутствующих: {len(result['missing'])}")
            if result['damaged'] or result['missing']:
                raise RuntimeError("Обнаружены проблемы целостности хранилища")
        elif args.command == "cleanup":
            result = BackupService(db, OBJECTS_DIR, device_id).cleanup_orphans()
            print(f"Удалено лишних объектов: {result['orphan_objects_removed']}")
            print(f"Удалено временных файлов: {result['temporary_files_removed']}")
        elif args.command == "init-exchange":
            manifest = ExchangeStore(args.path).initialize()
            print("Общая точка обмена создана или уже существует.")
            print(f"ID точки обмена: {manifest['exchange_id']}")
            print(f"Каталог: {args.path.resolve()}")
        elif args.command == "publish":
            result = ExchangeService(db, OBJECTS_DIR, device_id).publish_all(
                args.path, args.source_path, args.share_name
            )
            print(f"Опубликовано событий: {result['published']}")
            print(f"Обнаружено конфликтов: {result['conflicts_detected']}")
            print(f"ID точки обмена: {result['exchange_id']}")
        elif args.command == "pull":
            result = ExchangeService(db, OBJECTS_DIR, device_id).pull(args.path)
            print(f"Получено событий: {result['received_events']}")
            print(f"Импортировано версий: {result['imported_versions']}")
            print(f"Последовательность: {result['last_sequence']}")
        elif args.command == "exchange-status":
            result = ExchangeService(db, OBJECTS_DIR, device_id).status(args.path)
            print(f"ID точки обмена: {result['exchange_id']}")
            print(f"Следующий номер события: {result['next_sequence']}")
            print(f"Последний полученный номер: {result['last_pulled_sequence']}")
            print(f"Ожидают получения: {result['pending_events']}")
        elif args.command == "conflicts":
            rows = ExchangeService(db, OBJECTS_DIR, device_id).conflicts(args.path)
            print(f"Открытых конфликтов: {len(rows)}")
            for item in rows:
                print(
                    f"{item['relative_path']} | событие #{item['sequence']} | "
                    f"входящая версия: {item['incoming_version_id']} | "
                    f"текущая версия: {item['current_head_version_id']}"
                )
        elif args.command == "verify-exchange":
            result = ExchangeStore(args.path).verify()
            print(f"Событий в журнале: {result['events']}")
            print(f"Исправных объектов: {result['good_objects']}")
            print(f"Повреждённых: {len(result['damaged'])}")
            print(f"Отсутствующих: {len(result['missing'])}")
            if result["damaged"] or result["missing"]:
                raise RuntimeError("Обнаружены проблемы в общей точке обмена")
    except Exception as exc:
        parser.exit(1, f"Ошибка: {exc}\n")

if __name__ == "__main__":
    main()
