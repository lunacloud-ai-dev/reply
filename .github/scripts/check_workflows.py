"""Stdlib workflow guard for .github/workflows (no YAML library, no network).

Fails (exit 1) when a workflow:
  - pins an external action to anything but a full 40-hex commit SHA;
  - uses pull_request_target (runs untrusted PR code with secrets);
  - has no top-level `permissions:` block (default token scope is too broad);
  - runs actions/checkout without `persist-credentials: false`;
  - puts text that outsiders control (`github.event.*`, `github.head_ref`, `github.ref_name`, or the whole
    `github` object) into a `run:` or `script:` value. Pass it through `env:` instead.

Line-based on purpose: the workflows in this repo use a small, regular YAML subset.
Run: python3 -I .github/scripts/check_workflows.py [workflow_dir]
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

SHA_PIN = re.compile(r"@[0-9a-f]{40}\b")
USES = re.compile(r"""^\s*(?:-\s+)*(?:\{.*[\s,])?["']?uses["']?\s*:(?:\s+([^,}\s#]+)|\s*$)""")
CHECKOUT = re.compile(r"actions/checkout@")
PERSIST_OFF = re.compile(r"""["']?persist-credentials["']?\s*:\s*false\b""")
TOP_PERMISSIONS = re.compile(r"^permissions:", re.MULTILINE)
WORKFLOW_CALL = re.compile(r"^\s+workflow_call:", re.MULTILINE)
TRIGGER = re.compile(
    r"^\s+(push|pull_request|pull_request_target|workflow_run|issue_comment|schedule|workflow_dispatch|merge_group):",
    re.MULTILINE,
)
_FORBIDDEN_NAMES = ("pull_request_target", "workflow_run", "issue_comment")
FORBIDDEN_TRIGGERS = {
    name: re.compile(
        rf"""(?:^\s*["']?{name}["']?\s*:|^\s*["']?on["']?\s*:\s*["']?{name}["']?\s*$|[\[,{{]\s*["']?{name}["']?\s*[\],}}:]|^\s*-\s*["']?{name}["']?\s*$)""",
        re.MULTILINE,
    )
    for name in _FORBIDDEN_NAMES
}
CODE_KEY = re.compile(r"""^(\s*(?:-\s+)*)["']?(?:run|script)["']?\s*:(?:\s|$)""")
CODE_KEY_IN_FLOW = re.compile(r"""^(\s*(?:-\s+)*).*?[{,]\s*["']?(?:run|script)["']?\s*:""")
VALUE_START = re.compile(r"""\s*(?:-\s+)*(?:[^\s#:](?:[^:]|:(?!\s))*:\s+)?(?:[!&]\S+\s+)*""")
EXPRESSION = re.compile(r"\$\{\{((?:'[^']*'|[^'])*?)\}\}")
UNTRUSTED = re.compile(
    r"""(?<![\w.-])github\s*(?:
        \.\s*(?:event|head_ref|ref_name|ref|base_ref|\*)(?![\w-])      # github.head_ref
        | \[                                                           # github[anything computed]
        | (?![\w.\s\[-]) | \s+(?![.\[]) | $                            # the whole object, as in toJSON(github)
    )""",
    re.IGNORECASE | re.VERBOSE,
)
NAMED_INDEX = re.compile(r"\[\s*'([\w-]+)'\s*\]")  # github['head_ref'] is github.head_ref
LITERAL = re.compile(r"'[^']*'")
_YAML_ESCAPE = re.compile(r"\\(x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|[nrt\"\\/])")


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _strip_comment(line: str) -> str:
    """The line without its comment. A quote mark inside a plain value, as in `it's`, opens nothing."""
    quote: str | None = None
    flow = 0
    i = 0
    while i < len(line):
        ch = line[i]
        if quote == '"':
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                quote = None
        elif quote == "'":
            if ch == "'":
                if i + 1 < len(line) and line[i + 1] == "'":
                    i += 2
                    continue
                quote = None
        elif ch in "\"'[{" and (VALUE_START.fullmatch(line[:i]) or (flow and line[:i].rstrip()[-1:] in "[{,:")):
            if ch in "[{":
                flow += 1
            else:
                quote = ch
        elif ch in "]}" and flow:
            flow -= 1
        elif ch == "#" and (i == 0 or line[i - 1].isspace()):
            return line[:i]
        i += 1
    return line


def _decode_yaml_escapes(text: str) -> str:
    def repl(match: re.Match[str]) -> str:
        esc = match.group(1)
        if esc.startswith(("x", "u", "U")):
            return chr(int(esc[1:], 16))
        return {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\", "/": "/"}.get(esc, match.group(0))

    return _YAML_ESCAPE.sub(repl, text)


def _step_block(lines: list[str], index: int) -> list[str]:
    """Lines of the YAML list item (step) that contains lines[index]."""
    start = index
    while start > 0 and not lines[start].lstrip().startswith("- "):
        start -= 1
    base = _indent(lines[start])
    end = start + 1
    while end < len(lines):
        line = lines[end]
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and _indent(line) <= base:
            break
        end += 1
    return lines[start:end]


def _reusable_only(text: str) -> bool:
    return bool(WORKFLOW_CALL.search(text)) and not TRIGGER.search(text)


def _audit_local_action(
    target: str, repo_root: Path, rel: str, line_no: int, visited: set[Path] | None = None
) -> list[str]:
    if target.endswith((".yml", ".yaml")):
        return []
    action_dir = (repo_root / target).resolve()
    try:
        action_dir.relative_to(repo_root.resolve())
    except ValueError:
        return [f"{rel}:{line_no}: local action escapes repository: {target}"]
    manifest = next((action_dir / name for name in ("action.yml", "action.yaml") if (action_dir / name).is_file()), None)
    if manifest is None:
        return [f"{rel}:{line_no}: local action missing action.yml: {target}"]
    seen = set() if visited is None else visited
    if manifest in seen:
        return [f"{rel}:{line_no}: cyclic local action reference: {target}"]
    seen.add(manifest)
    sub_lines = manifest.read_text(encoding="utf-8").splitlines()
    sub_clean = [_strip_comment(line) for line in sub_lines]
    problems = _check_run_interpolation(sub_lines, f"{rel}:{line_no}: local action {target}")
    for sub_no, sub_line in enumerate(sub_clean, start=1):
        match = USES.match(sub_line)
        if match:
            nested = (match.group(1) or "missing").strip("'\"")
            if nested.startswith("./"):
                problems.extend(_audit_local_action(nested, repo_root, f"{rel}:{line_no}", sub_no, seen))
            elif not SHA_PIN.search(nested):
                problems.append(f"{rel}:{line_no}: local action {target} line {sub_no} not SHA-pinned: {nested}")
    return problems


def _value_end(lines: list[str], index: int, base_indent: int, start: int) -> int:
    """The line after the value that starts at column `start` of lines[index]."""
    end = index + 1
    first_rhs = lines[index][start:].lstrip()
    if first_rhs.startswith(('"', "'")):
        quote = first_rhs[0]
        closed = False
        text = "\n".join(lines[index:])
        pos = text.index(quote, start) + 1
        while pos < len(text):
            ch = text[pos]
            if quote == '"' and ch == "\\":
                pos += 2
                continue
            if ch == quote:
                if quote == "'" and pos + 1 < len(text) and text[pos + 1] == "'":
                    pos += 2
                    continue
                closed = True
                break
            pos += 1
        if closed:
            return index + text[: pos + 1].count("\n") + 1
    while end < len(lines) and (not lines[end].strip() or _indent(lines[end]) > base_indent):
        end += 1
    return end


def _check_run_interpolation(lines: list[str], rel: str) -> list[str]:
    """Untrusted expressions in code. A value is its line plus every deeper line, whatever its YAML style."""
    problems: list[str] = []
    index = 0
    while index < len(lines):
        clean_line = _strip_comment(lines[index])
        block = CODE_KEY.match(clean_line)
        match = block or CODE_KEY_IN_FLOW.match(clean_line)
        if not match:
            index += 1
            continue
        # In a flow step more keys can follow the first value, so its end is not the end of the step.
        end = max(
            _value_end(lines, index, len(match.group(1)), match.end()),
            index + 1 if block else _value_end(lines, index, len(match.group(1)), len(lines[index])),
        )
        value = "\n".join(lines[index:end])
        candidates = [value]
        if "\\" in value and '"' in value:
            candidates.append(_decode_yaml_escapes(value))
        reported: set[int] = set()
        for candidate in candidates:
            for found in EXPRESSION.finditer(candidate):
                if UNTRUSTED.search(LITERAL.sub("''", NAMED_INDEX.sub(r".\1", found.group(1))).strip()):
                    number = index + 1 + candidate.count("\n", 0, found.start())
                    if number not in reported:
                        reported.add(number)
                        problems.append(f"{rel}:{number}: untrusted github.* interpolation in run: or script:")
        index = end
    return problems


def check_file(path: Path, repo_root: Path | None = None) -> list[str]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    clean_lines = [_strip_comment(line) for line in lines]
    clean_text = "\n".join(clean_lines)
    problems: list[str] = []
    rel = path.as_posix()
    for name, pattern in FORBIDDEN_TRIGGERS.items():
        if pattern.search(clean_text):
            problems.append(f"{rel}: uses {name} (forbidden)")
    if not TOP_PERMISSIONS.search(clean_text) and not _reusable_only(clean_text):
        problems.append(f"{rel}: no top-level `permissions:` block")
    problems.extend(_check_run_interpolation(lines, rel))
    root = repo_root or (path.parents[2] if len(path.parents) > 2 else path.parent)
    for number, line in enumerate(clean_lines, start=1):
        match = USES.match(line)
        if not match:
            continue
        if match.group(1) is None:
            problems.append(f"{rel}:{number}: put the action on the same line as `uses:`")
            continue
        target = match.group(1).strip("'\"")
        if target.startswith("./"):
            problems.extend(_audit_local_action(target, root, rel, number))
            continue
        if not SHA_PIN.search(target):
            problems.append(f"{rel}:{number}: action not pinned to a full commit SHA: {target}")
        if CHECKOUT.search(target):
            block = _step_block(clean_lines, number - 1)
            if not any(PERSIST_OFF.search(b) for b in block):
                problems.append(
                    f"{rel}:{number}: actions/checkout without `persist-credentials: false`"
                )
    return problems


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(".github/workflows")
    files = sorted([*root.glob("*.yml"), *root.glob("*.yaml")])
    if not files:
        print(f"no workflows found in {root}", file=sys.stderr)
        return 1
    repo_root = root.resolve().parents[1] if len(root.resolve().parents) > 1 else root.resolve()
    problems: list[str] = []
    for path in files:
        problems.extend(check_file(path, repo_root=repo_root))
    for problem in problems:
        print(problem)
    print(f"checked {len(files)} workflow(s): {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
