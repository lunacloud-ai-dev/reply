"""A temporary home folder with invented data, shared by all tests."""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mybot import cli

SETUP = ["init", "--tool", "claude-code", "--provider", "Anthropic", "--model", "Example 1"]


class HomeTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        # A non-ASCII home folder checks paths as well as file content.
        self.home = Path(temp.name).resolve() / "ev ışğİçöü"
        self.home.mkdir()
        patch = mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.root = self.home / ".mybot"
        self.config = self.root / "config.json"
        self.profile = self.root / "profile"

    def run_cli(self, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main(args)
        self.assertNotIn(str(self.home), out.getvalue(), "the home path holds the username")
        return code, out.getvalue()

    def setup_mybot(self, *args: str) -> None:
        code, out = self.run_cli(*SETUP, *args)
        self.assertEqual(code, 0, out)

    def write_profile(self, data: object, folder: Path | None = None) -> None:
        text = json.dumps(data, ensure_ascii=False)
        ((folder or self.profile) / "profile.json").write_text(text, encoding="utf-8")
