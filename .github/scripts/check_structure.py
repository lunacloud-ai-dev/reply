"""Structure guard: every lunacloud repo has the same skeleton (stdlib only, no network).

Fails (exit 1) when:
  - a required file is missing;
  - a tracked top-level folder is neither standard nor listed, with a reason, under
    "extra_top_level" in .github/repo-standard.json;
  - docs/ (the website) holds working documents, which belong in private_docs/;
  - a generated repo still holds template placeholders or was never initialised;
  - a repo with code still has the template's empty scripts/check.sh. Without code, such as a repo of
    prompts only, that is a warning: there is nothing to test, so it must not block a merge.
The very first CI run of a new repo is the exception: "never initialised" is then only a warning,
because nobody has had a chance to run the setup script yet.
Warns, without failing, about unfinished README sections and about private_docs/ in a public repo.
Managed by lunacloud-repo-template. Run: python3 -I .github/scripts/check_structure.py [root]
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

TEMPLATE_REPO = "lunacloud-repo-template"
CONFIG = ".github/repo-standard.json"
REQUIRED = (
    "README.md",
    "LICENSE",
    "CHANGELOG.md",
    "CLAUDE.md",
    ".gitignore",
    ".gitattributes",
    ".github/CODEOWNERS",
    ".github/dependabot.yml",
    CONFIG,
    ".github/rulesets/main.json",
    ".github/workflows/ci.yml",
    ".github/workflows/release.yml",
    "scripts/check.sh",
)
STANDARD_FOLDERS = {
    ".agents", ".claude", ".devcontainer", ".github",
    "assets", "docs", "examples", "platforms", "private_docs", "prompts", "scripts",
    "skills", "src", "templates", "tests", "tools",
}  # fmt: skip
PLACEHOLDERS = {
    "README.md": "{{PROJECT_",
    "CLAUDE.md": "{{PROJECT_",
    "docs/index.html": "{{PROJECT_",
    "docs/logo.svg": "{{PROJECT_",
}
NOT_INITIALISED = "not initialised: run python3 .github/scripts/init_repo.py --help"
CHECKS, CHECKS_MARKER = "scripts/check.sh", "TEMPLATE-MARKER"
CODE_ENDINGS = (
    ".bat", ".c", ".cc", ".cjs", ".cpp", ".cs", ".cxx", ".dart", ".go", ".ipynb", ".java", ".js",
    ".jsx", ".kt", ".kts", ".lua", ".mjs", ".php", ".pl", ".ps1", ".py", ".r", ".rb", ".rs",
    ".scala", ".sh", ".sql", ".swift", ".ts", ".tsx", ".vue",
)  # fmt: skip
NOT_PROJECT_CODE = (".claude/", ".github/", "docs/", CHECKS, "scripts/build-release.sh")
DOCS_MARKDOWN = {"docs/whats-new.md"}  # read by the website build


def tracked_files(root: Path) -> list[str]:
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1"}
    out = subprocess.run(
        ["git", "-c", "core.fsmonitor=false", "-C", str(root), "ls-files", "-z"],
        capture_output=True,
        text=True,
        check=True,
        env=env,
    ).stdout
    return [name for name in out.split("\0") if name]


def has_code(files: list[str]) -> bool:
    """True when the project has code of its own, besides what the template brings."""
    return any(
        name.lower().endswith(CODE_ENDINGS) and not name.startswith(NOT_PROJECT_CODE)
        for name in files
    )


def checks_missing(root: Path) -> bool:
    path = root / CHECKS
    return path.is_file() and CHECKS_MARKER in path.read_text(encoding="utf-8")


def check(root: Path, files: list[str], repository: str) -> list[str]:
    problems = [f"missing required file: {f}" for f in REQUIRED if not (root / f).is_file()]
    if not (root / CONFIG).is_file():
        return problems
    config = json.loads((root / CONFIG).read_text(encoding="utf-8"))
    extra: dict[str, str] = config.get("extra_top_level", {})
    folders = {name.split("/", 1)[0] for name in files if "/" in name}
    for name in sorted(folders - STANDARD_FOLDERS):
        if not extra.get(name):
            problems.append(f"non-standard top-level folder without a reason in {CONFIG}: {name}/")
    for name in files:
        is_note = name.startswith("docs/adr/") or name.endswith(".md")
        if name.startswith("docs/") and is_note and name not in DOCS_MARKDOWN:
            problems.append(f"docs/ is the website; move to private_docs/ or README.md: {name}")
    if config.get("is_template"):
        # Only the template itself may stay uninitialised.
        if repository and repository.split("/")[-1] != TEMPLATE_REPO:
            problems.append(NOT_INITIALISED)
        return problems
    for name, marker in PLACEHOLDERS.items():
        path = root / name
        if path.is_file() and marker in path.read_text(encoding="utf-8"):
            problems.append(f"{name}: template placeholder left ({marker})")
    if checks_missing(root) and has_code(files):
        problems.append(f"{CHECKS}: the repo has code, so add its tests and remove {CHECKS_MARKER}")
    return problems


def is_template(root: Path) -> bool:
    path = root / CONFIG
    return path.is_file() and bool(json.loads(path.read_text(encoding="utf-8")).get("is_template"))


def warnings(root: Path, files: list[str], is_private: str) -> list[str]:
    found: list[str] = []
    readme = root / "README.md"
    if readme.is_file() and "FILL-IN" in readme.read_text(encoding="utf-8"):
        found.append("README.md still has FILL-IN sections")
    # The template's own check.sh keeps the marker on purpose.
    if checks_missing(root) and not has_code(files) and not is_template(root):
        found.append(f"{CHECKS} runs no checks; add them when the first code lands")
    notes = [f for f in files if f.startswith("private_docs/") and not f.endswith(".gitkeep")]
    if is_private == "false" and set(notes) - {"private_docs/README.md"}:
        found.append("this repo is public, so anyone can read private_docs/")
    return found


def is_first_run(env: Mapping[str, str]) -> bool:
    """True for the push that creates a repo from the template. Re-runs keep the same number."""
    return env.get("GITHUB_EVENT_NAME") == "push" and env.get("GITHUB_RUN_NUMBER") == "1"


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(".")
    files = tracked_files(root)
    problems = check(root, files, os.environ.get("GITHUB_REPOSITORY", ""))
    if NOT_INITIALISED in problems and is_first_run(os.environ):
        problems.remove(NOT_INITIALISED)
        print(f"::warning title=Set up this repo::{NOT_INITIALISED}. Later runs fail until then.")
    for warning in warnings(root, files, os.environ.get("REPO_IS_PRIVATE", "")):
        print(f"::warning::{warning}")
    for problem in problems:
        print(problem)
    print(f"structure check: {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
