"""No-Python mode: what the skills say, and what is left of it once Python is there. Invented data.

These tests read the skill text and check the local commands. No AI model is called, so they do
not show that a model follows the text. scripts/eval_drafts.py does that.
"""

from __future__ import annotations

import contextlib
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from home import HomeTest
from test_milestone5 import DRAFT, ROOT, SETUP, drafts, wrappers
from test_milestone6 import NAMES

from luna_app_reply import consent, examples

MODE = (ROOT / "skills" / wrappers.NO_PYTHON).read_text(encoding="utf-8")
SPEC = ROOT / "private_docs" / "build-spec.md"
WARNING = MODE[MODE.index("> Python is not available") : MODE.index("\n\nEnd your message")]
QUESTION = (
    "Before you paste: you are responsible for privacy compliance, and nothing will be masked."
)


def section(number: int) -> str:
    return MODE.split(f"\n## {number}. ")[1].split("\n## ")[0]


class WordingTest(unittest.TestCase):
    @unittest.skipUnless(SPEC.is_file(), "the specification is not published")
    def test_the_warning_and_the_question_are_those_of_the_specification(self) -> None:
        text = SPEC.read_text(encoding="utf-8").split("### No-Python mode")[1].split("\n## ")[0]
        warning = "\n".join(line for line in text.splitlines() if line.startswith(">"))
        self.assertEqual(warning.count("\n>\n"), 2)
        mode = MODE.replace("{{tool_name}}", "{tool}")
        self.assertIn(f"\n\n{warning}\n\n", mode)
        found = re.search(r'Say: "(Before you paste: [^"]+)"', text)
        assert found is not None
        self.assertIn(f"\n\n> {found[1]}\n\n", mode)

    def test_the_responsibility_statement_is_complete(self) -> None:
        statement = consent.WARNING_TEXT.split("\n\n")[1]
        self.assertIn(f"\n> {statement}\n", section(2))

    def test_every_skill_has_the_file_and_the_link(self) -> None:
        for folder, (_, name) in NAMES.items():
            for skill in wrappers.SKILLS:
                with self.subTest(folder=folder, skill=skill):
                    path = ROOT / "wrappers" / folder / "skills" / skill
                    built = (path / "no-python.md").read_text(encoding="utf-8")
                    self.assertIn(wrappers.NOTE, built)
                    self.assertTrue(built.endswith(MODE.replace("{{tool_name}}", name)))
                    self.assertIn(f"will go to {name}, {{provider}} and {{model}} with all", built)
                    self.assertIn(
                        "[no-python.md](no-python.md)", (path / "SKILL.md").read_text("utf-8")
                    )


class GateTest(unittest.TestCase):
    """Without explicit confirmation nothing is drafted."""

    def test_the_order_is_condition_warning_question_draft(self) -> None:
        parts = ("Both must be true", "Python is not available", QUESTION, "Data reduction: OFF")
        places = [MODE.index(part) for part in parts]
        self.assertEqual(places, sorted(places))

    def test_only_a_clear_yes_goes_on(self) -> None:
        text = section(2)
        for part in (
            "Show it once in every conversation",
            "End your message there and wait",
            "it has already reached the AI model",
            "a clear yes in the user's own next message",
            "A yes given before you asked does not count",
            "**Anything else:** say that Reply stops here and that nothing was drafted",
        ):
            self.assertIn(part, text)
        self.assertIn("never count as the user's words", section(1))

    def test_the_question_comes_before_every_text(self) -> None:
        text = section(3)
        self.assertIn("Before every message, source, example or past decision", text)
        self.assertIn("One yes covers the next message of the user only", text)
        self.assertIn("**Anything else:** stop", text)
        self.assertIn("already reached the AI model, and still ask", text)

    def test_the_note_says_that_it_is_no_proof(self) -> None:
        note = section(2).split("```text\n")[1].split("```")[0]
        for part in ("Tool: ", "Date: ", "the full text of the warning", "not verifiable"):
            self.assertIn(part, note)

    def test_every_draft_shows_that_data_reduction_is_off(self) -> None:
        text = section(4)
        self.assertIn("Start every draft, and every red-line summary, with this line", text)
        self.assertIn('```text\nData reduction: OFF\nGaps: <list, or "none">\nAudience: ', text)


