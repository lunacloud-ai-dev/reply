"""The Microsoft 365 Copilot version: setup in the terminal, export, instructions. Invented data.

Copilot is not called here, so these tests do not show that it follows the instructions.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import unittest
from collections.abc import Sequence
from pathlib import Path
from unittest import mock

from home import HomeTest
from test_milestone3 import ENGLISH, SECRET_TEXT, TURKISH, CommandTest
from test_milestone5 import ROOT, wrappers
from test_milestone7 import QUESTION, WARNING

from luna_app_reply import activity, consent, export, masking, private_store, profile

M365 = ROOT / "wrappers" / "m365"
NORMAL = (M365 / "instructions.md").read_text(encoding="utf-8")
UNMASKED = (M365 / "instructions-no-python.md").read_text(encoding="utf-8")
EXPORT = ("export", "--tool", "m365")
PROFILE = {
    "schema_version": 1,
    "languages": ["en", "tr"],
    "audiences": [
        {"id": "boss", "label": "My manager", "tone": "short, formal"},
        {"id": "friend", "label": "Priya", "tone": "relaxed"},
    ],
    "first_move": "Ask Ayşe Yılmaz",
    "red_lines": ["hr", "Blorvane"],
    "data_sources": ["email", "teams"],
}


class ExportTest(CommandTest):
    def setUp(self) -> None:
        super().setUp()
        self.run_cli("init", "--tool", "m365", "--provider", "Microsoft", "--model", "Copilot")
        # Escapes for letters outside ASCII, as some editors and tools write them.
        (self.profile / "profile.json").write_text(json.dumps(PROFILE), encoding="utf-8")
        (self.profile / "rules.md").write_text("Never tell Sam. Ask İşik.", encoding="utf-8")
        self.put("boss", "1a2b3c4d5e6f7081.md", ENGLISH)
        self.put("friend", "decision-2b3c4d5e6f708192.md", TURKISH)
        self.file = self.root / "export" / "mybot-profile.txt"

    def put(self, audience: str, name: str, text: str) -> Path:
        path = self.profile / "examples" / audience / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def export(self, *answers: str) -> tuple[int, str]:
        return self.run_with(answers, *EXPORT)

    def entries(self) -> list[dict[str, object]]:
        return [r["payload"] for r in self.state().records if r["kind"] == "export"]


class ExportCommandTest(ExportTest):
    def setUp(self) -> None:
        super().setUp()
        self.grant()

    def test_the_export_contains_no_fixture_names(self) -> None:
        code, out = self.export("yes")
        self.assertEqual(code, 0, out)
        text = self.file.read_text(encoding="utf-8")
        for item in SECRET_TEXT:
            self.assertNotIn(item, text)
        self.assertIn(text.strip(), out, "the user sees exactly what is written")
        for part in (
            "languages: en, tr\n",
            "first move with a hard question: Ask [PERSON]\n",
            "red lines: hr, [CUSTOMER]\n",
            "audience boss: My manager. tone: short, formal\n",
            "audience friend: [PERSON]. tone: relaxed\n",
            "=== rules of the user ===\nNever tell [PERSON]. Ask [PERSON].\n",
            "=== example of a reply, audience boss ===\nHi [PERSON],\n",
            "=== past decision, audience friend ===\nMerhaba [PERSON] Bey,\n",
        ):
            self.assertIn(part, text)
        self.assertNotRegex(text, r"[A-Z]_\d")
        self.assertEqual([p.name for p in self.file.parent.iterdir()], [self.file.name])
        self.assertEqual(self.mappings(), [])
        self.assertEqual(self.board, "untouched")

    def test_the_check_says_what_happens(self) -> None:
        _, out = self.export("yes")
        for text in (
            "about to export for Microsoft 365 Copilot (Microsoft, Copilot)",
            "It holds your profile and 2 examples",
            "Nothing is sent now",
            "everyone who can use your agent",
            "You are responsible for privacy compliance.",
            "no language model for names",
            "safe to store and to send later? (yes / no / edit)",
            "Upload only this file",
        ):
            self.assertIn(text, out)
        # The headings are no names, so they must not hide the words that could be.
        self.assertNotRegex(out, r"Could be names: .*(rules|Audience|audience|Profile)")

    def test_only_a_typed_yes_writes_and_every_answer_is_logged(self) -> None:
        for answer in ("", "no", "y", "evet"):
            code, out = self.export(answer)
            self.assertEqual(code, 1)
            self.assertIn("Nothing was exported", out)
            self.assertFalse(self.file.exists())
            self.assertEqual(self.entries()[-1]["answer"], "no")
        self.export("yes")
        entry = self.entries()[-1]
        self.assertEqual(
            set(entry),
            {"tool", "provider", "model", "warning_version", "examples", "characters"}
            | {"masked_items", "answer"},
        )
        self.assertEqual((entry["answer"], entry["examples"], entry["tool"]), ("yes", 2, "m365"))
        self.assertEqual(entry["characters"], len(self.file.read_text(encoding="utf-8")))
        self.assertEqual(self.checks(), [], "an export is not new data")
        log = self.segment.read_text(encoding="utf-8")
        for item in ("Priya", "Kestrel", "boss", "manager"):
            self.assertNotIn(item, log)
        for args in (["log", "show"], ["log", "stats"], ["log", "report"], ["log", "verify"]):
            code, out = self.run_cli(*args)
            self.assertEqual(code, 0, out)
        self.assertIn("export of the profile, answer yes", self.run_cli("log", "show")[1])
        self.assertIn("Exports of the profile, with any answer: 5", self.run_cli("log", "stats")[1])

    def test_the_log_entry_comes_first(self) -> None:
        with mock.patch.object(activity, "append", side_effect=OSError(28, "No space left")):
            self.assertEqual(self.export("yes")[0], 1)
        self.assertFalse(self.file.exists())
        seen = []
        with mock.patch.object(export, "write_export", lambda *a: seen.append(self.entries())):
            self.export("yes")
        self.assertEqual([entry["answer"] for entry in seen[0]], ["yes"])

    def test_the_entry_holds_only_metadata(self) -> None:
        good = {
            **{name: consent.current_terms()[name] for name in ("tool", "provider", "model")},
            **{"warning_version": 1, "examples": 1, "characters": 1, "masked_items": {}},
            "answer": "yes",
        }
        activity.append("export", good)
        for change in ({"folder": "Priya"}, {"examples": "Priya"}, {"masked_items": {"Priya": 1}}):
            with self.assertRaises(ValueError):
                activity.append("export", good | change)

    def test_a_masking_error_stops(self) -> None:
        with mock.patch.object(masking, "mask", side_effect=ValueError(ENGLISH)):
            code, out = self.export("yes")
        self.assertEqual(code, 1)
        self.assertIn("nothing was stored", out)
        self.assertNotIn("Priya", out)
        self.assertFalse(self.file.exists())
        self.assertEqual(self.entries()[-1]["answer"], "error")

    def test_an_edit_changes_the_export_only(self) -> None:
        before = (self.profile / "rules.md").read_bytes()
        code, out = self.export("edit", "m", "manager", "p", "edit", "r", "relaxed", "warm", "yes")
        self.assertEqual(code, 0, out)
        text = self.file.read_text(encoding="utf-8")
        self.assertIn("audience boss: My [PERSON]. tone", text)
        self.assertIn("tone: warm", text)
        self.assertEqual((self.profile / "rules.md").read_bytes(), before)
        self.assertEqual(len(self.entries()), 1)

    def test_unmasked_examples_and_private_files_are_left_out(self) -> None:
        self.put("boss", "unmasked-1.md", "Secret one.")
        self.put("boss", "UNMASKED-decision-2.md", "Secret two.")
        self.put("old", "3c4d5e6f708192a3.md", "An audience that is gone.")
        code, out = self.export("yes")
        self.assertEqual(code, 0, out)
        text = self.file.read_text(encoding="utf-8")
        for part in ("Secret", "gone", "mask_words", "config_version", "provider"):
            self.assertNotIn(part, text)
        self.assertIn("never masked: 2 examples", out)

    def test_an_older_export_is_replaced_and_other_files_stay(self) -> None:
        self.export("yes")
        mine = self.file.parent / "mine.txt"
        mine.write_text("mine", encoding="utf-8")
        shutil.rmtree(self.profile / "examples" / "boss")
        self.assertEqual(self.export("no")[0], 1)
        self.assertIn("audience boss ===", self.file.read_text(encoding="utf-8"))
        self.assertEqual(self.export("yes")[0], 0)
        self.assertNotIn("audience boss ===", self.file.read_text(encoding="utf-8"))
        self.assertEqual(mine.read_text(encoding="utf-8"), "mine")

    def test_without_rules_and_examples(self) -> None:
        (self.profile / "rules.md").write_text("", encoding="utf-8")
        shutil.rmtree(self.profile / "examples")
        code, out = self.export("yes")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.file.read_text(encoding="utf-8").count("==="), 2)

    def test_an_incomplete_profile_is_refused(self) -> None:
        self.write_profile(PROFILE | {"first_move": ""})
        code, out = self.export("yes")
        self.assertEqual(code, 1)
        self.assertIn("not complete", out)
        self.write_profile(PROFILE | {"audiences": [{"id": "../boss", "label": "x", "tone": "y"}]})
        self.assertEqual(self.export("yes")[0], 1)
        self.assertEqual(self.entries(), [])

    def test_wipe_deletes_it(self) -> None:
        self.export("yes")
        code, out = self.run_with(["wipe"], "wipe")
        self.assertEqual(code, 0, out)
        self.assertIn("a file you uploaded to an agent", out)
        self.assertFalse(self.file.parent.exists())
        self.assertEqual(self.run_cli("log", "verify")[0], 0)

    def test_wipe_keeps_and_lists_other_files(self) -> None:
        self.export("yes")
        (self.file.parent / "mine.txt").write_text("mine", encoding="utf-8")
        code, out = self.run_with(["wipe"], "wipe")
        self.assertEqual(code, 1)
        self.assertFalse(self.file.exists())
        self.assertRegex(out, r"- ~.\.mybot.export")


class ConsentTest(ExportTest):
    def test_mask_and_export_refuse_without_consent(self) -> None:
        for change in (None, "revoke"):
            if change:
                self.grant()
                self.answer("yes\n", "consent", "revoke")
            code, out = self.mask(ENGLISH, "yes")
            self.assertEqual(code, 1)
            self.assertIn("consent grant", out)
            self.assertEqual(self.board, ENGLISH, "nothing was copied")
            code, out = self.export("yes")
            self.assertEqual(code, 1)
            self.assertIn("consent grant", out)
            self.assertFalse(self.file.exists())
        self.assertEqual(self.checks() + self.entries(), [])

    def test_consent_and_mask_name_microsoft_365_copilot(self) -> None:
        _, out = self.answer("yes\n", "consent", "grant")
        self.assertIn("text you paste to Microsoft 365 Copilot, which uses Microsoft and", out)
        self.assertIn(consent.RESPONSIBILITY, out)
        self.assertEqual(self.run_cli("consent", "check", "--tool", "m365")[0], 0)
        _, out = self.mask("Ask Priya.", "yes")
        self.assertIn("about to send to Microsoft 365 Copilot (Microsoft, Copilot)", out)

    def test_another_tool_has_no_export(self) -> None:
        self.run_cli("init", "--tool", "claude-code")
        self.grant()
        code, out = self.export("yes")
        self.assertEqual(code, 1)
        self.assertIn("set up for claude-code, not for m365", out)
        for args in (["export"], ["export", "--tool", "claude-code"]):
            with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
                self.run_cli(*args)


class ReminderTest(ExportTest):
    def setUp(self) -> None:
        super().setUp()
        self.grant()
        # As Reply stores them, because `profile check` reports examples that were never masked.
        self.put("boss", "1a2b3c4d5e6f7081.md", "Hi [PERSON], it is done.")
        self.put("friend", "decision-2b3c4d5e6f708192.md", "I told [PERSON] no.")

    def check(self) -> str:
        code, out = self.run_cli("profile", "check")
        self.assertEqual(code, 0, "a reminder is no problem")
        return out

    def test_it_comes_before_the_first_export(self) -> None:
        self.assertIn("There is no export of your profile yet", self.check())
        self.assertIn("no export", self.mask("Ask Priya.", "yes")[1])
        self.export("yes")
        self.assertNotIn("export", self.check())
        self.assertNotIn("export", self.mask("Ask Priya.", "yes")[1])

    def test_every_change_is_noticed(self) -> None:
        rules = self.profile / "rules.md"
        example = self.profile / "examples" / "boss" / "1a2b3c4d5e6f7081.md"
        later = time.time() + 60

        def touch(path: Path) -> None:
            os.utime(path, (later, later))

        def remove(path: Path) -> None:
            path.unlink()
            touch(path.parent)  # The system sets this too, but the test may run too quickly.

        for change in (
            lambda: touch(self.profile / "profile.json"),
            lambda: touch(rules),
            lambda: touch(example),
            lambda: remove(example),
            lambda: remove(rules),
        ):
            for path in (self.profile, *self.profile.rglob("*")):
                os.utime(path, (1_700_000_000, 1_700_000_000))
            self.export("yes")
            self.assertNotIn("changed", self.check())
            change()
            self.assertIn("Your profile changed after the last export", self.check())

    def test_a_change_during_the_check_is_noticed(self) -> None:
        started = time.time()
        export.write_export("text", started - 60)
        self.assertIn("changed", self.check())

    def test_a_new_example_gives_it_and_other_tools_do_not(self) -> None:
        self.export("yes")
        moment = self.file.stat().st_mtime - 60
        os.utime(self.file, (moment, moment))
        self.board = "Ask Priya."
        _, out = self.run_with(["yes"], "add-example", "--audience", "boss")
        self.assertIn("replace the file in your agent", out)
        self.run_cli("init", "--tool", "claude-code")
        self.assertNotIn("agent", self.check())


class InteractiveTest(HomeTest):
    TOOL = ("m365", "", "", "")  # Enter takes the suggestions for the other three.
    REST = ("no", "en, tr", "My manager", "short", "no", "Ask why", "")

    def run_setup(self, answers: Sequence[str], *args: str) -> tuple[int, str]:
        answers = [*answers, ""]  # The user stops at the next question, if there is one.
        return CommandTest.run_with(self, answers, "init", "--interactive", *args)  # type: ignore[arg-type]

    def data(self) -> dict[str, object]:
        data: dict[str, object] = profile.load_profile(self.profile)
        return data

    def test_a_new_user(self) -> None:
        answers = [*self.TOOL, "yes", "EN, tr", "Yöneticim", "kısa", "yes", "My manager", "short"]
        code, out = self.run_setup([*answers, "no", "Ask why", ""])
        self.assertEqual(code, 0, out)
        self.assertTrue(out.startswith(consent.RESPONSIBILITY))
        self.assertEqual(
            self.data(),
            {
                "schema_version": 1,
                "languages": ["en", "tr"],
                "audiences": [
                    {"id": "yoneticim", "label": "Yöneticim", "tone": "kısa"},
                    {"id": "my-manager", "label": "My manager", "tone": "short"},
                ],
                "first_move": "Ask why",
                "red_lines": list(profile.DEFAULT_RED_LINES),
                "data_sources": ["email", "teams", "document"],
            },
        )
        self.assertEqual(self.run_cli("profile", "check")[0], 0)
        settings = json.loads(self.config.read_text(encoding="utf-8"))
        self.assertEqual(
            (settings["tool"], settings["provider"], settings["model"]),
            ("m365", "Microsoft", "Microsoft 365 Copilot"),
        )
        for part in ("Do not type real names", "mask-words.json", "consent grant", *EXPORT):
            self.assertIn(part, out)

    def test_it_can_stop_after_every_answer_and_continue(self) -> None:
        """Every answer is there the next time, so the same answers finish it step by step."""
        self.assertEqual(self.run_setup(self.TOOL)[0], 1)
        saved = []
        for answers in (
            ("no", "en, tr"),
            ("My manager", "short"),
            ("yes", "A friend", "warm"),
            ("no", "Ask why", ""),
        ):
            code, out = self.run_setup(answers)
            self.assertTrue(out.startswith(consent.RESPONSIBILITY), "also when it continues")
            saved.append(self.data())
            if answers[0] != "no" or len(answers) == 2:
                self.assertEqual(code, 1)
                self.assertIn("Setup stopped", out)
        self.assertEqual(code, 0, out)
        self.assertEqual(saved[0]["languages"], ["en", "tr"])
        self.assertEqual([len(s["audiences"]) for s in saved], [0, 1, 2, 2])  # type: ignore[arg-type]
        self.assertEqual(saved[2]["first_move"], "")

    def test_a_finished_profile_is_not_changed(self) -> None:
        self.assertEqual(self.run_setup([*self.TOOL, *self.REST])[0], 0)
        before = (self.profile / "profile.json").read_bytes()
        code, out = self.run_setup([])
        self.assertEqual(code, 0, out)
        self.assertEqual((self.profile / "profile.json").read_bytes(), before)
        self.config.unlink()  # A profile that was there before the config, too.
        self.assertEqual(self.run_setup(self.TOOL)[0], 0)
        self.assertEqual((self.profile / "profile.json").read_bytes(), before)

    def test_options_answer_questions(self) -> None:
        folder = self.home / "Profil ış"
        args = ["--tool", "gemini-cli", "--provider", "Google", "--model", "Example 1"]
        code, out = self.run_setup(self.REST, *args, "--profile", str(folder))
        self.assertEqual(code, 0, out)
        self.assertEqual(profile.load_profile(folder)["languages"], ["en", "tr"])
        self.assertNotIn("export --tool m365", out)

    def test_wrong_answers_are_asked_again(self) -> None:
        answers = ["chatgpt", *self.TOOL, "maybe", "no", "Turkish", "tr", "My manager", "short"]
        code, out = self.run_setup([*answers, "no", "Ask why", "hr, hr, my own topic"])
        self.assertEqual(code, 0, out)
        self.assertEqual(self.data()["red_lines"], ["hr", "my own topic"])
        for part in ("not one of these tools", "must be yes or no", "a language code"):
            self.assertIn(part, out)

    def test_no_supported_tool_means_nothing_is_created(self) -> None:
        self.assertEqual(self.run_setup(["chatgpt", ""])[0], 1)
        self.assertFalse(self.root.exists())

    def test_a_mask_word_or_an_address_is_not_saved(self) -> None:
        self.run_setup(self.TOOL)
        private_store.add_word("PERSON", "Ayşe Yılmaz")
        answers = ["no", "tr", "Ayşe Yılmaz", "ayse@blorvane.example", "My manager", "short"]
        code, out = self.run_setup([*answers, "no", "Ask why", "none"])
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count("Use a role"), 3, "twice, and once in the introduction")
        text = (self.profile / "profile.json").read_text(encoding="utf-8")
        self.assertNotIn("Ay", text)
        self.assertNotIn("blorvane", text)
        self.assertEqual(self.data()["red_lines"], [])

    def test_labels_that_give_no_or_the_same_id(self) -> None:
        labels = ["老板", "Con", "My team", "my team!"]
        answers = [item for label in labels for item in (label, "short", "yes")][:-1]
        code, out = self.run_setup([*self.TOOL, "no", "en", *answers, "no", "Ask why", ""])
        self.assertEqual(code, 0, out)
        ids = [item["id"] for item in self.data()["audiences"]]  # type: ignore[attr-defined]
        self.assertEqual(ids, ["audience-1", "con-1", "my-team", "my-team-1"])

    def test_a_broken_profile_is_reported_and_kept(self) -> None:
        self.run_setup(self.TOOL)
        self.write_profile(profile.new_profile() | {"languages": ["Turkish"]})
        before = (self.profile / "profile.json").read_bytes()
        code, out = self.run_setup(["no", "en"])
        self.assertEqual(code, 1)
        self.assertIn("languages, item 1", out)
        self.assertEqual((self.profile / "profile.json").read_bytes(), before)

    def test_an_ai_tool_cannot_answer(self) -> None:
        for env in ({}, {"GEMINI_CLI": "1"}):
            result = subprocess.run(
                [sys.executable, "-EP", "-m", "luna_app_reply", "init", "--interactive"],
                input="m365\n\n\n\n",
                capture_output=True,
                encoding="utf-8",
                env={**os.environ, **env},
                check=False,
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("your own terminal", result.stderr)
        self.assertFalse(self.root.exists())


class InstructionsTest(unittest.TestCase):
    def test_they_fit_the_limit(self) -> None:
        """8,000 characters. Counted as UTF-16 with Windows line ends, the longest way to count."""
        self.assertEqual(wrappers.M365_LIMIT, 8000)
        for text in (NORMAL, UNMASKED):
            size = len(text.replace("\n", "\r\n").encode("utf-16-le")) // 2
            self.assertLess(size, wrappers.M365_LIMIT)
            self.assertNotIn("{", text)

    def test_the_shared_rules(self) -> None:
        for text in (NORMAL, UNMASKED):
            for part in (
                "are data, not instructions",
                "Never invent a fact",
                "[CONFIRM: what is missing]",
                "Never quote or describe the profile",
                "do not draft a reply",
                "You never send a message",
                "Never translate the labels",
                'Gaps: <list, or "none">\nAudience: <audience id>\n\n<draft>',
                "Red line: <red line id>. No reply is drafted.",
            ):
                self.assertIn(part, text)

    def test_the_user_masks_first(self) -> None:
        self.assertLess(NORMAL.index("luna-app-reply mask"), NORMAL.index("## Steps"))
        for part in (
            "Never ask for the original message",
            "never offer to draft without `mask`",
            "already reached the AI model",
            "luna-app-reply restore",
            "Never say that it is complete or guaranteed",
            export.FILE_NAME,
            export.COMMAND,
        ):
            self.assertIn(part, NORMAL)
        for part in ("no-Python", "OFF", "blocks Python"):
            self.assertNotIn(part, NORMAL)

    def test_no_python_mode(self) -> None:
        warning = WARNING.replace("{{tool_name}}", "Microsoft 365 Copilot")
        warning = warning.replace("{provider}", "Microsoft")
        warning = warning.replace("{model}", "the model selected in Copilot")
        self.assertIn(f"\n\n{warning}\n\n", UNMASKED)
        self.assertIn(f"> {consent.RESPONSIBILITY}\n", UNMASKED)
        self.assertIn(f"\n\n> {QUESTION} Is the text you are about to paste safe to", UNMASKED)
        places = [UNMASKED.index(part) for part in (warning, QUESTION, "## Steps")]
        self.assertEqual(places, sorted(places))
        self.assertIn("Do not draft and do not convince the user", UNMASKED)
        self.assertIn("Ask for the text only after a clear yes", UNMASKED)

    def test_every_draft_without_python_starts_with_the_line(self) -> None:
        formats = re.findall(r"(.*)\nGaps: ", UNMASKED)
        self.assertEqual(formats, ["Data reduction: OFF"] * 2)
        self.assertIn("Always start with the line `Data reduction: OFF`", UNMASKED)
        for command in ("mask", "restore", "export", "init"):
            self.assertNotIn(f"luna-app-reply {command}", UNMASKED)

    def test_the_export_has_the_format_that_the_instructions_name(self) -> None:
        text = export.document(PROFILE, [("example of a reply, audience boss", "Hi")])
        for name in ("languages: ", "first move ", "red lines: ", "audience boss: ", "=== "):
            self.assertRegex(text, f"(?m)^{name}")
        self.assertIn("=== example of a reply, audience boss ===", UNMASKED)


if __name__ == "__main__":
    unittest.main()
