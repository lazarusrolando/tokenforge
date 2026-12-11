from __future__ import annotations

import os
import sqlite3
import stat
import struct
import sys
import time
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

from .privacy import windows_protect

METRIC_ROWS = 1_000
RAW_ROWS = 32
RAW_BYTES = 16 * 1024 * 1024
RAW_AGE_SECONDS = 7 * 24 * 60 * 60
METRICS_FILE = "metrics.sqlite3"
ARCHIVE_FILE = "raw.sqlite3"
SQLITE_LIMITS = {METRICS_FILE: 1024 * 1024, ARCHIVE_FILE: 32 * 1024 * 1024}
ARCHIVE_HEADER = struct.Struct("!I")


def estimate_tokens(byte_count: int) -> int:
    return (byte_count + 3) // 4


def state_path() -> Path:
    override = os.environ.get("TOKENFORGE_HOME")
    if override:
        result = Path(override)
    elif os.name == "nt":
        local = os.environ.get("LOCALAPPDATA")
        result = (Path(local) if local else Path.home() / "AppData" / "Local") / "TokenForge"
    elif sys.platform == "darwin":
        result = Path.home() / "Library" / "Application Support" / "TokenForge"
    else:
        xdg = Path(os.environ.get("XDG_STATE_HOME", ""))
        result = (xdg if xdg.is_absolute() else Path.home() / ".local" / "state") / "tokenforge"
    if not result.is_absolute() or result.parent == result or result.drive.startswith("\\\\"):
        raise OSError("TokenForge needs a dedicated absolute local state directory")
    return result


def private_path(path: Path, *, directory: bool = False) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    correct_type = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if not correct_type or path.is_junction() or (not directory and info.st_nlink != 1):
        raise OSError("Unexpected state path type")
    if os.name != "nt" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise OSError("State path must be private to the current user")
    return True


@contextmanager
def database(filename: str, *, create: bool = False):
    root = state_path()
    if create:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not private_path(root, directory=True):
        yield None
        return

    path = root / filename
    exists = private_path(path)
    if not create and not exists:
        yield None
        return
    if not exists:
        # Establish restrictive POSIX permissions before SQLite touches the file.
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            private_path(path)
        else:
            os.close(fd)

    for suffix in ("-journal", "-wal", "-shm"):
        private_path(path.with_name(path.name + suffix))
    with closing(sqlite3.connect(path, timeout=3)) as connection:
        connection.execute("PRAGMA trusted_schema = OFF")
        connection.execute("PRAGMA secure_delete = ON")
        connection.execute("PRAGMA temp_store = MEMORY")
        page_size = connection.execute("PRAGMA page_size").fetchone()[0]
        connection.execute(f"PRAGMA max_page_count = {SQLITE_LIMITS[filename] // page_size}")
        with connection:
            yield connection


def record_metrics(before: int, after: int, failed: bool) -> None:
    with database(METRICS_FILE, create=True) as connection:
        assert connection is not None
        connection.execute("""
            CREATE TABLE IF NOT EXISTS metrics (
                id INTEGER PRIMARY KEY, before_bytes INTEGER NOT NULL,
                after_bytes INTEGER NOT NULL, failed INTEGER NOT NULL
            )
        """)
        connection.execute(
            "INSERT INTO metrics (before_bytes, after_bytes, failed) VALUES (?, ?, ?)",
            (before, after, int(failed)),
        )
        connection.execute("DELETE FROM metrics WHERE id <= last_insert_rowid() - ?", (METRIC_ROWS,))


def usage() -> tuple[int, int, int, int, int, int]:
    with database(METRICS_FILE) as connection:
        if connection is None or not connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'metrics'"
        ).fetchone():
            return (0, 0, 0, 0, 0, 0)
        return connection.execute("""
            SELECT COUNT(*), COALESCE(SUM(failed), 0),
                   COALESCE(SUM(before_bytes), 0), COALESCE(SUM(after_bytes), 0),
                   COALESCE(SUM((before_bytes + 3) / 4), 0),
                   COALESCE(SUM((after_bytes + 3) / 4), 0)
            FROM metrics
        """).fetchone()


def retain_raw(stdout: bytes, stderr: bytes, returncode: int) -> str:
    payload = ARCHIVE_HEADER.pack(len(stdout)) + stdout + stderr
    if os.name == "nt":
        payload = windows_protect(payload)
    if len(payload) > RAW_BYTES:
        raise OSError("Capture exceeds the archive budget")
    capture_id = uuid4().hex
    now = int(time.time())
    with database(ARCHIVE_FILE, create=True) as connection:
        assert connection is not None
        connection.execute("""
            CREATE TABLE IF NOT EXISTS captures (
                seq INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL, created INTEGER NOT NULL,
                returncode INTEGER NOT NULL, payload BLOB NOT NULL
            )
        """)
        connection.execute("DELETE FROM captures WHERE created <= ?", (now - RAW_AGE_SECONDS,))
        connection.execute(
            "INSERT INTO captures (id, created, returncode, payload) VALUES (?, ?, ?, ?)",
            (capture_id, now, returncode, payload),
        )
        connection.execute("""
            DELETE FROM captures WHERE seq IN (
                SELECT seq FROM (
                    SELECT seq, row_number() OVER newest AS count,
                           sum(length(payload)) OVER newest AS total
                    FROM captures WINDOW newest AS (ORDER BY seq DESC)
                ) WHERE count > ? OR total > ?
            )
        """, (RAW_ROWS, RAW_BYTES))
    return capture_id


def recall_raw(capture_id: str) -> tuple[bytes, bytes, int] | None:
    with database(ARCHIVE_FILE) as connection:
        if connection is None or not connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'captures'"
        ).fetchone():
            return None
        connection.execute("DELETE FROM captures WHERE created <= ?", (int(time.time()) - RAW_AGE_SECONDS,))
        row = connection.execute("SELECT payload, returncode FROM captures WHERE id = ?", (capture_id,)).fetchone()
    if row is None:
        return None
    payload, returncode = row
    if os.name == "nt":
        payload = windows_protect(payload, decrypt=True)
    if len(payload) < ARCHIVE_HEADER.size:
        raise OSError("Invalid capture header")
    stdout_end = ARCHIVE_HEADER.size + ARCHIVE_HEADER.unpack_from(payload)[0]
    if stdout_end > len(payload):
        raise OSError("Invalid capture length")
    return payload[ARCHIVE_HEADER.size:stdout_end], payload[stdout_end:], returncode
