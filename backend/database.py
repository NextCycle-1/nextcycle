"""SQLite connections, online backups, and transactional versioned migrations."""

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from flask import current_app, has_app_context

from backend.config import Config

DB_PATH = Path(Config.DATABASE_PATH)
LATEST_SCHEMA_VERSION = 2


def database_path():
    return Path(current_app.config.get("DATABASE_PATH", DB_PATH)) if has_app_context() else DB_PATH


def get_db_connection():
    connection = sqlite3.connect(database_path(), timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    return connection


@contextmanager
def db_connection():
    connection = get_db_connection()
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _read_schema_version(path):
    if not path.exists():
        return 0
    connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
        ).fetchone()
        if not exists:
            return 0
        result = connection.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()
        return int(result[0])
    finally:
        connection.close()


def backup_database(path=None):
    """Create a SQLite-consistent backup using SQLite's online backup API."""
    path = Path(path or database_path())
    if not path.exists():
        return None
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup_path = path.with_name(f"{path.stem}.pre-migration-{stamp}{path.suffix}.bak")
    source = sqlite3.connect(path, timeout=10)
    destination = sqlite3.connect(backup_path)
    try:
        source.backup(destination)
        destination.commit()
    except Exception:
        destination.close()
        source.close()
        backup_path.unlink(missing_ok=True)
        raise
    destination.close()
    source.close()
    return backup_path


def _add_column(connection, table, column, declaration):
    existing = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
    if column not in existing:
        connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")


def _migration_1(connection):
    """Create/upgrade the schema as it existed before report-linked collections."""
    statements = [
        """CREATE TABLE IF NOT EXISTS waste_categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE,
            recyclable INTEGER NOT NULL, disposal_method TEXT)""",
        """CREATE TABLE IF NOT EXISTS smart_bins (
            id INTEGER PRIMARY KEY AUTOINCREMENT, location TEXT NOT NULL,
            fill_level REAL DEFAULT 0, capacity REAL NOT NULL, status TEXT DEFAULT 'normal')""",
        """CREATE TABLE IF NOT EXISTS waste_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT, category_id INTEGER REFERENCES waste_categories(id),
            bin_id INTEGER REFERENCES smart_bins(id), location TEXT NOT NULL, description TEXT,
            status TEXT DEFAULT 'pending', created_at TEXT DEFAULT CURRENT_TIMESTAMP)""",
        """CREATE TABLE IF NOT EXISTS ai_classification_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT, waste_record_id INTEGER NOT NULL REFERENCES waste_records(id),
            predicted_category_id INTEGER REFERENCES waste_categories(id), confidence REAL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP)""",
        """CREATE TABLE IF NOT EXISTS collection_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT, bin_id INTEGER REFERENCES smart_bins(id),
            collected_weight REAL, worker_id INTEGER, collection_time TEXT DEFAULT CURRENT_TIMESTAMP)""",
        """CREATE TABLE IF NOT EXISTS recycling_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT, collection_id INTEGER NOT NULL REFERENCES collection_records(id),
            category_id INTEGER NOT NULL REFERENCES waste_categories(id), quantity REAL NOT NULL,
            recycling_status TEXT DEFAULT 'pending')""",
        """CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT, full_name TEXT NOT NULL,
            email TEXT NOT NULL COLLATE NOCASE UNIQUE, password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'citizen' CHECK (role IN ('citizen','admin','worker')),
            active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""",
        """CREATE TABLE IF NOT EXISTS collection_assignments (
            id INTEGER PRIMARY KEY AUTOINCREMENT, bin_id INTEGER NOT NULL REFERENCES smart_bins(id),
            worker_id INTEGER NOT NULL REFERENCES users(id), assigned_by INTEGER REFERENCES users(id),
            scheduled_for TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'assigned' CHECK (status IN ('assigned','in_progress','completed','cancelled')),
            route_order INTEGER, notes TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""",
        """CREATE TABLE IF NOT EXISTS report_status_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT, waste_record_id INTEGER NOT NULL REFERENCES waste_records(id),
            changed_by INTEGER REFERENCES users(id), old_status TEXT, new_status TEXT NOT NULL,
            note TEXT, changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""",
        """CREATE TABLE IF NOT EXISTS bin_readings (
            id INTEGER PRIMARY KEY AUTOINCREMENT, bin_id INTEGER NOT NULL REFERENCES smart_bins(id),
            fill_level REAL NOT NULL CHECK (fill_level >= 0 AND fill_level <= 100),
            source TEXT NOT NULL DEFAULT 'simulated' CHECK (source IN ('simulated','device','manual')),
            recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""",
    ]
    for statement in statements:
        connection.execute(statement)

    additions = [
        ("waste_records", "reporter_id", "INTEGER REFERENCES users(id)"),
        ("waste_records", "latitude", "REAL"),
        ("waste_records", "longitude", "REAL"),
        ("waste_records", "image_path", "TEXT"),
        ("smart_bins", "latitude", "REAL"),
        ("smart_bins", "longitude", "REAL"),
        ("smart_bins", "reading_source", "TEXT NOT NULL DEFAULT 'simulated'"),
        ("smart_bins", "reading_at", "TEXT"),
        ("collection_records", "assignment_id", "INTEGER REFERENCES collection_assignments(id)"),
        ("collection_records", "status", "TEXT NOT NULL DEFAULT 'completed'"),
        ("collection_records", "collected_weight_unit", "TEXT"),
        ("recycling_records", "quantity_unit", "TEXT"),
        ("ai_classification_records", "method", "TEXT NOT NULL DEFAULT 'rules'"),
        ("ai_classification_records", "model_version", "TEXT"),
    ]
    for table, column, declaration in additions:
        _add_column(connection, table, column, declaration)

    for statement in [
        "CREATE INDEX IF NOT EXISTS idx_reports_reporter_created ON waste_records(reporter_id, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_reports_status_created ON waste_records(status, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_assignments_worker_status ON collection_assignments(worker_id, status, scheduled_for)",
        "CREATE INDEX IF NOT EXISTS idx_bin_readings_bin_time ON bin_readings(bin_id, recorded_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_recycling_status ON recycling_records(recycling_status)",
    ]:
        connection.execute(statement)


