from __future__ import annotations

import re
from collections.abc import Sequence
from itertools import groupby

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


def select_filter(argv: Sequence[str]):
    from .engine import match
    item = match(argv)
    return item.transform if item else None


def compress(argv: Sequence[str], stdout: bytes, stderr: bytes, returncode: int, mode="safe") -> bytes:
    from .engine import process
    return process(argv, stdout, stderr, returncode, mode).data
