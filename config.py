from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
DATA_DIR = PROJECT_DIR / "data"
DB_PATH = DATA_DIR / "metadata.db"
OBJECTS_DIR = DATA_DIR / "objects"
LOG_DIR = PROJECT_DIR / "logs"
