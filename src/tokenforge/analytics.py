"""Read old and new schemas without backfilling invented metadata."""
import sqlite3
import time

from .session import validate
from .storage import METRICS_FILE, database, estimate_tokens, workspace


def report(root=None, sid=None, week=False) -> dict:
    if sid is not None:
        validate(sid)
    rows = []
    with database(METRICS_FILE) as db:
        if db and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='metrics'").fetchone():
            db.row_factory = sqlite3.Row
            rows = [dict(row) for row in db.execute("SELECT * FROM metrics ORDER BY id DESC LIMIT 1000")]
    if root is not None or sid:
        scope = workspace(root)
        rows = [r for r in rows if r.get("scope") == scope]
    if sid:
        rows = [r for r in rows if r.get("sid") == sid]
    if week:
        cutoff = time.time()-7*86400
        rows = [r for r in rows if (r.get("created") or 0) >= cutoff]
    filters, sessions, reasons = {}, {}, {}
    before = after = 0
    for r in rows:
        start, end = estimate_tokens(r["before_bytes"]), estimate_tokens(r["after_bytes"])
        before += start
        after += end
        for key, group in (("filter_id", filters), ("sid", sessions)):
            if r.get(key):
                entry = group.setdefault(r[key], {"runs": 0, "estimated_reduction": 0})
                entry["runs"] += 1
                entry["estimated_reduction"] += start-end
        if reason := r.get("reason"):
            reasons[reason] = reasons.get(reason, 0)+1
    times = [r["duration_ms"] for r in rows if r.get("duration_ms") is not None]
    measured = sum(bool(r.get("category")) for r in rows)
    return {"runs": len(rows), "failed": sum(r["failed"] for r in rows),
            "before_bytes": sum(r["before_bytes"] for r in rows),
            "after_bytes": sum(r["after_bytes"] for r in rows),
            "estimated_tokens_before": before, "estimated_tokens_after": after,
            "estimated_reduction": before-after,
            "reduction_percent": round(100*(before-after)/before, 2) if before else 0,
            "filters": dict(sorted(filters.items(), key=lambda x: -x[1]["estimated_reduction"])),
            "sessions": sessions, "fallbacks": reasons,
            "fallback_percent": round(100*sum(reasons.values())/measured, 2) if measured else None,
            "average_elapsed_ms": round(sum(times)/len(times), 2) if times else None,
            "method": "estimated, ceil(bytes/4) per run; excludes envelopes and billing"}


def html_report(data: dict) -> str:
    from html import escape
    import json
    rows = "".join(f"<tr><th>{escape(key.replace('_', ' '))}</th>"
                   f"<td><pre>{escape(json.dumps(value, indent=2))}</pre></td></tr>"
                   for key, value in data.items())
    return ("<!doctype html><meta charset=utf-8><title>TokenForge local report</title>"
            "<style>body{font:16px system-ui;max-width:60rem;margin:3rem auto}"
            "th,td{padding:.5rem;text-align:left;border-bottom:1px solid #aaa}"
            "pre{white-space:pre-wrap}</style><h1>TokenForge output estimates</h1>"
            "<p>Local output metrics only. No provider usage or billing data.</p><table>" + rows + "</table>")
