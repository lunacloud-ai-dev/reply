"""The command `luna-app-reply`: a small file that starts Python with -EP.

The launcher that pip makes for a package starts Python without -E and -P. A file such as
luna_app_reply.py in a folder that PYTHONPATH names would then run in place of Reply. So Reply makes
its own launcher, with both flags and the full path of the Python that has Reply.
"""

from __future__ import annotations

import importlib
import os
import shlex
import shutil
import site
import sys
import sysconfig
import tempfile
from pathlib import Path

from luna_app_reply.config import ReplyError, display

NAME = "luna-app-reply"
LONG_FORM = "python -EP -m luna_app_reply"  # Works without the launcher.


def path() -> Path:
    """Return where the launcher belongs: beside the other commands of this Python."""
    scheme = None
    if sys.prefix == sys.base_prefix and site.ENABLE_USER_SITE:
        user_site = Path(site.getusersitepackages()).resolve()
        if Path(__file__).resolve().is_relative_to(user_site):
            scheme = sysconfig.get_preferred_scheme("user")
    folder = sysconfig.get_path("scripts", scheme) if scheme else sysconfig.get_path("scripts")
    return Path(folder) / (f"{NAME}.exe" if os.name == "nt" else NAME)


def install() -> Path:
    target = path()
    if not sys.executable:
        raise ReplyError("Python does not know its own path, so the command cannot be made.")
    target.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        _write_exe(target)
    else:
        _write_script(target)
    return target


def _write_script(target: Path) -> None:
    text = f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -EP -m luna_app_reply "$@"\n'
    handle, temporary = tempfile.mkstemp(dir=target.parent, prefix=".mybot-", suffix=".tmp")
    try:
        with open(handle, "w", encoding="utf-8", errors="surrogateescape") as file:
            file.write(text)
        os.chmod(temporary, 0o755)
        os.replace(temporary, target)
    except BaseException:
        os.unlink(temporary)
        raise


def _write_exe(target: Path) -> None:
    """Use the launcher program that pip has for every command on Windows.

    A .cmd file would be simpler, but Windows reads the arguments of one as commands: a file named
    `a&b.txt` would run `b.txt`.
    """
    try:
        maker = importlib.import_module("pip._vendor.distlib.scripts").ScriptMaker(
            None, str(target.parent)
        )
        maker.variants = {""}  # Only this name, without copies for each Python version.
        maker.clobber = True
        maker.make(f"{NAME} = luna_app_reply.__main__:main", {"interpreter_args": ["-EP"]})
    except (ImportError, AttributeError, TypeError, ValueError) as exc:
        raise ReplyError(
            f"The command cannot be made, because this Python has no pip that fits "
            f"({type(exc).__name__}). Install pip, or write `{LONG_FORM}` instead of `{NAME}`."
        ) from exc


def remove() -> bool:
    target = path()
    if not target.exists():
        return False
    target.unlink()
    return True


def path_note(target: Path) -> str | None:
    """Say what the user must do before the terminal finds the command."""
    found = shutil.which(NAME)
    if found is None:
        return (
            f"your terminal does not find it yet. Add the folder {display(target.parent)} to your "
            f"PATH and open a new terminal, or write `{LONG_FORM}` instead."
        )
    if not os.path.samefile(found, target):
        return f"your terminal finds another {NAME} first: {display(Path(found))}. Remove that one."
    return None
