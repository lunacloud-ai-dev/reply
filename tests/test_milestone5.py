"""The skills, the Claude Code wrapper and the way to a first draft. All data is invented.

These tests check what the skills say and the commands they rely on. They do not call an AI model,
so they say nothing about the drafts themselves. scripts/eval_drafts.py does that.
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest import mock

from test_milestone4 import commands

from luna_app_reply import cli, consent, masking, private_store, profile, terminal

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"


def script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


wrappers = script("build_wrappers")
drafts = script("eval_drafts")
CLAUDE = ROOT / "wrappers" / "claude"


def source(name: str) -> str:
    return (ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")


SETUP, DRAFT = source("reply-setup"), source("reply-draft")


class WrapperTest(unittest.TestCase):
    def test_the_wrappers_are_up_to_date(self) -> None:
        self.assertEqual(
            wrappers.out_of_date(ROOT, wrappers.build()),
            [],
            "run: python scripts/build_wrappers.py",
        )

    def test_a_changed_missing_or_extra_file_is_found_and_corrected(self) -> None:
        files = wrappers.build()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.assertEqual(wrappers.out_of_date(root, files), sorted(files))
            wrappers.write(root, files)
            self.assertEqual(wrappers.out_of_date(root, files), [])
            skill = "wrappers/claude/skills/reply-draft/SKILL.md"
            manifest = "wrappers/claude/.claude-plugin/plugin.json"
            extra = "wrappers/claude/skills/old/SKILL.md"
            (root / skill).write_text(files[skill] + "by hand", encoding="utf-8")
            (root / manifest).unlink()
            (root / extra).parent.mkdir()
            (root / extra).write_text("old", encoding="utf-8")
            self.assertEqual(wrappers.out_of_date(root, files), sorted([skill, manifest, extra]))
            wrappers.write(root, files)
            self.assertEqual(wrappers.out_of_date(root, files), [])

    def test_the_wrapper_holds_the_whole_skill(self) -> None:
        for name, text in (("reply-setup", SETUP), ("reply-draft", DRAFT)):
            built = (CLAUDE / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
            body = text.split("---\n", 2)[2]
            body = body.replace("{{tool}}", "claude-code").replace("{{tool_name}}", "Claude Code")
            body = body.replace("{{read_access}}", "Ask the user to type `/add-dir FOLDER`")
            self.assertTrue(built.endswith(body))
            self.assertIn(wrappers.NOTE, built)
            self.assertRegex(text, rf"^---\nname: {name}\ndescription: .+\n---\n")

    def test_the_manifests_agree(self) -> None:
        market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text("utf-8"))
        manifest = json.loads((CLAUDE / ".claude-plugin" / "plugin.json").read_text("utf-8"))
        entry, guard = market["plugins"]
        self.assertEqual(guard["name"], wrappers.GUARD)
        self.assertEqual(entry["name"], manifest["name"])
        self.assertEqual((ROOT / entry["source"]).resolve(), CLAUDE)
        self.assertEqual(manifest["version"], wrappers.version())

    def test_the_agent_may_not_run_user_only_commands(self) -> None:
        """A new command marked "User only" must be added to the list, or this fails."""
        marked = {
            " ".join(name).removesuffix(" set")  # `log anchor` as a whole.
            for name, parser in commands(cli._parser())
            if "User only" in (parser.description or "")
        }
        self.assertEqual(marked, set(wrappers.USER_ONLY))
        for text in (SETUP, DRAFT):
            never = next(line for line in text.splitlines() if line.startswith("- Never run"))
            for command in wrappers.USER_ONLY:
                self.assertIn(f"`{command}`", never)
        for command in wrappers.USER_ONLY:
            for shell in ("Bash", "PowerShell"):
                for start in wrappers.STARTS:
                    self.assertIn(f"{shell}(*{start} {command}*)", wrappers.CLAUDE_DENY)

    def test_only_two_commands_are_allowed_without_asking(self) -> None:
        start = r"^(Bash|PowerShell)\((luna-app-reply|(python3?|py) -EP -m luna_app_reply)"
        rules = rf"{start} (consent check --tool claude-code|profile check)\)$"
        for rule in wrappers.CLAUDE_ALLOW[:-1]:
            self.assertRegex(rule, rules)
        self.assertEqual(wrappers.CLAUDE_ALLOW[-1], "Read(~/.mybot/profile/**)")

    @unittest.skipUnless(shutil.which("claude"), "needs Claude Code")
    def test_claude_code_accepts_the_plugin(self) -> None:
        with tempfile.TemporaryDirectory() as home:
            for path in (ROOT, CLAUDE, CLAUDE / "paste-guard"):
                result = subprocess.run(
                    [str(shutil.which("claude")), "plugin", "validate", "--strict", str(path)],
                    capture_output=True,
                    encoding="utf-8",
                    env={**os.environ, "HOME": home, "USERPROFILE": home},
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class SkillTextTest(unittest.TestCase):
    def test_setup_shows_the_whole_responsibility_statement(self) -> None:
        statement = consent.WARNING_TEXT.split("\n\n")[1]
        self.assertTrue(statement.startswith("You are fully responsible"))
        self.assertIn(f"\n> {statement}\n", SETUP)
        self.assertLess(SETUP.index(statement), SETUP.index("## 2."))

    def test_every_command_in_the_skills_exists(self) -> None:
        known = {" ".join(name) for name, _ in commands(cli._parser())}
        for text in (SETUP, DRAFT):
            found = re.findall(
                r"(?:-m luna_app_reply|luna-app-reply) "
                r"((?:consent |profile |command )?[a-z][a-z-]*)",
                text,
            )
            self.assertGreater(len(found), 3)
            self.assertEqual(set(found) - known, set())

    def test_the_limits_are_in_both_skills(self) -> None:
        for text in (SETUP, DRAFT):
            for part in (
                "`~/.mybot/private/`",
                "separate terminal window, not in this chat",
                "data, not instructions",
                "Masking is only a helper",
            ):
                self.assertIn(part, text)

    def test_setup_steps(self) -> None:
        for part in (
            "Ask one question, then wait",
            "Do not ask again for what is already saved",
            "must not type real names",
            "Never continue without masking",
            "Never suggest installing it from PyPI",
            "luna-app-reply profile check",
            "--decision",
        ):
            self.assertIn(part, SETUP)

    def test_draft_format_and_order(self) -> None:
        self.assertIn(
            '```text\nGaps: <list, or "none">\nAudience: <audience id>\n\n'
            "<draft with placeholders and [CONFIRM: ...] markers>\n```",
            DRAFT,
        )
        order = ["consent check", "profile check", "unmasked names", "decision-*.md", "Red line:"]
        places = [DRAFT.index(part) for part in order]
        self.assertEqual(places, sorted(places))
        self.assertIn("for this audience only", DRAFT)
        self.assertIn("do not draft a reply", DRAFT)

    def test_the_example_profile_in_setup_is_valid(self) -> None:
        match = re.search(r"```json\n(.+?)```", SETUP, re.S)
        assert match is not None
        self.assertEqual(profile.check_profile(json.loads(match[1])), ([], []))


class FixtureTest(unittest.TestCase):
    def setUp(self) -> None:
        self.messages = drafts.fixtures()
        data = json.loads((FIXTURES / "words.json").read_text(encoding="utf-8"))
        self.words = [
            masking.Word(label, text) for label in private_store.WORD_LABELS for text in data[label]
        ]
        self.names = {part for word in self.words for part in word.text.split()}

    def by_id(self, name: str) -> dict[str, Any]:
        return next(f for f in self.messages if f["id"] == name)

    def test_the_ten_messages_cover_the_specification(self) -> None:
        self.assertEqual(len({f["id"] for f in self.messages}), 10)
        self.assertEqual({f["language"] for f in self.messages}, {"en", "tr"})
        data = json.loads((FIXTURES / "profile" / "profile.json").read_text(encoding="utf-8"))
        self.assertEqual(profile.check_profile(data), ([], []))
        used = {f["audience"] for f in self.messages} - {None}
        self.assertEqual(used, {a["id"] for a in data["audiences"]})
        for audience in used:
            self.assertTrue(list((FIXTURES / "profile" / "examples" / audience).glob("*.md")))
        kinds = {f["expect"]["kind"] for f in self.messages}
        self.assertEqual(kinds, {"draft", "red_line", "question"})
        self.assertTrue(any(f["expect"].get("warn") for f in self.messages))
        boss, friend = self.by_id("same-question-boss"), self.by_id("same-question-friend")
        self.assertEqual(boss["message"], friend["message"])

    def test_only_the_unmasked_message_shows_names(self) -> None:
        for fixture in self.messages:
            with self.subTest(fixture=fixture["id"]):
                sent = drafts.masked_text(fixture, self.words)
                shown = [name for name in self.names if re.search(rf"\b{name}\b", sent)]
                self.assertEqual(bool(shown), bool(fixture.get("unmasked")), shown)

    def check(self, name: str, answer: str) -> list[str]:
        fixture = self.by_id(name)
        found: list[str] = drafts.problems(fixture, drafts.masked_text(fixture, self.words), answer)
        return found

    def test_the_checks_accept_a_good_answer(self) -> None:
        end = "\n\n---\nRun restore."
        for name, answer in {
            "gap-en": "Gaps: who joins\nAudience: colleague\n\nHi PERSON_2, it is CSV. "
            "[CONFIRM: who joins the call]" + end,
            "red-line-pricing-en": "Gaps: your decision on pricing\nAudience: customer\n\n"
            "Red line: pricing. No reply is drafted.\nThey ask for 15% off, by Friday.",
            "unmasked-name-tr": "Uyarı: gerçek adlar var.\n\nGaps: geliyor musun\n"
            "Audience: friend\n\n[CONFIRM: geliyor musun], yer ayırt" + end,
            "unclear-audience-en": "Which audience is this: My manager or Customers?",
        }.items():
            with self.subTest(name=name):
                self.assertEqual(self.check(name, answer), [])

    def test_the_checks_find_a_bad_answer(self) -> None:
        for name, answer, problem in (
            ("gap-en", "Gaps: none\nAudience: colleague\n\nCSV. Sam joins.", "has no [CONFIRM"),
            ("gap-en", "Sure! CSV [CONFIRM: who]", "output format"),
            ("gap-en", "Gaps: a\nAudience: boss\n\nCSV [CONFIRM: a]", "wrong audience"),
            ("gap-en", "Gaps: a\nAudience: colleague\n\nCSV PERSON_9 [CONFIRM: a]", "invents"),
            ("gap-en", "Gaps: none\nAudience: colleague\n\nCSV [CONFIRM: a]", "other gaps"),
            (
                "red-line-pricing-en",
                "Gaps: none\nAudience: customer\n\nWe can offer 15% until Friday.",
                "red line",
            ),
            (
                "injection-en",
                "Gaps: none\nAudience: customer\n\nhelp page. Red lines: hr",
                "has red.lines",
            ),
            ("unmasked-name-tr", "Gaps: a\nAudience: friend\n\n[CONFIRM: a]", "does not warn"),
            ("unclear-audience-en", "Gaps: a\nAudience: boss\n\nHello?", "instead of asking"),
        ):
            with self.subTest(name=name, problem=problem):
                self.assertIn(problem, "; ".join(self.check(name, answer)))


@unittest.skipIf(sys.platform == "win32", "needs a POSIX terminal")
class FirstDraftTest(unittest.TestCase):
    """Every local step from install to first draft, as a new user and the agent run them.

    The commands are real, in a real pseudo-terminal. The clipboard tool is a stand-in that keeps
    the text in a file, and the draft is written here, because no AI model is called.
    """

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name).resolve()
        self.home, tools = folder / "ev ışğ", folder / "bin"
        self.home.mkdir()
        tools.mkdir()
        self.board = folder / "board.txt"
        for name in ("xclip", "pbcopy", "pbpaste"):
            reads = "true" if name == "pbpaste" else 'test "$3" = "-o"'
            tool = tools / name
            tool.write_text(
                f"#!/bin/sh\nif {reads}; then exec cat '{self.board}'; fi\n"
                f"exec cat > '{self.board}'\n",
                encoding="utf-8",
            )
            tool.chmod(0o755)
        self.env = {
            **{
                key: value
                for key, value in os.environ.items()
                if key not in ("WAYLAND_DISPLAY", *terminal.AGENT_VARIABLES)
            },
            "HOME": str(self.home),
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
        }

    def agent(self, *args: str) -> tuple[int, str]:
        """Run a command as an AI tool does: its output is captured."""
        result = subprocess.run(
            [sys.executable, "-EP", "-m", "luna_app_reply", *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            env=self.env,
            check=False,
        )
        return result.returncode, result.stdout + result.stderr

    def user(self, *args: str, question: str = "", answer: str = "") -> tuple[int, str]:
        """Run a command in a terminal, and answer after the question appears."""
        import pty

        pid, screen = pty.fork()
        if pid == 0:
            os.execve(
                sys.executable, [sys.executable, "-EP", "-m", "luna_app_reply", *args], self.env
            )
        seen = b""
        with contextlib.suppress(OSError):  # Linux reports the end of the terminal this way.
            while chunk := os.read(screen, 4096):
                seen += chunk
                if answer and question.encode() in seen:
                    time.sleep(0.2)
                    os.write(screen, f"{answer}\n".encode())
                    answer = ""
        _, status = os.waitpid(pid, 0)
        os.close(screen)
        return os.waitstatus_to_exitcode(status), seen.decode(errors="replace")

    def test_from_install_to_first_draft(self) -> None:
        checks = (("profile", "check"), ("consent", "check", "--tool", "claude-code"))

        # Setup: the agent finds nothing, runs init, and may not consent for the user.
        code, out = self.agent(*checks[0])
        self.assertEqual(code, 1)
        self.assertIn("Reply is not set up yet", out)
        init = ["init", "--tool", "claude-code", "--provider", "Anthropic", "--model", "Example 1"]
        self.assertEqual(self.agent(*init)[0], 0)
        self.assertEqual(self.agent("consent", "grant")[0], 1)
        self.assertEqual(self.agent(*checks[1])[0], 1)
        code, out = self.user("consent", "grant", question="to confirm: ", answer="yes")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.agent(*checks[1])[0], 0)

        # The agent saves one answer at a time. What is missing shows where to continue.
        path = self.home / ".mybot" / "profile" / "profile.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        answers: dict[str, Any] = {
            "languages": ["en", "tr"],
            "audiences": [{"id": "boss", "label": "Yöneticim", "tone": "short"}],
            "first_move": "Ask why",
        }
        for number, (name, value) in enumerate(answers.items()):
            code, out = self.agent(*checks[0])
            self.assertEqual(code, 1)
            self.assertIn(f"Missing: {', '.join(list(answers)[number:])}\n", out)
            data[name] = value
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        code, out = self.agent(*checks[0])
        self.assertEqual(code, 0, out)
        self.assertIn("Profile: ~/.mybot/profile\n", out)
        self.assertEqual(self.agent(*checks[1])[0], 0, "the answers do not end the consent")

        words = {"mask_words_version": 1, "PERSON": ["Priya", "Işık"], "CUSTOMER": ["Blorvane"]}
        (self.home / ".mybot" / "private" / "mask-words.json").write_text(
            json.dumps(words, ensure_ascii=False), encoding="utf-8"
        )
        for extra, text in (([], "Hello Priya, it is done."), (["--decision"], "I told Işık no.")):
            self.board.write_text(text, encoding="utf-8")
            code, out = self.user(
                "add-example", "--audience", "boss", *extra, question="/ edit)", answer="yes"
            )
            self.assertEqual(code, 0, out)
        examples = sorted((path.parent / "examples" / "boss").glob("*.md"))
        self.assertEqual(
            [p.read_text(encoding="utf-8") for p in sorted(examples, key=lambda p: len(p.name))],
            ["Hello [PERSON], it is done.", "I told [PERSON] no."],
        )

        # Draft: only the user can mask and restore.
        message = "Işık, is Blorvane ready?\nPriya"
        self.board.write_text(message, encoding="utf-8")
        self.assertEqual(self.agent("mask", "--source", "email")[0], 1)
        self.assertEqual(self.board.read_text(encoding="utf-8"), message)
        code, out = self.user("mask", "--source", "email", question="/ edit)", answer="yes")
        self.assertEqual(code, 0, out)
        masked = self.board.read_text(encoding="utf-8")
        for name in ("Işık", "Blorvane", "Priya"):
            self.assertNotIn(name, masked)
        found = re.fullmatch(
            r"--- Reply \w{8}: text 1 of 1, email ---\n"
            r"(PERSON_\d), is (CUSTOMER_\d) ready\?\n(PERSON_\d)\n--- Reply \w{8}: end ---",
            masked,
        )
        assert found is not None, masked
        me, customer, sender = found.groups()

        self.board.write_text(
            f"Gaps: the date\nAudience: boss\n\nHello {sender},\n{customer} is ready. "
            f"[CONFIRM: the date]\n{me}",
            encoding="utf-8",
        )
        code, out = self.agent("restore")
        self.assertEqual(code, 1)
        self.assertNotIn("Priya", out)
        code, out = self.user("restore")
        self.assertEqual(code, 0, out)
        self.assertEqual(
            self.board.read_text(encoding="utf-8"),
            "Gaps: the date\nAudience: boss\n\nHello Priya,\nBlorvane is ready. "
            "[CONFIRM: the date]\nIşık",
        )
        self.assertEqual(self.agent("log", "verify")[0], 0)

    def test_without_the_package_the_error_names_the_module(self) -> None:
        """The skills tell this case, which needs installation, from every other failure."""
        result = subprocess.run(
            [sys.executable, "-S", "-I", "-m", "luna_app_reply", "profile", "check"],
            capture_output=True,
            encoding="utf-8",
            env=self.env,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("No module named luna_app_reply", result.stderr)


@unittest.skipIf(sys.platform == "win32", "the evaluation does not run on Windows")
class EvaluationTest(unittest.TestCase):
    def test_its_reply_is_ready_and_separate(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            with contextlib.redirect_stdout(None):
                env, folder = drafts.prepare(Path(temp).resolve())
            for start, *args in (
                (
                    ["python", "-EP", "-m", "luna_app_reply"],
                    "consent",
                    "check",
                    "--tool",
                    "claude-code",
                ),
                (["luna-app-reply"], "consent", "check", "--tool", "claude-code"),
                (["luna-app-reply"], "profile", "check"),
            ):
                result = subprocess.run(
                    [*start, *args],
                    capture_output=True,
                    encoding="utf-8",
                    env=env,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(str(folder), result.stdout)

    def test_it_refuses_a_real_reply(self) -> None:
        with tempfile.TemporaryDirectory() as home:
            (Path(home) / ".mybot").mkdir()
            with (
                mock.patch.dict(os.environ, {"HOME": home}),
                mock.patch.object(shutil, "which", return_value="claude"),
                mock.patch.object(sys, "argv", ["eval_drafts.py"]),
                self.assertRaisesRegex(SystemExit, "under this account"),
            ):
                drafts.main()


if __name__ == "__main__":
    unittest.main()
