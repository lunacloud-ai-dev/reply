"""Decide whether CodeQL runs and for which languages; prints GitHub Actions outputs.

"codeql" in .github/repo-standard.json: "auto" (public repos only, the default), "on" (also when
private; needs GitHub Code Security) or "off". Scanned are the workflows ("actions") and Python; a
project adds others with "codeql_languages", for example ["javascript-typescript"]. A language with
no files is left out, because CodeQL fails with "no source code seen" on it. Managed by lunacloud-repo-template.
Run: python3 -I .github/scripts/codeql_plan.py ROOT PRIVATE   (PRIVATE is true or false)
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

CONFIG = Path(".github") / "repo-standard.json"
MODES = ("auto", "on", "off")
# CodeQL language -> (build mode, file endings)
LANGUAGES = {
    "c-cpp": ("none", (".c", ".cc", ".cpp", ".cxx")),
    "csharp": ("none", (".cs",)),
    "go": ("autobuild", (".go",)),
    "java-kotlin": ("none", (".java", ".kt")),
    "javascript-typescript": ("none", (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx")),
    "python": ("none", (".py",)),
    "ruby": ("none", (".rb",)),
    "rust": ("none", (".rs",)),
}
DEFAULT_LANGUAGES = ("python",)  # besides "actions"; the template's own scripts are Python


def should_run(mode: str, private: bool, event: str = "") -> bool:
    if mode not in MODES:
        raise SystemExit(f'{CONFIG}: "codeql" must be one of {", ".join(MODES)}')
    if event == "pull_request" and mode == "off":
        mode = "auto"
    return mode == "on" or (mode == "auto" and not private)


def languages(files: list[str], extra: Sequence[str] = ()) -> list[dict[str, str]]:
    unknown = sorted(set(extra) - set(LANGUAGES) - {"actions"})
    if unknown:
        raise SystemExit(f'{CONFIG}: unknown "codeql_languages": {", ".join(unknown)}')
    found = [{"language": "actions", "build": "none"}]  # every repo has workflows
    for language, (build, endings) in LANGUAGES.items():
        if language not in (*DEFAULT_LANGUAGES, *extra):
            continue
        if any(name.endswith(endings) for name in files):
            # Kotlin is only seen in a real build.
            kotlin = language == "java-kotlin" and any(name.endswith(".kt") for name in files)
            found.append({"language": language, "build": "autobuild" if kotlin else build})
    return found


def not_scanned(files: list[str], extra: Sequence[str] = ()) -> list[str]:
    """Languages with code in the repo that no scan covers. docs/ holds the site kit's script."""
    code = [name for name in files if not name.startswith("docs/")]
    return [
        language
        for language, (_, endings) in LANGUAGES.items()
        if language not in (*DEFAULT_LANGUAGES, *extra)
        and any(name.endswith(endings) for name in code)
    ]


def main(argv: list[str]) -> int:
    if len(argv) not in (3, 5) or argv[2] not in ("true", "false") or (len(argv) == 5 and argv[3] != "--event"):
        raise SystemExit("usage: codeql_plan.py ROOT true|false [--event EVENT]")
    root = Path(argv[1])
    event = argv[4] if len(argv) == 5 else ""
    config = json.loads((root / CONFIG).read_text(encoding="utf-8"))
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1"}
    out = subprocess.run(
        ["git", "-c", "core.fsmonitor=false", "-C", str(root), "ls-files", "-z"],
        capture_output=True,
        text=True,
        check=True,
        env=env,
    ).stdout
    run = should_run(config.get("codeql", "auto"), argv[2] == "true", event=event)
    print(f"run={'true' if run else 'false'}")
    files, extra = out.split(chr(0)), config.get("codeql_languages", [])
    print(f"matrix={json.dumps({'include': languages(files, extra)})}")
    skipped = not_scanned(files, extra)
    if run and skipped:  # on stderr, because stdout becomes the step's outputs
        names = ", ".join(skipped)
        print(f'::warning::CodeQL skips {names}; add to "codeql_languages"', file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
