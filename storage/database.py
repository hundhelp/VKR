import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS devices (
    device_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sync_roots (
    root_id TEXT PRIMARY KEY,
    source_path TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS files (
    file_id TEXT PRIMARY KEY,
    root_id TEXT NOT NULL REFERENCES sync_roots(root_id),
    relative_path TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(root_id, relative_path)
);
CREATE TABLE IF NOT EXISTS objects (
    sha256 TEXT PRIMARY KEY,
    size INTEGER NOT NULL CHECK(size >= 0),
    storage_path TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS file_versions (
    version_id TEXT PRIMARY KEY,
    file_id TEXT NOT NULL REFERENCES files(file_id),
    object_hash TEXT NOT NULL REFERENCES objects(sha256),
    device_id TEXT NOT NULL REFERENCES devices(device_id),
    size INTEGER NOT NULL CHECK(size >= 0),
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_versions_file ON file_versions(file_id, created_at);
CREATE INDEX IF NOT EXISTS idx_versions_object ON file_versions(object_hash);
CREATE TABLE IF NOT EXISTS operations (
    operation_id TEXT PRIMARY KEY,
    operation_type TEXT NOT NULL,
    status TEXT NOT NULL,
    details TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS exchange_publications (
    version_id TEXT PRIMARY KEY REFERENCES file_versions(version_id),
    event_id TEXT NOT NULL UNIQUE,
    sequence INTEGER NOT NULL,
    exchange_id TEXT NOT NULL,
    published_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS exchange_cursors (
    exchange_id TEXT PRIMARY KEY,
    last_sequence INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS exchange_file_heads (
    exchange_id TEXT NOT NULL,
    shared_root_id TEXT NOT NULL,
    relative_path TEXT NOT NULL,
    head_version_id TEXT NOT NULL,
    head_sequence INTEGER NOT NULL,
    head_device_id TEXT NOT NULL,
    object_hash TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(exchange_id, shared_root_id, relative_path)
);
CREATE TABLE IF NOT EXISTS sync_conflicts (
    conflict_id TEXT PRIMARY KEY,
    exchange_id TEXT NOT NULL,
    shared_root_id TEXT NOT NULL,
    relative_path TEXT NOT NULL,
    base_revision TEXT,
    incoming_version_id TEXT NOT NULL,
    current_head_version_id TEXT,
    incoming_device_id TEXT NOT NULL,
    current_device_id TEXT,
    sequence INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    detected_at TEXT NOT NULL,
    resolved_at TEXT
);
"""

class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def connect(self):
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 30000")
        connection.execute("PRAGMA journal_mode = WAL")
        return connection

    def initialize(self):
        with self.connect() as connection:
            connection.executescript(SCHEMA)
            # Совместимость с БД 0.1.0, в которой finished_at отсутствовал.
            columns = {row[1] for row in connection.execute("PRAGMA table_info(operations)")}
            if "finished_at" not in columns:
                connection.execute("ALTER TABLE operations ADD COLUMN finished_at TEXT")

    @contextmanager
    def transaction(self):
        connection = self.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def execute(self, sql, params=()):
        connection = self.connect()
        try:
            cursor = connection.execute(sql, params)
            connection.commit()
            return cursor.lastrowid
        finally:
            connection.close()

    def fetchone(self, sql, params=()):
        connection = self.connect()
        try:
            row = connection.execute(sql, params).fetchone()
            return dict(row) if row else None
        finally:
            connection.close()

    def fetchall(self, sql, params=()):
        connection = self.connect()
        try:
            return [dict(row) for row in connection.execute(sql, params).fetchall()]
        finally:
            connection.close()
