import unittest

from measure_fixtures import CASES, fixture
from tokenforge.filters import compress


class FiltersTests(unittest.TestCase):
    def test_supported_successes_shrink_deterministically(self):
        for filename, argv, status in CASES[:3]:
            with self.subTest(filename=filename):
                raw = fixture(filename)
                shown = compress(argv, raw, b"", status)
                self.assertLess(len(shown), len(raw))
                self.assertEqual(shown, compress(argv, raw, b"", status))

    def test_policies_and_embedded_patch(self):
        for filename, argv, _ in CASES[:3]:
            data = fixture(filename)
            sizes = []
            for mode in ("safe", "balanced", "compact"):
                sizes.append(len(compress(argv, data, b"", 0, mode)))
                for other in (b"", data + b"--- a/file\n+++ b/file\n", data + b'{"ok":true}\n'):
                    self.assertEqual(compress(argv, other, b"", 0, mode), other)
            self.assertLessEqual(sizes[1], sizes[0])
            self.assertLess(sizes[2], len(data))
            if argv[0] == "git":
                self.assertIn(b"hints omitted", compress(argv, data, b"", 0, "compact"))

    def test_git_retains_branch_and_file_records(self):
        shown = compress(["git.exe", "status"], fixture("git-status.txt"), b"", 0)
        for record in (b"On branch main", b"ahead of 'origin/main' by 1 commit", b"README.md",
                       b"src/tokenforge/cli.py", b"notes.txt", b"Changes not staged"):
            self.assertIn(record, shown)
        self.assertNotIn(b"(use ", shown)

    def test_pytest_keeps_final_progress_and_summary_with_crlf(self):
        raw = fixture("pytest-quiet.txt").replace(b"\n", b"\r\n")
        shown = compress(["python3.12", "-m", "pytest", "-q"], raw, b"", 0)
        self.assertIn(b"2 earlier pytest progress lines omitted\r\n", shown)
        self.assertTrue(shown.endswith(b" [100%]\r\n216 passed in 0.24s\r\n"))

    def test_pytest_keeps_unexpected_text_and_nonpassing_markers(self):
        raw = fixture("pytest-quiet.txt")
        for data in (raw.replace(b" [100%]", b"s [100%]"), b"a plugin warning\n" + raw):
            self.assertEqual(compress(["pytest", "-q"], data, b"", 0), data)

    def test_cmake_leaves_diagnostics_and_final_target(self):
        raw = fixture("cmake-build.txt").replace(b"[100%] Linking", b"warning: unusual flag\n[100%] Linking")
        shown = compress(["cmake", "--build", "build"], raw, b"", 0)
        self.assertIn(b"11 earlier CMake compile-progress lines omitted", shown)
        self.assertIn(b"module_12.cpp.obj\nwarning: unusual flag\n", shown)
        self.assertTrue(shown.endswith(b"[100%] Built target demo\n"))

    def test_failures_and_stderr_disable_filtering(self):
        filename, argv, status = CASES[-1]
        failed = fixture(filename)
        self.assertEqual(compress(argv, failed, b"", status), failed)
        raw = fixture("cmake-build.txt")
        self.assertEqual(compress(argv, raw, b"warning!", 0), raw)

    def test_unknown_commands_flags_and_structured_output_pass_through(self):
        raw = fixture("git-status.txt")
        for argv in (["unknown", "status"], ["git", "status", "--porcelain"], ["git", "diff"],
                     ["git.example", "status"], ["python", "-m", "pytest", "--junitxml=report.xml"]):
            self.assertEqual(compress(argv, raw, b"", 0), raw)
        for data in (b'{"status":"ok"}\n', b"[1,2]\n", b"<?xml version='1.0'?>\n", raw + b"\0binary",
                     raw + b"\xff", raw + b"\x1b[31mc\x1b[0m\n", raw + b"progress\rrewritten\n"):
            self.assertEqual(compress(["git", "status"], data, b"", 0), data)
