"""Talk to the user in person, in their own terminal."""

from __future__ import annotations

import contextlib
import os
import sys
from collections.abc import Iterator
from typing import TextIO

from luna_app_reply.config import ReplyError

# AI tools set these for the commands they run. Gemini CLI and VS Code run commands in a real
# terminal, so a check for captured output does not notice them.
AGENT_VARIABLES = ("AI_AGENT", "CLAUDECODE", "GEMINI_CLI", "COPILOT_CLI", "COPILOT_AGENT")


def run_by_agent() -> bool:
    return any(os.environ.get(name) for name in AGENT_VARIABLES)


class Terminal:
    """Shows text on stdout and reads answers from the keyboard, never from a pipe."""

    def __init__(self, keyboard: TextIO) -> None:
        self._keyboard = keyboard
        self._marks = _can_highlight()

    def show(self, text: str = "") -> None:
        print(text)

    def mark(self, text: str) -> str:
        """Highlight text, if the terminal can."""
        return f"\033[1;7m{text}\033[0m" if self._marks else text

    def ask(self, question: str) -> str:
        """Return the typed line. Ctrl+C and the end of input count as an empty answer."""
        sys.stdout.flush()
        _forget_typed_keys(self._keyboard)
        try:
            if self._keyboard is sys.stdin:
                return input(question).strip()
            print(question, end="", flush=True)
            return self._keyboard.readline().strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return ""


@contextlib.contextmanager
def open_terminal() -> Iterator[Terminal]:
    """Refuse to go on unless a person can read the output and type the answer.

    An AI tool captures the output or sets a variable, so it gets no further than this. When text
    is piped in, the answers still come from the keyboard.
    """
    if run_by_agent() or not (sys.stdout and sys.stdout.isatty()):
        raise ReplyError(
            "This can show real names or needs your answer, so run it in your own terminal and not "
            "through an AI tool, also not in a terminal that an AI tool opened. Do not redirect "
            "its output. On Windows, use PowerShell or Windows Terminal instead of Git Bash."
        )
    if sys.stdin and sys.stdin.isatty():
        yield Terminal(sys.stdin)
        return
    try:
        keyboard = open("CONIN$" if os.name == "nt" else "/dev/tty", encoding="utf-8")
    except OSError as exc:
        raise ReplyError(
            "Reply cannot read your keyboard here. Run it in your own terminal."
        ) from exc
    with keyboard:
        yield Terminal(keyboard)


def _forget_typed_keys(keyboard: TextIO) -> None:
    """Drop keys typed before the question, so nobody approves a text before seeing it."""
    if sys.platform == "win32":
        import msvcrt

        while msvcrt.kbhit():
            msvcrt.getwch()
    else:
        import termios

        with contextlib.suppress(termios.error, OSError, ValueError):
            termios.tcflush(keyboard.fileno(), termios.TCIFLUSH)


def _can_highlight() -> bool:
    if os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return False
    if sys.platform == "win32":
        # Older Windows consoles understand the codes only after this switch.
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.GetStdHandle.restype = ctypes.c_void_p
        handle = ctypes.c_void_p(kernel32.GetStdHandle(-11))
        mode = ctypes.c_ulong()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        return bool(kernel32.SetConsoleMode(handle, mode.value | 0x0004))
    return True
