# TokenForge

TokenForge is a Python 3.12+ local context manager for coding agents. Compress recognized terminal output, inspect selected Python source, compare Git changes and check when previously supplied files change. The base installation uses only the standard library. TokenForge itself makes no network requests and sends no telemetry. Commands you choose to run have your normal permissions and can use the network.

The CLI and optional stdio MCP server share the process runner, compression engine, workspace checks and private SQLite storage. See [engineering notes](DESIGN.md) and [release notes](CHANGELOG.md).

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

## Policies and sessions

~~~powershell
tf filters list
tf run --mode safe -- git status
tf run --mode balanced -- python -m pytest -q
tf run --mode compact -- cmake --build build
tf run --analyze-failures -- python -m pytest -q
$sid = tf session start
tf session show $sid
tf run --session $sid -- git status
tf stats --session $sid --json
~~~

Safe is the default described above. Balanced removes recognized blank separators and shortens progress notices. Compact explicitly marks Git hint removal and can replace even final build or passing test progress with an omission notice when a summary remains. Analysis adds a JSON excerpt to stderr on recognized pytest failures. It leaves the original streams intact. Exception counts are mentions and can include repeated frames. Unknown reports stay visible.

Sessions use the resolved working directory as the workspace. Start in the repository root and stay there. In bash or zsh use `sid=$(tf session start)`. Every command executes. Only use these next two commands if you consent to retaining the original output locally.

~~~powershell
tf run --session $sid --keep-raw -- git status
tf run --session $sid --keep-raw -- git status
~~~

A duplicate notice names the previous capture. A Git delta uses + and - for records added or removed within unchanged sections. Use `tf recall ID` for either retained version, including the current ID on stderr. Missing, expired, ambiguous or inefficient comparisons fall back to normal filtering. Without retention, sessions still group metrics. Add `--no-dedupe` to bypass comparison and baseline updates. Sessions expire on access after 24 hours. Ending one clears its observations and baselines. Metrics and raw captures follow independent limits.

## Source and Git

~~~powershell
tf symbols src/tokenforge/engine.py
tf inspect src/tokenforge/engine.py --symbol match --session $sid
tf freshness src/tokenforge/engine.py --session $sid
tf inspect src/tokenforge/engine.py --lines 1:10
tf inspect src/tokenforge/engine.py --full
tf diff
tf diff --staged --json
tf diff --summary
tf diff --file src/tokenforge/engine.py --hunk 1
tf session end $sid
~~~

Inspect defaults to a Python outline. Use qualified names such as Class.method. Ranges are inclusive. Selected UTF-8 bytes go to stdout, with metadata on stderr, or use --json. No source is executed. Freshness compares the latest explicit session inspection with the current whole-file fingerprint and leaves the baseline intact. Reinspect to update. A missing file can mean deletion or movement. Checking its new name may identify a possible rename by file identity. Import and reference matches are syntactic. Syntax errors still permit text ranges.

Git compares tracked worktree changes against the index or staged changes against HEAD. Hunk numbering starts at one. Binary changes, mode changes and empty files may have no text hunks. Rename detection is off. Conflicts, submodules and untracked files are outside the comparison. File flags and Python changes are textual indicators. Git settings such as end-of-line conversion can affect comparisons. Use trusted Git repositories only.

Use workspace-relative paths. Links, traversal, special files and common sensitive paths are refused. Pass --policy PATH to inspection and diff commands for additional exclusions. Source and individual Git subprocess outputs are limited to 256 KiB. Source responses and individual hunks are limited to 64 KiB. Diff analysis handles up to 64 paths and about 30 seconds per request. Use --file or a smaller range when limits apply.

## Local state and raw recovery

SQLite metrics keep aggregate inputs for the newest 1,000 completed `run` calls. Rows contain byte counts, exit status, elapsed time, category, filter or fallback reason, timestamp, hashed working directory and optional session ID. No command arguments or output text enter metrics. `stats` estimates tokens using one token per four output bytes, rounded up separately for each run. Results count the displayed compression summaries and exclude TokenForge's own stderr notices. `raw` and `recall` do not contribute data. The estimate can differ from the actual token counts seen by an agent.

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

## Codex Desktop, Claude Desktop and other MCP clients

Install the optional MCP dependencies with `python -m pip install ".[desktop]"` from this project. The base CLI continues to work with the standard library. The desktop extra uses the MCP Python SDK and tomlkit.

Create a local JSON policy with an absolute workspace and named command argument lists. On Windows, for example, adjust the paths in this policy to your machine.

```json
{
  "workspace": "C:/projects/my-project",
  "commands": {
    "status": ["C:/Program Files/Git/cmd/git.exe", "status"]
  },
  "timeout_seconds": 30,
  "allow_raw": false,
  "allow_inspect": false,
  "redact": true,
  "exclude": ["private/*", "*credentials*"]
}
```

Run `tf desktop all --policy C:/path/to/policy.json` to install the server configuration, or replace `all` with `codex` or `claude`. The installer merges the entry into Codex's `config.toml` or Claude Desktop's `claude_desktop_config.json`, retains other settings, and refuses to replace a different existing TokenForge entry. Restart the desktop app to load the tools. The registered interpreter and policy paths must remain available.

