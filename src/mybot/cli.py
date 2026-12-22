"""Commands. Run them as `python -m mybot <command>`."""

from __future__ import annotations

import argparse
import io
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from mybot import __version__, config, profile
from mybot.config import MybotError, display


def _init(args: argparse.Namespace) -> int:
    changes: dict[str, Any] = {}
    for name in ("tool", "provider", "model"):
        value = getattr(args, name)
        if value is not None:
            problem = config.text_problem(value)
            if problem:
                raise MybotError(f"--{name} {problem}.")
            changes[name] = value.strip()
    if args.profile is not None:
        if not args.profile.strip():
            raise MybotError("--profile cannot be empty.")
        try:
            changes["profile_path"] = str(Path(args.profile).expanduser().absolute())
        except RuntimeError as exc:
            raise MybotError("--profile starts with ~ but that home folder is unknown.") from exc

    first_run = not config.config_path().exists()
    if first_run:
        needed = [f"--{n}" for n in ("tool", "provider", "model") if n not in changes]
        if needed:
            raise MybotError(
                f"The first run also needs {', '.join(needed)}. Run:\n  {config.INIT_EXAMPLE}\n"
                f"TOOL is the AI tool your company allows: {', '.join(config.TOOLS)}."
            )
        settings = config.Config(**{"profile_path": config.DEFAULT_PROFILE, **changes})
    else:
        settings = replace(config.load_config(), **changes)

    folder = settings.profile_dir  # Refuses unsafe locations before anything is written.
    created = first_run and not profile.profile_file(folder).exists()
    if not created:
        # A profile that is gone was moved or deleted. An empty replacement would hide that.
        profile.load_profile(folder)

    config.ensure_private_folder(config.home_dir())
    config.ensure_private_folder(config.private_dir())
    config.ensure_private_folder(config.log_dir())
    if created:
        profile.create_profile(folder)
    # Written last, so an interrupted first run can simply be repeated.
    if first_run or changes:
        config.save_config(settings)

    print(f"Config: {display(config.config_path())}")
    print(f"Profile: {display(folder)} ({'new' if created else 'already there, not changed'})")
    print(f"AI tool: {settings.tool} ({settings.provider}, {settings.model})")
    return 0


def _profile_check(args: argparse.Namespace) -> int:
    folder = config.load_config().profile_dir
    missing, problems = profile.check_profile(profile.load_profile(folder))
    print(f"Profile: {display(folder)}")
    print(f"Schema version: {profile.SCHEMA_VERSION} (current)")
    if missing:
        print(f"Missing: {', '.join(missing)}")
    for problem in problems:
        print(f"Problem: {problem}")
    if missing or problems:
        return 1
    print("The profile is complete.")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m mybot",
        description="Drafts replies in your own style. You review and send every message.",
        allow_abbrev=False,
    )
    parser.add_argument("--version", action="version", version=f"MyBot {__version__}")
    commands = parser.add_subparsers(title="commands", required=True, metavar="COMMAND")

    init = commands.add_parser(
        "init",
        help="create the config and folders, or change a setting",
        description="Create the config and folders. Run it again to change only the settings "
        "you name. It never overwrites a profile.",
        allow_abbrev=False,
    )
    init.add_argument("--tool", choices=config.TOOLS, help="the AI tool your company allows")
    init.add_argument("--provider", help="the company behind the AI tool")
    init.add_argument("--model", help="the model the AI tool uses")
    init.add_argument(
        "--profile",
        metavar="FOLDER",
        help="where the profile is; after moving it, give the new folder",
    )
    init.set_defaults(run=_init)

    profile_commands = commands.add_parser(
        "profile", help="work with your profile", allow_abbrev=False
    ).add_subparsers(title="commands", required=True, metavar="COMMAND")
    check = profile_commands.add_parser(
        "check",
        help="compare the schema version and list missing fields",
        description="Exit code 0 means the profile is complete, 1 means it is not.",
        allow_abbrev=False,
    )
    check.set_defaults(run=_profile_check)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    args = _parser().parse_args(argv)
    try:
        result: int = args.run(args)
        return result
    except MybotError as exc:
        print(f"MyBot: {exc}", file=sys.stderr)
    except OSError as exc:
        where = f" {display(Path(exc.filename))}" if isinstance(exc.filename, str) else ""
        print(f"MyBot: cannot use{where}: {exc.strerror or 'unknown error'}", file=sys.stderr)
    return 1
