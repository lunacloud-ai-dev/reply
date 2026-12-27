"""Examples, learn, compact and wipe. All names and texts are invented."""

from __future__ import annotations

import argparse
import ast
import json
import os
import shutil
import subprocess
import sys
import unittest
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any
from unittest import mock

from home import without_random
from test_milestone2 import CHECK
from test_milestone3 import ENGLISH, SECRET_TEXT, TURKISH, CommandTest

from luna_app_reply import activity, cli, examples, export, masking, private_store
from luna_app_reply.config import ReplyError

SOURCE = Path(cli.__file__).parent


class ExampleTest(CommandTest):
    def setUp(self) -> None:
        super().setUp()
        path = self.profile / "profile.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        audiences = [
            {"id": name, "label": f"Label {name}", "tone": "short"} for name in ("boss", "friend")
        ]
        self.write_profile(data | {"audiences": audiences})
        self.grant()

    def add(self, text: str, *answers: str, args: Sequence[str] = ()) -> tuple[int, str]:  # type: ignore[override]
        self.board = text
        return self.run_with(answers, "add-example", "--audience", "boss", *args)

    def learn(self, text: str, *answers: str) -> tuple[int, str]:
        self.board = text
        return self.run_with(answers, "learn", "--audience", "boss")

    def stored(self, folder: Path | None = None) -> list[Path]:
        return sorted(p for p in ((folder or self.profile) / "examples").rglob("*") if p.is_file())

    def texts(self) -> list[str]:
        return [path.read_text(encoding="utf-8") for path in self.stored()]