`tf serve --policy C:/path/to/policy.json` starts the stdio MCP server. It exposes `tokenforge_run`, `tokenforge_recall`, and `tokenforge_stats`. Ask the desktop agent to use `tokenforge_run` with task `status`. Command presets fix the executable, arguments, and working directory in the local policy. Only configure commands and workspaces you trust. Processes run with your account permissions, and command presets can run project scripts or child processes. This policy is an execution allowlist, with the operating system's permissions providing the security boundary.

Raw retention requires both `allow_raw` in the policy and `keep_raw` in the tool call. Enabling raw access permits recall of scoped captures from this workspace, including CLI captures. Legacy unscoped captures are CLI-only. Output over 2 MiB or a timeout stops the direct child and returns an explicit incomplete-output error. Child processes started by the command can outlive it. Use the terminal CLI for long-running or large-output tasks. MCP output represents binary data as base64 and reports command exit codes separately from transport errors.

Token estimates cover command output and exclude protocol envelopes, tool definitions, and agent prompts. An agent must choose the TokenForge tools to receive compressed results. No background interception or access to private model context is involved.

## MCP permissions and tools

Keep policy JSON outside the repository in an owner-controlled directory. Use chmod 600 on Unix or a user-private ACL on Windows. Run `tf config validate --policy PATH`, `tf config show --policy PATH` (preset names only, no argv) and `tf doctor --policy PATH`. Installation is explicit. Other clients can start the same interpreter with arguments `-m tokenforge serve --policy PATH`.

| Tool | Inputs and access |
| --- | --- |
| tokenforge_run | task, optional keep_raw, mode, session_id, no_dedupe, analyze_failures. Exact preset only. |
| tokenforge_recall | capture_id. Requires allow_raw. |
| tokenforge_stats | Workspace aggregate. |
| tokenforge_session_stats | session_id from the same workspace. |
| tokenforge_inspect_file | path, optional lines such as 1:20 and session_id. |
| tokenforge_get_symbol | path, symbol, optional session_id. |
| tokenforge_file_outline | path, optional session_id. |
| tokenforge_check_freshness | path and session_id. |
| tokenforge_diff_summary | Optional path and staged boolean. |
| tokenforge_get_diff_hunk | path, positive hunk number, optional staged boolean. |

Source and freshness tools require `"allow_inspect": true`. Git tools require a separate owner-approved `"git_executable": "C:/Program Files/Git/cmd/git.exe"`. That grants access to tracked diffs including non-Python files and deleted content. Use an absolute Git path such as /usr/bin/git on Unix. Exclusions match case-insensitive relative paths and components. They constrain source and diff tools only. They cannot control output from approved command presets. MCP returns JSON text and structured content, with failures flagged. Treat all repository and command data as untrusted.

Redaction is off unless enabled in policy. With redact enabled, common credentials, authorization headers, database URLs and private key patterns are masked in MCP responses and non-UTF-8 binary streams are withheld. This can change exact content. It cannot catch every secret, particularly partial, encoded or split data. It does not sanitize CLI output or originals retained with consent. Keep raw access disabled for sensitive workspaces. Set TOKENFORGE_RETENTION_DAYS to an integer 1 through 7 to shorten retention. Never share a state directory with untrusted users.

On timeout or overflow TokenForge attempts to terminate the isolated POSIX group or Windows Job Object, then the direct process. Job assignment may fail and descendants can escape or start before assignment. This is not a sandbox. Windows relies on account ACLs for configuration and metadata. Path checks cannot protect against concurrent hostile filesystem changes, inherited environment overrides or a malicious executable. Use OS isolation for untrusted projects.

## Analytics and benchmarks

~~~powershell
tf stats --week --json
tf report --html | Set-Content -Encoding utf8 report.html
tf benchmark
tf benchmark --suite git --json
tf benchmark --suite pytest
tf benchmark --suite cmake --verify-raw
~~~

Use `tf report --html > report.html` on Unix. Reports cover the newest 1,000 measured calls across local workspaces unless filtered by session. Week means the last seven days. Elapsed time includes child execution. Fallback rate counts recorded non-compressions, including no gain. Estimates exclude wrapper notices, optional analysis, MCP envelopes and redaction. They measure neither provider usage nor billing.

Benchmarks use bundled synthetic LF and CRLF examples, binary and patch negatives, a failing build, and when available Git status from a newly created temporary repository. No user checkout is sampled. Median filter latency uses 25 calls. Peak traced Python allocations use a separate call. False suppression counts changed protected outputs. A real child checks exit 7 and stderr. --verify-raw explicitly enables temporary fixture-only round trips. For optional measured counts install `python -m pip install ".[tokenizer]"` and pass `--tokenizer PATH` to benchmark with a trusted local tokenizer.json. No model download occurs. Counts exclude special tokens and depend on that vocabulary.

## Development and troubleshooting

Install an editable checkout with `python -m pip install -e ".[desktop]"` for protocol tests. Run `python -m unittest discover -s tests -v` from the checkout. CI covers Python 3.12/3.13 on Windows, Linux and macOS, first base then desktop.

If a command passes through, check flags, locale, color, stderr and exit status. For missing captures check the working directory, state directory, age and size limits. Use tf doctor to inspect paths and SQLite health. Preserve corrupt databases before recovery and try a new private TOKENFORGE_HOME to isolate a state issue. A missing optional desktop module requires the desktop extra. Restart clients after changing a policy. Resolve conflicting desktop entries manually after reviewing the existing configuration.
