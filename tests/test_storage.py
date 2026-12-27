import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from tokenforge import storage


class StorageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="tokenforge-state-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "state"
        env = patch.dict(os.environ, {"TOKENFORGE_HOME": str(self.root)})
        env.start()
        self.addCleanup(env.stop)

    def test_metrics_are_bounded_with_concurrent_writers(self):
        with patch.object(storage, "METRIC_ROWS", 4), ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda _: storage.record_metrics(9, 5, False), range(12)))
        self.assertEqual(storage.usage(), (4, 0, 36, 20, 12, 8))

    def test_raw_payload_limit_and_age(self):
        with patch.object(storage, "RAW_BYTES", 1700):
            first = storage.retain_raw(b"a" * 1000, b"", 0)
            second = storage.retain_raw(b"b" * 1000, b"", 1)
            self.assertIsNone(storage.recall_raw(first))
            self.assertEqual(storage.recall_raw(second), (b"b" * 1000, b"", 1))
        with patch.object(storage.time, "time", return_value=storage.time.time() + storage.RAW_AGE_SECONDS + 5):
            self.assertIsNone(storage.recall_raw(second))

    def test_shorter_expiry_survives_environment_change(self):
        with patch.dict(os.environ, TOKENFORGE_RETENTION_DAYS="1"):
            cid = storage.retain_raw(b"ok", b"", 0)
        with patch.object(storage.time, "time", return_value=storage.time.time()+86401):
            self.assertIsNone(storage.recall_raw(cid))

    def test_raw_capture_count(self):
        with patch.object(storage, "RAW_ROWS", 2):
            original = storage.retain_raw(b"original", b"", 0)
            storage.retain_raw(b"middle", b"", 0)
            newest = storage.retain_raw(b"newest", b"", 3)
        self.assertIsNone(storage.recall_raw(original))
        self.assertEqual(storage.recall_raw(newest), (b"newest", b"", 3))

    @unittest.skipIf(os.name == "nt", "POSIX file permission rule")
    def test_state_paths_require_owner_only_permissions(self):
        storage.record_metrics(0, 0, False)
        self.assertEqual(self.root.stat().st_mode & 0o777, 0o700)
        metrics = self.root / storage.METRICS_FILE
        self.assertEqual(metrics.stat().st_mode & 0o777, 0o600)
        metrics.chmod(0o644)
        with self.assertRaises(OSError):
            storage.usage()
