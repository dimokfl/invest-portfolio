"""Transactional, versioned migrations; no implicit executescript commits."""
from dataclasses import dataclass
import sqlite3
from typing import Callable

@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    checksum: str
    apply: Callable

class MigrationRunner:
    def __init__(self, migrations):
        self.migrations = tuple(sorted(migrations, key=lambda item: item.version))
        versions = [m.version for m in self.migrations]
        if versions != list(range(1, len(versions)+1)):
            raise ValueError("Migrations must have consecutive unique versions starting at 1")

    def current_version(self, conn):
        exists = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='_schema_migrations'").fetchone()
        if not exists:
            return 0
        return conn.execute("SELECT COALESCE(MAX(version),0) FROM _schema_migrations").fetchone()[0]

    def apply_pending(self, conn):
        if conn.in_transaction:
            raise ValueError("Migration runner requires its own transaction")
        conn.execute("BEGIN IMMEDIATE")
        try:
            current = self.current_version(conn)
            if current > len(self.migrations):
                raise ValueError("Database schema is newer than this application")
            if current:
                recorded = dict(conn.execute("SELECT version, checksum FROM _schema_migrations"))
                for migration in self.migrations:
                    if migration.version <= current and recorded.get(migration.version) != migration.checksum:
                        raise ValueError("Migration checksum mismatch")
            conn.execute("""CREATE TABLE IF NOT EXISTS _schema_migrations (
                            version INTEGER PRIMARY KEY, name TEXT NOT NULL,
                            checksum TEXT NOT NULL, applied_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
            applied = []
            for migration in self.migrations:
                if migration.version > current:
                    migration.apply(conn)
                    conn.execute("INSERT INTO _schema_migrations(version,name,checksum) VALUES(?,?,?)",
                                 (migration.version,migration.name,migration.checksum))
                    applied.append(migration.version)
            conn.commit()
            return tuple(applied)
        except BaseException:
            conn.rollback()
            raise

def execute_script(conn, script):
    """Execute complete SQLite statements without sqlite3.executescript's implicit COMMIT."""
    pending = ""
    for char in script:
        pending += char
        if char == ";" and sqlite3.complete_statement(pending):
            conn.execute(pending)
            pending = ""
    if pending.strip():
        conn.execute(pending)

def add_column_if_missing(conn, table, column, declaration):
    # Identifiers are developer-owned constants, never external inputs.
    columns = {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}
    if not columns:
        raise ValueError(f"Missing table for migration: {table}")
    if column not in columns:
        conn.execute(f'ALTER TABLE "{table}" ADD COLUMN "{column}" {declaration}')
