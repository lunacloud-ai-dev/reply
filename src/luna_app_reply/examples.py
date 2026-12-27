"""The user's stored examples, and the deletion of all user data.

Layout inside the profile folder:
  examples/<audience>/<id>.md            a masked reply
  examples/<audience>/decision-<id>.md   a masked past decision, with the reasoning
  examples/<audience>/unmasked-*.md      saved by the skills in no-Python mode, never masked

The id is random, so a file name says nothing about the text.

A wipe deletes only files with names that Reply gives, because the profile may share its folder
with other files. It never goes through a link. Whatever is left is listed for the user.
"""

from __future__ import annotations

import contextlib
import os
import re
import secrets
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

from luna_app_reply import config, export, injection, masking, private_store, profile
from luna_app_reply.config import ReplyError, display
from luna_app_reply.vendor.promptsuite.config import atomic_write_text

# How much of two examples must match, counted in words, to propose removing one.
NEAR_DUPLICATE = 0.85
_TEMP = r"\.mybot-.*\.tmp"  # Left behind if a write was interrupted.
_REPLY = r"[0-9a-f]{16}\.md"
_DECISION = rf"decision-{_REPLY}"
_UNMASKED = r"unmasked-(?:decision-)?[0-9]+\.md"
_EXAMPLE = rf"{_REPLY}|{_DECISION}|{_UNMASKED}"
_MAPPING = r"[0-9a-f]{16}\.json"


def store(folder: Path, audience: str, text: str, *, decision: bool = False) -> None:
    """Store an approved text. `audience` was checked with `profile.check_audience`."""
    if not profile.profile_file(folder).is_file():
        # Deleted or moved while the user was reading. Do not start a new folder there.
        raise ReplyError(f"Nothing was stored. There is no profile in {display(folder)} any more.")
    name = f"{'decision-' if decision else ''}{secrets.token_hex(8)}.md"
    atomic_write_text(folder / "examples" / audience / name, text)


def count(folder: Path) -> tuple[int, int]:
    """Return the number of examples that are sent, and of those that were never masked."""
    names = [path.name for path in (folder / "examples").glob("*/*.md")]
    unmasked = sum(name.lower().startswith("unmasked-") for name in names)
    return len(names) - unmasked, unmasked


# What `mask` finds without the user's own words. Names are left to `warnings`.
_PATTERN_LABELS = ("EMAIL", "PHONE", "CARD", "IBAN", "NATIONAL_ID", "SECRET")


def _sent(folder: Path) -> Iterator[tuple[Path, str]]:
    """Return the files that the AI tool reads with a draft, without the unmasked ones."""
    paths = [profile.profile_file(folder), folder / "rules.md"]
    paths += sorted((folder / "examples").glob("*/*.md"))
    for path in paths:
        if path.is_file() and not path.name.lower().startswith("unmasked-"):
            yield path, path.read_text(encoding="utf-8-sig", errors="replace")


def _shown(path: Path) -> str:
    """Name a file only if Reply named it, because another name can hold a real one."""
    known = path.name in ("profile.json", "rules.md") or re.fullmatch(_EXAMPLE, path.name)
    return path.name if known else "a file that Reply did not make"


def problems(folder: Path) -> list[str]:
    """Return what must be corrected before the profile is sent. Quotes nothing.

    An AI tool may run this, so it does not look for the user's mask words. It could otherwise
    find out which names are on the list, by trying them.
    """
    found = []
    foreign = 0
    for path, text in _sent(folder):
        name = _shown(path)
        if path.parent != folder and name != path.name:
            foreign += 1
            continue
        counts = masking.count_found(text, ())
        items = ", ".join(
            f"{label} {counts[label]}" for label in _PATTERN_LABELS if label in counts
        )
        if items:
            found.append(f"{name} holds data that should be masked: {items}")
        hidden = masking.hidden_characters(text)
        if hidden:
            found.append(f"{name} has {hidden} hidden characters")
    if foreign:
        found.append(
            f"files in the examples folder that Reply did not make: {foreign}. They were never "
            "masked. Add each one with add-example in your own terminal, then delete it"
        )
    return found


def suspicious(folder: Path) -> list[str]:
    """Name the files that may hold instructions for the AI tool."""
    # Reply's own words, such as rules.md, are normal in the rules of the user.
    return [
        _shown(path)
        for path, text in _sent(folder)
        if path.parent != folder and injection.find(text)
    ]


def warnings(folder: Path, words: Sequence[masking.Word]) -> list[str]:
    """What the user must know about the profile before each send. Only for the user's eyes."""
    lines = [f"Your profile: {problem}." for problem in problems(folder)]
    for path, text in _sent(folder):
        counts = masking.count_found(text, words)
        number = sum(counts.get(label, 0) for label in masking.WORD_LABELS)
        if number:
            lines.append(f"Your profile: {_shown(path)} holds words from your list: {number}.")
    lines += [
        f"Your profile: {name} may hold instructions for the AI tool. Read it."
        for name in suspicious(folder)
    ]
    return lines


# ---- finding files ---------------------------------------------------------


def _is_link(path: Path) -> bool:
    """True for symbolic links, and for junctions on Windows."""
    return path.resolve() != path.parent.resolve() / path.name


