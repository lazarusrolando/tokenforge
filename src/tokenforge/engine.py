"""Shared recognition and safety gates for terminal and MCP clients."""
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from . import filters as f

MODES = ("safe", "balanced", "compact")
GIT_RECORD = re.compile(
    rb"Your branch (?:is |and ).+|Changes to be committed:|Changes not staged for commit:|"
    rb"Untracked files:|No commits yet|nothing to commit, working tree clean|"
    rb"no changes added to commit \(use .+\)|nothing added to commit but untracked files present .+|"
    rb"\t[^\t]+"
)
BUILD_RECORD = re.compile(rb"\[ *\d{1,3}%\] (?:Linking (?:C|CXX) .+|Built target \S+)")


@dataclass(frozen=True)
class Filter:
    name: str
    matches: Callable[[str, list[str]], bool]
    accepts: Callable[[list[bytes]], bool]
    transform: Callable[[list[bytes]], bytes]
    description: str


@dataclass(frozen=True)
class Result:
    data: bytes
    category: str
    reason: str = ""
    recognized: bool = False


def git_format(rows: list[bytes]) -> bool:
    return bool(re.fullmatch(rb"(?:On branch |HEAD detached (?:at |from ))\S+", rows[0])) and all(
        not row or row in f.GIT_HINTS or GIT_RECORD.fullmatch(row) for row in rows[1:])


def build_format(rows: list[bytes]) -> bool:
    return any(f.CMAKE_PROGRESS.fullmatch(r) for r in rows) and all(
        not r or f.CMAKE_PROGRESS.fullmatch(r) or BUILD_RECORD.fullmatch(r)
        or r.startswith(b"warning: ") for r in rows)


def quiet_format(rows: list[bytes]) -> bool:
    return bool(f.PYTEST_SUCCESS.fullmatch(rows[-1])) and all(
        not r or f.PYTEST_PROGRESS.fullmatch(r) for r in rows[:-1])


REGISTRY = (
    Filter("git", lambda n, a: n == "git" and a in (["status"], ["status", "--long"]),
           git_format, f.git_status, "English status hints"),
    Filter("pytest", lambda n, a: n == "pytest" and a in (["-q"], ["--quiet"]),
           quiet_format, f.pytest_progress, "quiet passing progress"),
    Filter("cmake", lambda n, a: n == "cmake" and len(a) == 2 and a[0] == "--build",
           build_format, f.cmake_progress, "C/C++ compile progress"),
)


def match(argv: Sequence[str]) -> Filter | None:
    if not argv:
        return None
    name = Path(argv[0]).name.lower().removesuffix(".exe")
    args = list(argv[1:])
    if re.fullmatch(r"python(?:3(?:\.\d+)?)?", name) and args[:2] == ["-m", "pytest"]:
        name, args = "pytest", args[2:]
    return next((item for item in REGISTRY if item.matches(name, args)), None)


def process(argv: Sequence[str], stdout: bytes, stderr: bytes, code: int, mode="safe") -> Result:
    if mode not in MODES:
        raise ValueError("Unknown compression mode")
    item = match(argv)
    name = item.name if item else "unknown"
    if code or stderr or not stdout or not item:
        reason = "failure" if code else "stderr" if stderr else "empty" if not stdout else "command"
        return Result(stdout, name, reason)
    try:
        stdout.decode()
    except UnicodeDecodeError:
        return Result(stdout, name, "encoding")
    lines = stdout.splitlines(keepends=True)
    rows = [line.rstrip(b"\r\n") for line in lines]
    if f.NON_TEXT.search(stdout) or not item.accepts(rows):
        return Result(stdout, name, "format")
    shown = item.transform(lines)
    if mode != "safe":
        shown = b"".join(line for line in shown.splitlines(True) if line.strip())
        if name != "git":
            shown = re.sub(rb"\[tf\] (\d+) earlier [^\n]+? lines omitted", rb"[tf] \1 omitted", shown)
    if mode == "compact" and name == "git" and any(r in f.GIT_HINTS for r in rows):
        shown = b"[tf] Git hints omitted\n" + shown
    if mode == "compact" and name != "git":
        pattern = f.PYTEST_PROGRESS if name == "pytest" else f.CMAKE_PROGRESS
        keep = [line for row, line in zip(rows, lines) if row and not pattern.fullmatch(row)]
        if keep:
            summary = b"[tf] progress omitted\n" + b"".join(keep)
            if len(summary) < len(shown):
                shown = summary
    if len(shown) >= len(stdout):
        return Result(stdout, name, "no_gain", True)
    return Result(shown, name, recognized=True)