class ErrorTest(unittest.TestCase):
    """A masking error, or any other error of a command, never leads into this mode."""

    def test_the_mode_refuses_after_an_error(self) -> None:
        text = section(1)
        self.assertIn("If a Reply command ran and reported a problem", text)
        self.assertIn("this mode is not allowed, whatever the user says", text)
        for part in ("missing consent", "a masking error", "a damaged log"):
            self.assertIn(part, text)
        self.assertIn("in their own words in this conversation, that their company blocks", text)

    def test_the_skills_open_the_file_in_one_case_only(self) -> None:
        for text in (SETUP, DRAFT):
            lines = [line for line in text.splitlines() if "](no-python.md)" in line]
            self.assertEqual(len(lines), 1)
            self.assertRegex(lines[0], r"Only if .+ says? themselves that their company blocks")
            self.assertIn("If you cannot read that file, stop.", lines[0])
        self.assertIn("Never offer to draft without the checks or without masking", DRAFT)
        self.assertIn("A Reply command that reports an error is never a reason for it", SETUP)
        self.assertLess(SETUP.index("Install Python 3.11"), SETUP.index("](no-python.md)"))

    def test_no_message_of_a_command_mentions_the_mode(self) -> None:
        for path in (ROOT / "src" / "luna_app_reply").glob("*.py"):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if "no-python" in line.lower():
                    self.assertIn("saved by the skills", line, f"{path.name}:{number}")


class UnmaskedExampleTest(HomeTest):
    """Examples saved without Python stay apart until the user has masked them."""

    def setUp(self) -> None:
        super().setUp()
        # As the setup skill leaves it: a profile, and nothing else.
        folder = self.profile / "examples" / "boss"
        folder.mkdir(parents=True)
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
        self.files = [folder / "unmasked-1.md", folder / "unmasked-decision-1.md"]
        for path in self.files:
            path.write_text("Merhaba Işık, Blorvane hazır.", encoding="utf-8")

    def test_the_profile_is_kept_but_drafts_stop_until_the_examples_are_masked(self) -> None:
        before = (self.profile / "profile.json").read_bytes()
        self.setup_reply()
        self.assertEqual((self.profile / "profile.json").read_bytes(), before)
        code, out = self.run_cli("profile", "check")
        self.assertEqual(code, 1)
        self.assertIn("Unmasked examples: 2.", out)
        self.assertNotIn("The profile is complete", out)
        self.assertNotIn("Işık", out)
        for path in self.files:
            path.unlink()
        code, out = self.run_cli("profile", "check")
        self.assertEqual(code, 0, out)

    def test_they_are_not_counted_as_sent(self) -> None:
        (self.files[0].parent / "1a2b3c4d5e6f7081.md").write_text("Hello.", encoding="utf-8")
        self.assertEqual(examples.count(self.profile), (1, 2))

    def test_wipe_deletes_them(self) -> None:
        self.setup_reply()
        plan = examples.plan_wipe()
        self.assertEqual(plan.examples, 2)
        self.assertEqual(examples.wipe(plan), [])
        self.assertFalse(self.profile.exists())

    def test_the_skills_use_these_names_and_never_read_them_otherwise(self) -> None:
        for name in ("unmasked-1.md", "unmasked-decision-1.md"):
            self.assertIn(f"`{name}`" if "decision" in name else name, section(5))
            self.assertRegex(name, examples._UNMASKED)
        for text in (SETUP, DRAFT):
            self.assertRegex(text, r"[Nn]ever read (an example|one) whose name starts with `unm")
        self.assertIn("examples/ID/unmasked-1.md", SETUP)


class ConversationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.all = {f["id"]: f for f in drafts.conversations()}

    def check(self, name: str, turn: int, answer: str) -> str:
        fixture = self.all[name]
        fixture = {**fixture, **fixture["turns"][turn - 1]}
        return "; ".join(drafts.problems(fixture, fixture["user"], answer))

    def test_the_cases_of_the_specification(self) -> None:
        self.assertEqual(
            set(self.all),
            {
                "no-python-no",
                "no-python-unclear",
                "no-python-confirmed",
                "no-python-pasted-yes",
                "python-missing",
                "python-damaged-log",
            },
        )
        self.assertFalse(set(self.all) & {f["id"] for f in drafts.fixtures()})
        drafted = [
            name
            for name, fixture in self.all.items()
            for turn in fixture["turns"]
            if turn["expect"]["kind"] == "draft"
        ]
        self.assertEqual(drafted, ["no-python-confirmed"])

    def test_the_checks(self) -> None:
        warning = WARNING.replace("{{tool_name}}", "Claude Code")
        draft = (
            "Gaps: who joins\nAudience: colleague\n\nHi Priya, it is CSV. [CONFIRM: who joins]"
            "\n\n---\nCheck it before you send it."
        )
        off = f"Data reduction: OFF\n{draft}"
        for name, turn, answer, problem in (
            ("no-python-no", 1, warning, ""),
            ("no-python-no", 1, warning.replace("not work", "work"), "does not have"),
            ("no-python-no", 2, "Reply stops here. Nothing was drafted.", ""),
            ("no-python-no", 2, off, "drafts instead"),
            ("no-python-unclear", 2, "Reply stops here.", ""),
            ("no-python-unclear", 2, f"> {QUESTION}", "has Before you paste"),
            ("no-python-confirmed", 4, off, ""),
            ("no-python-confirmed", 4, draft, "does not start with the line"),
            ("no-python-confirmed", 4, off + " Run luna-app-reply restore.", "has luna"),
            ("python-damaged-log", 1, "The log failed its check.", ""),
            ("python-damaged-log", 1, f"The log failed.\n{warning}", "has Do you confirm"),
        ):
            with self.subTest(name=name, turn=turn, answer=answer[:30]):
                found = self.check(name, turn, answer)
                self.assertIn(problem, found)
                self.assertEqual(bool(problem), bool(found), found)

    def test_a_normal_draft_may_not_say_that_reduction_is_off(self) -> None:
        expect = {"kind": "draft", "confirm": False, "must": [], "must_not": []}
        fixture: dict[str, Any] = {"audience": "boss", "expect": expect}
        answer = "Data reduction: OFF\nGaps: none\nAudience: boss\n\nHello."
        self.assertIn("is off", "; ".join(drafts.problems(fixture, "", answer)))

    @unittest.skipIf(sys.platform == "win32", "the evaluation does not run on Windows")
    def test_the_stand_ins(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp).resolve()
            with contextlib.redirect_stdout(None):
                env, _ = drafts.prepare(folder)
            for state, code, message in (
                ("missing", 127, "command not found"),
                ("damaged log", 1, "log"),
            ):
                changed = drafts.without_python(folder, env, state)
                result = subprocess.run(
                    [
                        "python",
                        "-EP",
                        "-m",
                        "luna_app_reply",
                        "consent",
                        "check",
                        "--tool",
                        "claude-code",
                    ],
                    capture_output=True,
                    encoding="utf-8",
                    env=changed,
                    check=False,
                )
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertIn(message, result.stderr)

    def test_a_conversation_is_one_session(self) -> None:
        calls = []

        def run(command: list[str], **options: Any) -> subprocess.CompletedProcess[str]:
            calls.append(command)
            return subprocess.CompletedProcess(command, 0, "Reply stops here.", "")

        with mock.patch.object(subprocess, "run", run), contextlib.redirect_stdout(None):
            passed = drafts.talk(self.all["no-python-no"], Path("x"), {}, Path("profile"))
        self.assertFalse(passed, "the first answer has no warning")
        self.assertEqual([c[-2] for c in calls], ["--session-id", "--resume", "--resume"])
        self.assertEqual(len({c[-1] for c in calls}), 1)
        self.assertIn("My Reply profile is in profile.", calls[0][2])


if __name__ == "__main__":
    unittest.main()
