"""Stdlib red-flag scanner for shipped Python (no network, no third-party packages).

Reports (exit 1 on any finding that is not in ALLOWLIST):
  - eval / exec calls
  - pickle / marshal / shelve loading
  - os.system / os.popen / os.exec* / os.spawn* / os.posix_spawn*, asyncio shells, runpy and pty.spawn
  - the calls above, and subprocess, passed around under another name instead of called
  - any call with shell=True
  - subprocess called with a string instead of a list
  - ctypes imports
  - long base64-looking string literals that decode as base64
  - http(s) URLs whose host is not in HOST_ALLOWLIST
  - literal references to credential files (~/.ssh, ~/.aws, .netrc, .git-credentials, .env)

Scope: Python in src/, scripts/, tools/ and skills/, excluding test directories.
This file is managed by lunacloud-repo-template: do not edit it in a project. Project-specific
hosts and exceptions go in .github/repo-standard.json ("extra_hosts", "redflag_exceptions"),
each with a reason. An exception covers one file and one rule.
Run: python3 -I .github/scripts/redflag_scan.py [repo_root]
"""

from __future__ import annotations

import ast
import base64
import binascii
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

SCAN_DIRS = ("src", "scripts", "tools", "skills")
EXCLUDED_PARTS = {"tests", "test", "__pycache__", ".venv", "build", "dist"}

# Hosts that shipped code may contact or name in URLs. Local and namespace-only hosts included.
HOST_ALLOWLIST = {
    "github.com",
    "api.github.com",
    "pypi.org",
    "files.pythonhosted.org",
    "www.python.org",
    "pip.pypa.io",
    "docs.astral.sh",
    "json.schemastore.org",
    "www.w3.org",
    "lunacloud-ai-dev.github.io",
    "localhost",
    "127.0.0.1",
}

CONFIG = Path(".github") / "repo-standard.json"


def load_project_config(root: Path) -> tuple[set[str], set[tuple[str, str]]]:
    """Extra hosts and (path, rule) exceptions; an entry without a reason is an error."""
    path = root / CONFIG
    if not path.is_file():
        return set(), set()
    data = json.loads(path.read_text(encoding="utf-8"))
    hosts: dict[str, str] = data.get("extra_hosts", {})
    exceptions: list[dict[str, str]] = data.get("redflag_exceptions", [])
    if not all(hosts.values()) or not all(e.get("reason") for e in exceptions):
        raise SystemExit(f"{CONFIG}: every extra host and exception needs a reason")
    return set(hosts), {(e["path"], e["rule"]) for e in exceptions}


SUBPROCESS_CALLS = {"run", "Popen", "call", "check_call", "check_output"}
BANNED_GETATTR_NAMES = {"eval", "exec", "compile", "__import__", "system", "popen", "import_module"}
STAR_BANNED_MODULES = {
    "os", "posix", "subprocess", "ctypes", "pickle", "marshal", "shelve", "importlib", "builtins",
}
BASE64_RE = re.compile(r"^[A-Za-z0-9+/]{120,}={0,2}$")
URL_RE = re.compile(r"https?://([^/\s'\"\\:]+)")
CREDENTIAL_RE = re.compile(
    r"(\.ssh[/\\]|\.aws[/\\]credentials|\.netrc\b|\.git-credentials"
    r"|(?:^|[/\\])\.env(?!\.(?:example|sample|template|dist)\b)(?:\.[a-z0-9_-]+)?(?:$|[\s'\"/]))",
    re.IGNORECASE,
)
BANNED_MODULE_CALLS = {
    ("pickle", "load"),
    ("pickle", "loads"),
    ("marshal", "load"),
    ("marshal", "loads"),
    ("shelve", "open"),
    ("os", "system"),
    ("os", "popen"),
    ("posix", "system"),
    ("posix", "popen"),
    ("subprocess", "getoutput"),
    ("subprocess", "getstatusoutput"),
    ("asyncio", "create_subprocess_shell"),
    ("runpy", "run_path"),
    ("runpy", "run_module"),
    ("pty", "spawn"),
}
PROCESS_CALL = re.compile(r"(?:exec|spawn)[lv]p?e?|posix_spawnp?")  # in os and posix


def _is_banned(owner: str | None, name: str | None) -> bool:
    if owner in ("os", "posix") and PROCESS_CALL.fullmatch(name or ""):
        return True
    return (owner, name) in BANNED_MODULE_CALLS


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    rule: str
    detail: str

    def render(self) -> str:
        return f"{self.path}:{self.line}: [{self.rule}] {self.detail}"


def _call_name(node: ast.Call) -> tuple[str | None, str | None]:
    func = node.func
    if isinstance(func, ast.Name):
        return None, func.id
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        return func.value.id, func.attr
    return None, None


def _looks_like_base64_blob(value: str) -> bool:
    if not BASE64_RE.match(value):
        return False
    try:
        base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        return False
    return True


