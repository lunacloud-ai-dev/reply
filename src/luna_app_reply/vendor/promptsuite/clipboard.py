"""Clipboard helpers copied from PromptSuite. See README.md in this folder."""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import time
from typing import Any

TIMEOUT_S = 5


class ClipboardError(RuntimeError):
    """Raised when no clipboard tool is available or a clipboard command fails."""


if sys.platform == "win32":
    from ctypes import wintypes

    _CF_UNICODETEXT = 13
    _GMEM_MOVEABLE = 0x0002
    _HWND_MESSAGE = -3

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    def _declare(function: Any, result: Any, *arguments: Any) -> Any:
        function.restype = result
        function.argtypes = arguments
        return function

    _create_window = _declare(
        _user32.CreateWindowExW,
        wintypes.HWND,
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        wintypes.HMENU,
        wintypes.HINSTANCE,
        wintypes.LPVOID,
    )
    _destroy_window = _declare(_user32.DestroyWindow, wintypes.BOOL, wintypes.HWND)
    _open = _declare(_user32.OpenClipboard, wintypes.BOOL, wintypes.HWND)
    _close = _declare(_user32.CloseClipboard, wintypes.BOOL)
    _empty = _declare(_user32.EmptyClipboard, wintypes.BOOL)
    _available = _declare(_user32.IsClipboardFormatAvailable, wintypes.BOOL, wintypes.UINT)
    _get = _declare(_user32.GetClipboardData, wintypes.HANDLE, wintypes.UINT)
    _set = _declare(_user32.SetClipboardData, wintypes.HANDLE, wintypes.UINT, wintypes.HANDLE)
    _alloc = _declare(_kernel32.GlobalAlloc, wintypes.HGLOBAL, wintypes.UINT, ctypes.c_size_t)
    _free = _declare(_kernel32.GlobalFree, wintypes.HGLOBAL, wintypes.HGLOBAL)
    _size = _declare(_kernel32.GlobalSize, ctypes.c_size_t, wintypes.HGLOBAL)
    _lock = _declare(_kernel32.GlobalLock, wintypes.LPVOID, wintypes.HGLOBAL)
    _unlock = _declare(_kernel32.GlobalUnlock, wintypes.BOOL, wintypes.HGLOBAL)

    _register = _declare(_user32.RegisterClipboardFormatW, wintypes.UINT, wintypes.LPCWSTR)
    # Windows then keeps the text out of its clipboard history and off the user's other devices.
    # https://learn.microsoft.com/windows/win32/dataxchg/clipboard-formats
    _KEEP_LOCAL = (
        "ExcludeClipboardContentFromMonitorProcessing",
        "CanIncludeInClipboardHistory",
        "CanUploadToCloudClipboard",
    )

    class _Clipboard:
        """The open clipboard. Writing needs an owner window, so make one that is never shown."""

        def __enter__(self) -> None:
            self.window = _create_window(
                0, "STATIC", None, 0, 0, 0, 0, 0, _HWND_MESSAGE, None, None, None
            )
            if not self.window:
                raise ClipboardError("the Windows clipboard could not be opened")
            deadline = time.monotonic() + TIMEOUT_S
            while not _open(self.window):  # Another program may hold it for a moment.
                if time.monotonic() >= deadline:
                    _destroy_window(self.window)
                    raise ClipboardError("another program is using the Windows clipboard")
                time.sleep(0.02)

        def __exit__(self, *_: object) -> None:
            _close()
            _destroy_window(self.window)

    def _read_windows() -> str:
        with _Clipboard():
            if not _available(_CF_UNICODETEXT):
                return ""
            handle = _get(_CF_UNICODETEXT)
            pointer = _lock(handle) if handle else None
            if not pointer:
                raise ClipboardError("the Windows clipboard could not be read")
            try:
                data = ctypes.string_at(pointer, _size(handle))
            finally:
                _unlock(handle)
        return data.decode("utf-16-le", errors="replace").split("\0", 1)[0]

    def _put(kind: int, data: bytes) -> None:
        handle = _alloc(_GMEM_MOVEABLE, len(data))
        pointer = _lock(handle) if handle else None
        if not pointer:
            raise ClipboardError("there is not enough memory for the clipboard")
        ctypes.memmove(pointer, data, len(data))
        _unlock(handle)
        if not _set(kind, handle):
            _free(handle)  # Windows owns the memory only after a success.
            raise ClipboardError("the Windows clipboard could not be written")

    def _write_windows(text: str) -> None:
        with _Clipboard():
            if not _empty():
                raise ClipboardError("the Windows clipboard could not be written")
            for name in _KEEP_LOCAL:  # Before the text, so it is never there without them.
                _put(_register(name), b"\0\0\0\0")
            _put(_CF_UNICODETEXT, text.encode("utf-16-le") + b"\0\0")


def _read_cmd() -> list[str] | None:
    if sys.platform == "darwin":
        return ["pbpaste"] if shutil.which("pbpaste") else None
    for cmd in (
        ["wl-paste", "--no-newline"],
        ["xclip", "-selection", "clipboard", "-o"],
        ["xsel", "--clipboard", "--output"],
    ):
        if _usable(cmd[0]):
            return cmd
    return None


def _write_cmd() -> list[str] | None:
    if sys.platform == "darwin":
        return ["pbcopy"] if shutil.which("pbcopy") else None
    for cmd in (
        ["wl-copy"],
        ["xclip", "-selection", "clipboard", "-i"],
        ["xsel", "--clipboard", "--input"],
    ):
        if _usable(cmd[0]):
            return cmd
    return None


def _usable(name: str) -> bool:
    """The Wayland tools are often installed on systems that do not run Wayland."""
    if name.startswith("wl-") and not os.environ.get("WAYLAND_DISPLAY"):
        return False
    return shutil.which(name) is not None


def _environment() -> dict[str, str]:
    env = dict(os.environ)
    if sys.platform == "darwin":
        env["LC_ALL"] = "en_US.UTF-8"  # Without it, pbcopy and pbpaste may not use UTF-8.
    return env


def read_clipboard() -> str:
    """Read text from the system clipboard."""
    if sys.platform == "win32":
        return _read_windows()
    cmd = _read_cmd()
    if cmd is None:
        raise ClipboardError("no clipboard tool found (install wl-clipboard, xclip or xsel)")
    try:
        proc = subprocess.run(
            cmd, capture_output=True, check=False, timeout=TIMEOUT_S, env=_environment()
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ClipboardError(f"{cmd[0]} could not read the clipboard") from e
    if proc.returncode != 0:
        raise ClipboardError(f"{cmd[0]} could not read the clipboard, or it holds no text")
    return proc.stdout.decode("utf-8", errors="replace")


def write_clipboard(text: str) -> None:
    """Write text to the system clipboard."""
    if sys.platform == "win32":
        _write_windows(text)
        return
    cmd = _write_cmd()
    if cmd is None:
        raise ClipboardError("no clipboard tool found (install wl-clipboard, xclip or xsel)")
    try:
        # xclip and wl-copy keep running in the background and hold on to their output, so
        # capturing it would wait until the time runs out.
        proc = subprocess.run(
            cmd,
            input=text.encode("utf-8"),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=TIMEOUT_S,
            env=_environment(),
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ClipboardError(f"{cmd[0]} could not write the clipboard") from e
    if proc.returncode != 0:
        raise ClipboardError(f"{cmd[0]} could not write the clipboard")
