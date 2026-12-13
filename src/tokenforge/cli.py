from __future__ import annotations

import argparse
import platform
import re
import shutil
import sqlite3
import sys
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path

from .agents import SKILL_PATHS, install_skill, skill_status
from .filters import compress
from .process import LaunchError, Output, collect, run_raw, shell_status
from .storage import (
    ARCHIVE_FILE, METRIC_ROWS, METRICS_FILE, private_path, recall_raw,
    record_metrics, retain_raw, state_path, usage,
)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="tf", description="Local terminal-output compression.")
    commands = root.add_subparsers(dest="action", required=True)
    run = commands.add_parser("run", help="compress recognized successful output", usage="tf run [--keep-raw] -- COMMAND [ARG ...]")
    run.add_argument("--keep-raw", action="store_true", help="allow local storage of raw output from this invocation")
    commands.add_parser("raw", help="run with the original terminal streams", usage="tf raw -- COMMAND [ARG ...]")
    recall = commands.add_parser("recall", help="replay an opted-in output capture")
    recall.add_argument("id", metavar="ID")
    commands.add_parser("stats", help="show recent local output counts and estimates")
    init = commands.add_parser("init", help="install the skill in the current project")
    target = init.add_mutually_exclusive_group(required=True)
    target.add_argument("--codex", dest="agents", action="store_const", const=("Codex",))
    target.add_argument("--claude", dest="agents", action="store_const", const=("Claude Code",))
    target.add_argument("--all", dest="agents", action="store_const", const=tuple(SKILL_PATHS))
    commands.add_parser("doctor", help="inspect local configuration")
    serve = commands.add_parser("serve", help="start the local MCP server (desktop extra required)")
    serve.add_argument("--policy", required=True, type=Path)
    desktop = commands.add_parser("desktop", help="install the local MCP server for a desktop app")
    desktop.add_argument("agent", choices=("codex", "claude", "all"))
    desktop.add_argument("--policy", required=True, type=Path)
    return root


def notice(message: str) -> None:
    print(f"[tf] {message}", file=sys.stderr)


def run(argv: Sequence[str], keep_raw: bool) -> int:
    output = Output()
    capture = collect(argv, output)
    shown_bytes = capture.byte_count
    if capture.streams is None:
        if keep_raw:
            notice("output exceeded 2 MiB and was passed through without a capture.")
    else:
        stdout, stderr = capture.streams
        capture_id = None
        if keep_raw:
            try:
                capture_id = retain_raw(stdout, stderr, capture.returncode)
            except (OSError, sqlite3.Error):
                notice("raw capture failed. Showing the full original output.")
        visible = stdout
        if not keep_raw or capture_id is not None:
            visible = compress(argv, stdout, stderr, capture.returncode)
        shown_bytes = len(visible) + len(stderr)
        output.write(0, visible, final=True)
        output.write(1, stderr, final=True)
        if capture_id is not None:
            notice(f"raw capture available via tf recall {capture_id}")

    try:
        record_metrics(capture.byte_count, shown_bytes, bool(capture.returncode))
    except (OSError, sqlite3.Error):
        notice("local metrics are unavailable.")
    return shell_status(capture.returncode)


def recall(capture_id: str) -> int:
    if not re.fullmatch(r"[0-9a-f]{32}", capture_id):
        notice("expected a 32-character capture ID from tf run --keep-raw.")
        return 2
    try:
        capture = recall_raw(capture_id)
    except (OSError, sqlite3.Error):
        notice("could not read the local capture archive.")
        return 1
    if capture is None:
        notice("capture not found. It may have expired or been evicted.")
        return 1
    stdout, stderr, returncode = capture
    output = Output()
    output.write(0, stdout, final=True)
    output.write(1, stderr, final=True)
    return shell_status(returncode)


def stats() -> int:
    count, failed, before, after, tokens_before, tokens_after = usage()
    print(f"Runs {count} ({failed} failed, newest {METRIC_ROWS:,} measured runs)")
    print(f"Output bytes {before:,} -> {after:,} ({before - after:,} saved)")
    print(f"Estimated tokens {tokens_before:,} -> {tokens_after:,} ({tokens_before - tokens_after:,} saved)")
    print("Estimate uses 1 token per 4 output bytes, rounded up per run.")
    return 0


def init(agents: Sequence[str]) -> int:
    status = 0
    for agent in agents:
        relative = SKILL_PATHS[agent]
        try:
            result = install_skill(Path.cwd(), relative)
        except OSError:
            result = "could not install"
        print(f"{agent} {result} at {relative.as_posix()}")
        if result not in {"created", "installed"}:
            status = 1
    return status


def doctor() -> int:
    print(f"Python {platform.python_version()} on {platform.system()}")
    print(f"SQLite {sqlite3.sqlite_version}")
    print(f"tf executable {shutil.which('tf') or 'missing from PATH (python -m tokenforge also works)'}")
    status = 0
    try:
        root = state_path()
        if private_path(root, directory=True):
            for filename in (METRICS_FILE, ARCHIVE_FILE):
                private_path(root / filename)
            print(f"Local state {root}")
        else:
            print(f"Local state {root} (created on first write)")
        with closing(sqlite3.connect(":memory:")) as connection:
            connection.execute("SELECT 1").fetchone()
    except (OSError, sqlite3.Error):
        notice("the local state path or SQLite is unavailable.")
        status = 1
    for agent, relative in SKILL_PATHS.items():
        try:
            result = skill_status(Path.cwd(), relative)
        except OSError:
            result = "unreadable"
        print(f"{agent} skill {result} at {relative.as_posix()}")
        if result in {"conflict", "unreadable"}:
            status = 1
    return status


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    command: list[str] = []
    if arguments and arguments[0] in {"run", "raw"} and "--" in arguments:
        separator = arguments.index("--")
        arguments, command = arguments[:separator], arguments[separator + 1:]
    cli = parser()
    options = cli.parse_args(arguments)
    if options.action in {"run", "raw"} and (not command or not command[0]):
        cli.error(f"tf {options.action} requires -- followed by an executable and its arguments")
    try:
        match options.action:
            case "run":
                return run(command, options.keep_raw)
            case "raw":
                return shell_status(run_raw(command))
            case "recall":
                return recall(options.id)
            case "stats":
                return stats()
            case "init":
                return init(options.agents)
            case "doctor":
                return doctor()
            case "serve":
                from .server import serve
                return serve(options.policy)
            case "desktop":
                from .desktop import install
                agents = ("codex", "claude") if options.agent == "all" else (options.agent,)
                for agent in agents:
                    print(f"{agent} {install(agent, options.policy)}")
                return 0
    except LaunchError as error:
        notice(str(error))
        return error.status
    except KeyboardInterrupt:
        return 130
    except ImportError:
        notice('Install the desktop extra with pip install "tokenforge[desktop]" from the project directory or wheel.')
        return 1
    except (ValueError, KeyError, TypeError) as error:
        notice(f"Invalid configuration: {error}")
        return 1
    except (OSError, sqlite3.Error):
        notice("could not complete the operation.")
        return 1