def _collect_aliases(tree: ast.AST) -> tuple[dict[str, str], dict[str, tuple[str, str]]]:
    module_aliases: dict[str, str] = {}
    symbol_aliases: dict[str, tuple[str, str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                local_name = alias.asname or alias.name.split(".")[0]
                module_aliases[local_name] = alias.name if alias.asname else alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                if alias.name != "*":
                    symbol_aliases[alias.asname or alias.name] = (node.module, alias.name)
    return module_aliases, symbol_aliases


def scan_source(
    rel: str, source: str, extra_hosts: frozenset[str] | set[str] = frozenset()
) -> list[Finding]:
    findings: list[Finding] = []
    try:
        tree = ast.parse(source, filename=rel)
    except SyntaxError as exc:
        return [Finding(rel, exc.lineno or 0, "parse", f"cannot parse: {exc.msg}")]

    module_aliases, symbol_aliases = _collect_aliases(tree)
    not_passed_on = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    for node in ast.walk(tree):
        for note in (getattr(node, "annotation", None), getattr(node, "returns", None)):
            if note is not None:
                not_passed_on.update(id(part) for part in ast.walk(note))
    for node in ast.walk(tree):
        if isinstance(node, (ast.Name, ast.Attribute)) and id(node) not in not_passed_on:
            if isinstance(node, ast.Name):
                module, name = symbol_aliases.get(node.id, ("", node.id))
            else:
                base = node.value.id if isinstance(node.value, ast.Name) else ""
                module, name = module_aliases.get(base, ""), node.attr
            module = module.split(".")[0]
            if (
                _is_banned(module, name)
                or (module == "subprocess" and name in SUBPROCESS_CALLS)
                or (module in ("", "builtins") and isinstance(node, ast.Name) and name in ("eval", "exec"))
                or (module == "builtins" and name in ("eval", "exec"))
            ):
                findings.append(Finding(rel, node.lineno, "unsafe-call", f"{name} used without calling it"))
        if isinstance(node, ast.Call):
            owner, name = _call_name(node)
            if owner is None and name in symbol_aliases:
                resolved_owner, resolved_name = symbol_aliases[name]
            elif owner is not None and owner in module_aliases:
                resolved_owner, resolved_name = module_aliases[owner], name
            else:
                resolved_owner, resolved_name = owner, name
            owner_root = resolved_owner.split(".")[0] if resolved_owner else None
            if (resolved_owner is None or owner_root == "builtins") and resolved_name in ("eval", "exec"):
                findings.append(Finding(rel, node.lineno, "eval-exec", f"call to {resolved_name}()"))
            elif (resolved_owner is None or owner_root == "builtins") and resolved_name in (
                "__import__",
                "compile",
            ):
                findings.append(Finding(rel, node.lineno, "dynamic-code", f"call to {resolved_name}()"))
            elif owner_root == "importlib" and resolved_name == "import_module":
                findings.append(Finding(rel, node.lineno, "dynamic-code", "call to importlib.import_module()"))
            if (resolved_owner is None or owner_root == "builtins") and resolved_name == "getattr":
                if len(node.args) >= 2:
                    arg = node.args[1]
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        if arg.value in BANNED_GETATTR_NAMES:
                            findings.append(
                                Finding(rel, node.lineno, "unsafe-call", f"getattr(..., {arg.value!r})")
                            )
                    else:
                        findings.append(Finding(rel, node.lineno, "unsafe-call", "dynamic getattr()"))
            if owner_root == "subprocess" and resolved_name in SUBPROCESS_CALLS:
                first = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "args"), None)
                if first is not None and not isinstance(first, (ast.List, ast.Tuple)):
                    findings.append(
                        Finding(
                            rel,
                            node.lineno,
                            "subprocess-string",
                            "subprocess given a non-list command; use a list",
                        )
                    )
            if _is_banned(owner_root, resolved_name):
                findings.append(
                    Finding(rel, node.lineno, "unsafe-call", f"{owner_root}.{resolved_name}()")
                )
            for keyword in node.keywords:
                if (
                    keyword.arg == "shell"
                    and isinstance(keyword.value, ast.Constant)
                    and bool(keyword.value.value)
                ):
                    findings.append(
                        Finding(rel, node.lineno, "shell-true", f"shell={keyword.value.value!r}")
                    )
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names = (
                [alias.name for alias in node.names]
                if isinstance(node, ast.Import)
                else [node.module or ""]
            )
            if any(name.split(".")[0] == "ctypes" for name in names):
                findings.append(Finding(rel, node.lineno, "ctypes", "imports ctypes"))
            if (
                isinstance(node, ast.ImportFrom)
                and not node.level
                and node.module
                and node.module.split(".")[0] in STAR_BANNED_MODULES
                and any(alias.name == "*" for alias in node.names)
            ):
                findings.append(
                    Finding(rel, node.lineno, "unsafe-import", f"star import from {node.module}")
                )
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            value = node.value
            if _looks_like_base64_blob(value):
                findings.append(
                    Finding(
                        rel,
                        node.lineno,
                        "base64-blob",
                        f"base64-looking literal ({len(value)} chars)",
                    )
                )
            for match in URL_RE.finditer(value):
                host = match.group(1).lower().rstrip(".")
                if host not in HOST_ALLOWLIST and host not in extra_hosts:
                    findings.append(
                        Finding(rel, node.lineno, "host", f"URL host not on allowlist: {host}")
                    )
            if CREDENTIAL_RE.search(value):
                findings.append(
                    Finding(
                        rel,
                        node.lineno,
                        "credential-path",
                        f"literal credential path: {value[:60]!r}",
                    )
                )
    return findings


def _is_scanned(path: Path, root: Path) -> bool:
    parts = set(path.relative_to(root).parts)
    return path.suffix == ".py" and not (parts & EXCLUDED_PARTS)


def scan_tree(root: Path) -> list[Finding]:
    extra_hosts, exceptions = load_project_config(root)
    findings: list[Finding] = []
    for folder in SCAN_DIRS:
        base = root / folder
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            if not _is_scanned(path, root):
                continue
            rel = path.relative_to(root).as_posix()
            for finding in scan_source(rel, path.read_text(encoding="utf-8"), extra_hosts):
                if (rel, finding.rule) in exceptions:
                    continue
                findings.append(finding)
    return findings


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(".")
    findings = scan_tree(root)
    for finding in findings:
        print(finding.render())
    print(f"red-flag scan: {len(findings)} finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
