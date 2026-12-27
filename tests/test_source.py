import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tokenforge.diff import analyze
from tokenforge.session import session
from tokenforge.source import inspect_file


class Source(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, TOKENFORGE_HOME=str(self.root / "state")))
        self.path = self.root / "test_mod.py"
        self.path.write_bytes(b"import os\r\nraise SystemExit\r\nclass C:\r\n    def f(self): return os.name\r\n")

    def test_static(self):
        result = inspect_file(self.root, self.path.name, "C.f")
        self.assertEqual(result["imports"], ["import os\r\n"])
        self.assertEqual(result["source"], "    def f(self): return os.name\r\n")
        self.assertEqual(inspect_file(self.root, self.path.name, lines="1:2")["source"], "import os\r\nraise SystemExit\r\n")
        self.path.write_bytes(b"(")
        self.assertIn("warning", inspect_file(self.root, self.path.name))
        for path in ("../mod.py", str(self.path), ".git/config.py", "test_mod.py:secret"):
            with self.assertRaises(ValueError):
                inspect_file(self.root, path)
        with self.assertRaises(ValueError):
            inspect_file(self.root, self.path.name, exclude=["test*"])

    def test_size_limits(self):
        self.path.write_bytes(b"#" * 70000)
        with self.assertRaises(ValueError):
            inspect_file(self.root, self.path.name, full=True)
        self.path.write_bytes(b"#" * 300000)
        with self.assertRaises(ValueError):
            inspect_file(self.root, self.path.name)

    def test_symlink(self):
        try:
            (self.root / "alias.py").symlink_to(self.path)
        except OSError:
            self.skipTest("Symlink creation unavailable")
        with self.assertRaises(ValueError):
            inspect_file(self.root, "alias.py")

    def test_tracking(self):
        sid = session("start", root=self.root)["id"]

        def query(name, check=True):
            return inspect_file(self.root, name, sid=sid, check=check)
        query(self.path.name, False)
        self.path.write_bytes(b"def replacement(): pass\n")
        result = query(self.path.name)["freshness"]
        self.assertIn("C.f", result["changed_symbols"])
        self.assertEqual(result["changes"][0]["new"], [1, 1])
        self.assertEqual(query(self.path.name)["freshness"]["status"], "changed")
        self.path.rename(self.root / "new.py")
        self.assertIn("possible_rename_from", query("new.py")["freshness"])
        self.assertEqual(query(self.path.name)["status"], "deleted or moved")

    @unittest.skipUnless(shutil.which("git"), "requires Git")
    def test_diff(self):
        def git(*args):
            subprocess.run(["git", "-c", "core.autocrlf=false", *args], cwd=self.root, check=True)
        git("init", "-q")
        git("add", self.path.name)
        self.assertEqual(analyze(self.root, True)["files"][0]["symbols"]["C.f"], "added")
        self.path.write_bytes(b"def new(): pass\n")
        result = analyze(self.root)["files"][0]
        self.assertEqual(result["symbols"], {"C": "deleted", "C.f": "deleted", "new": "added"})
        self.assertIn("+def new()", analyze(self.root, file=self.path.name, hunk=1)["patch"])
        self.assertEqual(self.path.read_bytes(), b"def new(): pass\n")
