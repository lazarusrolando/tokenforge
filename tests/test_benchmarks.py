import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tokenforge.analytics import report, html_report
from tokenforge.benchmarks import benchmark
from tokenforge.storage import database, METRICS_FILE, record_metrics


class Measurements(unittest.TestCase):
    def test_suite(self):
        data = benchmark("cmake", True)
        self.assertTrue(data["exit_preserved"])
        self.assertEqual(data["false_suppression_rate"], 0)
        for row in data["cases"]:
            self.assertTrue(row["raw_recovered"] and row["diagnostic_preserved"])

    def test_migration(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, TOKENFORGE_HOME=str(root / "state")))
        with database(METRICS_FILE, create=True) as db:
            db.execute("CREATE TABLE metrics(id INTEGER PRIMARY KEY,before_bytes,after_bytes,failed)")
            db.execute("INSERT INTO metrics VALUES(1,8,2,0)")
        sid = "a"*32
        record_metrics(20, 4, False, sid=sid, filter_id="git", category="git", duration_ms=3)
        self.assertEqual(report()["runs"], 2)
        self.assertEqual(report(week=True)["runs"], 1)
        self.assertEqual(report(root)["runs"], 0)
        self.assertEqual(report(sid=sid)["estimated_reduction"], 4)
        self.assertIn("&lt;", html_report({"x": "<script>"}))
        (root / "state" / METRICS_FILE).write_bytes(b"corrupted database")
        with self.assertRaises(sqlite3.DatabaseError):
            report()
