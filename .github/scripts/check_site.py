"""Check the website in docs/ (stdlib only, no network).

Fails (exit 1) when an HTML page links to an in-page anchor that does not exist, loads a script,
style, image or frame from another site, or loads a local file that is missing. With --publish it
also fails on unfinished text: FILL-IN or a {{PLACEHOLDER}}. No HTML pages means nothing to check.
Managed by lunacloud-repo-template. Run: python3 -I .github/scripts/check_site.py [--publish] [dir]
"""

from __future__ import annotations

import re
import sys
from html.parser import HTMLParser
from pathlib import Path

UNFINISHED = re.compile(r"FILL-IN|\{\{[^{}]*\}\}")
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
# Attributes that make the browser fetch a file; <a href> is only navigation.
LOADING = {
    ("script", "src"),
    ("link", "href"),
    ("img", "src"),
    ("iframe", "src"),
    ("source", "src"),
    ("video", "src"),
    ("video", "poster"),
    ("audio", "src"),
    ("object", "data"),
    ("embed", "src"),
    ("form", "action"),
    ("input", "formaction"),
    ("use", "href"),
}
SAFE_DATA_IMAGE = re.compile(r"^data:image/(?:png|jpe?g|gif|webp);base64,", re.IGNORECASE)
CSS_URL = re.compile(r"""url\(\s*(?:'([^']*)'|"([^"]*)"|([^)'"\s]+))\s*\)""", re.IGNORECASE)
CSS_IMPORT = re.compile(r"""@import\s+(?:url\(\s*)?(?:'([^']*)'|"([^"]*)"|([^\s;)]+))""", re.IGNORECASE)
REMOTE_RE = re.compile(r"(?:[a-z][a-z0-9+.-]*:|//)", re.IGNORECASE)
UNSAFE_HREF = re.compile(r"^\s*(?:javascript|vbscript|data)\s*:", re.IGNORECASE)


def _check_target(path: Path, root: Path, line: int, target: str) -> str | None:
    if target.startswith("#"):
        return None
    if target.lower().startswith("data:"):
        if SAFE_DATA_IMAGE.match(target):
            return None
        return f"{path}:{line}: disallowed data URI: {target[:40]}"
    if REMOTE_RE.match(target):
        return f"{path}:{line}: loads a remote resource: {target}"
    local_part = re.split(r"[?#]", target)[0]
    resolved = (path.parent / local_part).resolve()
    try:
        resolved.relative_to(root.resolve())
    except ValueError:
        return f"{path}:{line}: path escapes site root: {target}"
    if not resolved.is_file():
        return f"{path}:{line}: missing file: {target}"
    return None


class Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids = {"top"}
        self.anchors: list[tuple[int, str]] = []
        self.loads: list[tuple[int, str]] = []
        self.inline_issues: list[tuple[int, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        line = self.getpos()[0]
        values = {name.lower(): (value or "") for name, value in attrs}
        if values.get("id"):
            self.ids.add(values["id"])
        if tag in ("a", "area"):
            href = values.get("href", "")
            stripped_href = re.sub(r"[\x00-\x20]+", "", href)
            if UNSAFE_HREF.match(stripped_href):
                self.inline_issues.append((line, f"disallowed link scheme in <{tag} href>"))
            elif tag == "a" and href.startswith("#") and len(href) > 1:
                self.anchors.append((line, href[1:]))
        if tag == "base":
            self.inline_issues.append((line, "uses disallowed <base> element"))
        if tag == "script" and not values.get("src", "").strip():
            self.inline_issues.append((line, "uses inline <script> without src"))
        if tag == "style":
            self.inline_issues.append((line, "uses inline <style> element"))
        if "style" in values:
            self.inline_issues.append((line, "uses inline style attribute"))
        if tag == "meta" and values.get("http-equiv", "").lower() == "refresh":
            self.inline_issues.append((line, "uses disallowed meta http-equiv=refresh"))
        for name in values:
            if name.startswith("on"):
                self.inline_issues.append((line, f"uses inline event handler: {name}"))
        if tag in ("img", "source") and values.get("srcset"):
            for candidate in values["srcset"].split(","):
                parts = candidate.strip().split()
                if parts:
                    self.loads.append((line, parts[0]))
        if tag == "link" and values.get("rel") == "canonical":
            return
        for name, value in values.items():
            if value and (tag, name) in LOADING:
                self.loads.append((line, value))


class SvgChecker(HTMLParser):
    def __init__(self, path: Path, root: Path) -> None:
        super().__init__()
        self.path = path
        self.root = root
        self.issues: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        line = self.getpos()[0]
        lower_tag = tag.lower().rsplit(":", 1)[-1]
        if lower_tag == "script":
            self.issues.append(f"{self.path}:{line}: SVG contains <script>")
        for name, value in attrs:
            lower_name = name.lower()
            val = value or ""
            if lower_name.startswith("on"):
                self.issues.append(f"{self.path}:{line}: SVG uses inline event handler: {lower_name}")
            if lower_name in ("href", "xlink:href") and val.strip():
                stripped = re.sub(r"[\x00-\x20]+", "", val)
                if UNSAFE_HREF.match(stripped):
                    self.issues.append(f"{self.path}:{line}: SVG uses disallowed href scheme")
                else:
                    problem = _check_target(self.path, self.root, line, val.strip())
                    if problem:
                        self.issues.append(problem)


def check_svg(path: Path, root: Path) -> list[str]:
    checker = SvgChecker(path, root)
    checker.feed(path.read_text(encoding="utf-8"))
    return checker.issues


def check_css(path: Path, root: Path) -> list[str]:
    text = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.DOTALL)
    found: list[str] = []
    for regex in (CSS_IMPORT, CSS_URL):
        for match in regex.finditer(text):
            target = next(g for g in match.groups() if g is not None).strip()
            if not target:
                continue
            line = text.count("\n", 0, match.start()) + 1
            problem = _check_target(path, root, line, target)
            if problem:
                found.append(problem)
    return found


def check_page(path: Path, publish: bool, root: Path | None = None) -> list[str]:
    site_root = root or path.parent
    text = path.read_text(encoding="utf-8")
    page = Page()
    page.feed(text)
    found = [f"{path}:{n}: no element with id {a}" for n, a in page.anchors if a not in page.ids]
    found.extend(f"{path}:{n}: {msg}" for n, msg in page.inline_issues)
    for line, target in page.loads:
        problem = _check_target(path, site_root, line, target)
        if problem:
            found.append(problem)
    if publish:
        left = len(UNFINISHED.findall(COMMENT.sub("", text)))
        if left:
            found.append(f"{path}: {left} unfinished place(s): FILL-IN or {{{{...}}}}")
    return found


def main(argv: list[str]) -> int:
    args = [a for a in argv[1:] if a != "--publish"]
    root = Path(args[0]) if args else Path("docs")
    pages = sorted(root.rglob("*.html"))
    styles = sorted(root.rglob("*.css"))
    svgs = sorted(root.rglob("*.svg"))
    problems = [p for page in pages for p in check_page(page, "--publish" in argv, root=root)]
    problems.extend(p for style in styles for p in check_css(style, root))
    problems.extend(p for svg in svgs for p in check_svg(svg, root))
    for problem in problems:
        print(problem)
    print(f"site check: {len(pages)} page(s), {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
