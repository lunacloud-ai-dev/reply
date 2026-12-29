"""Secret scan over every tracked file (stdlib only, no network).

Runs in every repo, because GitHub's own secret scanning is a paid product on private repos.
It looks for well-known credential formats only, so it is a safety net, not a full replacement:
it skips large files. Findings never print the value.
With --history it also reads every file version reachable from HEAD, so a secret that was committed and
then deleted is found too. That needs a full clone (`fetch-depth: 0`).
Exceptions: "secret_exceptions" in .github/repo-standard.json, {"path/prefix": "reason"}.
Managed by lunacloud-repo-template. Run: python3 -I .github/scripts/secret_scan.py [root] [--history]
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

CONFIG = Path(".github") / "repo-standard.json"
MAX_BYTES = 2_000_000
PATTERNS = {
    "private key": r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----",
    "GitHub token": r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})",
    "AWS access key": r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b",
    "Anthropic key": r"\bsk-ant-[A-Za-z0-9_-]{32,}",
    "OpenAI key": r"\bsk-(?:proj|svcacct|admin)-[A-Za-z0-9_-]{32,}",
    "Google API key": r"\bAIza[A-Za-z0-9_-]{35}",
    "GCP service account": r'"type"\s*:\s*"service_account"',
    "database URI": r"\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis)://[^:\s]+:[^@\s]+@",
    "JWT token": r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b",
    "Slack token": r"\bxox[abeoprs]-[A-Za-z0-9-]{20,}",
    "Stripe live key": r"\b[rs]k_live_[A-Za-z0-9]{20,}",
    "npm token": r"\bnpm_[A-Za-z0-9]{36}\b",
    "PyPI token": r"\bpypi-AgEI[A-Za-z0-9_-]{50,}",
}
COMPILED = {name: re.compile(pattern) for name, pattern in PATTERNS.items()}


def scan_text(text: str) -> list[tuple[int, str]]:
    present = {name: pattern for name, pattern in COMPILED.items() if pattern.search(text)}
    if not present:  # nearly always, and much faster than going line by line
        return []
    return [
        (number, name)
        for number, line in enumerate(text.splitlines(), start=1)
        for name, pattern in present.items()
        if pattern.search(line)
    ]


def is_exempt(name: str, skip: tuple[str, ...]) -> bool:
    for prefix in skip:
        if prefix.endswith("/"):
            if name.startswith(prefix):
                return True
        elif name == prefix or name.startswith(prefix + "/"):
            return True
    return False


def exceptions(root: Path) -> tuple[str, ...]:
    path = root / CONFIG
    if not path.is_file():
        return ()
    listed: dict[str, str] = json.loads(path.read_text(encoding="utf-8")).get(
        "secret_exceptions", {}
    )
    if not all(listed.values()) or "" in listed:
        raise SystemExit(f"{CONFIG}: every secret exception needs a path and a reason")
    return tuple(listed)


def git(root: Path, *args: str, stdin: str = "") -> bytes:
    return subprocess.run(
        ["git", "-c", "core.fsmonitor=false", "-C", str(root), *args],
        capture_output=True,
        input=stdin.encode(),
        check=True,
        env={**os.environ, "GIT_CONFIG_NOSYSTEM": "1"},
    ).stdout


def _escape_msg(value: str) -> str:
    return value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _escape_prop(value: str) -> str:
    return _escape_msg(value).replace(":", "%3A").replace(",", "%2C")


def scan_history(root: Path, skip: tuple[str, ...]) -> int:
    """Findings in every file version reachable from HEAD, streamed one blob at a time."""
    if git(root, "rev-parse", "--is-shallow-repository").strip() != b"false":
        print("::error::the history scan needs a full clone (fetch-depth: 0)")
        return 1
    names: dict[str, set[str]] = {}
    log = git(root, "log", "-m", "--root", "--no-renames", "--format=", "--raw", "--no-abbrev", "-z", "HEAD")
    fields = iter(log.decode("utf-8", "surrogateescape").split("\0"))
    for field in fields:
        header = field.strip().split()
        if len(header) != 5 or not header[0].startswith(":"):
            continue
        name = next(fields)
        if header[1] in ("100644", "100755") and not is_exempt(name, skip):
            names.setdefault(header[3], set()).add(name)
    sizes = git(root, "cat-file", "--batch-check=%(objectname) %(objectsize)", stdin="\n".join(names))
    readable = []
    for blob, size in (line.split() for line in sizes.decode().splitlines()):
        if int(size) <= MAX_BYTES:
            readable.append(blob)
        else:
            where = _escape_msg(ascii(min(names[blob]))[1:-1])
            print(f"::warning::{where} (blob {blob[:12]}) skipped by the history scan (exceeds {MAX_BYTES} bytes)")
    count = 0
    if readable:
        proc = subprocess.Popen(
            ["git", "-c", "core.fsmonitor=false", "-C", str(root), "cat-file", "--batch"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env={**os.environ, "GIT_CONFIG_NOSYSTEM": "1"},
        )
        assert proc.stdin is not None and proc.stdout is not None
        try:
            for blob in readable:
                proc.stdin.write(f"{blob}\n".encode())
                proc.stdin.flush()
                header = proc.stdout.readline().split()
                if len(header) != 3:
                    raise RuntimeError(f"git gave no content for blob {blob}, so the history scan is not complete")
                size = int(header[2])
                text = proc.stdout.read(size).decode("utf-8", "ignore")
                proc.stdout.read(1)  # the line break after each blob
                for line, kind in scan_text(text):
                    where = _escape_msg(ascii(min(names[blob]))[1:-1])
                    print(
                        f"::error::possible {kind} in git history: {where} line {line}, blob {blob[:12]}; revoke it"
                    )
                    count += 1
        finally:
            proc.stdin.close()
            proc.stdout.close()
            if proc.wait() != 0:
                raise subprocess.CalledProcessError(proc.returncode, proc.args)
    print(f"history scan: {len(names)} file version(s), {count} finding(s)")
    return count


def main(argv: list[str]) -> int:
    args = [arg for arg in argv[1:] if arg != "--history"]
    root = Path(args[0]) if args else Path(".")
    skip = exceptions(root)
    out = git(root, "ls-files", "-z").decode("utf-8", "surrogateescape")
    count = 0
    for name in filter(None, out.split("\0")):
        path = root / name
        if is_exempt(name, skip) or path.is_symlink() or not path.is_file():
            continue
        safe_name = _escape_prop(name)
        if path.stat().st_size > MAX_BYTES:
            print(f"::warning file={safe_name}::skipped by secret scan (exceeds {MAX_BYTES} bytes)")
            continue
        for line, kind in scan_text(path.read_text(encoding="utf-8", errors="ignore")):
            print(f"::error file={safe_name},line={line}::possible {kind}; revoke it, then remove it")
            count += 1
    if "--history" in argv:
        count += scan_history(root, skip)
    print(f"secret scan: {count} finding(s)")
    return 1 if count else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
