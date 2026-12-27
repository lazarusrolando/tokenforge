# 0.3.0rc1 local verification

Baseline 4c4cf86, Windows 3.13.17 with desktop dependencies: 21 passed,
two POSIX skips. No tests failed. Git diff whitespace check passed.
Local wheel SHA-256
`561b72155d8a483c6d93fe560f03c6a93b524d8977c0d26641b465c793fc78ec`.
The wheel included all runtime modules, the shared skill, four text fixtures
and license. Tested with the checkout removed from PYTHONPATH on Windows.

| Environment | Passed | Skipped |
| --- | ---: | ---: |
| Windows 3.12.16 base wheel | 33 | 5 |
| Windows 3.12.16 wheel with desktop and tokenizer | 36 | 2 |
| Windows 3.13.17 base wheel | 33 | 5 |
| Windows 3.13.17 wheel with desktop | 36 | 2 |
| Ubuntu WSL 3.14.4 base from source | 34 | 4 |

The stdio protocol test exercises all ten tools using temporary workspace
and policy files. It includes a staged Git hunk, workspace denial and
credential redaction. No live desktop client session or macOS run was
verified. CI configuration is not evidence of a CI run.

## Windows 3.13.17 packaged benchmark

Run `tf benchmark --verify-raw --json`. The temporary Git repository,
host timing and allocator peaks can vary. Time is the median of 25 filter
calls, excluding process launch and storage. Estimates use ceil(bytes/4).

| Case | Input B | Output B | Est. in | Est. out | Median us | Peak traced B |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| git-status | 510 | 211 | 128 | 53 | 25.0 | 3921 |
| git-crlf | 526 | 222 | 132 | 56 | 25.2 | 3983 |
| git-patch | 526 | 526 | 132 | 132 | 21.2 | 4171 |
| git-binary | 512 | 512 | 128 | 128 | 6.0 | 1387 |
| git-local | 213 | 148 | 54 | 37 | 20.5 | 2833 |
| pytest-quiet | 260 | 145 | 65 | 37 | 25.7 | 3094 |
| pytest-crlf | 264 | 148 | 66 | 37 | 25.7 | 3098 |
| pytest-patch | 276 | 276 | 69 | 69 | 9.8 | 2164 |
| pytest-binary | 262 | 262 | 66 | 66 | 6.0 | 1293 |
| cmake-build | 883 | 186 | 221 | 47 | 39.3 | 5845 |
| cmake-crlf | 897 | 190 | 225 | 48 | 39.1 | 5873 |
| cmake-patch | 899 | 899 | 225 | 225 | 27.2 | 4724 |
| cmake-binary | 885 | 885 | 222 | 222 | 6.2 | 2133 |
| cmake-failure | 360 | 360 | 90 | 90 | 5.4 | 1292 |

All 14 marker checks and temporary raw replays passed. Zero of seven
protected outputs changed. A separate CLI child returned exit 7 and its
expected stderr. These tests do not establish a general false suppression
rate or actual billing savings. An offline smoke test with a synthetic
WordLevel whitespace tokenizer on Python 3.12 counted 12 then 13 tokens
for pytest-quiet, despite fewer output bytes.

## Created

- `CHANGELOG.md`
- `DESIGN.md`
- `VERIFICATION.md`
- `src/tokenforge/analytics.py`
- `src/tokenforge/benchmarks.py`
- `src/tokenforge/diagnostics.py`
- `src/tokenforge/diff.py`
- `src/tokenforge/engine.py`
- `src/tokenforge/fixtures/cmake-build.txt`
- `src/tokenforge/fixtures/cmake-failure.txt`
- `src/tokenforge/fixtures/git-status.txt`
- `src/tokenforge/fixtures/pytest-quiet.txt`
- `src/tokenforge/freshness.py`
- `src/tokenforge/session.py`
- `src/tokenforge/source.py`
- `tests/fixtures/failures/collection.txt`
- `tests/fixtures/failures/color.txt`
- `tests/fixtures/failures/interrupt.txt`
- `tests/fixtures/failures/multiple.txt`
- `tests/fixtures/failures/param.txt`
- `tests/fixtures/failures/setup.txt`
- `tests/fixtures/failures/single.txt`
- `tests/fixtures/failures/teardown.txt`
- `tests/fixtures/failures/unexpected.txt`
- `tests/fixtures/failures/unicode.txt`
- `tests/test_benchmarks.py`
- `tests/test_privacy.py`
- `tests/test_sessions.py`
- `tests/test_source.py`

## Modified

- `.github/workflows/tests.yml`
- `README.md`
- `pyproject.toml`
- `src/tokenforge/SKILL.md`
- `src/tokenforge/cli.py`
- `src/tokenforge/filters.py`
- `src/tokenforge/privacy.py`
- `src/tokenforge/process.py`
- `src/tokenforge/server.py`
- `src/tokenforge/storage.py`
- `tests/test_cli.py`
- `tests/test_desktop.py`
- `tests/test_filters.py`
- `tests/test_storage.py`
