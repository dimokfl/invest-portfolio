"""Consistent SQLite snapshots and non-destructive, fresh-file recovery."""
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import os
import re
import sqlite3
import time
import uuid


@dataclass(frozen=True)
class SnapshotCheck:
    integrity: str
    schema_version: int
    table_counts: dict


@dataclass(frozen=True)
class BackupManifest:
    destination: Path
    created_at: str
    schema_version: int
    table_counts: dict
    sha256: str


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def verify_snapshot(path: Path) -> SnapshotCheck:
    path = Path(path).resolve()
    conn = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
    try:
        conn.execute('PRAGMA query_only=ON')
        conn.execute('BEGIN')
        if conn.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise ValueError('SQLite snapshot integrity check failed')
        names = [row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND substr(name,1,7) != 'sqlite_' ORDER BY name")]
        counts = {}
        for name in names:
            quoted = '"' + name.replace('"', '""') + '"'
            counts[name] = conn.execute(f'SELECT COUNT(*) FROM {quoted}').fetchone()[0]
        version = (conn.execute('SELECT COALESCE(MAX(version),0) FROM _schema_migrations').fetchone()[0]
                   if '_schema_migrations' in names else 0)
        return SnapshotCheck('ok', version, counts)
    finally:
        conn.close()


def _publish_snapshot(temporary: Path, destination: Path):
    # Both paths are in one directory. Never replace a concurrent caller's file.
    if os.name == 'nt':
        os.rename(temporary, destination)  # Windows refuses an existing destination.
    else:
        os.link(temporary, destination)  # Atomic no-clobber publication on POSIX.


def _create_snapshot(source: Path, destination: Path, validate=None) -> BackupManifest:
    source = Path(source).resolve()
    requested = Path(destination).expanduser().absolute()
    # Resolve parents without following a final destination symlink.
    destination = requested.parent.resolve() / requested.name
    if source == destination:
        raise ValueError('Snapshot must use a different path')
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    if not source.is_file():
        raise FileNotFoundError(source)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f'.{destination.name}.{uuid.uuid4().hex}.pending')
    published_identity = None
    started = time.monotonic()

    def progress(status, remaining, total):
        if time.monotonic() - started > 30:
            raise TimeoutError('SQLite snapshot exceeded 30 seconds')

    try:
        src = sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)
        try:
            dst = sqlite3.connect(temporary)
            try:
                src.backup(dst, pages=256, progress=progress, sleep=0.01)
            finally:
                dst.close()
        finally:
            src.close()
        check = verify_snapshot(temporary)
        if validate is not None:
            validate(temporary)
        digest = file_sha256(temporary)
        with temporary.open('r+b') as stream:
            stream.flush()
            os.fsync(stream.fileno())
        identity = temporary.stat()
        _publish_snapshot(temporary, destination)
        published_identity = (identity.st_dev, identity.st_ino)
        if verify_snapshot(destination) != check or file_sha256(destination) != digest:
            raise ValueError('Published snapshot does not match its manifest')
        return BackupManifest(destination, datetime.now(timezone.utc).isoformat(),
                              check.schema_version, check.table_counts, digest)
    except BaseException:
        if published_identity is not None:
            try:
                current = destination.stat()
                if (current.st_dev, current.st_ino) == published_identity:
                    destination.unlink()
            except OSError:
                pass  # Preserve the original failure, including cleanup denial.
        raise
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def create_snapshot(source: Path, destination: Path) -> BackupManifest:
    """Copy committed SQLite state (including WAL) to a verified new snapshot."""
    return _create_snapshot(source, destination)


def _check_portfolio_schema(source, version):
    from database import Database
    database = Database(source, read_only=True)
    database.validate_schema()
    # Build only an empty in-memory reference using the application's existing
    # schema builders. Never initialize or migrate the source backup.
    reference = sqlite3.connect(':memory:')
    reference.row_factory = sqlite3.Row
    schema = Database(source, read_only=True)
    schema._schema_connection = reference
    try:
        schema._init_schema()
        if version == 1:
            schema._migrate()
            schema._migrate_accounts()
        names = [row[0] for row in reference.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND substr(name,1,7) != 'sqlite_'")]
        with database.connect() as conn:
            conn.execute('BEGIN')
            recorded = (list(conn.execute('SELECT version,checksum FROM _schema_migrations ORDER BY version'))
                        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='_schema_migrations'").fetchone()
                        else [])
            expected = [(1, hashlib.sha256(b'legacy-schema-v1').hexdigest())] if version == 1 else []
            if [tuple(row) for row in recorded] != expected:
                raise ValueError('Backup migration history is incompatible')
            for name in names:
                quoted = '"' + name.replace('"', '""') + '"'
                needed = {row[1] for row in reference.execute(f'PRAGMA table_info({quoted})')}
                present = {row[1] for row in conn.execute(f'PRAGMA table_info({quoted})')}
                # Legacy v0 may lack whole optional tables created by migration.
                if version == 0 and not present and name not in {
                    'bonds', 'stocks', 'payments', 'bond_operations', 'stock_operations'
                }:
                    continue
                if not needed.issubset(present):
                    raise ValueError('Backup is missing required portfolio columns')
    finally:
        schema._schema_connection = None
        reference.close()


def check_recovery_source(source: Path, *, expected_sha256=None) -> SnapshotCheck:
    """Check a closed portfolio backup without migrating or changing its schema."""
    source = Path(source).resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    if any(Path(str(source) + suffix).exists() and Path(str(source) + suffix).stat().st_size
           for suffix in ('-wal', '-journal')):
        raise ValueError('Recovery requires a closed standalone backup without a journal')
    if expected_sha256 is not None:
        if not isinstance(expected_sha256, str) or not re.fullmatch(r'[0-9a-fA-F]{64}', expected_sha256):
            raise ValueError('Expected SHA-256 must contain 64 hexadecimal characters')
        if file_sha256(source) != expected_sha256.lower():
            raise ValueError('Backup SHA-256 does not match the expected value')
    check = verify_snapshot(source)
    _check_portfolio_schema(source, check.schema_version)
    return check


def restore_snapshot(source: Path, destination: Path, *, expected_sha256=None) -> BackupManifest:
    """Recover into a fresh database; never overwrite a live or existing file.

    Recover the database only. Settings, credentials, external reports and code are
    separate artifacts. Close writers to the backup before this operation.
    """
    source = Path(source).resolve()
    before = file_sha256(source)
    check_recovery_source(source, expected_sha256=expected_sha256)
    requested = Path(destination).expanduser().absolute()
    if any(Path(str(requested) + suffix).exists() for suffix in ('-wal', '-shm', '-journal')):
        raise ValueError('Recovery destination must have no SQLite sidecar files')

    def validate(temporary):
        check_recovery_source(temporary)
        if file_sha256(source) != before:
            raise ValueError('Backup changed during recovery')
        check_recovery_source(source, expected_sha256=expected_sha256)

    return _create_snapshot(source, requested, validate)
