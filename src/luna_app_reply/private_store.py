"""The files in ~/.mybot/private that hold real names: mask words and name mappings.

Layout:
  mask-words.json            the user's own list
  mappings/<id>.json         the real names of one masked message, deleted after restore
  placeholder-numbers.json   the last number used for each label

Placeholder numbers are never used twice, not even in different messages. A draft can therefore
only be restored with the names of its own message, however many are open.

No error message here may contain a mask word or a name.
"""

from __future__ import annotations

import contextlib
import secrets
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from luna_app_reply import config, terminal
from luna_app_reply.config import ReplyError, display
from luna_app_reply.masking import MASK_LABELS, WORD_LABELS, Word, clean, word_problem
from luna_app_reply.vendor.promptsuite import filelock

_VERSION = 1
KEEP_MAPPINGS = timedelta(days=7)


def words_path() -> Path:
    return config.private_dir() / "mask-words.json"


def mappings_dir() -> Path:
    return config.private_dir() / "mappings"


def _numbers_path() -> Path:
    return config.private_dir() / "placeholder-numbers.json"


@contextlib.contextmanager
def locked() -> Iterator[None]:
    config.ensure_private_folder(config.private_dir())
    config.ensure_private_folder(mappings_dir())
    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(filelock.locked(config.private_dir() / ".lock", timeout=10))
        except TimeoutError as exc:
            raise ReplyError("Another Reply command is using these files. Try again.") from exc
        yield


# ---- mask words ------------------------------------------------------------


def _read_words() -> dict[str, Any]:
    path = words_path()
    try:
        data = config.read_json_object(path)
    except FileNotFoundError:
        return {"mask_words_version": _VERSION, **{label: [] for label in WORD_LABELS}, "exact": []}
    shown = display(path)
    version = data.get("mask_words_version")
    if version is None or not config.is_version(version):
        raise ReplyError(f'{shown}: "mask_words_version" is missing or is not a whole number.')
    if version > _VERSION:
        raise ReplyError(f"{shown} was written by a newer version of Reply. Update Reply.")
    problems = []
    for name, entries in data.items():
        if name == "mask_words_version":
            continue
        # A misspelled heading would silently leave its names unmasked.
        if name not in (*WORD_LABELS, "exact"):
            problems.append(f"only these lists are allowed: {', '.join(WORD_LABELS)}, exact")
        elif not isinstance(entries, list):
            problems.append(f'"{name}" must be a list')
        else:
            for number, entry in enumerate(entries, 1):
                problem = word_problem(entry)
                if problem:
                    problems.append(f'"{name}" entry {number} {problem}')
    if problems:
        raise ReplyError(f"{shown} needs correcting:\n  - " + "\n  - ".join(problems))
    return data


def load_words() -> list[Word]:
    data = _read_words()

    def entries(name: str) -> list[str]:
        return [" ".join(clean(entry).split()) for entry in data.get(name, [])]

    exact = set(entries("exact"))
    return [Word(label, text, text in exact) for label in WORD_LABELS for text in entries(label)]


def add_word(label: str, text: str) -> None:
    with locked():
        data = _read_words()
        entries = data.setdefault(label, [])
        if text not in entries:
            entries.append(text)
            config.write_json(words_path(), data)


def create_words_file() -> None:
    """Give the user a file to fill in. Never change one that exists."""
    with locked():
        if not words_path().exists():
            config.write_json(words_path(), _read_words())


# ---- mappings --------------------------------------------------------------


def _is_number(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def allocate(labels: Sequence[str]) -> list[int]:
    """Return a new number for each label."""
    with locked():
        path = _numbers_path()
        try:
            last = config.read_json_object(path)
        except FileNotFoundError:
            last = {}
        if not all(label in MASK_LABELS and _is_number(n) for label, n in last.items()):
            raise ReplyError(
                f"{display(path)} is damaged. Finish your open drafts, then delete it."
            )
        numbers = []
        for label in labels:
            last[label] = last.get(label, 0) + 1
            numbers.append(last[label])
        config.write_json(path, last)
        return numbers


@dataclass(frozen=True)
class Mapping:
    path: Path
    names: dict[str, str]
    created: str = ""

    def delete(self) -> None:
        self.path.unlink(missing_ok=True)


def save_mapping(names: dict[str, str]) -> Mapping:
    """Save the names of one message, also if it has none.

    An empty one shows `restore` that a draft with names cannot belong to this message.
    """
    with locked():
        path = mappings_dir() / f"{secrets.token_hex(8)}.json"
        created = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        config.write_json(path, {"mapping_version": _VERSION, "created": created, "names": names})
    return Mapping(path, names, created)


def delete_old_mappings() -> None:
    with locked():
        limit = datetime.now(timezone.utc) - KEEP_MAPPINGS
        for path in mappings_dir().iterdir():
            # The file's own time also covers damaged files and what a crash left behind.
            changed = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
            if changed < limit:
                path.unlink()


def open_mappings() -> list[Mapping]:
    """Return every mapping that was not restored yet, the latest one last."""
    if terminal.run_by_agent():
        raise ReplyError("Only the user can open the real names, in their own terminal.")
    with locked():
        mappings = []
        for path in sorted(mappings_dir().glob("*.json")):
            data = config.read_json_object(path)
            names, created = data.get("names"), data.get("created")
            if data.get("mapping_version") != _VERSION or not (
                isinstance(names, dict)
                and all(isinstance(name, str) for name in names.values())
                and isinstance(created, str)
            ):
                raise ReplyError(f"{display(path)} is not a usable mapping. Delete it.")
            mappings.append(Mapping(path, names, created))
        return sorted(mappings, key=lambda mapping: mapping.created)
