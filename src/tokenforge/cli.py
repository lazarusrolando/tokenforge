from __future__ import annotations

import argparse
import json
import platform
import re
import shutil
import sqlite3
import sys
import time
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path

from .agents import SKILL_PATHS, install_skill, skill_status
from .engine import MODES, REGISTRY, process
from .process import LaunchError, Output, collect, run_raw, shell_status
from .session import dedupe, session
from .storage import (
    ARCHIVE_FILE, METRIC_ROWS, METRICS_FILE, private_path, recall_raw,
    record_metrics, retain_raw, state_path,
)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="tf", description="Local context management for coding agents.")
    commands = root.add_subparsers(dest="action", required=True)
    run = commands.add_parser("run", help="compress recognized successful output", usage="tf run [options] -- COMMAND [ARG ...]")
    run.add_argument("--analyze-failures", action="store_true")
    run.add_argument("--session")
    run.add_argument("--no-dedupe", action="store_true")
    sessions = commands.add_parser("session")
    sessions.add_argument("operation", choices=("start", "show", "end"))
    sessions.add_argument("id", nargs="?")
    run.add_argument("--mode", choices=MODES, default="safe")
    commands.add_parser("filters").add_argument("operation", choices=["list"])
    run.add_argument("--keep-raw", action="store_true", help="allow local storage of raw output from this invocation")
    commands.add_parser("raw", help="run with the original terminal streams", usage="tf raw -- COMMAND [ARG ...]")
    recall = commands.add_parser("recall", help="replay an opted-in output capture")
    recall.add_argument("id", metavar="ID")
    for action in ("stats", "report"):
        stats_parser = commands.add_parser(action)
        stats_parser.add_argument("--session")
        stats_parser.add_argument("--week", action="store_true")
        if action == "stats":
            stats_parser.add_argument("--json", action="store_true")
        else:
            stats_parser.add_argument("--html", action="store_true", required=True)
    bench = commands.add_parser("benchmark")
    bench.add_argument("--suite", choices=("git", "pytest", "cmake"))
    bench.add_argument("--json", action="store_true")
    bench.add_argument("--verify-raw", action="store_true")
    bench.add_argument("--tokenizer", type=Path)
    init = commands.add_parser("init", help="install the skill in the current project")
    target = init.add_mutually_exclusive_group(required=True)
    target.add_argument("--codex", dest="agents", action="store_const", const=("Codex",))
    target.add_argument("--claude", dest="agents", action="store_const", const=("Claude Code",))
    target.add_argument("--all", dest="agents", action="store_const", const=tuple(SKILL_PATHS))
    for action in ("symbols", "inspect", "freshness"):
        source = commands.add_parser(action)
        source.add_argument("path")
        source.add_argument("--policy", type=Path)
        source.add_argument("--session", required=action == "freshness")
        source.add_argument("--json", action="store_true")
        if action == "inspect":
            group = source.add_mutually_exclusive_group()
            group.add_argument("--symbol")
            group.add_argument("--lines")
            group.add_argument("--full", action="store_true")
    diff = commands.add_parser("diff")
    diff.add_argument("--policy", type=Path)
    diff.add_argument("--staged", action="store_true")
    diff.add_argument("--file")
    diff.add_argument("--hunk", type=int)
    diff.add_argument("--json", action="store_true")
    diff.add_argument("--summary", action="store_true")
    commands.add_parser("doctor").add_argument("--policy", type=Path)
    config = commands.add_parser("config")
    config.add_argument("operation", choices=("show", "validate"))
    config.add_argument("--policy", type=Path, required=True)
    serve = commands.add_parser("serve", help="start the local MCP server (desktop extra required)")
    serve.add_argument("--policy", required=True, type=Path)
    desktop = commands.add_parser("desktop", help="install the local MCP server for a desktop app")
    desktop.add_argument("agent", choices=("codex", "claude", "all"))
    desktop.add_argument("--policy", required=True, type=Path)
    return root


def notice(message: str) -> None:
    print(f"[tf] {message}", file=sys.stderr)


