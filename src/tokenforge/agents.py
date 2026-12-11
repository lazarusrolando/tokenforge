from __future__ import annotations

import os
import tempfile
from importlib.resources import files
from pathlib import Path

SKILL_PATHS = {
    "Codex": Path(".agents/skills/tokenforge/SKILL.md"),
    "Claude Code": Path(".claude/skills/tokenforge/SKILL.md"),
}


def skill_content() -> bytes:
    return files("tokenforge").joinpath("SKILL.md").read_bytes()


def skill_status(root: Path, relative: Path) -> str:
    path = root
    for part in relative.parts[:-1]:
        path /= part
        if path.is_symlink() or path.is_junction() or (path.exists() and not path.is_dir()):
            return "conflict"
    destination = root / relative
    if destination.is_symlink() or destination.is_junction():
        return "conflict"
    if not destination.exists():
        return "missing"
    content = skill_content()
    if destination.is_file():
        with destination.open("rb") as existing:
            current = existing.read(2 * len(content) + 1).replace(b"\r\n", b"\n")
        if current == content.replace(b"\r\n", b"\n"):
            return "installed"
    return "conflict"


def install_skill(root: Path, relative: Path) -> str:
    status = skill_status(root, relative)
    if status != "missing":
        return status
    destination = root / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    staged = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".tokenforge-", delete=False) as pending:
            staged = Path(pending.name)
            pending.write(skill_content())
        try:
            # Publish the complete file atomically. An existing destination always wins.
            if os.name == "nt":
                os.rename(staged, destination)
            else:
                os.link(staged, destination)
        except FileExistsError:
            return skill_status(root, relative)
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)
    return "created"
