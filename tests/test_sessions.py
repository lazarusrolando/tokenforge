import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from tokenforge.session import dedupe, session, TTL
from tokenforge.storage import recall_raw, retain_raw


class Sessions(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, TOKENFORGE_HOME=str(self.root / "state")))
        self.sid = session("start")["id"]

    def test_expiry_scope_end(self):
        cid = retain_raw(b"secret", b"", 0)
        self.assertIsNone(recall_raw(cid, root=self.root))
        with self.assertRaises(ValueError):
            session("show", self.sid, self.root)
        session("end", self.sid)
        with self.assertRaises(ValueError):
            session("show", self.sid)
        sid = session("start")["id"]
        with patch("time.time", return_value=time.time()+TTL+1), self.assertRaises(ValueError):
            session("show", sid)

    def test_legacy_unscoped_archive_is_cli_only(self):
        from tokenforge.storage import database, ARCHIVE_FILE
        cid = retain_raw(b"legacy", b"", 0)
        with database(ARCHIVE_FILE) as db:
            db.execute("UPDATE captures SET scope=NULL")
        self.assertIsNone(recall_raw(cid, root=Path.cwd()))
        self.assertEqual(recall_raw(cid)[0], b"legacy")

    def test_changes_and_stale(self):
        data = b"On branch main\nUntracked files:\n" + b"".join(b"\t%d\n" % n for n in range(50))

        def observe(raw, flags=()):
            cid = retain_raw(raw, b"", 0)
            return dedupe(self.sid, ["git", "status", *flags], raw, raw, "git", cid)

        self.assertEqual(observe(data), data)
        self.assertIn(b"Unchanged", observe(data))
        self.assertEqual(observe(data, ["--long"]), data)
        self.assertIn(b"+ Untracked files: new", observe(data + b"\tnew\n"))
        with patch("tokenforge.storage.RAW_ROWS", 1):
            self.assertEqual(observe(data), data)
