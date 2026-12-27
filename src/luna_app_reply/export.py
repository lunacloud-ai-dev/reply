"""The profile as one text file for an AI tool that cannot read local files: Microsoft 365 Copilot.

`document` builds the raw text. It must go through a `review.Review`, which masks and shows it,
before `write_export` may store it. Agent Builder accepts .txt files, but not .md or .json, and
it uploads single files, not folders:
https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/agent-builder-add-knowledge
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from luna_app_reply import config, masking, profile
from luna_app_reply.vendor.promptsuite.config import atomic_write_text

TOOLS = ("m365",)
FILE_NAME = "mybot-profile.txt"
COMMAND = "luna-app-reply export --tool m365"


def folder() -> Path:
    return config.home_dir() / "export"


def path() -> Path:
    return folder() / FILE_NAME


def sources(profile_dir: Path, data: dict[str, Any]) -> list[tuple[str, Path]]:
    """Return a heading and a file for the rules and each example, without the unmasked ones."""
    found = []
    rules = profile_dir / "rules.md"
    if rules.is_file() and rules.stat().st_size:
        found.append(("rules of the user", rules))
    for audience in data["audiences"]:
        files = sorted((profile_dir / "examples" / audience["id"]).glob("*.md"))
        for file in files:
            name = file.name.lower()
            if not name.startswith("unmasked-"):
                kind = "past decision" if name.startswith("decision-") else "example of a reply"
                found.append((f"{kind}, audience {audience['id']}", file))
    return found


def document(data: dict[str, Any], texts: list[tuple[str, str]]) -> str:
    """Return the raw text of the export. `data` has passed `profile.check_profile`."""
    # Only the fields that a draft needs. Values come from the parsed file, because an escape
    # such as "\\u015f" in the JSON text would hide a name from masking.
    lines = [
        "=== profile of the user ===",
        f"languages: {', '.join(data['languages'])}",
        f"first move with a hard question: {data['first_move']}",
        f"red lines: {', '.join(data['red_lines']) or 'none'}",
    ]
    for item in data["audiences"]:
        lines.append(f"audience {item['id']}: {item['label']}. tone: {item['tone']}")
    blocks = ["\n".join(lines)]
    for heading, text in texts:
        body = "".join(map(_no_heading, text.splitlines(keepends=True))).strip()
        blocks.append(f"=== {heading} ===\n{body}")
    return "\n\n".join(blocks) + "\n"


def _no_heading(line: str) -> str:
    """Change a line that looks like a heading, so that no text can start a block of its own.

    Every other line stays as it is. The check then still finds and reports hidden characters.
    """
    seen = masking.clean(line)
    if not seen.lstrip().startswith("==="):
        return line
    return re.sub(r"^(\s*)={3,}", r"\1= = =", seen)


def write_export(text: str, read_at: float) -> None:
    """Store an approved text in place of the older export, and touch nothing else there.

    The file gets the time at which the profile was read, so a change made while the user was
    reading the text still counts as newer.
    """
    config.ensure_private_folder(folder())
    atomic_write_text(path(), text)
    os.utime(path(), (read_at, read_at))


def reminder(settings: config.Config) -> str | None:
    """Return a reminder if the profile changed after the last export.

    It compares the times of the files. Reply stores no hash, and cannot see what was uploaded.
    """
    if settings.tool not in TOOLS:
        return None
    todo = f"Run `{COMMAND}` in your own terminal, then replace the file in your agent."
    if not path().is_file():
        return f"There is no export of your profile yet. {todo}"
    base = settings.profile_dir
    # A folder's own time shows that a file was removed.
    used = [base, profile.profile_file(base), base / "rules.md", *(base / "examples").rglob("*")]
    if any(p.exists() and p.stat().st_mtime > path().stat().st_mtime for p in used):
        return f"Your profile changed after the last export. {todo}"
    return None