def run(argv: Sequence[str], keep_raw: bool, mode: str = "safe", sid=None, no_dedupe=False, analyze=False) -> int:
    started = time.perf_counter()
    category, filter_id, reason = "unknown", None, "overflow"
    output = Output()
    capture = collect(argv, output)
    if sid is not None:
        try:
            session("show", sid)
        except (ValueError, sqlite3.Error, OSError):
            notice("session unavailable; run counted without a session.")
            sid = None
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
        reason = "archive"
        visible = stdout
        if not keep_raw or capture_id is not None:
            result = process(argv, stdout, stderr, capture.returncode, mode)
            visible = result.data
            category, reason = result.category, result.reason
            filter_id = category if not reason else None
            if sid and not no_dedupe and result.recognized:
                if capture_id:
                    try:
                        visible = dedupe(sid, argv, stdout, visible, result.category, capture_id)
                        if visible != result.data:
                            filter_id, reason = "session", ""
                    except (OSError, sqlite3.Error, ValueError):
                        notice("session unavailable, showing normal output.")
                else:
                    notice("deduplication requires --keep-raw for recoverable output.")
        shown_bytes = len(visible) + len(stderr)
        output.write(0, visible, final=True)
        output.write(1, stderr, final=True)
        if analyze and capture.returncode:
            from .diagnostics import analyze_failure
            analysis = analyze_failure(argv, stdout, stderr)
            if analysis:
                notice(json.dumps(analysis))
        if capture_id is not None:
            notice(f"raw capture available via tf recall {capture_id}")

    try:
        record_metrics(capture.byte_count, shown_bytes, bool(capture.returncode), sid=sid,
                       category=category, filter_id=filter_id, code=capture.returncode, reason=reason,
                       duration_ms=(time.perf_counter()-started)*1000)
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


def stats(options) -> int:
    from .analytics import report, html_report
    data = report(sid=options.session, week=options.week)
    if options.action == "report":
        print(html_report(data))
        return 0
    if options.json:
        print(json.dumps(data))
        return 0
    count, failed = data["runs"], data["failed"]
    before, after = data["before_bytes"], data["after_bytes"]
    tokens_before, tokens_after = data["estimated_tokens_before"], data["estimated_tokens_after"]
    print(f"Runs {count} ({failed} failed, newest {METRIC_ROWS:,} measured runs)")
    print(f"Output bytes {before:,} -> {after:,} ({before - after:,} saved)")
    print(f"Estimated tokens {tokens_before:,} -> {tokens_after:,} ({tokens_before - tokens_after:,} saved)")
    print(f"Reduction {data['reduction_percent']}%, fallback % {data['fallback_percent']}, "
          f"average elapsed ms {data['average_elapsed_ms']}")
    print("Filters", json.dumps(data["filters"]))
    print("Sessions", json.dumps(data["sessions"]))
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


