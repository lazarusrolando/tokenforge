"""Compare the latest observation per path, without storing file bodies."""
import json
import time
from difflib import SequenceMatcher

from .session import context, digest


def observe(root, sid, name, data, ranges, symbol, selected, identity, check=False) -> dict:
    with context(sid, root) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS observations(
            sid TEXT REFERENCES sessions ON DELETE CASCADE, path TEXT, inode TEXT,
            timestamp INTEGER, hash TEXT, symbol TEXT, selection TEXT, lines TEXT,
            symbols TEXT, PRIMARY KEY(sid,path))""")
        old = db.execute("SELECT path,hash,lines,symbols,timestamp FROM observations WHERE sid=? AND path=?",
                         (sid, name)).fetchone()
        if data is None:
            return {"file": name, "status": "deleted or moved" if old else "unobserved",
                    "previous": old[1] if old else None}
        inode = json.dumps(identity)
        if not old and identity[1]:
            prior = db.execute("SELECT path,hash,lines,symbols,timestamp FROM observations WHERE sid=? AND inode=?",
                               (sid, inode)).fetchone()
            if prior and not (root / prior[0]).exists():
                old = prior
        current = digest(data)
        rows = data.splitlines(True)
        lines = [digest(row) for row in rows] if len(rows) <= 1024 else []
        symbols = {key: digest(b"".join(rows[a-1:b])) for key, (a, b) in ranges.items()}
        if len(json.dumps(symbols)) > 32768:
            symbols = {}
        result = {"current": current, "status": "unobserved" if check else "first observation"}
        if old:
            result.update(previous=old[1], observed_at=old[4], status="unchanged" if old[1] == current else "changed")
            if old[0] != name:
                result["possible_rename_from"] = old[0]
            if old[1] != current:
                previous = json.loads(old[2])
                prior = json.loads(old[3])
                if (previous or old[1] == digest(b"")) and (lines or not rows):
                    result["changes"] = [
                        {"kind": tag, "old": [i+1, j] if j>i else None, "new": [k+1, l] if l>k else None}
                        for tag, i, j, k, l in SequenceMatcher(None, previous, lines, autojunk=False).get_opcodes()
                        if tag != "equal"]
                if prior or symbols:
                    result["changed_symbols"] = sorted(k for k in prior.keys() | symbols.keys()
                                                       if prior.get(k) != symbols.get(k))
        if not check:
            db.execute("INSERT OR REPLACE INTO observations VALUES(?,?,?,?,?,?,?,?,?)",
                       (sid, name, inode, int(time.time()), current, symbol, json.dumps(selected),
                        json.dumps(lines), json.dumps(symbols)))
            db.execute("""DELETE FROM observations WHERE rowid NOT IN
                          (SELECT rowid FROM observations ORDER BY rowid DESC LIMIT 96)""")
        return result
