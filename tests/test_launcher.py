"""The command `luna-app-reply` must be as safe as the long form. Invented data only."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from home import SETUP, HomeTest

from luna_app_reply import cli, consent, launcher

ROOT = Path(__file__).resolve().parent.parent


class LauncherTest(HomeTest):
    """The real launcher of this system, in a folder of its own with a difficult name."""

    def setUp(self) -> None:
        super().setUp()
        self.scripts = self.home / "my scripts & 'more'"
        name = "luna-app-reply.exe" if os.name == "nt" else "luna-app-reply"
        patch = mock.patch.object(launcher, "path", return_value=self.scripts / name)
        patch.start()
        self.addCleanup(patch.stop)

    def install(self) -> Path:
        code, out = self.run_cli("command", "install")
        self.assertEqual(code, 0, out)
        return launcher.path()

    def start(self, *args: str, **extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(launcher.path()), *args],
            cwd=extra.pop("cwd", str(self.home)),
            env={**os.environ, **extra},
            capture_output=True,
            encoding="utf-8",
            check=False,
        )

    def test_it_works_and_can_be_made_again(self) -> None:
        self.install()
        self.assertEqual(self.install().parent, self.scripts)
        self.assertEqual([p.name for p in self.scripts.iterdir()], [launcher.path().name])
        result = self.start("--version")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertRegex(result.stdout, r"^Reply \d")
        self.assertIn("usage: luna-app-reply", self.start("--help").stdout)
        self.assertEqual(self.start("consent", "check", "--tool", "claude-code").returncode, 1)

    def test_files_of_the_open_project_do_not_run(self) -> None:
        """Also not files that Python loads before the first line of Reply."""
        self.install()
        project, proof = self.home / "project", self.home / "proof"
        (project / "encodings").mkdir(parents=True)
        plant = f"open({str(proof)!r}, 'w').close()\n"
        for name in ("luna_app_reply", "argparse", "json", "sitecustomize", "encodings/__init__"):
            (project / f"{name}.py").write_text(plant, encoding="utf-8")
        attack = {"cwd": str(project), "PYTHONPATH": str(project)}
        for extra in ({}, {"PYTHONSTARTUP": str(project / "json.py")}, {"PYTHONINSPECT": ""}):
            result = self.start(*SETUP, **attack, **extra)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(proof.exists())
        # The same files do run without -E, as in the launcher that pip would make.
        shutil.rmtree(project / "encodings")
        env = {**os.environ, "PYTHONPATH": str(project)}
        subprocess.run(
            [sys.executable, "-c", "import luna_app_reply"], cwd=self.home, env=env, check=False
        )
        self.assertTrue(proof.exists(), "the attack works without -EP")

    def test_arguments_arrive_as_they_are(self) -> None:
        """A name of a file must never become a command."""
        self.install()
        proof = self.home / "proof"
        for text in ("a & echo x>proof", "a&echo x>proof", "$(touch proof)", "%PATH% ^ ! ğİ", "*"):
            with self.subTest(text=text):
                result = self.start(*SETUP[:-1], text)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"(Anthropic, {text})", result.stdout)
                self.assertFalse(proof.exists())

    def test_it_can_be_removed(self) -> None:
        target = self.install()
        self.assertIn("is removed", self.run_cli("command", "remove")[1])
        self.assertFalse(target.exists())
        self.assertIn("no command to remove", self.run_cli("command", "remove")[1])

    def test_the_user_is_told_if_the_terminal_does_not_find_it(self) -> None:
        with mock.patch.dict(os.environ, {"PATH": str(self.home)}):
            self.assertIn("python -EP -m luna_app_reply", self.run_cli("command", "install")[1])
        with mock.patch.dict(os.environ, {"PATH": str(self.scripts)}):
            self.assertNotIn("Note", self.run_cli("command", "install")[1])
            other = self.home / launcher.path().name
            shutil.copy(launcher.path(), other)
            with mock.patch.dict(os.environ, {"PATH": f"{self.home}{os.pathsep}{self.scripts}"}):
                self.assertIn("finds another", self.run_cli("command", "install")[1])

    @unittest.skipUnless(os.name == "nt", "only Windows needs pip for this")
    def test_without_pip_it_says_what_to_do(self) -> None:
        with mock.patch.dict(sys.modules, {"pip._vendor.distlib.scripts": None}):
            code, out = self.run_cli("command", "install")
        self.assertEqual(code, 1)
        self.assertIn("python -EP -m luna_app_reply", out)
        self.assertFalse(launcher.path().exists())


class PlaceTest(unittest.TestCase):
    def test_it_goes_beside_the_other_commands_of_this_python(self) -> None:
        self.assertTrue(launcher.path().name.startswith("luna-app-reply"))
        if sys.prefix != sys.base_prefix:
            self.assertEqual(launcher.path().parent, Path(sys.executable).parent)

    def test_a_package_for_one_user_gets_a_command_for_one_user(self) -> None:
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.object(sys, "base_prefix", sys.prefix),
            mock.patch.object(launcher.site, "ENABLE_USER_SITE", True),
            mock.patch.object(launcher.site, "getusersitepackages", return_value=str(ROOT / "src")),
            mock.patch.object(
                launcher, "__file__", str(ROOT / "src" / "luna_app_reply" / "launcher.py")
            ),
            mock.patch.object(launcher.sysconfig, "get_path", return_value=folder) as get_path,
        ):
            self.assertEqual(launcher.path().parent, Path(folder))
        self.assertIn("user", get_path.call_args.args[1])

    def test_the_package_has_no_entry_point(self) -> None:
        """pip would start it without -EP."""
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        for name in ("scripts", "gui-scripts", "entry-points"):
            self.assertNotIn(name, project["project"])
        self.assertNotIn("script-files", project["tool"]["setuptools"])


class RenameTest(HomeTest):
    def test_a_consent_from_before_the_new_name_stays_valid(self) -> None:
        self.setup_reply()
        terms = consent.current_terms()
        terms["warning_text"] = terms["warning_text"].replace("Reply", "MyBot")
        self.assertIn("MyBot will send", terms["warning_text"])
        cli.activity.append("grant", terms)
        self.assertEqual(self.run_cli("consent", "check", "--tool", "claude-code")[0], 0)
        self.assertEqual(self.run_cli("log", "verify")[0], 0)


if __name__ == "__main__":
    unittest.main()
