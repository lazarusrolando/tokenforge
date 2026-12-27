"""Bounded static Python inspection. Never import the target module."""
import ast
import fnmatch
import json
import re
from pathlib import Path, PureWindowsPath

MAX_FILE = 256 * 1024
MAX_RESPONSE = 64 * 1024
EXCLUDE = (".git", ".hg", ".svn", ".env*", "*.pem", "*.key", ".venv", "node_modules",
           ".ssh", ".aws", "__pycache__")


def checked(root: Path, name: str, exclude=()) -> Path:
    root = root.resolve(strict=True)
    if not name or len(name) > 1024 or any(ord(c) < 32 for c in name) or ":" in name:
        raise ValueError("Use a workspace-relative path")
    path = Path(name)
    if path.anchor or PureWindowsPath(name).anchor or ".." in path.parts or not path.parts:
        raise ValueError("Path outside workspace")
    current = root
    for part in path.parts:
        current /= part
        relative = current.relative_to(root).as_posix().casefold()
        if (part.endswith((" ", ".")) or current.is_symlink() or current.is_junction()
                or any(fnmatch.fnmatchcase(value, pattern.casefold())
                       for pattern in (*EXCLUDE, *exclude) for value in (relative, part.casefold()))):
            raise ValueError("Excluded or linked path")
    if current.resolve() != current or not current.resolve().is_relative_to(root):
        raise ValueError("Path outside workspace")
    if current.exists() and (not current.is_file() or current.stat().st_nlink != 1):
        raise ValueError("Expected an ordinary unlinked file")
    return current


def read(path: Path) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(MAX_FILE + 1)
    if len(data) > MAX_FILE or b"\0" in data:
        raise ValueError("Only text up to 256 KiB is supported")
    return data


def definitions(tree: ast.AST) -> list[tuple[str, ast.AST]]:
    result = []

    def visit(parent, prefix):
        for node in ast.iter_child_nodes(parent):
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                name = prefix + node.name
                result.append((name, node))
                visit(node, name + ".")
            else:
                visit(node, prefix)

    try:
        visit(tree, "")
    except RecursionError as exc:
        raise ValueError("Source nesting too deep for inspection") from exc
    if len(result) > 2048 or sum(len(key) for key, _ in result) > MAX_FILE:
        raise ValueError("Too many definitions")
    return result


def span(node) -> tuple[int, int]:
    return min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])]), node.end_lineno


def parse(data: bytes):
    try:
        return ast.parse(data.decode("utf-8-sig")), None
    except (SyntaxError, UnicodeError, RecursionError, ValueError) as exc:
        return None, f"Cannot parse UTF-8 Python at line {getattr(exc, 'lineno', '?')}"


def inspect_file(root: Path, name: str, symbol=None, lines=None, full=False,
                 exclude=(), sid=None, check=False) -> dict:
    if sum(x is not None for x in (symbol, lines)) + bool(full) > 1:
        raise ValueError("Choose symbol, lines or full")
    path = checked(root, name, exclude)
    if path.suffix != ".py":
        raise ValueError("Expected a .py file")
    relative = path.relative_to(root.resolve()).as_posix()
    from .freshness import observe
    try:
        data = read(path)
    except FileNotFoundError:
        if sid:
            return observe(root, sid, relative, None, {}, None, None, None, check)
        raise
    rows = data.splitlines(True)
    tree, error = parse(data)
    nodes = definitions(tree) if tree else []
    outline = [{"name": key, "kind": type(node).__name__, "range": span(node)} for key, node in nodes]
    result = {"file": relative}
    selection = None
    if error:
        result["warning"] = error
    if symbol is not None:
        matches = [node for key, node in nodes if key == symbol]
        if len(matches) != 1:
            raise ValueError(error or "Missing or ambiguous qualified symbol")
        node = matches[0]
        selection = span(node)
        used = {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
        result["references"] = sorted({key for key, _ in nodes if key.split(".")[-1] in used})
        imports = []
        for stmt in ast.walk(tree):
            if isinstance(stmt, (ast.ImportFrom, ast.Import)) and any(
                    (alias.asname or alias.name.split(".")[0]) in used for alias in stmt.names):
                imports.append(b"".join(rows[stmt.lineno-1:stmt.end_lineno]).decode())
        result["imports"] = imports
    elif lines is not None:
        if not re.fullmatch(r"\d{1,8}:\d{1,8}", lines):
            raise ValueError("Use inclusive START:END")
        selection = tuple(map(int, lines.split(":")))
        if not 1 <= selection[0] <= selection[1] <= len(rows):
            raise ValueError("Line range outside file")
    elif full:
        selection = (1, len(rows))
    elif not check:
        result["outline"] = outline
    if selection:
        start, end = selection
        result.update(range=selection, source=b"".join(rows[start-1:end]).decode())
    if len(json.dumps(result).encode()) > MAX_RESPONSE:
        raise ValueError("Response exceeds 64 KiB; select fewer lines")
    if sid:
        ranges = {key: span(node) for key, node in nodes}
        info = path.stat()
        result["freshness"] = observe(root, sid, relative, data, ranges, symbol, selection,
                                      (info.st_dev, info.st_ino), check)
    return result
