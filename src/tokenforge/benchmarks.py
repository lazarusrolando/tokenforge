"""Offline measurements on bundled, non-user data."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path
from statistics import median
from unittest.mock import patch

from .engine import process
from .storage import estimate_tokens, retain_raw, recall_raw

CASES = {
    "git": ("git-status", ["git", "status"], b"README.md"),
    "pytest": ("pytest-quiet", ["pytest", "-q"], b"216 passed"),
    "cmake": ("cmake-build", ["cmake", "--build", "build"], b"Built target demo"),
}


def live_git(root: Path) -> bytes:
    # Only a new temporary repository and files created by this benchmark.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, LC_ALL="C")
    git = shutil.which("git")
    subprocess.run([git, "init", "-q", "--template=", "-b", "main"], cwd=root, env=env,
                   check=True, timeout=10, capture_output=True)
    (root / "README.md").write_bytes(b"benchmark")
    return subprocess.run([git, "status"], cwd=root, env=env, capture_output=True,
                          check=True, timeout=10).stdout


def cases(suite, root):
    for name, (filename, argv, marker) in CASES.items():
        if suite and name != suite:
            continue
        folder = Path(__file__).with_name("fixtures")
        raw = (folder / (filename + ".txt")).read_bytes().replace(b"\r\n", b"\n")
        yield filename, argv, raw, 0, marker, False
        yield name+"-crlf", argv, raw.replace(b"\n", b"\r\n"), 0, marker, False
        yield name+"-patch", argv, raw + b"--- a/x\n+++ b/x\n", 0, marker, True
        yield name+"-binary", argv, raw + b"\0\xff", 0, marker, True
        if name == "cmake":
            failure = (folder / "cmake-failure.txt").read_bytes().replace(b"\r\n", b"\n")
            yield "cmake-failure", argv, failure, 2, b"missing_symbol", True
        if name == "git" and shutil.which("git"):
            yield "git-local", argv, live_git(root), 0, marker, False


def benchmark(suite=None, verify_raw=False, tokenizer=None) -> dict:
    encoder = None
    if tokenizer:
        try:
            from tokenizers import Tokenizer
        except ImportError as exc:
            raise ValueError("Install the tokenizer extra") from exc
        try:
            encoder = Tokenizer.from_file(str(tokenizer))
        except Exception as exc:
            # The optional Rust binding uses a generic exception for invalid JSON.
            raise ValueError("Provide a readable local tokenizer.json") from exc
        encoder.no_truncation()
        encoder.no_padding()
    results = []
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for name, argv, raw, status, marker, protected in cases(suite, root):
            samples = []
            for _ in range(25):
                start = time.perf_counter_ns()
                shown = process(argv, raw, b"", status).data
                samples.append(time.perf_counter_ns()-start)
            tracemalloc.start()
            try:
                process(argv, raw, b"", status)
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
            item = {"case": name, "bytes": [len(raw), len(shown)],
                    "estimated_tokens": [estimate_tokens(len(raw)), estimate_tokens(len(shown))],
                    "median_us": median(samples)/1000, "peak_python_bytes": peak,
                    "protected": protected, "false_suppression": protected and shown != raw,
                    "diagnostic_preserved": marker in shown, "raw_recovered": None}
            if verify_raw:
                with patch.dict(os.environ, TOKENFORGE_HOME=str(root / "private")):
                    cid = retain_raw(raw, b"", status)
                    item["raw_recovered"] = recall_raw(cid) == (raw, b"", status)
            if encoder and b"\0" not in raw:
                item["tokenizer_counts"] = [len(encoder.encode(data.decode(), add_special_tokens=False).ids)
                                            for data in (raw, shown)]
            results.append(item)
        env = dict(os.environ, TOKENFORGE_HOME=str(root / "exit-state"))
        child = subprocess.run([sys.executable, "-m", "tokenforge", "run", "--", sys.executable, "-c",
                                "import sys;sys.stderr.write('diagnostic');sys.exit(7)"],
                               capture_output=True, env=env, cwd=root, timeout=20)
    return {"cases": results, "exit_preserved": child.returncode == 7 and child.stderr == b"diagnostic",
            "false_suppression_rate": sum(r["false_suppression"] for r in results)
                                      / sum(r["protected"] for r in results)}
