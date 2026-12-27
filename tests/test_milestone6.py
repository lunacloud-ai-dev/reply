"""The Gemini CLI and GitHub Copilot wrappers, and one profile in every tool. Invented data only.

No AI tool is signed in or called here, so these tests say nothing about its answers.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from home import HomeTest
from test_milestone5 import ROOT, SETUP, source, wrappers

from luna_app_reply import activity, cli, config, consent, terminal

NAMES = {
    "claude": ("claude-code", "Claude Code"),
    "gemini": ("gemini-cli", "Gemini CLI"),
    "copilot": ("copilot-vscode", "GitHub Copilot in VS Code"),
}
AGENT_COMMANDS = (
    "python -EP -m luna_app_reply profile check",
    "luna-app-reply names install",
    "luna-app-reply profile check",
    "luna-app-reply consent check --tool gemini-cli",
    'luna-app-reply init --tool gemini-cli --provider "Example" --model "Example 1"',
    "luna-app-reply log show",
    "cat ~/.mybot/profile/profile.json",
)
PRIVATE_PATHS = (
    "~/.mybot/private/mask-words.json",
    "C:\\Users\\Example\\.mybot\\private",
    json.dumps("C:\\Users\\Example\\.mybot\\private"),  # Gemini CLI matches the JSON text.
)


def built(folder: str, skill: str) -> str:
    return (ROOT / "wrappers" / folder / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")


class EveryWrapperTest(unittest.TestCase):
    def test_every_tool_has_a_wrapper(self) -> None:
        # Microsoft 365 Copilot has instructions instead of skills (tests/test_milestone9.py).
        self.assertEqual(set(wrappers.WRAPPERS), {*NAMES, "m365"})
        self.assertEqual({*(tool for tool, _ in NAMES.values()), "m365"}, set(config.TOOLS))

    def test_the_whole_skill_with_the_right_tool(self) -> None:
        for folder, (tool, name) in NAMES.items():
            for skill in wrappers.SKILLS:
                with self.subTest(folder=folder, skill=skill):
                    text = built(folder, skill)
                    self.assertNotIn("{{", text)
                    self.assertIn(wrappers.NOTE, text)
                    self.assertIn(f"consent check --tool {tool}\n", text.replace("`", "\n"))
                    self.assertEqual(set(re.findall(r"--tool ([a-z0-9-]+)", text)), {tool})
                    self.assertRegex(text, f"{name} refuses to read the (profile )?folder")
                    # Every line of the source without a field is there, in the same order.
                    lines = iter(text.splitlines())
                    for line in source(skill).splitlines():
                        if "{{" not in line:
                            self.assertIn(line, lines)

    def test_the_responsibility_statement_and_the_limits(self) -> None:
        statement = consent.WARNING_TEXT.split("\n\n")[1]
        for folder in NAMES:
            with self.subTest(folder=folder):
                self.assertIn(f"\n> {statement}\n", built(folder, "reply-setup"))
                for skill in wrappers.SKILLS:
                    text = built(folder, skill)
                    never = next(x for x in text.splitlines() if x.startswith("- Never run"))
                    for command in wrappers.USER_ONLY:
                        self.assertIn(f"`{command}`", never)
                    self.assertIn("anything in `~/.mybot/private/`", text)
                    self.assertIn("never `~/.mybot`, which also holds the private folder", text)

    def test_setup_names_every_supported_tool(self) -> None:
        for name in (*(name for _, name in NAMES.values()), "Microsoft 365 Copilot"):
            self.assertIn(name, SETUP)
        self.assertNotIn("is supported so far", SETUP)

    def test_only_claude_code_gets_permissions_in_the_skill(self) -> None:
        """Rules for Copilot would allow every Python command. Gemini CLI has no such field."""
        for folder in ("gemini", "copilot"):
            for skill in wrappers.SKILLS:
                header = built(folder, skill).split("---\n")[1]
                fields = [line.split(":")[0] for line in header.splitlines()]
                self.assertEqual(fields, ["name", "description"])


class RuleTest(unittest.TestCase):
    def check(self, command: str, private: str) -> None:
        for name in wrappers.USER_ONLY:
            for line in (
                f"luna-app-reply {name}",
                f"C:\\Scripts\\luna-app-reply.exe {name}",
                f"python -EP -m luna_app_reply {name}",
                f"cd x && py -m luna_app_reply  {name} --help",
            ):
                self.assertRegex(line, command)
        for line in AGENT_COMMANDS:
            self.assertNotRegex(line, command)
            self.assertNotRegex(line, private)
        for path in PRIVATE_PATHS:
            self.assertRegex(path, private)

    def test_gemini_policy(self) -> None:
        text = (ROOT / "wrappers" / "gemini" / "policies" / "reply.toml").read_text("utf-8")
        found = dict(re.findall(r"^(commandRegex|argsPattern) = '([^']+)'$", text, re.M))
        self.check(found["commandRegex"], found["argsPattern"])
        self.assertEqual(re.findall(r'^decision = "(.+)"$', text, re.M), ["deny", "deny"])
        self.assertEqual(text.count("[[rule]]"), 2)
        if sys.version_info >= (3, 11):
            import tomllib

            rules = tomllib.loads(text)["rule"]
            self.assertEqual(rules[0]["commandRegex"], found["commandRegex"])
            self.assertIn("read_file", rules[1]["toolName"])

    def test_gemini_manifest(self) -> None:
        path = ROOT / "wrappers" / "gemini" / "gemini-extension.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((data["name"], data["version"]), ("reply", wrappers.version()))

    def test_copilot_settings_only_ask(self) -> None:
        path = ROOT / "wrappers" / "copilot" / "settings-example.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(list(data), ["chat.tools.terminal.autoApprove"])
        rules = data["chat.tools.terminal.autoApprove"]
        for rule in rules.values():
            self.assertEqual(rule, {"approve": False, "matchCommandLine": True})
        command, private, imports = (key[1:-1] for key in rules)
        self.assertRegex('python -c "from luna_app_reply import cli"', imports)
        self.check(command, private)

    @unittest.skipUnless(shutil.which("gemini"), "needs Gemini CLI")
    def test_gemini_cli_accepts_the_extension(self) -> None:
        with tempfile.TemporaryDirectory() as home:
            result = subprocess.run(
                [
                    str(shutil.which("gemini")),
                    "extensions",
                    "validate",
                    str(ROOT / "wrappers" / "gemini"),
                ],
                capture_output=True,
                encoding="utf-8",
                env={**os.environ, "HOME": home, "USERPROFILE": home},
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("successfully validated", result.stdout + result.stderr)


class OneProfileTest(HomeTest):
    def check(self, tool: str) -> tuple[int, str]:
        return self.run_cli("consent", "check", "--tool", tool)

    def files(self) -> dict[str, bytes]:
        return {
            path.relative_to(self.profile).as_posix(): path.read_bytes()
            for path in self.profile.rglob("*")
            if path.is_file()
        }

    def test_the_same_profile_works_in_every_tool(self) -> None:
        self.setup_reply()
        self.write_profile(
            {
                "schema_version": 1,
                "languages": ["en", "tr"],
                "audiences": [{"id": "boss", "label": "Yöneticim", "tone": "kısa"}],
                "first_move": "Ask why",
                "red_lines": ["hr"],
                "data_sources": ["email", "teams"],
            }
        )
        (self.profile / "rules.md").write_text("# Rules\n\n- Kısa yaz.\n", encoding="utf-8")
        example = self.profile / "examples" / "boss" / "1a2b3c4d5e6f7081.md"
        example.parent.mkdir(parents=True)
        example.write_text("Merhaba [PERSON], hazır.", encoding="utf-8")
        before = self.files()
        self.assertEqual(len(before), 3)

        old = None
        # The way back to an earlier tool needs new consent too.
        for tool in ("claude-code", "gemini-cli", "copilot-vscode", "claude-code"):
            with self.subTest(tool=tool):
                code, out = self.run_cli("init", "--tool", tool, "--provider", f"Maker of {tool}")
                self.assertEqual(code, 0, out)
                self.assertEqual(self.check(tool)[0], 1, "the old consent does not count")
                with (
                    mock.patch.object(cli, "_require_terminal"),
                    mock.patch("builtins.input", return_value="yes"),
                ):
                    code, out = self.run_cli("consent", "grant")
                self.assertEqual(code, 0, out)
                self.assertIn(f"Maker of {tool}", out)
                self.assertEqual(self.check(tool)[0], 0)
                code, out = self.run_cli("profile", "check")
                self.assertEqual(code, 0, out)
                self.assertEqual(self.files(), before)
                if old:
                    code, out = self.check(old)
                    self.assertEqual(code, 1, "a draft in the old tool stops")
                    self.assertIn(f"set up for {tool}, not for {old}", out)
                old = tool
        state = activity.read_log()
        assert state is not None
        self.assertEqual(state.problems, [])


class Screen(io.StringIO):
    def isatty(self) -> bool:
        return True


class AgentTerminalTest(HomeTest):
    """Gemini CLI and VS Code run commands in a real terminal, so its presence proves nothing."""

    COMMANDS = (
        ("consent", "grant"),
        ("consent", "revoke"),
        ("wipe",),
        ("mask", "--source", "email"),
        ("restore",),
        ("add-example", "--audience", "boss"),
        ("learn", "--audience", "boss"),
        ("compact",),
    )

    def setUp(self) -> None:
        super().setUp()
        self.setup_reply()

    def test_an_ai_tool_with_a_terminal_is_refused(self) -> None:
        for name in terminal.AGENT_VARIABLES:
            for command in self.COMMANDS:
                screen = Screen()
                with (
                    self.subTest(name=name, command=command),
                    mock.patch.dict(os.environ, {name: "1"}),
                    mock.patch("sys.stdin", Screen("yes\n")),
                    contextlib.redirect_stdout(screen),
                    contextlib.redirect_stderr(screen),
                ):
                    self.assertEqual(cli.main(command), 1)
                    self.assertIn("a terminal that an AI tool opened", screen.getvalue())

    @unittest.skipIf(sys.platform == "win32", "needs a POSIX terminal")
    def test_in_a_real_terminal(self) -> None:
        for name, stops in (("GEMINI_CLI", True), ("AI_AGENT", True), ("OTHER", False)):
            with self.subTest(name=name):
                code, out = self.in_terminal({name: "1"}, "consent", "revoke")
                self.assertEqual("terminal that an AI tool opened" in out, stops, out)
                self.assertTrue(code == 1 or not stops)

    def in_terminal(self, extra: dict[str, str], *args: str) -> tuple[int, str]:
        import pty

        pid, screen = pty.fork()
        if pid == 0:
            command = [sys.executable, "-EP", "-m", "luna_app_reply", *args]
            os.execve(sys.executable, command, {**os.environ, **extra})
        os.write(screen, b"no\n")
        seen = b""
        with contextlib.suppress(OSError):
            while chunk := os.read(screen, 4096):
                seen += chunk
        _, status = os.waitpid(pid, 0)
        os.close(screen)
        return os.waitstatus_to_exitcode(status), seen.decode(errors="replace")


class DocumentTest(unittest.TestCase):
    def test_the_permission_prompts_are_documented(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for title, parts in {
            "### Permissions in Gemini CLI": ("/directory add", "**Allow once**"),
            "### Permissions in GitHub Copilot in VS Code": ("**Allow Once**", "Manual"),
        }.items():
            text = readme.split(title + "\n")[1].split("\n### ")[0]
            for part in (*parts, "`~/.mybot/private/`", "not a security boundary"):
                self.assertIn(part, text)
        self.assertNotIn("--yolo", readme)
        self.assertNotIn('"chat.tools.global.autoApprove": true', readme)


if __name__ == "__main__":
    unittest.main()
