"""Reproduce the output-size comparison with synthetic fixtures and no child tools."""

from pathlib import Path

from tokenforge.filters import compress
from tokenforge.storage import estimate_tokens

FIXTURES = Path(__file__).with_name("fixtures")
CASES = (
    ("git-status.txt", ["git", "status"], 0),
    ("pytest-quiet.txt", ["python", "-m", "pytest", "-q"], 0),
    ("cmake-build.txt", ["cmake", "--build", "build"], 0),
    ("cmake-failure.txt", ["cmake", "--build", "build"], 2),
)


def fixture(name: str) -> bytes:
    # Normalize checkouts with CRLF so the fixture comparison is reproducible.
    return (FIXTURES / name).read_bytes().replace(b"\r\n", b"\n")


def main() -> None:
    print(f"{'Fixture':20} {'Output bytes':>15} {'Estimated tokens':>19} {'Byte reduction':>15}")
    for filename, argv, returncode in CASES:
        raw = fixture(filename)
        shown = compress(argv, raw, b"", returncode)
        byte_pair = f"{len(raw)} -> {len(shown)}"
        token_pair = f"{estimate_tokens(len(raw))} -> {estimate_tokens(len(shown))}"
        reduction = 100 * (len(raw) - len(shown)) / len(raw)
        print(f"{filename:20} {byte_pair:>15} {token_pair:>19} {reduction:>14.1f}%")


if __name__ == "__main__":
    main()
