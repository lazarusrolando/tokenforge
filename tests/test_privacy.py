import unittest
from pathlib import Path

from tokenforge.diagnostics import analyze_failure
from tokenforge.filters import compress
from tokenforge.privacy import redact


class Privacy(unittest.TestCase):
    def test_failures(self):
        for file in Path(__file__).with_name("fixtures").joinpath("failures").glob("*.txt"):
            data = file.read_bytes()
            argv = ["python", "-m", "pytest", "-q"]
            self.assertEqual(compress(argv, data, b"", 1), data)
            value = analyze_failure(argv, data, b"")
            self.assertEqual(bool(value), file.stem != "unexpected", file)
            if file.stem == "multiple":
                self.assertEqual(value["exception_mentions"], {"ConnectionError": 2})
            if file.stem == "single":
                self.assertEqual(value["locations"][0]["line"], 84)

    def test_redact(self):
        for prefix in ("Authorization: Bearer ", "access_token=", "password = ", "postgres://",
                       "-----BEGIN PRIVATE KEY-----\n", "api-key: ", "sk-"):
            self.assertNotIn("sensitive", redact(prefix + "sensitive"))
        self.assertEqual(redact({"encoding": "base64"})["encoding"], "withheld")
