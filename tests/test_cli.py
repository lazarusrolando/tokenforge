import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from tokenforge.agents import SKILL_PATHS, skill_content
from tokenforge.process import CAPTURE_LIMIT


class CliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="tokenforge-test-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cwd = self.root
        self.state = self.root / "state"
        self.env = {**os.environ, "TOKENFORGE_HOME": str(self.state)}

    def tf(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "tokenforge", *args], cwd=self.cwd, env=self.env,
            capture_output=True, timeout=20, check=False,
        )

    def child(self, action, source, *args):
        return self.tf(*action, "--", sys.executable, "-c", source, *args)

    @unittest.skipUnless(shutil.which("git"), "requires Git")
    def test_session_cli_round_trip(self):
        subprocess.run(["git", "init", "-q"], cwd=self.cwd, check=True)
        self.env.update(LC_ALL="C", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        for i in range(20):
            (self.cwd / f"example-{i}.txt").touch()
        sid = self.tf("session", "start").stdout.decode().strip()
        args = ("run", "--session", sid, "--keep-raw")
        command = ("--", "git", "status")
        first = self.tf(*args, *command)
        self.assertIn(b"example-1.txt", first.stdout)
        self.assertIn(b"Unchanged since capture", self.tf(*args, *command).stdout)
        (self.cwd / "extra.txt").touch()
        delta = self.tf(*args, *command)
        self.assertIn(b"+ Untracked files: extra.txt", delta.stdout)
        self.assertIn(b"example-1.txt", self.tf(*args, "--no-dedupe", *command).stdout)
        stats = json.loads(self.tf("stats", "--session", sid, "--json").stdout)
        self.assertEqual(stats["filters"]["session"]["runs"], 2)
        self.assertIn(b"<!doctype html>", self.tf("report", "--html").stdout)

    def test_argv_is_literal_in_run_and_raw(self):
        args = ("two words", "a&b", "x|y", "--", 'with"quote', "tokenforge-secret")
        for action in ("run", "raw"):
            result = self.child((action,), "import json,sys; print(json.dumps(sys.argv[1:]))", *args)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), list(args))
            self.assertEqual(result.stderr, b"")
        self.assertFalse((self.state / "raw.sqlite3").exists())
        metrics = self.state / "metrics.sqlite3"
        self.assertNotIn(b"tokenforge-secret", metrics.read_bytes())
        with closing(sqlite3.connect(metrics)) as connection:
            count, before, after, failed = connection.execute(
                "SELECT count(*), before_bytes, after_bytes, failed FROM metrics"
            ).fetchone()
        self.assertEqual((count, failed), (1, 0))
        self.assertEqual(before, after)

    def test_failure_preserves_binary_streams_in_both_modes(self):
        code = "import os; os.write(1, b'out\\x00\\xff\\n'); os.write(2, b'Traceback\\r\\nerror\\x80'); os._exit(19)"
        for action in ("run", "raw"):
            result = self.child((action,), code)
            self.assertEqual(result.returncode, 19)
            self.assertEqual(result.stdout, b"out\x00\xff\n")
            self.assertEqual(result.stderr, b"Traceback\r\nerror\x80")

    def test_recall_replays_original_streams_without_reexecution(self):
        code = (
            "import os; from pathlib import Path; "
            "p = Path('executions'); p.write_bytes(p.read_bytes() + b'x' if p.exists() else b'x'); "
            "os.write(1, b'private-capture-value\\x00'); os.write(2, b'diagnostic\\xff'); os._exit(9)"
        )
        first = self.child(("run", "--keep-raw"), code)
        self.assertEqual(first.returncode, 9, first.stderr)
        match = re.search(rb"tf recall ([0-9a-f]{32})", first.stderr)
        self.assertIsNotNone(match, first.stderr)
        replay = self.tf("recall", match.group(1).decode())
        self.assertEqual(replay.returncode, first.returncode)
        self.assertEqual(replay.stdout, b"private-capture-value\x00")
        self.assertEqual(replay.stderr, b"diagnostic\xff")
        self.assertEqual((self.root / "executions").read_bytes(), b"x")
        if os.name == "nt":
            self.assertNotIn(b"private-capture-value", (self.state / "raw.sqlite3").read_bytes())

    def test_oversized_output_streams_all_bytes_and_is_not_archived(self):
        code = (
            "import os,sys; size=int(sys.argv[1]); out=sys.stdout.buffer; err=sys.stderr.buffer; "
            "[(out.write(b'o'*4096), err.write(b'e'*4096)) for _ in range(size//4096)]; "
            "out.flush(); err.flush(); os._exit(5)"
        )
        result = self.child(("run", "--keep-raw"), code, str(CAPTURE_LIMIT))
        self.assertEqual(result.returncode, 5)
        self.assertEqual(result.stdout, b"o" * CAPTURE_LIMIT)
        self.assertEqual(result.stderr[:CAPTURE_LIMIT], b"e" * CAPTURE_LIMIT)
        self.assertIn(b"passed through", result.stderr[CAPTURE_LIMIT:])
        self.assertFalse((self.state / "raw.sqlite3").exists())

    def test_usage_errors_status_and_doctor(self):
        self.assertEqual(self.tf("run", sys.executable).returncode, 2)
        self.assertEqual(self.tf("raw", "--").returncode, 2)
        self.assertEqual(self.tf("run", "--", "tokenforge-nonexistent-executable").returncode, 127)
        self.assertEqual(self.tf("recall", "../path").returncode, 2)
        self.assertEqual(self.tf("recall", "a" * 32).returncode, 1)
        doctor = self.tf("doctor")
        self.assertEqual(doctor.returncode, 0, doctor.stderr)
        self.assertIn(b"Codex skill missing", doctor.stdout)
        initial = self.tf("stats")
        self.assertIn(b"Estimated tokens 0 -> 0", initial.stdout)
        self.assertFalse(self.state.exists())
        self.child(("run",), "import os; os.write(1,b'12345')")
        self.assertIn(b"Estimated tokens 2 -> 2", self.tf("stats").stdout)

    def test_install_is_idempotent_and_preserves_a_conflicting_file(self):
        first = self.tf("init", "--all")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        installed = [self.root / path for path in SKILL_PATHS.values()]
        for skill in installed:
            self.assertEqual(skill.read_bytes(), skill_content())
        repeated = self.tf("init", "--all")
        self.assertEqual(repeated.returncode, 0, repeated.stderr)
        self.assertNotIn(b"created", repeated.stdout)
        installed[1].write_bytes(b"Existing skill")
        conflict = self.tf("init", "--claude")
        self.assertEqual(conflict.returncode, 1)
        self.assertIn(b"conflict", conflict.stdout)
        self.assertEqual(installed[1].read_bytes(), b"Existing skill")

    @unittest.skipUnless(os.name == "nt", "Windows batch execution rule")
    def test_windows_batch_is_never_launched(self):
        batch = self.root / "write.cmd"
        batch.write_bytes(b"@echo executed>sentinel.txt\r\n")
        for action in ("raw", "run"):
            result = self.tf(action, "--", str(batch), "a&b")
            self.assertEqual(result.returncode, 126, result.stderr)
            self.assertFalse((self.root / "sentinel.txt").exists())

    @unittest.skipIf(os.name == "nt", "POSIX signal exit convention")
    def test_signal_status_matches_the_shell(self):
        result = self.child(("run",), "import os,signal; os.kill(os.getpid(),signal.SIGTERM)")
        self.assertEqual(result.returncode, 128 + signal.SIGTERM)

    @unittest.skipUnless(shutil.which("git"), "Git missing")
    def test_real_git_status_compresses_and_raw_capture_recovers(self):
        git = shutil.which("git")
        self.cwd = self.root / "repo"
        self.cwd.mkdir()
        self.env["GIT_CONFIG_NOSYSTEM"] = "1"
        self.env["GIT_CONFIG_GLOBAL"] = os.devnull
        self.env["LC_ALL"] = "C"
        subprocess.run([git, "init", "-q"], cwd=self.cwd, env=self.env, check=True)
        (self.cwd / "untracked.txt").write_text("untracked", encoding="utf-8")
        raw = self.tf("raw", "--", git, "status")
        result = self.tf("run", "--keep-raw", "--", git, "status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertLess(len(result.stdout), len(raw.stdout))
        self.assertIn(b"untracked.txt", result.stdout)
        capture_id = re.search(rb"tf recall ([0-9a-f]{32})", result.stderr).group(1).decode()
        replay = self.tf("recall", capture_id)
        self.assertEqual((replay.stdout, replay.stderr, replay.returncode), (raw.stdout, raw.stderr, 0))

        unavailable = self.root / "not-a-directory"
        unavailable.write_bytes(b"existing file")
        self.env["TOKENFORGE_HOME"] = str(unavailable)
        result = self.tf("run", "--keep-raw", "--", git, "status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, raw.stdout)
        self.assertIn(b"raw capture failed", result.stderr)
        self.assertEqual(unavailable.read_bytes(), b"existing file")