class StoreTest(ExampleTest):
    def test_no_fixture_name_is_stored(self) -> None:
        for text in (ENGLISH, TURKISH):
            for run in (self.add, self.learn):
                code, out = run(text, "yes")
                self.assertEqual(code, 0, out)
                self.assertTrue(any(stored in out for stored in self.texts()))
        self.assertEqual(len(self.stored()), 4)
        for path in self.stored():
            text = path.read_text(encoding="utf-8")
            self.assertRegex(path.name, r"^[0-9a-f]{16}\.md$")
            self.assertEqual(path.parent.name, "boss")
            self.assertIn("[PERSON]", text)
            self.assertNotRegex(text, r"[A-Z]_\d")
            for item in SECRET_TEXT:
                self.assertNotIn(item, text)
        self.assertEqual(self.mappings(), [])
        self.assertEqual(self.board, cli.CLEARED, "nothing is copied, and the original goes")
        self.assertFalse((self.root / "private" / "placeholder-numbers.json").exists())

    def test_the_user_sees_exactly_what_is_stored(self) -> None:
        code, out = self.add("Priya, Sam ve Ayşeye: Kestrel.", "yes")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.texts(), ["[PERSON], [PERSON] ve [PERSON]'ye: [PROJECT]."])

    def test_the_wording_is_about_storing(self) -> None:
        for run in (self.add, self.learn):
            _, out = run("Ask Priya.", "yes")
            for text in (
                "about to store as an example",
                "Nothing is sent now, but claude-code (Anthropic, Example 1) receives it later",
                "You are responsible for privacy compliance.",
                "does not guarantee that all sensitive data is removed",
                "safe to store and to send later? (yes / no / edit)",
                "no language model for names",
                "Stored.",
            ):
                self.assertIn(text, out)
            for text in ("Copied", "copied", "about to send"):
                self.assertNotIn(text, out)

    def test_only_a_typed_yes_stores_and_every_answer_is_logged(self) -> None:
        for run, command in ((self.add, "add-example"), (self.learn, "learn")):
            for answer in ("", "no", "y", "evet"):
                code, out = run(ENGLISH, answer)
                self.assertEqual(code, 1)
                self.assertIn("Nothing was stored", out)
                self.assertEqual(self.checks()[-1]["answer"], "no")
            self.assertEqual(self.stored(), [])
            run("Ask Priya.", "yes")
            entry = self.checks()[-1]
            self.assertEqual(
                (entry["source"], entry["command"], entry["answer"], entry["masked_items"]),
                ("example", command, "yes", {"PERSON": 1}),
            )
            self.assertEqual(entry["characters"], len("Ask [PERSON]."))
            self.stored()[0].unlink()

    def test_nothing_is_stored_if_the_log_fails(self) -> None:
        with mock.patch.object(activity, "append", side_effect=OSError(28, "No space left")):
            self.assertEqual(self.add(ENGLISH, "yes")[0], 1)
        self.assertEqual(self.stored(), [])

    def test_the_log_entry_comes_first(self) -> None:
        seen = []
        with mock.patch.object(examples, "store", lambda *a, **k: seen.append(self.checks())):
            self.add(ENGLISH, "yes")
        self.assertEqual([c["answer"] for c in seen[0]], ["yes"])

    def test_a_masking_error_stops(self) -> None:
        with mock.patch.object(masking, "mask", side_effect=ValueError(ENGLISH)):
            code, out = self.learn(ENGLISH, "yes")
        self.assertEqual(code, 1)
        self.assertIn("nothing was stored", out)
        self.assertNotIn("Priya", out)
        self.assertEqual(self.stored(), [])
        self.assertEqual(self.checks()[-1]["answer"], "error")

    def test_the_audience_must_be_in_the_profile(self) -> None:
        for audience in ("other", "../boss", "..", "", "BOSS", "/tmp", "boss/../../x"):
            with self.subTest(audience=audience):
                self.board = "Ask Priya."
                code, out = self.run_with(["yes"], "add-example", f"--audience={audience}")
                self.assertEqual(code, 1)
                self.assertIn("no such audience", out)
                self.assertNotIn("Label", out)
        data = json.loads((self.profile / "profile.json").read_text(encoding="utf-8"))
        data["audiences"][0]["id"] = "../boss"
        self.write_profile(data)
        code, out = self.run_with(["yes"], "learn", "--audience", "../boss")
        self.assertEqual(code, 1)
        self.assertIn("profile check", out)
        self.assertEqual(self.stored(), [])
        self.assertEqual(self.checks(), [])

    def test_consent_is_needed(self) -> None:
        self.answer("yes\n", "consent", "revoke")
        for run in (self.add, self.learn):
            code, out = run(ENGLISH, "yes")
            self.assertEqual(code, 1)
            self.assertIn("consent grant", out)
        self.assertEqual(self.stored(), [])

    def test_a_decision_is_marked_in_the_file_name(self) -> None:
        code, out = self.add("I told Priya no, because of cost.", "yes", args=["--decision"])
        self.assertEqual(code, 0, out)
        self.assertRegex(self.stored()[0].name, r"^decision-[0-9a-f]{16}\.md$")
        self.assertEqual(self.texts(), ["I told [PERSON] no, because of cost."])

    def test_a_file_name_is_never_kept(self) -> None:
        note = self.home / "Priya.txt"
        note.write_text("Kestrel is late.", encoding="utf-8")
        code, out = self.add("", "yes", args=[str(note)])
        self.assertEqual(code, 0, out)
        self.assertNotIn("Priya", out)
        self.assertEqual(self.texts(), ["[PROJECT] is late."])

    def test_edit_works_on_the_text_as_shown(self) -> None:
        answers = ["edit", "r", "[PERSON] wrote", "Sam's friend Mert wrote"]
        answers += ["edit", "m", "Mert", "p", "edit", "r", "1", "2", "yes"]
        code, out = self.add("Priya wrote 1 file to Priya and [PERSON].", *answers)
        self.assertEqual(code, 0, out)
        self.assertEqual(
            self.texts(), ["[PERSON]'s friend [PERSON] wrote 2 file to [PERSON] and [PERSON]."]
        )
        self.assertEqual([c["answer"] for c in self.checks()], ["yes"], "logged once")
        self.assertEqual(self.mappings(), [])

    def test_a_draft_that_was_not_restored(self) -> None:
        self.learn("Hi PERSON_7, ask Priya.", "yes")
        self.assertEqual(self.texts(), ["Hi [PERSON], ask [PERSON]."])

    def test_a_profile_that_disappears_is_not_started_again(self) -> None:
        shutil.rmtree(self.profile)
        with self.assertRaises(ReplyError):
            examples.store(self.profile, "boss", "text")
        self.assertFalse(self.profile.exists())