def doctor(policy=None) -> int:
    from importlib.util import find_spec
    import tomllib
    from .desktop import config_path
    from .storage import CONTEXT_FILE, database, retention
    print("Python 3.12+ compatible", sys.version_info >= (3, 12))
    print("Desktop dependencies", {name: bool(find_spec(name)) for name in ("mcp", "tomlkit")})
    if policy:
        from .server import load_policy
        load_policy(policy)
        print("Policy valid")
    print(f"Python {platform.python_version()} on {platform.system()}")
    print(f"SQLite {sqlite3.sqlite_version}")
    print(f"tf executable {shutil.which('tf') or 'missing from PATH (python -m tokenforge also works)'}")
    status = 0
    try:
        print("Archive retention (days)", retention() // 86400)
        root = state_path()
        if private_path(root, directory=True):
            for filename in (METRICS_FILE, ARCHIVE_FILE, CONTEXT_FILE):
                with database(filename) as db:
                    if db and db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                        raise OSError("Corrupt local state")
                    print(filename, "ok" if db else "not created")
            print(f"Local state {root}")
        else:
            print(f"Local state {root} (created on first write)")
        with closing(sqlite3.connect(":memory:")) as connection:
            connection.execute("SELECT 1").fetchone()
    except (OSError, sqlite3.Error):
        notice("the local state path or SQLite is unavailable.")
        status = 1
    for agent in ("codex", "claude"):
        try:
            path = config_path(agent)
            if path.is_file():
                text = path.read_text(encoding="utf-8-sig")
                servers = (tomllib.loads(text).get("mcp_servers", {}) if agent == "codex"
                           else json.loads(text).get("mcpServers", {}))
                print(agent, "desktop entry", "present" if "tokenforge" in servers else "absent")
            else:
                print(agent, "desktop config absent")
        except (ValueError, OSError, AttributeError, TypeError, KeyError):
            notice(f"{agent} desktop configuration unreadable")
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
        exclude = ()
        if options.action in {"inspect", "symbols", "freshness", "diff"} and options.policy:
            from .server import load_policy
            policy = load_policy(options.policy)
            if Path(policy["workspace"]) != Path.cwd().resolve():
                raise ValueError("Run from the policy workspace")
            exclude = policy.get("exclude", ())
        match options.action:
            case "run":
                return run(command, options.keep_raw, options.mode, options.session, options.no_dedupe, options.analyze_failures)
            case "session":
                info = session(options.operation, options.id)
                print(info["id"] if options.operation == "start" else json.dumps(info))
                return 0
            case "filters":
                for item in REGISTRY:
                    print(item.name, item.description)
                return 0
            case "raw":
                return shell_status(run_raw(command))
            case "recall":
                return recall(options.id)
            case "stats" | "report":
                return stats(options)
            case "benchmark":
                from .benchmarks import benchmark
                result = benchmark(options.suite, options.verify_raw, options.tokenizer)
                print(json.dumps(result, indent=None if options.json else 2))
                return int(not result["exit_preserved"] or result["false_suppression_rate"] > 0
                           or any(not item["diagnostic_preserved"] or item["raw_recovered"] is False
                                  for item in result["cases"]))
            case "config":
                from .server import load_policy
                policy = load_policy(options.policy)
                policy["commands"] = list(policy["commands"])
                print(json.dumps(policy) if options.operation == "show" else "Policy valid")
                return 0
            case "inspect" | "symbols" | "freshness":
                from .source import inspect_file
                result = inspect_file(Path.cwd(), options.path, getattr(options, "symbol", None),
                                      getattr(options, "lines", None), getattr(options, "full", False),
                                      sid=options.session, check=options.action == "freshness", exclude=exclude)
                if "source" in result and not options.json:
                    sys.stdout.buffer.write(result.pop("source").encode())
                    if len(result) > 2:
                        notice(json.dumps(result))
                else:
                    print(json.dumps(result, indent=None if options.json else 2))
                return 0
            case "diff":
                from .diff import analyze
                result = analyze(Path.cwd(), options.staged, options.file, options.hunk, exclude)
                if options.json:
                    print(json.dumps(result))
                elif "patch" in result:
                    sys.stdout.buffer.write(result["patch"].encode())
                else:
                    print("Changed files", len(result["files"]))
                    for row in result["files"]:
                        print(row["file"], f"+{row['added']} -{row['removed']}",
                              *(k for k in ("test", "dependency", "generated_hint", "binary") if row[k]))
                        if not options.summary:
                            print(json.dumps(row.get("symbols", row.get("warning", {}))))
                return 0
            case "init":
                return init(options.agents)
            case "doctor":
                return doctor(options.policy)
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
    except sqlite3.Error:
        notice("Local SQLite state unreadable or busy. Check tf doctor and preserve the database before repair.")
        return 1
    except FileNotFoundError:
        notice("File unavailable. Check the workspace-relative path or policy location.")
        return 1
    except (ValueError, KeyError, TypeError, RecursionError) as error:
        notice(f"Invalid request or configuration: {error}")
        return 1
    except OSError:
        notice("Check local file permissions and tf doctor.")
        return 1