def _migration_2(connection):
    _add_column(connection, "collection_assignments", "waste_record_id", "INTEGER REFERENCES waste_records(id)")
    _add_column(connection, "collection_assignments", "accepted_at", "TEXT")
    _add_column(connection, "collection_assignments", "started_at", "TEXT")
    _add_column(connection, "collection_assignments", "completed_at", "TEXT")
    # Fails safely, with the pre-migration backup retained, if legacy assignments
    # already have duplicate collection records linked to the same assignment.
    connection.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_collection_records_assignment_unique "
        "ON collection_records(assignment_id) WHERE assignment_id IS NOT NULL"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_assignments_report ON collection_assignments(waste_record_id)"
    )
    connection.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_assignment_report_active "
        "ON collection_assignments(waste_record_id) "
        "WHERE waste_record_id IS NOT NULL AND status != 'cancelled'"
    )


MIGRATIONS = {1: _migration_1, 2: _migration_2}


def initialize_database():
    """Back up an existing database, then apply each pending migration atomically."""
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    current_version = _read_schema_version(path)
    backup_path = None
    if path.exists() and current_version < LATEST_SCHEMA_VERSION:
        backup_path = backup_database(path)

    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    try:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations "
            "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
        )
        version = int(connection.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()[0])
        for target_version in range(version + 1, LATEST_SCHEMA_VERSION + 1):
            migration = MIGRATIONS[target_version]
            connection.execute("BEGIN IMMEDIATE")
            try:
                migration(connection)
                connection.execute("INSERT INTO schema_migrations(version) VALUES (?)", (target_version,))
                connection.commit()
            except Exception:
                connection.rollback()
                raise
    finally:
        connection.close()
    return backup_path


if __name__ == "__main__":
    backup_path = initialize_database()
    if backup_path:
        print(f"Database backup created: {backup_path}")
    print(f"Database schema is at version {LATEST_SCHEMA_VERSION}.")