# ---- every input path ------------------------------------------------------

# The only functions in Reply that may read outside text or a file, or fill the clipboard. A new
# one fails the test below. If it takes text from the user, that text must become a Review.
READERS = {
    "cli._read_input",  # The one way in for the user's text.
    "config.read_json_object",
    "activity._read_keys",
    "activity._read_head",
    "activity._read_records",
    "activity.read_anchor",
    "activity._write_anchor",  # Opens to append.
    "activity._write_record",  # Opens to append.
    "logview.write_new_file",  # Opens to create.
    "logview.export_zip",  # A buffer in memory.
    "terminal.open_terminal",  # The keyboard.
    "guard.run",  # Counts what it finds in a prompt, and gives the text to nothing else.
    "launcher._write_script",  # Writes the command. It reads nothing.
    "name_model._open",  # The files of the name model, checked by their SHA-256.
    "name_model.install",  # Opens to write.
    "examples.near_duplicates",  # Text that is masked and approved already.
    "examples._sent",  # The same text. Only counts and file names leave it.
    "cli._clear_clipboard",  # Compares the clipboard with a text that was read before.
}
KEYBOARD = {"cli._confirmed", "terminal.Terminal.ask"}
# Restore takes a draft with placeholders and gives the user, not an AI tool, the real names.
NOT_MASKED = {"restore"}


def uses(*names: str) -> set[str]:
    """Return every function in the package that uses one of these names."""
    found = set()

    def visit(node: ast.AST, where: str) -> None:
        for child in ast.iter_child_nodes(node):
            inside = where
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                inside = f"{where}.{child.name}"
            name = getattr(child, "attr", None) or getattr(child, "id", None)
            if name in names:
                found.add(where)
            visit(child, inside)

    for path in SOURCE.glob("*.py"):
        visit(ast.parse(path.read_text(encoding="utf-8")), path.stem)
    return found


def commands(
    parser: argparse.ArgumentParser, name: tuple[str, ...] = ()
) -> Iterator[tuple[tuple[str, ...], argparse.ArgumentParser]]:
    groups = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    if not groups:
        yield name, parser
    for group in groups:
        for child, inner in group.choices.items():
            yield from commands(inner, (*name, child))


