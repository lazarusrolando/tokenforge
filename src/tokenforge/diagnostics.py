"""Additive analysis of pytest reports. Never replaces either original stream."""
import re
from collections import Counter
from pathlib import Path

ANSI = re.compile(r"\x1b\[[0-9;]*m")
LOCATION = re.compile(r"^(.+?\.py):([0-9]{1,8})(?::| in |$)")
EXCEPTION = re.compile(r"^(?:E\s+)?(?:[\w.]+\.)?(\w*(?:Error|Exception|Interrupt|Exit|Failure))\b")


def analyze_failure(argv, stdout: bytes, stderr: bytes) -> dict | None:
    name = Path(argv[0]).name.lower().removesuffix(".exe")
    if name != "pytest" and not (name.startswith("python") and list(argv[1:3]) == ["-m", "pytest"]):
        return None
    try:
        rows = ANSI.sub("", (stdout + b"\n" + stderr).decode()).splitlines()
    except UnicodeDecodeError:
        return None
    tests, sections, paths, evidence, summary = [], [], [], [], None
    groups = []
    current = None
    counts = Counter()
    for line in rows:
        if line.startswith(("FAILED ", "ERROR ")):
            tests.append(line.split(" - ", 1)[0])
        if re.match(r"^_{3,} .+ _{3,}$", line):
            sections.append(line.strip("_ "))
            current = {"section": sections[-1], "exceptions": [], "locations": [], "evidence": []}
            groups.append(current)
        location = LOCATION.match(line)
        if location:
            paths.append({"path": location[1], "line": int(location[2])})
            if current is not None:
                current["locations"].append(paths[-1])
        error = EXCEPTION.match(line)
        if error:
            counts[error[1]] += 1
            if current is not None:
                current["exceptions"].append(error[1])
        if line.startswith(("E ", "> ", "+ ", "- ")):
            evidence.append(line[:512])
            if current is not None and len(current["evidence"]) < 10:
                current["evidence"].append(evidence[-1])
        if re.search(r"\d+ (?:failed|errors?|passed).* in [\d.]+s", line):
            summary = line
    if not (tests or sections or paths or counts or summary):
        return None
    return {"groups": groups[:50], "tests": tests[:100], "tracebacks": sections[:100], "locations": paths[:100],
            "exception_mentions": dict(counts.most_common(50)), "assertion_excerpt": evidence[:20],
            "summary": summary, "excerpt_only": True}
