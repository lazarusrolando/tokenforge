# TokenForge

TokenForge is a local Python 3.12+ CLI that reduces the terminal output a coding agent has to read. It handles a small set of human-readable Git, pytest, and CMake formats. It uses the Python standard library at runtime and has no API keys, background service, or telemetry.

## Install on Windows

From this directory in PowerShell, with Python 3.12 or newer on PATH:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\tf.exe doctor
```

Use `tf` if the virtual environment is active or the launcher is on PATH. You can also use `python -m tokenforge` with the interpreter where it is installed. On Linux or macOS, use `python3 -m venv .venv`, `.venv/bin/python -m pip install -e .`, and `.venv/bin/tf doctor`. Installation from source may fetch the setuptools build backend. The installed CLI works offline.

## Run commands

```text
tf run -- git status
tf run -- python -m pytest -q
tf run -- cmake --build build
tf raw -- git diff
tf run --keep-raw -- git status
tf recall <capture-id>
tf stats
tf doctor
```

`run` starts the executable once and preserves its exit status. Each argument after `--` is forwarded as an argument, using the caller's quoting rules. `raw` inherits the terminal streams for live output, exact output, or interactive use. Shell built-ins, aliases, pipelines, and redirects are handled by your shell. On Windows, TokenForge requires a native `.exe` or `.com` executable. For a tool exposed as a batch shim, call its native interpreter and entry script explicitly, or run the original command through your shell.

| Supported form | What can be shortened |
| --- | --- |
| `git status`, `git status --long` | Exact English usage hints. Branch state and file records stay visible. |
| `pytest -q`, `python -m pytest -q` and their `--quiet` equivalents | Consecutive dot-only progress lines in an all-passing quiet report. The last progress line and test summary stay visible. |
| `cmake --build <dir>` | Consecutive C/C++ compile progress lines in the Makefile reporter. The last line of each group, other build messages, and final target stay visible. |

Nonzero exits and any child stderr disable filtering. Unknown commands, machine-readable options, Git patches, and unmatched formats pass through. Colored output, non-UTF-8 output, and logs with terminal control characters also pass through. Ninja and MSBuild output currently pass through. `run` keeps stdout and stderr separate and may buffer up to 2 MiB of combined output. Larger output switches to streaming pass-through and is ineligible for recall. The original timing and interleaving of the two streams can change under `run` and `recall`. Redirected streams preserve original bytes when passed through or recalled. The Windows console displays captured output as UTF-8 and replaces undecodable characters. Use `raw` for interactive programs or native console encoding.

## Local state and raw recovery

SQLite metrics keep aggregate inputs for the newest 1,000 completed `run` calls. The fields are byte counts and a failure flag. `stats` estimates tokens using one token per four output bytes, rounded up separately for each run. Results count the displayed compression summaries and exclude TokenForge's own stderr notices. `raw` and `recall` do not contribute data. The estimate can differ from the actual token counts seen by an agent.

Raw retention requires `--keep-raw` per run. This can store sensitive output from either stream. Keep the emitted ID to replay the two streams and original exit status without rerunning the command. If TokenForge cannot save a requested capture, it shows the full original output. Without opt-in, omitted lines cannot be recalled.

The separate raw archive retains at most 32 captures and 16 MiB of payload, with a seven-day expiry checked on archive access. Windows raw payloads use user-scope DPAPI encryption. On Linux and macOS the state directory and database files require owner-only access and raw payloads are plaintext inside that directory. The state directory defaults to `%LOCALAPPDATA%\TokenForge` on Windows, `~/Library/Application Support/TokenForge` on macOS, or `${XDG_STATE_HOME:-~/.local/state}/tokenforge` on Linux. Set `TOKENFORGE_HOME` to a dedicated absolute local directory if desired. The SQLite databases may reserve reusable pages after eviction. Expiry and eviction are not a guarantee of secure erasure from disk or backups.

## Install the shared agent skill

Run `tf init --codex`, `tf init --claude`, or `tf init --all` from the project where you want the skill. The installer uses your current directory and preserves existing files. On Linux and macOS it uses hard links to publish the file atomically. It installs the same packaged `SKILL.md` at either destination. Existing custom content reports a conflict. Start a new agent session from that project with `tf` available in its terminal. The skill describes when to use TokenForge. It adds no hooks or settings changes.

| Agent | Project skill path | Official instructions |
| --- | --- | --- |
| Codex | `.agents/skills/tokenforge/SKILL.md` | [Codex skill discovery](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills) |
| Claude Code | `.claude/skills/tokenforge/SKILL.md` | [Claude Code skill discovery](https://code.claude.com/docs/en/skills#where-skills-live) |

In an interactive Claude Code session, `/tokenforge` can invoke the skill. Codex exposes skills through its skill picker or `$tokenforge`. Automatic use depends on the agent and the task.

## Test and measure

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe tests\measure_fixtures.py
```

On Linux and macOS, use `.venv/bin/python` and `tests/measure_fixtures.py`. The fixture script uses synthetic terminal outputs and reports measured byte sizes and estimated token counts. The fixtures do not measure model billing, latency, or savings over a real coding session.

The MVP covers local terminal output. MCP integration, context optimization, and semantic retrieval are future work.