def _files(folder: Path, pattern: str) -> list[Path]:
    if not folder.is_dir() or _is_link(folder):
        return []
    return sorted(
        path
        for path in folder.iterdir()
        if re.fullmatch(pattern, path.name) and path.is_file() and not _is_link(path)
    )


def _audience_folders(folder: Path) -> list[Path]:
    examples = folder / "examples"
    if not examples.is_dir() or _is_link(examples):
        return []
    return sorted(path for path in examples.iterdir() if path.is_dir() and not _is_link(path))


# ---- compact ---------------------------------------------------------------


@dataclass(frozen=True)
class Example:
    path: Path
    text: str
    words: list[str]


def near_duplicates(folder: Path) -> Iterator[tuple[Example, Example]]:
    """Return pairs for the same audience, the older one first. Decisions are kept apart."""
    for audience in _audience_folders(folder):
        for pattern in (_REPLY, _DECISION):
            paths = sorted(_files(audience, pattern), key=lambda path: path.stat().st_mtime)
            found = []
            for path in paths:
                text = masking.clean(path.read_text(encoding="utf-8", errors="replace"))
                found.append(Example(path, text, re.findall(r"\w+", masking.fold(text))))
            for number, older in enumerate(found):
                for newer in found[number + 1 :]:
                    if _alike(older.words, newer.words):
                        yield older, newer


def _alike(a: list[str], b: list[str]) -> bool:
    match = SequenceMatcher(None, a, b, autojunk=False)
    # The quick ones are upper limits, so they only save time.
    return all(
        ratio() >= NEAR_DUPLICATE
        for ratio in (match.real_quick_ratio, match.quick_ratio, match.ratio)
    )


# ---- wipe ------------------------------------------------------------------


@dataclass
class WipePlan:
    profiles: list[Path] = field(default_factory=list)
    files: list[Path] = field(default_factory=list)  # In the order in which they are deleted.
    settings: list[Path] = field(default_factory=list)  # Deleted last.
    warnings: list[str] = field(default_factory=list)
    examples: int = 0
    mappings: int = 0


def plan_wipe() -> WipePlan:
    """List what a wipe deletes. A broken config does not stop it."""
    plan = WipePlan()
    default = config.home_dir() / "profile"
    if default.is_dir() and not _is_link(default):
        # Also when the config names another folder, because this may be an old copy.
        plan.profiles.append(default.resolve())
    try:
        moved = config.resolve_profile_path(
            str(config.read_json_object(config.config_path())["profile_path"])
        )
    except (KeyError, OSError, ReplyError):
        plan.warnings.append(
            "Reply cannot read from config.json where your profile is. If you moved it, delete "
            "that folder yourself."
        )
    else:
        # Without this file, the folder may hold something else by now.
        if not os.path.lexists(profile.profile_file(moved)):
            plan.warnings.append(
                f"There is no Reply profile in {display(moved)}. If you moved it, delete that "
                "folder yourself, or stop here and run:\n"
                "    luna-app-reply init --profile NEW_FOLDER"
            )
        elif moved not in plan.profiles:
            plan.profiles.append(moved)

    for folder in plan.profiles:
        for audience in _audience_folders(folder):
            plan.examples += len(_files(audience, _EXAMPLE))
            plan.files += _files(audience, f"{_EXAMPLE}|{_TEMP}")
        plan.files += _files(folder, rf"rules\.md|{_TEMP}")
        # Last, because a repeated wipe recognizes the folder by it.
        plan.files += _files(folder, r"profile\.json")
    plan.files += _files(export.folder(), rf"{re.escape(export.FILE_NAME)}|{_TEMP}")
    plan.mappings = len(_files(private_store.mappings_dir(), _MAPPING))
    plan.files += _files(private_store.mappings_dir(), f"{_MAPPING}|{_TEMP}")
    plan.files += _files(
        config.private_dir(), rf"mask-words\.json|placeholder-numbers\.json|{_TEMP}"
    )
    plan.settings = _files(config.home_dir(), rf"config\.json|{_TEMP}")
    return plan


def wipe(plan: WipePlan) -> list[Path]:
    """Delete the files, then the folders that are empty. Return what is still there."""
    with private_store.locked():
        failed = [path for path in plan.files if not _delete(path)]
        if not failed:  # The config says where the profile is, so a second try needs it.
            for path in plan.settings:
                _delete(path)
        folders = [private_store.mappings_dir(), export.folder()]
        for folder in plan.profiles:
            folders += [*_audience_folders(folder), folder / "examples"]
            if config.home_dir().resolve() in folder.parents:  # Elsewhere, the user made it.
                folders.append(folder)
        for folder in folders:
            if not _is_link(folder):
                with contextlib.suppress(OSError):
                    folder.rmdir()
    return failed + [path for path in _remaining(plan) if path not in failed]


def _delete(path: Path) -> bool:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        return False
    return True


def _remaining(plan: WipePlan) -> list[Path]:
    home, private = config.home_dir(), config.private_dir()
    left = [path for path in home.iterdir() if path.name not in ("log", "private", "name-model")]
    left += [path for path in private.iterdir() if path.name not in ("log", ".lock")]
    for folder in plan.profiles:
        if folder != (home / "profile").resolve():
            # Only the names Reply uses. The user's other files there are none of its business.
            names = ("examples", "rules.md", "profile.json")
            left += [folder / name for name in names if os.path.lexists(folder / name)]
    return sorted(left)
