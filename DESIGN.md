# TokenForge 0.3 engineering notes

Baseline 4c4cf86, Windows Python 3.13.17 with desktop dependencies
ran 23 tests in 66.934 s, 21 passed and two POSIX checks skipped.
The v0.2 CLI splits at -- and collects independent pipes up to 2 MiB.
Keep this boundary and the raw execution path. Risks identified include
global MCP archive and metrics access, permissive mixed CMake input,
and subprocess descendants surviving cancellation.

## Adding filters
Register exact executable and argument matchers in engine.py with a
format validator, transform and omission label. Shared gates reject
stderr, failures, controls and non UTF-8. Add positive and adversarial
byte fixtures and require savings before substituting output.

## Session storage
context.sqlite3 stores up to 64 sessions for 24 hours and 512 baseline
references, never command text. Identity hashes resolved working directory,
argv and selected Git, Python, locale and PATH variables. Only recognized
successful output with a live authorized archive baseline can be replaced.
Raw SQLite gains a scope column under BEGIN IMMEDIATE. NULL legacy rows
are available only through local CLI recall, never to MCP.

## Static context
Python uses ast, qualified definition names and inclusive byte-line slices.
Freshness stores the latest selection metadata and SHA-256 line hashes
(up to 1024 lines) and symbol hashes per file, capped at 96 observations.
Checks do not advance observations. Git disables external diff, textconv,
optional locks, rename detection, submodules and fsmonitor. Git configuration
and clean filters still require a trusted checkout. Diffs are textual.

## Persistence and migration
Private storage uses SQLite with trusted_schema disabled and secure_delete enabled.
Metrics keep the v0.2 id, byte fields and failed flag. New nullable scope, sid,
category, filter_id, created, duration_ms, code and reason columns are added
transactionally on write. Counts derive from byte lengths. Legacy rows have
unknown attribution and appear only in unfiltered CLI totals. Unknown metadata
is excluded from averages. Raw rows also gain an absolute expires deadline.
The earliest configured cutoff wins. Budgets are shared across workspaces.
File paths, selection names, timestamps, hashes and session identifiers are
sensitive metadata. Even hashes can reveal low-entropy values by guessing.

## Release procedure
Use a clean Python 3.12+ environment. Run base and desktop tests, verify
benchmark --verify-raw, git diff --check, and python -m pip wheel --no-deps .
Install the wheel in a fresh environment outside src. Verify tf doctor,
filters list, benchmark and isolated CLI sessions. Test migrations with
disposable copies, verify stdio and review package contents for secrets.
Keep external policy and user state out of source and wheels. Update
CHANGELOG.md and pyproject.toml together. Tag or publish only after review.

## Deferred integrations
A future language adapter can return named definitions, byte ranges and
parse warnings from an optional local Tree-sitter grammar. Require parity
on malformed files, encoding, exact ranges and path guards before adding it.
Python ast already covers the current scope.

No gateway is active. A future explicit server registry should isolate
credentials per upstream, negotiate capabilities and require per-tool
opt-in. Forward authorized calls exactly once. Preserve errors, cancellation,
structured results, unknown fields and binary blocks. Only transform approved
text blocks, retain originals by separate consent scoped to workspace, server
and tool, and record only approved metadata. Defer until protocol compatibility
and recovery tests justify intermediary access.
