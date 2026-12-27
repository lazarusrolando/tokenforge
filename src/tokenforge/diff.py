"""Read-only Git patch and textual definition comparisons."""
import re
import shutil
import time
from pathlib import Path

from .process import collect
from .source import checked, definitions, parse, read, span, MAX_FILE, MAX_RESPONSE


class Limit:
    def write(self, *args, **kwargs):
        raise ValueError("Git response exceeds 256 KiB; select a smaller diff")


def symbols(data: bytes) -> dict | None:
    tree, _ = parse(data)
    if tree is None:
        return None
    rows = data.splitlines(True)
    result = {}
    for name, node in definitions(tree):
        if name in result:
            return None
        start, end = span(node)
        result[name] = b"".join(rows[start-1:end])
    return result


def analyze(root: Path, staged=False, file=None, hunk=None, exclude=(), executable=None) -> dict:
    git = executable or shutil.which("git")
    if not git:
        raise ValueError("Git unavailable")
    root = root.resolve()
    if file is not None:
        file = checked(root, file, exclude).relative_to(root).as_posix()
        if "\\" in file:
            raise ValueError("Use a portable Git path")
    if hunk is not None and (not file or hunk < 1):
        raise ValueError("Use --file and a positive hunk number")

    deadline = time.monotonic() + 30

    def run(*args):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Git analysis timed out; select one file")
        command = [git, "--no-optional-locks", "--literal-pathspecs", "-c", "core.fsmonitor=false", *args]
        cap = collect(command, Limit(), limit=MAX_FILE, cwd=root, timeout=min(10, remaining), isolated_input=True)
        if cap.returncode:
            raise ValueError("Git inspection failed; check repository, index and paths")
        return cap.streams[0]

    if run("rev-parse", "--show-prefix").strip() or Path(
            run("rev-parse", "--show-toplevel").decode().rstrip("\r\n")).resolve() != root:
        raise ValueError("Run from the repository root")
    flags = ["diff", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames",
             "--ignore-submodules=all", "--diff-filter=AMDT"]
    if staged:
        flags.append("--cached")
    paths = run(*flags, "--name-only", "-z", "--", *([file] if file else [])).split(b"\0")[:-1]
    if len(paths) > 64:
        raise ValueError("More than 64 files; select --file")
    results = []
    for raw in paths:
        name = raw.decode()
        if "\\" in name:
            raise ValueError("Unsupported Git path")
        path = checked(root, name, exclude)
        patch = run(*flags, "--", name)
        chunks = re.split(rb"(?m)(?=^@@ )", patch)
        if hunk is not None:
            if hunk >= len(chunks) or len(chunks[hunk]) > MAX_RESPONSE:
                raise ValueError("Missing or oversized hunk")
            return {"file": name, "hunk": hunk, "patch": chunks[hunk].decode()}
        lines = b"".join(chunks[1:]).split(b"\n")
        item = {"file": name, "hunks": len(chunks)-1,
                "added": sum(row.startswith(b"+") for row in lines),
                "removed": sum(row.startswith(b"-") for row in lines),
                "binary": b"Binary files " in chunks[0],
                "dependency": path.name in ("pyproject.toml", "package.json", "Cargo.toml", "Pipfile",
                                             "package-lock.json", "go.mod") or path.name.startswith("requirements")
                              or name.endswith(".lock"),
                "test": "tests" in Path(name).parts or path.name.startswith("test_") or name.endswith("_test.py"),
                "generated_hint": name.endswith((".lock", ".min.js", "_pb2.py")) or "generated" in name}
        if name.endswith(".py") and not item["binary"]:
            left = "HEAD:" if staged else ":"
            old = b"" if b"\nnew file mode " in patch else run("cat-file", "blob", left + name)
            new = b"" if b"\ndeleted file mode " in patch else (
                run("cat-file", "blob", ":" + name) if staged else read(path))
            a, b = symbols(old), symbols(new)
            if a is None or b is None:
                item["warning"] = "Ambiguous or invalid Python"
            else:
                item["symbols"] = {key: "added" if key not in a else "deleted" if key not in b else "modified"
                                   for key in sorted(a.keys() | b.keys()) if a.get(key) != b.get(key)}
        results.append(item)
    if hunk:
        raise ValueError("No matching changes")
    return {"staged": staged, "files": results}
