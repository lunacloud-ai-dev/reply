"""Config, folders and profile format. Each test uses a temporary home and invented data."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mybot import cli, config, profile

SETUP = ["init", "--tool", "claude-code", "--provider", "Anthropic", "--model", "Example 1"]
COMPLETE = {
    "schema_version": 1,
    "languages": ["en", "tr"],
    "audiences": [{"id": "boss", "label": "Yöneticim Işıl Şağan", "tone": "kısa, açık"}],
    "first_move": "Önce soruyu netleştiririm",
    "red_lines": [],
    "data_sources": ["email", "document"],
}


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


class InitTest(HomeTest):
    def test_first_run_creates_everything(self) -> None:
        self.setup_mybot()
        self.assertEqual(
            json.loads(self.config.read_text(encoding="utf-8")),
            {
                "config_version": 1,
                "profile_path": "~/.mybot/profile",
                "tool": "claude-code",
                "provider": "Anthropic",
                "model": "Example 1",
            },
        )
        for folder in ("private", "log", "profile/examples"):
            self.assertTrue((self.root / folder).is_dir(), folder)

    def test_first_run_needs_tool_provider_and_model(self) -> None:
        code, out = self.run_cli("init", "--provider", "Anthropic")
        self.assertEqual(code, 1)
        self.assertIn("--tool, --model", out)
        self.assertFalse(self.root.exists())

    def test_running_again_changes_nothing(self) -> None:
        self.setup_mybot()
        self.write_profile(COMPLETE)
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(self.run_cli("init")[0], 0)
        after = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_changes_only_the_named_setting_and_keeps_unknown_ones(self) -> None:
        self.setup_mybot()
        before = json.loads(self.config.read_text(encoding="utf-8")) | {"later": {"a": 1}}
        self.config.write_text(json.dumps(before), encoding="utf-8")
        self.assertEqual(self.run_cli("init", "--model", "Örnek 2")[0], 0)
        after = json.loads(self.config.read_text(encoding="utf-8"))
        self.assertEqual(after, before | {"model": "Örnek 2"})

    def test_invalid_values_are_refused(self) -> None:
        for args in (["--model", " "], ["--provider", "a\x1b[2J"], ["--profile", ""]):
            with self.subTest(args=args):
                self.assertEqual(self.run_cli(*SETUP, *args)[0], 1)
                self.assertFalse(self.root.exists())

    def test_existing_profile_is_adopted(self) -> None:
        synced = self.home / "synced"
        synced.mkdir()
        self.write_profile(COMPLETE, synced)
        self.setup_mybot("--profile", str(synced))
        self.assertEqual(profile.load_profile(synced), COMPLETE)
        self.assertEqual(self.run_cli("profile", "check")[0], 0)

    def test_folder_with_other_files_is_refused(self) -> None:
        other = self.home / "Documents"
        other.mkdir()
        (other / "notes.txt").write_text("x", encoding="utf-8")
        code, out = self.run_cli(*SETUP, "--profile", str(other))
        self.assertEqual(code, 1)
        self.assertIn("already holds other files", out)
        self.assertEqual([p.name for p in other.iterdir()], ["notes.txt"])
        self.assertFalse(self.config.exists())

    def test_interrupted_first_run_can_be_repeated(self) -> None:
        with mock.patch.object(config, "save_config", side_effect=OSError(28, "No space left")):
            code, out = self.run_cli(*SETUP)
        self.assertEqual(code, 1)
        self.assertIn("No space left", out)
        self.setup_mybot()

    def test_a_failed_write_keeps_the_old_config(self) -> None:
        self.setup_mybot()
        before = self.config.read_bytes()
        with mock.patch("os.replace", side_effect=PermissionError(13, "Denied")):
            self.assertEqual(self.run_cli("init", "--model", "Example 2")[0], 1)
        self.assertEqual(self.config.read_bytes(), before)
        self.assertEqual(list(self.root.glob("*.tmp")), [])


class MovedProfileTest(HomeTest):
    def setUp(self) -> None:
        super().setUp()
        self.setup_mybot()
        self.write_profile(COMPLETE)
        self.moved = self.home / "Eşitlenen klasör" / "mybot"
        self.moved.parent.mkdir()
        shutil.move(self.profile, self.moved)

    def test_moved_profile_is_found(self) -> None:
        self.assertEqual(self.run_cli("init", "--profile", str(self.moved))[0], 0)
        code, out = self.run_cli("profile", "check")
        self.assertEqual(code, 0, out)
        self.assertEqual(profile.load_profile(self.moved), COMPLETE)
        self.assertTrue((self.root / "private").is_dir())

    def test_relative_path_is_stored_as_a_full_path(self) -> None:
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.moved.parent)
        self.assertEqual(self.run_cli("init", "--profile", "mybot")[0], 0)
        os.chdir(self.home)
        self.assertEqual(self.run_cli("profile", "check")[0], 0)

    def test_missing_profile_is_reported_and_not_replaced(self) -> None:
        config_before = self.config.read_bytes()
        wrong = str(self.home / "wrong")
        for args in (["init"], ["profile", "check"], ["init", "--profile", wrong]):
            with self.subTest(args=args):
                code, out = self.run_cli(*args)
                self.assertEqual(code, 1)
                self.assertIn("init --profile", out)
        self.assertFalse(self.profile.exists())
        self.assertFalse(Path(wrong).exists())
        self.assertEqual(self.config.read_bytes(), config_before)


class ProfileLocationTest(HomeTest):
    def test_unsafe_locations_are_refused(self) -> None:
        places = [".mybot", ".mybot/private", ".mybot/private/x", ".mybot/log", ".mybot/PRIVATE"]
        for place in [*places, ".", "x/../.mybot/private"]:
            with self.subTest(place=place):
                code, out = self.run_cli(*SETUP, "--profile", str(self.home / place))
                self.assertEqual(code, 1)
                self.assertIn("must be separate", out)
                self.assertFalse(self.root.exists())

    def test_link_to_private_is_refused(self) -> None:
        self.setup_mybot()
        link = self.home / "link"
        try:
            link.symlink_to(self.root / "private", target_is_directory=True)
        except OSError:
            self.skipTest("this system does not allow links")
        self.write_profile(COMPLETE, link)
        self.assertIn("must be separate", self.run_cli("init", "--profile", str(link))[1])

    def test_hand_edited_config_is_checked_too(self) -> None:
        self.setup_mybot()
        data = json.loads(self.config.read_text(encoding="utf-8"))
        cases = {"~/.mybot/private": "must be separate", "profile": "must be a full path"}
        for value, message in cases.items():
            with self.subTest(value=value):
                self.config.write_text(json.dumps(data | {"profile_path": value}), encoding="utf-8")
                code, out = self.run_cli("profile", "check")
                self.assertEqual(code, 1)
                self.assertIn(message, out)

    @unittest.skipIf(sys.platform == "win32", "POSIX permissions")
    def test_folders_are_limited_to_the_user_on_posix(self) -> None:
        (self.root / "private").mkdir(parents=True)
        os.chmod(self.root / "private", 0o755)
        self.setup_mybot()
        for folder in (self.root, self.root / "private", self.root / "log"):
            self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.config.stat().st_mode), 0o600)

    @unittest.skipUnless(sys.platform == "win32", "Windows access list")
    def test_folders_are_limited_to_the_user_on_windows(self) -> None:
        self.setup_mybot()
        listing = subprocess.run(
            ["icacls", str(self.root / "private"), "/findsid", "*S-1-1-0"],
            capture_output=True,
            check=True,
        )
        self.assertNotIn(b"SID Found", listing.stdout)
        sddl = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "(Get-Acl -LiteralPath $env:MYBOT_TEST_DIR).Sddl",
            ],
            env=os.environ | {"MYBOT_TEST_DIR": str(self.root / "private")},
            capture_output=True,
            check=True,
            encoding="utf-8",
        ).stdout
        self.assertIn("D:", sddl)
        # WD is Everyone, BU is Users, AU is Authenticated Users.
        for group in (";;;WD)", ";;;BU)", ";;;AU)"):
            self.assertNotIn(group, sddl)


class BrokenConfigTest(HomeTest):
    def test_missing_config(self) -> None:
        code, out = self.run_cli("profile", "check")
        self.assertEqual(code, 1)
        self.assertIn("not set up yet", out)
        self.assertIn("python -m mybot init", out)

    def test_broken_config_is_explained_and_never_overwritten(self) -> None:
        self.setup_mybot()
        good = json.loads(self.config.read_text(encoding="utf-8"))
        cases: list[tuple[bytes, str]] = [
            (b"", "line 1"),
            (b'{"config_version": 1,', "not valid JSON"),
            (b"[]", "JSON object"),
            ('{"model": "ş"}'.encode("cp1254"), "UTF-8"),
            (json.dumps(good | {"config_version": 2}).encode(), "Update mybot"),
            (json.dumps(good | {"config_version": True}).encode(), "config_version"),
            (json.dumps({"config_version": 1}).encode(), '"model" is missing'),
            (json.dumps(good | {"tool": "other"}).encode(), "must be one of"),
            (json.dumps(good | {"provider": 5}).encode(), '"provider" must be text'),
        ]
        for content, message in cases:
            self.config.write_bytes(content)
            for args in (["profile", "check"], ["init"], SETUP):
                with self.subTest(content=content, args=args):
                    code, out = self.run_cli(*args)
                    self.assertEqual(code, 1)
                    self.assertIn(message, out)
                    self.assertEqual(self.config.read_bytes(), content)

    def test_config_saved_by_windows_notepad_is_accepted(self) -> None:
        self.setup_mybot()
        self.config.write_bytes(b"\xef\xbb\xbf" + self.config.read_bytes())
        self.assertEqual(self.run_cli("init")[0], 0)


class ProfileCheckTest(HomeTest):
    def setUp(self) -> None:
        super().setUp()
        self.setup_mybot()

    def test_new_profile_lists_what_setup_must_ask(self) -> None:
        code, out = self.run_cli("profile", "check")
        self.assertEqual(code, 1)
        self.assertIn("Missing: languages, audiences, first_move\n", out)
        self.assertNotIn("Problem", out)

    def test_complete_profile_prints_no_content(self) -> None:
        self.write_profile(COMPLETE)
        code, out = self.run_cli("profile", "check")
        self.assertEqual(code, 0)
        self.assertNotIn("Işıl", out)

    def test_schema_versions(self) -> None:
        for version, message in ((2, "Update mybot"), (None, "schema_version"), ("1", "whole")):
            with self.subTest(version=version):
                self.write_profile(COMPLETE | {"schema_version": version})
                code, out = self.run_cli("profile", "check")
                self.assertEqual(code, 1)
                self.assertIn(message, out)

    def test_problems_name_the_place_but_not_the_value(self) -> None:
        name = "Zeynepşah"
        boss = {"id": "boss", "label": "x", "tone": "y"}
        cases = [
            ({"languages": [name]}, "languages, item 1"),
            ({"languages": ["en", "en"]}, "item 2: is listed twice"),
            ({"languages": name}, "languages must be a list"),
            ({"data_sources": [name]}, "email, teams, document"),
            ({"red_lines": [["a"]]}, "red_lines, item 1"),
            ({"first_move": {"a": name}}, "first_move must be text"),
            ({"audiences": [name]}, "audiences, item 1"),
            ({"audiences": [boss, boss]}, "item 2: id is used twice"),
            ({"audiences": [boss | {"id": f"../{name}"}]}, "id must be"),
            ({"audiences": [boss | {"id": "con"}]}, "id must be"),
            ({"audiences": [{"id": "boss", "label": name}]}, "tone must be text"),
        ]
        for change, message in cases:
            with self.subTest(change=change):
                self.write_profile(COMPLETE | change)
                code, out = self.run_cli("profile", "check")
                self.assertEqual(code, 1)
                self.assertIn(message, out)
                self.assertNotIn(name, out)

    def test_broken_profile_file(self) -> None:
        (self.profile / "profile.json").write_text('{"first_move": "Zeynep', encoding="utf-8")
        code, out = self.run_cli("profile", "check")
        self.assertEqual(code, 1)
        self.assertIn("profile.json is not valid JSON", out)
        self.assertNotIn("Zeynep", out)


class ModuleTest(HomeTest):
    def test_runs_as_a_module_with_piped_output(self) -> None:
        folder = str(self.home / "Şirket İçi")
        result = subprocess.run(
            [sys.executable, "-m", "mybot", *SETUP, "--profile", folder],
            capture_output=True,
            encoding="utf-8",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Şirket İçi", result.stdout)


if __name__ == "__main__":
    unittest.main()
