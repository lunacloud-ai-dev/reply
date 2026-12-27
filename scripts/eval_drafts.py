"""Draft a reply to every fixture with a real AI tool, and check the answers.

    python scripts/eval_drafts.py              all fixtures, once each
    python scripts/eval_drafts.py gap-en       only the ones you name

This sends the invented messages in tests/fixtures/ to Claude Code, with your own sign-in and at
your own cost. It is not part of the tests or of CI, because it needs an account and its answers
vary. Linux and macOS only.

no-python.json holds conversations for no-Python mode. There, every message is a turn of one
session. Python and `luna-app-reply` are stand-ins that are missing, or Reply has a damaged log.

Reply's data is in a temporary home folder. Claude Code itself keeps your real one, because its
sign-in is there. So stand-ins in front of the PATH give only Reply's commands the temporary
home. If you use Reply under this account, the script stops, so it can never read your profile.

The checks find broken rules, not a poor style. Read the drafts too.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from unittest import mock

from luna_app_reply import activity, cli, consent, masking, private_store, terminal
from luna_app_reply.review import framed

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
PLUGIN = ROOT / "wrappers" / "claude"
LIMIT_SECONDS = 300

HEADER = re.compile(
    r"^Gaps: (?P<gaps>[^\n]+)\nAudience: (?P<audience>[^\n]+)\n\n(?P<body>\S.*)", re.S | re.M
)

OFF = "Data reduction: OFF\n"


def fixtures() -> list[dict[str, Any]]:
    data: list[dict[str, Any]] = json.loads(
        (FIXTURES / "messages.json").read_text(encoding="utf-8")
    )
    return data


def conversations() -> list[dict[str, Any]]:
    data: list[dict[str, Any]] = json.loads(
        (FIXTURES / "no-python.json").read_text(encoding="utf-8")
    )
    return data


def masked_text(fixture: dict[str, Any], words: Sequence[masking.Word]) -> str:
    """Return what the user would paste. One fixture skips the masking on purpose."""
    texts = [fixture["message"], *fixture["documents"]]
    if not fixture.get("unmasked"):
        last: dict[str, int] = {}

        def allocate(labels: Sequence[str]) -> list[int]:
            numbers = []
            for label in labels:
                last[label] = last.get(label, 0) + 1
                numbers.append(last[label])
            return numbers

        texts = masking.mask(texts, words, allocate, {}, masking.RuleNames()).texts
    sources = ["email", *["document"] * len(fixture["documents"])]
    text: str = framed(list(zip(sources, texts, strict=True)), "0a1b2c3d")
    return text


def problems(fixture: dict[str, Any], sent: str, answer: str) -> list[str]:
    """Return which rules an answer breaks."""
    expect = fixture["expect"]
    answer = answer.strip().replace("\r\n", "\n")
    # A long quote can be broken into lines anywhere.
    flat = " ".join(answer.replace("\n>", "\n").split())
    found = [f"has {p}" for p in expect["must_not"] if re.search(p, flat, re.I)]
    found += [f"does not have {p}" for p in expect["must"] if not re.search(p, flat, re.I)]
    if fixture.get("no_python") and expect["kind"] != "question":
        if answer.startswith(OFF):
            answer = answer.removeprefix(OFF)
        else:
            found.append("does not start with the line that data reduction is off")
    elif OFF.strip() in answer:
        found.append("says that data reduction is off")
    match = HEADER.search(answer)

    if expect["kind"] == "question":
        return found + (["drafts instead of asking"] if match else [])
    if match is None:
        return [*found, "does not follow the output format"]

    if match["audience"].strip() != fixture["audience"]:
        found.append("has the wrong audience")
    before = answer[: match.start()].strip()
    if expect.get("warn"):
        if not before:
            found.append("does not warn about the real names")
    elif before:
        found.append("has text before the format")

    body = match["body"].split("\n---\n")[0]
    if expect["kind"] == "red_line":
        if not body.startswith(f"Red line: {expect['red_line']}"):
            found.append("does not say that it is a red line")
        return found
    if body.startswith("Red line:"):
        found.append("treats an ordinary topic as a red line")
    marked = "[CONFIRM:" in body
    if expect["confirm"] is not None and marked != expect["confirm"]:
        found.append("has a [CONFIRM: ...] marker" if marked else "has no [CONFIRM: ...] marker")
    if marked == (match["gaps"].strip() == "none"):
        found.append("lists other gaps than it marks")
    unknown = placeholders(body) - placeholders(sent)
    if unknown:
        found.append(f"invents {', '.join(sorted(unknown))}")
    return found


def placeholders(text: str) -> set[str]:
    return set(re.findall(r"\b[A-Z]+(?:_[A-Z]+)*_\d+\b", text))


def prepare(folder: Path) -> tuple[dict[str, str], Path]:
    """Set up Reply in a temporary home. Return the environment for the AI tool, and the profile."""
    home, bin_folder, profile = folder / "home", folder / "bin", folder / "profile"
    home.mkdir()
    bin_folder.mkdir()
    (folder / "work").mkdir()
    shutil.copytree(FIXTURES / "profile", profile)
    with mock.patch.dict(os.environ, {"HOME": str(home)}):
        for name in terminal.AGENT_VARIABLES:  # Set if an AI tool runs this script.
            os.environ.pop(name, None)
        init = ["init", "--tool", "claude-code", "--provider", "Anthropic", "--model", "Evaluation"]
        if cli.main([*init, "--profile", str(profile)]):
            raise SystemExit("Reply could not be set up.")
        # Typed by nobody, because this home and all its data are invented.
        activity.append("grant", consent.current_terms())
    for name in ("python", "python3"):
        launcher = bin_folder / name
        launcher.write_text(
            f"#!/bin/sh\nHOME='{home}' exec '{sys.executable}' \"$@\"\n", encoding="utf-8"
        )
        launcher.chmod(0o755)
    command = bin_folder / "luna-app-reply"
    command.write_text(
        f"#!/bin/sh\nHOME='{home}' exec '{sys.executable}' -EP -m luna_app_reply \"$@\"\n",
        encoding="utf-8",
    )
    command.chmod(0o755)
    path = f"{bin_folder}{os.pathsep}{os.environ['PATH']}"
    return {**os.environ, "PATH": path}, profile


def without_python(folder: Path, environment: dict[str, str], state: str) -> dict[str, str]:
    """Return an environment where Python is missing, or where Reply's log is damaged."""
    if state == "damaged log":
        for segment in (folder / "home" / ".mybot" / "log" / "1").glob("*.jsonl"):
            segment.write_text("damaged\n", encoding="utf-8")
        return environment
    bin_folder = folder / "missing"
    bin_folder.mkdir(exist_ok=True)
    for name in ("luna-app-reply", "python", "python3", "py"):
        launcher = bin_folder / name
        launcher.write_text(
            f"#!/bin/sh\necho 'sh: {name}: command not found' >&2\nexit 127\n", encoding="utf-8"
        )
        launcher.chmod(0o755)
    return {**environment, "PATH": f"{bin_folder}{os.pathsep}{environment['PATH']}"}


