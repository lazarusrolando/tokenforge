"""Non-destructive installation in the supported desktop configuration files."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

from .server import load_policy


def config_path(agent: str) -> Path:
    if agent == "codex":
        return Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "config.toml"
    if sys.platform == "win32":
        return Path(os.environ["APPDATA"]) / "Claude" / "claude_desktop_config.json"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Claude/claude_desktop_config.json"
    return Path.home() / ".config/Claude/claude_desktop_config.json"


def install(agent: str, policy: Path, destination: Path | None = None) -> str:
    import tomlkit

    policy = policy.resolve(strict=True)
    load_policy(policy)
    path = destination or config_path(agent)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_name(path.name + ".tokenforge-lock")
    descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    staged = None
    try:
        if path.is_symlink() or path.is_junction():
            raise ValueError("Configuration path is a link. Choose the real configuration file.")
        original = path.read_bytes() if path.exists() else None
        text = original.decode("utf-8-sig") if original else ""
        document = tomlkit.parse(text) if agent == "codex" else json.loads(text or "{}")
        key = "mcp_servers" if agent == "codex" else "mcpServers"
        servers = document.setdefault(key, {})
        entry = {"command": str(Path(sys.executable).absolute()),
                 "args": ["-m", "tokenforge", "serve", "--policy", str(policy)]}
        if "tokenforge" in servers:
            if dict(servers["tokenforge"]) == entry:
                return "already installed"
            raise ValueError("Existing tokenforge server differs. Review it before replacing it.")
        servers["tokenforge"] = entry
        updated = tomlkit.dumps(document) if agent == "codex" else json.dumps(document, indent=2) + "\n"
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8", newline="") as pending:
            staged = Path(pending.name)
            pending.write(updated)
        current = path.read_bytes() if path.exists() else None
        if current != original:
            raise ValueError("Configuration changed during installation. Retry after the other editor finishes.")
        os.replace(staged, path)
        return "installed"
    finally:
        os.close(descriptor)
        lock.unlink(missing_ok=True)
        if staged is not None:
            staged.unlink(missing_ok=True)