class InputPathTest(ExampleTest):
    raw: Sequence[Path] = ()

    def test_text_has_one_way_in_and_one_way_through(self) -> None:
        self.assertEqual(
            uses("read_clipboard", "read_text", "read_bytes", "open", "buffer", "readlines"),
            READERS,
        )
        self.assertEqual(uses("input", "readline"), KEYBOARD)
        self.assertEqual(uses("_read_input"), {"cli._read_parts", "cli._restore"})
        # What `_read_parts` returns goes into a Review, and only a Review masks.
        self.assertEqual(uses("_read_parts"), uses("Review"))
        # `_export` joins texts from `_read_parts` with the profile, and gives them to a Review.
        self.assertEqual(
            uses("Part"),
            {"cli._read_parts", "cli._export", "review.Review", "review.Review._edit"},
        )
        parser_only = {"cli._add_masking"}  # A variable with the same name.
        self.assertEqual(uses("mask") - parser_only, {"review.Review._mask"})
        # What leaves is the clipboard, a stored example or an export.
        self.assertEqual(uses("write_clipboard"), {"cli._copy", "cli._clear_clipboard"})
        self.assertEqual(uses("_copy"), {"cli._mask", "cli._restore"})
        self.assertEqual(uses("store"), {"cli._store_example", "cli._store_example.store"})
        self.assertEqual(uses("write_export"), {"cli._export"})

    def inputs(self, parser: argparse.ArgumentParser) -> Iterator[list[str]]:
        """Return arguments that reach every input of a command, whatever it is called."""
        (self.home / "note.txt").write_text(ENGLISH, encoding="utf-8", newline="\r\n")
        required: list[str] = []
        optional: list[list[str]] = [[]]
        for action in parser._actions:
            if action.nargs == 0:
                continue
            value = "note.txt"
            if action.dest == "audience":
                value = "boss"
            elif action.choices:
                value = str(next(iter(action.choices)))
            elif action.type is not None:
                value = "1"
            words = [*action.option_strings[-1:], value]
            if action.required and action.option_strings:
                required += words
            else:
                optional.append(words)
        for words in optional:
            yield required + words

    def everything_written(self) -> str:
        parts = [self.board]
        for path in self.home.rglob("*"):
            # The word list and the mappings are the places where names belong. `raw` are the
            # files that this test fills with names itself.
            places = {"note.txt", "mask-words.json", "mappings"}
            if path.is_file() and path not in self.raw and not places & {*path.parts}:
                name = str(path.relative_to(self.home))
                parts.append(name + path.read_text(encoding="utf-8", errors="replace"))
        return without_random("\n".join(parts))

    def test_every_command_masks_its_input_or_stops(self) -> None:
        """Runs every command there is, also ones added later, with text in every input."""
        path = self.profile / "profile.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        # Names in every file that `export` reads. The JSON hides the letters of TURKISH in escapes.
        example = self.profile / "examples" / "boss" / "0123456789abcdef.md"
        self.raw = [path, self.profile / "rules.md", example]
        example.parent.mkdir(parents=True)
        example.write_text(ENGLISH, encoding="utf-8", newline="\r\n")
        self.raw[1].write_text(TURKISH, encoding="utf-8", newline="\r\n")
        audiences = [{"id": "boss", "label": "Priya", "tone": "Kestrel"}]
        data |= {"data_sources": ["email", "teams", "document"], "languages": ["en"]}
        data |= {"audiences": audiences, "first_move": "Ask Ayşe Yılmaz."}
        path.write_text(json.dumps(data), encoding="utf-8")
        self.run_cli("init", "--tool", "m365")
        self.grant()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.home)
        backup = self.home.parent / "backup"
        shutil.copytree(self.root, backup)
        real_read, real_mask = cli._read_input, masking.mask
        masked_commands = set()

        for name, parser in commands(cli._parser()):
            for args in self.inputs(parser):
                for fails in (False, True):
                    read: list[str] = []
                    masked: list[str] = []

                    def reading(path: str | None, read: list[str] = read) -> str:
                        read.append(real_read(path))
                        return read[-1]

                    def masking_it(
                        texts: Sequence[str],
                        *rest: Any,
                        masked: list[str] = masked,
                        fails: bool = fails,
                    ) -> masking.Masked:
                        masked += texts
                        if fails:
                            raise ValueError(ENGLISH)
                        return real_mask(texts, *rest)

                    self.board = ENGLISH
                    answers = ["yes"] * 9
                    if "--source" in parser._option_string_actions and "--source" not in args:
                        answers.insert(0, "email")
                    with (
                        self.subTest(command=" ".join(name), args=args, fails=fails),
                        mock.patch.object(cli, "_read_input", reading),
                        mock.patch.object(masking, "mask", masking_it),
                        mock.patch.object(cli, "_require_terminal"),
                        mock.patch("builtins.input", return_value="yes"),
                    ):
                        code, out = self.run_with(answers, *name, *args)
                        written = self.everything_written().replace(ENGLISH, "", 1)
                        if not {*name} & NOT_MASKED:
                            if name == ("export",) and read:
                                self.assertEqual(len(masked), 1)
                                self.assertIn("Ayşe Yılmaz", masked[0], "also the profile")
                                for text in read:
                                    self.assertIn(text, masked[0])
                            else:
                                self.assertEqual(read, masked, "all text that is read is masked")
                            for item in SECRET_TEXT:
                                self.assertNotIn(item, written)
                                self.assertNotIn(item, without_random(out))
                        if read and name[0] not in NOT_MASKED:
                            masked_commands.add(name[0])
                            self.assertEqual(code, 1 if fails else 0, out)
                            self.assertEqual(bool(self.mappings()), name == ("mask",) and not fails)
                            if fails:
                                # What came from the clipboard must not stay there.
                                from_file = args[-1:] == ["note.txt"] and "--document" not in args
                                untouched = from_file or name == ("export",)
                                left = ENGLISH if untouched else cli.CLEARED
                                self.assertEqual(self.board, left)
                                self.assertEqual(self.stored(), [example])
                                self.assertFalse(export.path().exists())
                                self.assertNotIn("self-redacted", out)
                                last = self.state().records[-1]
                                own = "export" if name == ("export",) else "data_check"
                                self.assertEqual(last["kind"], own)
                                self.assertEqual(last["payload"]["answer"], "error")
                    shutil.rmtree(self.root)
                    shutil.copytree(backup, self.root)
        self.assertEqual(masked_commands, {*activity.CHECK_COMMANDS, "export"})

    def test_ai_tools_cannot_run_the_new_commands(self) -> None:
        self.add("Ask Priya.", "yes")
        before = self.everything_written()
        for args in (
            ["add-example", "--audience", "boss", "-"],
            ["learn", "--audience", "boss", "-"],
            ["compact"],
            ["export", "--tool", "m365"],
            ["wipe"],
        ):
            result = subprocess.run(
                [sys.executable, "-EP", "-m", "luna_app_reply", *args],
                input="wipe\nPriya\nyes\n",
                capture_output=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("your own terminal", result.stderr)
            self.assertNotIn("Priya", result.stdout + result.stderr)
        self.assertEqual(self.everything_written(), before)


class CompactTest(ExampleTest):
    LONG = "Thanks for the update. I will read the plan today and send my comments by {} evening."

    def put(self, text: str, audience: str = "boss", *, decision: bool = False) -> Path:
        before = set(self.stored())
        examples.store(self.profile, audience, text, decision=decision)
        (path,) = set(self.stored()) - before
        stamp = 1_700_000_000 + len(before)
        os.utime(path, (stamp, stamp))
        return path

    def test_the_older_one_goes_only_after_a_yes(self) -> None:
        older = self.put(self.LONG.format("Monday"))
        newer = self.put(self.LONG.format("Tuesday") + "\nIşık")
        self.put("Something else entirely, about lunch.")
        for answer in ("no", "", "stop", "y"):
            code, out = self.run_with([answer], "compact")
            self.assertEqual(code, 0)
            self.assertIn("Examples removed: 0.", out)
            self.assertEqual(len(self.stored()), 3)
        code, out = self.run_with(["yes"], "compact")
        self.assertEqual(code, 0)
        self.assertLess(out.index("Monday"), out.index("Tuesday"))
        self.assertIn("Examples removed: 1.", out)
        self.assertFalse(older.exists())
        self.assertTrue(newer.exists())
        self.assertIn("no near-duplicates", self.run_with([], "compact")[1])

    def test_one_of_a_group_always_stays(self) -> None:
        paths = [self.put(self.LONG.format("Monday")) for _ in range(4)]
        self.run_with(["yes"] * 3, "compact")
        self.assertEqual(self.stored(), [paths[-1]])

    def test_audiences_decisions_and_other_files_are_apart(self) -> None:
        text = self.LONG.format("Monday")
        self.put(text)
        self.put(text, "friend")
        self.put(text, decision=True)
        (self.profile / "examples" / "boss" / "mine.md").write_text(text, encoding="utf-8")
        self.assertIn("no near-duplicates", self.run_with([], "compact")[1])


class WipeTest(ExampleTest):
    def setUp(self) -> None:
        super().setUp()
        self.add("Ask Priya.", "yes")
        self.mask("Ask Priya.", "yes")
        (self.profile / "rules.md").write_text("Be short.", encoding="utf-8")

    def wipe(self, answer: str = "wipe") -> tuple[int, str]:
        return self.run_with([answer], "wipe")

    def names(self) -> set[str]:
        """Everything under ~/.mybot except the log and its keys."""
        return {
            path.relative_to(self.root).as_posix()
            for path in self.root.rglob("*")
            if path.relative_to(self.root).parts[0] != "log"
            and path.relative_to(self.root).parts[:2] != ("private", "log")
        }

    def assert_verifies(self) -> None:
        code, out = self.run_cli("log", "verify")
        self.assertEqual(code, 0, out)

    def test_it_deletes_all_but_the_log(self) -> None:
        anchor = self.home / "anchor.jsonl"
        self.assertEqual(self.run_cli("log", "anchor", "set", "--file", str(anchor))[0], 0)
        (self.root / "private" / ".mybot-x.tmp").write_text("Priya", encoding="utf-8")
        before = self.state().records
        code, out = self.wipe()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.names(), {"private", "private/.lock"})
        self.assert_verifies()
        state = self.state()
        self.assertEqual(state.records[:-1], before)
        self.assertEqual(state.records[-1]["kind"], "wipe")
        self.assertEqual(state.records[-1]["payload"], {"examples": 1, "mappings": 1})
        self.assertEqual(state.anchor, str(anchor))
        self.assertIn('"seq":%d' % state.seq, anchor.read_text(encoding="utf-8").splitlines()[-1])
        self.assertIn("deletion of all user data", self.run_cli("log", "show")[1])
        for args in (["log", "report"], ["log", "stats"], ["log", "show", "--json"]):
            self.assertEqual(self.run_cli(*args)[0], 0)

    def test_the_log_still_verifies_after_a_new_start(self) -> None:
        self.wipe()
        records = self.state().records
        self.setup_reply()
        self.assertEqual(self.state().records, records)
        self.assert_verifies()
        self.assertEqual(self.stored(), [])
        self.assertEqual(private_store.load_words(), [])
        code, out = self.run_cli(*CHECK)
        self.assertEqual(code, 1, "consent from before the wipe is over")
        self.assertIn("consent grant", out)
        self.grant()
        self.assertEqual(self.run_cli(*CHECK)[0], 0)
        self.assert_verifies()

    def test_only_the_typed_word_deletes(self) -> None:
        before = self.names()
        for answer in ("", "no", "yes", "y", "wipe it"):
            code, out = self.wipe(answer)
            self.assertEqual(code, 1)
            self.assertIn("Nothing was deleted", out)
        self.assertEqual(self.names(), before)
        self.assertNotIn("wipe", [r["kind"] for r in self.state().records])
        self.assertEqual(self.wipe("WİPE")[0], 0)

    def test_a_moved_profile_keeps_other_files(self) -> None:
        folder = self.home / "Belgeler ış"
        shutil.copytree(self.profile, folder)  # A copy: the old one is still there.
        self.assertEqual(self.run_cli("init", "--profile", str(folder))[0], 0)
        mine = [
            folder / "diary.md",
            folder / "photos" / "a.jpg",
            folder / "examples" / "boss" / "mine.md",
            folder / "examples" / "0123456789abcdef.md",
        ]
        for path in mine:
            path.parent.mkdir(exist_ok=True)
            path.write_text("mine", encoding="utf-8")
        code, out = self.wipe()
        self.assertEqual(code, 1, "the examples folder is still there")
        self.assertIn("Not everything is deleted", out)
        self.assertNotIn("diary", out)
        self.assertEqual(sorted(p for p in folder.rglob("*") if p.is_file()), sorted(mine))
        self.assertFalse(self.profile.exists())
        self.assertFalse(self.config.exists())

    def test_a_folder_without_a_profile_is_not_touched(self) -> None:
        folder = self.home / "moved"
        shutil.move(self.profile, folder)
        self.run_cli("init", "--profile", str(folder))
        (folder / "profile.json").unlink()
        code, out = self.wipe()
        self.assertEqual(code, 0, out)
        self.assertIn("There is no Reply profile in ~", out)
        self.assertTrue((folder / "rules.md").exists())

    def test_links_are_not_followed(self) -> None:
        outside = self.home / "outside"
        outside.mkdir()
        target = outside / "0123456789abcdef.md"
        target.write_text("mine", encoding="utf-8")
        words = self.home / "words.json"
        shutil.move(self.root / "private" / "mask-words.json", words)
        try:
            (self.profile / "examples" / "friend").symlink_to(outside, target_is_directory=True)
            (self.root / "private" / "mask-words.json").symlink_to(words)
        except OSError:
            self.skipTest("this system does not allow links")
        code, out = self.wipe()
        self.assertEqual(code, 1)
        self.assertTrue(target.exists())
        self.assertTrue(words.exists())
        self.assertIn("mask-words.json", out)
        self.assertEqual(
            self.names(),
            {
                "private",
                "private/.lock",
                "private/mask-words.json",
                "profile",
                "profile/examples",
                "profile/examples/friend",
            },
        )
        self.assert_verifies()

    def test_a_wipe_that_stops_halfway_can_be_repeated(self) -> None:
        folder = self.home / "moved"
        shutil.move(self.profile, folder)
        self.run_cli("init", "--profile", str(folder))
        total = len(examples.plan_wipe().files)
        real = examples._delete
        for number in range(total):
            done = 0

            def failing(path: Path, number: int = number) -> bool:
                nonlocal done
                done += 1
                if done > 1:
                    raise KeyboardInterrupt  # The first file goes, then the user stops it.
                return real(path)

            with self.subTest(number=number):
                with mock.patch.object(examples, "_delete", failing):
                    self.assertEqual(self.wipe()[0], 1)
                self.assertTrue(self.config.exists(), "it still says where the profile is")
                self.assertEqual(len(examples.plan_wipe().files), total - number - 1)
        self.assertEqual(self.wipe()[0], 0)
        self.assertEqual([p for p in folder.rglob("*") if p.is_file()], [])
        self.assertEqual(self.names(), {"private", "private/.lock"})
        self.assert_verifies()
        self.assertIn("nothing to delete", self.wipe()[1])

    def test_a_file_in_use_is_reported_and_the_config_stays(self) -> None:
        real = examples._delete
        with mock.patch.object(
            examples, "_delete", lambda path: path.name != "rules.md" and real(path)
        ):
            code, out = self.wipe()
        self.assertEqual(code, 1)
        self.assertIn("rules.md", out)
        self.assertTrue(self.config.exists())
        self.assertEqual(self.mappings(), [])

    def test_a_broken_config_does_not_stop_it(self) -> None:
        for text in ("{broken", '{"config_version": 1}', None):
            with self.subTest(text=text):
                if text is None:
                    self.config.unlink()
                else:
                    self.config.write_text(text, encoding="utf-8")
                _, out = self.wipe("no")
                self.assertIn("cannot read from config.json where your profile is", out)
        self.assertEqual(self.wipe()[0], 0)
        self.assertEqual(self.names(), {"private", "private/.lock"})

    def test_a_config_with_another_problem_still_gives_the_folder(self) -> None:
        folder = self.home / "moved"
        shutil.move(self.profile, folder)
        self.config.write_text(json.dumps({"profile_path": str(folder)}), encoding="utf-8")
        self.assertEqual(self.wipe()[0], 0)
        self.assertEqual(self.stored(folder), [])

    def test_a_damaged_log_is_kept_and_the_wipe_is_in_a_new_one(self) -> None:
        damaged = self.lines()[1:]
        self.segment.write_bytes(b"".join(damaged))
        code, out = self.wipe()
        self.assertEqual(code, 0, out)
        self.assertIn("this wipe starts a new one", out)
        self.assertEqual(self.lines(), damaged)
        state = self.state()
        self.assertEqual(state.number, 2)
        self.assertEqual([r["kind"] for r in state.records], ["new_log", "wipe"])
        self.setup_reply()
        self.assert_verifies()

    def test_nothing_is_deleted_if_the_log_cannot_be_written(self) -> None:
        before = self.names()
        with mock.patch.object(activity, "append", side_effect=OSError(28, "No space left")):
            code, out = self.wipe()
        self.assertEqual(code, 1)
        self.assertIn("Nothing was deleted", out)
        self.assertEqual(self.names(), before)

    def test_the_entry_holds_only_numbers(self) -> None:
        for payload in (
            {"examples": 1},
            {"examples": 1, "mappings": "Priya"},
            {"examples": 1, "mappings": 1, "folder": "Priya"},
        ):
            with self.assertRaises(ValueError):
                activity.append("wipe", payload)

    def test_no_setup_means_nothing_is_created(self) -> None:
        shutil.rmtree(self.root)
        code, out = self.wipe()
        self.assertEqual(code, 0)
        self.assertIn("nothing to delete", out)
        self.assertFalse(self.root.exists())


if __name__ == "__main__":
    unittest.main()
