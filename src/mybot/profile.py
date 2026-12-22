"""The profile folder and the schema of profile.json.

Schema version 1 is the first one, so there is nothing to migrate yet. An older or newer
profile is reported and left unchanged.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from mybot.config import (
    MybotError,
    display,
    is_version,
    read_json_object,
    text_problem,
    write_json,
)

SCHEMA_VERSION = 1
DEFAULT_RED_LINES = ("hr", "pricing", "delivery_dates", "conflicts")
DATA_SOURCES = ("email", "teams", "document")
DEFAULT_DATA_SOURCES = ("email", "teams")

_FIELDS = ("languages", "audiences", "first_move", "red_lines", "data_sources")
_LANGUAGE = re.compile(r"[a-z]{2,3}")
# An audience id becomes a folder name, so it must be valid on every operating system.
_AUDIENCE_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
_WINDOWS_RESERVED = re.compile(r"con|prn|aux|nul|com[0-9]|lpt[0-9]")


def profile_file(folder: Path) -> Path:
    return folder / "profile.json"


def new_profile() -> dict[str, Any]:
    """A profile before setup. Empty fields are reported as missing until setup fills them."""
    return {
        "schema_version": SCHEMA_VERSION,
        "languages": [],
        "audiences": [],
        "first_move": "",
        "red_lines": list(DEFAULT_RED_LINES),
        "data_sources": list(DEFAULT_DATA_SOURCES),
    }


def create_profile(folder: Path) -> None:
    """Create a profile in a new or empty folder. Never touch a folder that holds files."""
    if folder.exists() and any(folder.iterdir()):
        raise MybotError(
            f"{display(folder)} already holds other files and no profile.json. "
            "Choose an empty folder, a new one, or one that holds a MyBot profile."
        )
    (folder / "examples").mkdir(parents=True, exist_ok=True)
    write_json(profile_file(folder), new_profile())


def load_profile(folder: Path) -> dict[str, Any]:
    path = profile_file(folder)
    try:
        return read_json_object(path)
    except (FileNotFoundError, NotADirectoryError) as exc:
        raise MybotError(
            f"There is no MyBot profile in {display(folder)}. If you moved it, run:\n"
            "  python -EP -m mybot init --profile NEW_FOLDER"
        ) from exc


def _require_version(data: dict[str, Any]) -> None:
    version = data.get("schema_version")
    if not is_version(version):
        raise MybotError('profile.json: "schema_version" is missing or is not a whole number.')
    assert isinstance(version, int)
    if version > SCHEMA_VERSION:
        raise MybotError(
            f"This profile uses schema version {version}, but this MyBot supports version "
            f"{SCHEMA_VERSION}. Update MyBot. Your profile has not been changed."
        )


def data_sources(data: dict[str, Any]) -> list[str]:
    """Return the data sources in a fixed order. The rest of the profile may be incomplete."""
    _require_version(data)
    items = data.get("data_sources")
    if not isinstance(items, list) or not items or _list_problems("data_sources", items):
        raise MybotError(
            "profile.json: data_sources is missing or not valid. Run:\n"
            "  python -EP -m mybot profile check"
        )
    return [source for source in DATA_SOURCES if source in items]


def check_audience(data: dict[str, Any], audience: str) -> None:
    """Refuse an audience that is not in the profile. Its id is used as a folder name."""
    _require_version(data)
    items = data.get("audiences")
    if not isinstance(items, list) or audience_problems(items):
        raise MybotError(
            "profile.json: audiences is missing or not valid. Run:\n"
            "  python -EP -m mybot profile check"
        )
    if audience not in [item["id"] for item in items]:
        raise MybotError(
            'There is no such audience. Use an "id" from "audiences" in profile.json, or add '
            "the audience there first."
        )


def check_profile(data: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Return the missing fields, and the problems in the others.

    An unusable schema version is an error, because the fields cannot be judged without it.
    Problems name a field or a position, never a value from the profile.
    """
    _require_version(data)
    missing: list[str] = []
    problems: list[str] = []
    for name in _FIELDS:
        value = data.get(name)
        # An empty list of red lines is a valid choice. The other fields need an answer.
        if value is None or (name != "red_lines" and value in ("", [])):
            missing.append(name)
        elif name == "first_move":
            if not isinstance(value, str) or not value.strip():
                problems.append("first_move must be text")
        elif not isinstance(value, list):
            problems.append(f"{name} must be a list")
        elif name == "audiences":
            problems += audience_problems(value)
        else:
            problems += _list_problems(name, value)
    return missing, problems


def _list_problems(name: str, items: list[Any]) -> list[str]:
    problems = []
    seen: set[str] = set()
    for number, item in enumerate(items, start=1):
        problem = text_problem(item)
        if problem is None and name == "languages" and not _LANGUAGE.fullmatch(item):
            problem = "must be a language code such as en or tr"
        if problem is None and name == "data_sources" and item not in DATA_SOURCES:
            problem = "must be one of: " + ", ".join(DATA_SOURCES)
        if problem is None and item in seen:
            problem = "is listed twice"
        if problem:
            problems.append(f"{name}, item {number}: {problem}")
        else:
            seen.add(item)
    return problems


def audience_problems(items: list[Any]) -> list[str]:
    problems = []
    seen: set[str] = set()
    for number, item in enumerate(items, start=1):
        where = f"audiences, item {number}"
        if not isinstance(item, dict):
            problems.append(f"{where}: must be an object with id, label and tone")
            continue
        for name in ("label", "tone"):
            problem = text_problem(item.get(name))
            if problem:
                problems.append(f"{where}: {name} {problem}")
        audience_id = item.get("id")
        if (
            not isinstance(audience_id, str)
            or not _AUDIENCE_ID.fullmatch(audience_id)
            or _WINDOWS_RESERVED.fullmatch(audience_id)
        ):
            problems.append(
                f"{where}: id must be 1 to 40 characters from a-z, 0-9, - and _, start with a "
                "letter or digit, and not be a name Windows reserves, such as con"
            )
        elif audience_id in seen:
            problems.append(f"{where}: id is used twice")
        else:
            seen.add(audience_id)
    return problems
