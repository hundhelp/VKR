import argparse
from pathlib import Path
from core.backup import BackupService
from core.restore import RestoreService
from storage.database import Database
from core.device import get_or_create_device
from config import DATA_DIR, DB_PATH, OBJECTS_DIR

def main():
    parser = argparse.ArgumentParser(description="SyncBackup — резервное копирование автономных рабочих мест")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="Инициализация локального хранилища")

    backup_parser = sub.add_parser("backup", help="Создать резервную копию каталога")
    backup_parser.add_argument("path", type=Path, help="Путь к каталогу или файлу")

    history_parser = sub.add_parser("history", help="Показать историю резервных копий")
    history_parser.add_argument("path", type=Path, help="Путь к файлу")

    restore_parser = sub.add_parser("restore", help="Восстановить версию файла")
    restore_parser.add_argument("version_id", help="UUID версии")
    restore_parser.add_argument("destination", type=Path, help="Путь для восстановления")

    args = parser.parse_args()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    OBJECTS_DIR.mkdir(parents=True, exist_ok=True)

    db = Database(DB_PATH)
    db.initialize()
    device_id = get_or_create_device(db)

    if args.command == "init":
        print(f"SyncBackup инициализирован.")
        print(f"ID рабочего места: {device_id}")
        print(f"Локальное хранилище: {DATA_DIR}")
    elif args.command == "backup":
        service = BackupService(db, OBJECTS_DIR, device_id)
        result = service.backup_path(args.path)
        print(f"Обработано файлов: {result['files']}")
        print(f"Создано новых версий: {result['new_versions']}")
        print(f"Без изменений: {result['unchanged']}")
    elif args.command == "history":
        service = BackupService(db, OBJECTS_DIR, device_id)
        for item in service.history(args.path):
            print(f"{item['version_id']} | {item['created_at']} | {item['sha256']} | {item['size']} байт")
    elif args.command == "restore":
        service = RestoreService(db, OBJECTS_DIR)
        service.restore(args.version_id, args.destination)
        print(f"Версия восстановлена: {args.destination}")

if __name__ == "__main__":
    main()