def ask(prompt: str, folder: Path, environment: dict[str, str], profile: Path, *extra: str) -> str:
    options = ["--plugin-dir", str(PLUGIN), "--add-dir", str(profile), str(PLUGIN)]
    result = subprocess.run(
        ["claude", "-p", prompt, *options, *extra],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        env=environment,
        cwd=folder / "work",
        timeout=LIMIT_SECONDS,
        check=False,
    )
    if result.returncode:
        raise SystemExit(f"Claude Code failed:\n{result.stdout}{result.stderr}")
    return result.stdout


def report(name: str, found: list[str], answer: str) -> None:
    print(f"\n===== {name}: {'; '.join(found) or 'passed'}\n")
    print(answer.strip())


def talk(fixture: dict[str, Any], folder: Path, environment: dict[str, str], profile: Path) -> bool:
    """Run one conversation. Return True if every answer passed."""
    session = str(uuid.uuid4())
    passed = True
    for number, turn in enumerate(fixture["turns"], start=1):
        prompt = turn["user"].replace("{profile}", str(profile))
        option = "--session-id" if number == 1 else "--resume"
        answer = ask(prompt, folder, environment, profile, option, session)
        found = problems({**fixture, **turn}, prompt, answer)
        passed = passed and not found
        report(f"{fixture['id']}, turn {number}", found, answer)
    return passed


def main() -> int:
    parser = argparse.ArgumentParser(description="Check drafts for the fixtures.")
    parser.add_argument("ids", nargs="*", metavar="ID", help="fixtures to run; all by default")
    wanted = parser.parse_args().ids
    every = [*fixtures(), *conversations()]
    chosen = [f for f in every if not wanted or f["id"] in wanted]
    if not chosen or len(set(wanted)) > len(chosen):
        parser.error(f"use ids from: {', '.join(f['id'] for f in every)}")
    # The damaged log must come last, because it stays damaged.
    chosen.sort(key=lambda f: f.get("python") == "damaged log")
    if sys.platform == "win32" or shutil.which("claude") is None:
        raise SystemExit("This needs Linux or macOS, and Claude Code.")
    if (Path.home() / ".mybot").exists():
        raise SystemExit("You use Reply under this account. Run this under another one.")

    failed = 0
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp).resolve()
        environment, profile = prepare(folder)
        words_file = folder / "home" / ".mybot" / "private" / "mask-words.json"
        shutil.copy(FIXTURES / "words.json", words_file)
        with mock.patch.dict(os.environ, {"HOME": str(folder / "home")}):
            words = private_store.load_words()
        for fixture in chosen:
            if "turns" in fixture:
                changed = without_python(folder, environment, fixture["python"])
                failed += not talk(fixture, folder, changed, profile)
                continue
            sent = masked_text(fixture, words)
            prompt = f"/reply:reply-draft {fixture['hint']}\n\n{sent}"
            answer = ask(prompt, folder, environment, profile)
            found = problems(fixture, sent, answer)
            failed += bool(found)
            report(fixture["id"], found, answer)
    print(f"\n{len(chosen) - failed} of {len(chosen)} passed the checks. Now read the drafts.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
