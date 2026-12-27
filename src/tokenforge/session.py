"""Session metadata. Baselines reference separately authorized archive entries."""
import hashlib
import json
import os
import re
import time
from contextlib import contextmanager
from uuid import uuid4

from .storage import CONTEXT_FILE, database, recall_raw, workspace

TTL = 86400


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def validate(sid: str) -> None:
    if not re.fullmatch("[0-9a-f]{32}", sid):
        raise ValueError("Use a session ID from tf session start")


@contextmanager
def context(sid: str | None, root=None):
    with database(CONTEXT_FILE, create=True) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, scope TEXT, created INTEGER)")
        db.execute("""CREATE TABLE IF NOT EXISTS baselines(
            sid TEXT REFERENCES sessions ON DELETE CASCADE, identity TEXT, fingerprint TEXT,
            capture TEXT, PRIMARY KEY(sid,identity))""")
        db.execute("DELETE FROM sessions WHERE created<=?", (time.time()-TTL,))
        if sid is not None:
            validate(sid)
            if not db.execute("SELECT 1 FROM sessions WHERE id=? AND scope=?", (sid, workspace(root))).fetchone():
                db.commit()
                raise ValueError("Session unavailable in this workspace or expired")
        yield db


def session(operation: str, sid=None, root=None) -> dict:
    scope = workspace(root)
    if operation == "start":
        if sid is not None:
            raise ValueError("start takes no ID")
        with context(None, root) as db:
            sid = uuid4().hex
            db.execute("INSERT INTO sessions VALUES(?,?,?)", (sid, scope, int(time.time())))
            db.execute("DELETE FROM sessions WHERE rowid NOT IN (SELECT rowid FROM sessions ORDER BY rowid DESC LIMIT 64)")
            return {"id": sid}
    if not sid:
        raise ValueError("Specify a session ID")
    with context(sid, root) as db:
        created = db.execute("SELECT created FROM sessions WHERE id=?", (sid,)).fetchone()[0]
        count = db.execute("SELECT count(*) FROM baselines WHERE sid=?", (sid,)).fetchone()[0]
        if operation == "end":
            db.execute("DELETE FROM sessions WHERE id=?", (sid,))
        return {"id": sid, "created": created, "baselines": count, "ended": operation == "end"}


def git_delta(old: bytes, new: bytes, reference: str) -> bytes | None:
    def records(data):
        section = b""
        files, headers = [], []
        for line in data.splitlines():
            if line.startswith(b"\t"):
                files.append(section + b" " + line[1:])
            else:
                if line.endswith(b":"):
                    section = line
                headers.append(line)
        return files, headers

    before, headers = records(old)
    after, current = records(new)
    prior, latest = set(before), set(after)
    if headers != current or len(prior) != len(before) or len(latest) != len(after) or prior == latest:
        return None
    lines = [f"[tf] Changes since capture {reference}".encode()]
    lines.extend(b"- " + item for item in before if item not in latest)
    lines.extend(b"+ " + item for item in after if item not in prior)
    return b"\n".join(lines) + b"\n"


def dedupe(sid: str, argv, raw: bytes, shown: bytes, category: str, capture: str, root=None) -> bytes:
    env = {k: os.getenv(k) for k in ("LANG", "LC_ALL", "PATH", "GIT_DIR", "GIT_INDEX_FILE",
                                     "GIT_WORK_TREE", "VIRTUAL_ENV", "PYTEST_ADDOPTS")}
    identity = digest(json.dumps([workspace(root), list(argv), env], sort_keys=True).encode())
    fingerprint = digest(raw)
    with context(sid, root) as db:
        previous = db.execute("SELECT fingerprint,capture FROM baselines WHERE sid=? AND identity=?",
                              (sid, identity)).fetchone()
        db.execute("INSERT OR REPLACE INTO baselines VALUES(?,?,?,?)", (sid, identity, fingerprint, capture))
        db.execute("DELETE FROM baselines WHERE rowid NOT IN (SELECT rowid FROM baselines ORDER BY rowid DESC LIMIT 512)")
    if not previous:
        return shown
    prior, reference = previous
    baseline = recall_raw(reference, root=root)
    if not baseline or baseline[1] or baseline[2] or digest(baseline[0]) != prior:
        return shown
    if fingerprint == prior:
        delta = f"[tf] Unchanged since capture {reference}. Use tf recall {reference}\n".encode()
    elif category == "git":
        delta = git_delta(baseline[0], raw, reference)
    else:
        return shown
    return delta if delta and len(delta) < len(shown) else shown
