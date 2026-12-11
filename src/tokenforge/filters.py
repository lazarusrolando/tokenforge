from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from itertools import groupby
from pathlib import Path

GIT_HINTS = frozenset({
    b'  (use "git add <file>..." to include in what will be committed)',
    b'  (use "git add <file>..." to update what will be committed)',
    b'  (use "git restore <file>..." to discard changes in working directory)',
    b'  (use "git restore --staged <file>..." to unstage)',
    b'  (use "git reset HEAD <file>..." to unstage)',
    b'  (use "git push" to publish your local commits)',
    b'  (use "git pull" to update your local branch)',
})
PYTEST_PROGRESS = re.compile(rb"\.+ +\[ *(?:[0-9]{1,2}|100)%\]")
PYTEST_SUCCESS = re.compile(rb"[1-9][0-9]* passed in [0-9]+(?:\.[0-9]+)?s")
CMAKE_PROGRESS = re.compile(
    rb"\[ *(?:[0-9]{1,2}|100)%\] Building (?:C|CXX) object [A-Za-z0-9_./+\-]+\.(?:o|obj)"
)
NON_TEXT = re.compile(rb"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]|\r(?!\n)")


def git_status(lines: list[bytes]) -> bytes:
    if not lines[0].startswith((b"On branch ", b"HEAD detached ")):
        return b"".join(lines)
    return b"".join(line for line in lines if line.rstrip(b"\r\n") not in GIT_HINTS)


def collapse_progress(lines: list[bytes], pattern: re.Pattern[bytes], label: bytes) -> bytes:
    chunks = []
    for is_progress, group in groupby(lines, lambda line: bool(pattern.fullmatch(line.rstrip(b"\r\n")))):
        run = list(group)
        original = b"".join(run)
        if is_progress and len(run) > 1:
            newline = b"\r\n" if run[0].endswith(b"\r\n") else b"\n"
            omitted = str(len(run) - 1).encode("ascii")
            replacement = b"[tf] %s earlier %s lines omitted%s%s" % (omitted, label, newline, run[-1])
            chunks.append(replacement if len(replacement) < len(original) else original)
        else:
            chunks.append(original)
    return b"".join(chunks)


def pytest_progress(lines: list[bytes]) -> bytes:
    records = [line.rstrip(b"\r\n") for line in lines]
    # Only the quiet reporter's passing progress and summary qualify.
    if PYTEST_SUCCESS.fullmatch(records[-1]) and all(
        not record or PYTEST_PROGRESS.fullmatch(record) for record in records[:-1]
    ):
        return collapse_progress(lines, PYTEST_PROGRESS, b"pytest progress")
    return b"".join(lines)


def cmake_progress(lines: list[bytes]) -> bytes:
    return collapse_progress(lines, CMAKE_PROGRESS, b"CMake compile-progress")


def select_filter(argv: Sequence[str]) -> Callable[[list[bytes]], bytes] | None:
    name = Path(argv[0]).name.lower().removesuffix(".exe")
    args = list(argv[1:])
    if name == "git" and args[:1] == ["status"] and args[1:] in ([], ["--long"]):
        return git_status
    if re.fullmatch(r"python(?:3(?:\.\d+)?)?", name) and args[:2] == ["-m", "pytest"]:
        name, args = "pytest", args[2:]
    if name == "pytest" and args in (["-q"], ["--quiet"]):
        return pytest_progress
    if name == "cmake" and len(args) == 2 and args[0] == "--build":
        return cmake_progress
    return None


def compress(argv: Sequence[str], stdout: bytes, stderr: bytes, returncode: int) -> bytes:
    if returncode or stderr or not stdout:
        return stdout
    selected = select_filter(argv)
    if selected is None or NON_TEXT.search(stdout):
        return stdout
    try:
        text = stdout.decode("utf-8")
    except UnicodeDecodeError:
        return stdout
    if text.lstrip().startswith(("{", "[\"", "[[", "<", '"', "---\n", "---\r\n")):
        return stdout
    # Split on LF only. bytes.splitlines() also splits some non-LF control characters.
    records = stdout.split(b"\n")
    lines = [record + b"\n" for record in records[:-1]]
    if records[-1]:
        lines.append(records[-1])
    return selected(lines)
