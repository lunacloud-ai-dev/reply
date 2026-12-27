"""config.json, the folders under ~/.mybot, and where the profile lives."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from luna_app_reply.vendor.promptsuite.config import atomic_write_text

CONFIG_VERSION = 1
DEFAULT_PROFILE = "~/.mybot/profile"

# Assumption A2 in the specification: only claude-code is supported, the others are
# experimental. Add a tool here when it gets a wrapper.
TOOLS = ("claude-code", "gemini-cli", "copilot-vscode", "m365")
# For the user, where the id alone does not say which tool it is.
_TOOL_NAMES = {"m365": "Microsoft 365 Copilot"}

INIT_EXAMPLE = 'luna-app-reply init --tool TOOL --provider "PROVIDER" --model "MODEL"'


class ReplyError(Exception):
    """A problem the user can act on. The message is shown as it is.

    AI agents may run the commands that print these messages, so a message must never
    contain a value from the profile. Name the field or its position instead.
    """


@dataclass(frozen=True)
class Config:
    profile_path: str
    tool: str
    provider: str
    model: str
    # Fields this version does not know. They are kept when the file is saved again.
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def profile_dir(self) -> Path:
        return resolve_profile_path(self.profile_path)


def tool_name(tool: str) -> str:
    return _TOOL_NAMES.get(tool, tool)


def home_dir() -> Path:
    """Return ~/.mybot. The location is fixed, so Reply always knows where to look."""
    try:
        return Path.home() / ".mybot"
    except RuntimeError as exc:
        raise ReplyError("Reply cannot find your home folder.") from exc


def config_path() -> Path:
    return home_dir() / "config.json"


def private_dir() -> Path:
    return home_dir() / "private"


def log_dir() -> Path:
    return home_dir() / "log"


def display(path: Path) -> str:
    """Shorten the home folder to ~, because its full path usually holds the username."""
    for base in (Path.home(), Path.home().resolve()):
        try:
            return str(Path("~") / path.relative_to(base))
        except ValueError:
            continue
    return str(path)


def ensure_private_folder(path: Path) -> None:
    """Create a folder that only the current user can open.

    On Windows, mode 0o700 sets an access list from Python 3.13 and late 3.12 releases on.
    Older versions rely on the protection of the user's home folder.
    """
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if sys.platform != "win32":
        os.chmod(path, 0o700)


def read_json_object(path: Path) -> dict[str, Any]:
    """Read a JSON object, or explain the problem without quoting the file."""
    shown = display(path)
    try:
        # utf-8-sig also accepts the marker some Windows editors put at the start of a file.
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ReplyError(
            f"{shown} is not valid JSON (line {exc.lineno}, column {exc.colno}). "
            "Correct the file and try again. Reply has not changed it."
        ) from exc
    except UnicodeDecodeError as exc:
        raise ReplyError(
            f"{shown} is not saved as UTF-8. Save it as UTF-8 and try again. "
            "Reply has not changed it."
        ) from exc
    if not isinstance(data, dict):
        raise ReplyError(f"{shown} must hold a JSON object, written between {{ and }}.")
    return data


def write_json(path: Path, data: dict[str, Any]) -> None:
    atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def is_version(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def text_problem(value: object) -> str | None:
    """Return what is wrong with a one-line text value, or None."""
    if not isinstance(value, str) or not value.strip():
        return "must be text and cannot be empty"
    if not value.isprintable():
        return "must be a single line without control characters"
    return None


def same_place(a: Path, b: Path) -> bool:
    if str(a).casefold() == str(b).casefold():
        return True
    try:
        return a.samefile(b)
    except OSError:
        return False


def _overlap(a: Path, b: Path) -> bool:
    """True if the folders are the same, or one is inside the other."""
    return any(same_place(p, b) for p in (a, *a.parents)) or any(
        same_place(a, p) for p in b.parents
    )


def resolve_profile_path(text: str) -> Path:
    """Turn the configured path into a real one, and refuse unsafe locations."""
    try:
        path = Path(text).expanduser()
    except RuntimeError as exc:
        raise ReplyError("The profile path starts with ~ but that home folder is unknown.") from exc
    if not path.is_absolute():
        raise ReplyError("The profile path must be a full path, or start with ~.")
    path = path.resolve()
    for protected in (private_dir(), log_dir()):
        if _overlap(path, protected.resolve()):
            raise ReplyError(
                f"The profile cannot be stored in {display(path)}. Your AI tool reads the profile "
                f"folder, so it must be separate from {display(protected)}."
            )
    return path


def load_config() -> Config:
    path = config_path()
    try:
        data = read_json_object(path)
    except FileNotFoundError as exc:
        raise ReplyError(
            f"Reply is not set up yet: {display(path)} does not exist. Run:\n  {INIT_EXAMPLE}"
        ) from exc

    shown = display(path)
    version = data.pop("config_version", None)
    if not is_version(version):
        raise ReplyError(f'{shown}: "config_version" is missing or is not a whole number.')
    if version > CONFIG_VERSION:
        raise ReplyError(f"{shown} was written by a newer version of Reply. Update Reply.")

    values: dict[str, str] = {}
    problems: list[str] = []
    for name in ("profile_path", "tool", "provider", "model"):
        if name not in data:
            problems.append(f'"{name}" is missing')
            continue
        value = data.pop(name)
        problem = text_problem(value)
        if problem is None and name == "tool" and value not in TOOLS:
            problem = "must be one of: " + ", ".join(TOOLS)
        if problem:
            problems.append(f'"{name}" {problem}')
        else:
            values[name] = value
    if problems:
        raise ReplyError(f"{shown} needs correcting:\n  - " + "\n  - ".join(problems))
    return Config(**values, extra=data)


def save_config(config: Config) -> None:
    write_json(
        config_path(),
        {
            "config_version": CONFIG_VERSION,
            "profile_path": config.profile_path,
            "tool": config.tool,
            "provider": config.provider,
            "model": config.model,
            **config.extra,
        },
    )
