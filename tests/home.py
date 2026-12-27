"""A temporary home folder with invented data, shared by all tests."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from luna_app_reply import cli, terminal

SETUP = ["init", "--tool", "claude-code", "--provider", "Anthropic", "--model", "Example 1"]


def without_random(text: str) -> str:
    """Remove keys, hashes, ids and times, which can hold any digits, such as "0532", by chance."""
    text = re.sub(r"\d{4}-\d\d-\d\dT[\d:.]+", "", text)
    return re.sub(r"(?<![0-9a-f])(?:[0-9a-f]{64}|[0-9a-f]{16})(?![0-9a-f])", "", text)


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
        for name in terminal.AGENT_VARIABLES:  # Set if an AI tool runs these tests.
            os.environ.pop(name, None)
        self.root = self.home / ".mybot"
        self.config = self.root / "config.json"
        self.profile = self.root / "profile"

    def run_cli(self, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main(args)
        self.assertNotIn(str(self.home), out.getvalue(), "the home path holds the username")
        return code, out.getvalue()

    def setup_reply(self, *args: str) -> None:
        code, out = self.run_cli(*SETUP, *args)
        self.assertEqual(code, 0, out)

    def write_profile(self, data: object, folder: Path | None = None) -> None:
        text = json.dumps(data, ensure_ascii=False)
        ((folder or self.profile) / "profile.json").write_text(text, encoding="utf-8")
