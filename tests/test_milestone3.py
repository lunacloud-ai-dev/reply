"""Masking, the check before every send, and restore. All names and numbers are invented."""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import unittest
from collections.abc import Iterator, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest import mock

from home import without_random
from test_milestone2 import LogTest

from luna_app_reply import activity, cli, masking, private_store, terminal
from luna_app_reply.masking import RuleNames, Word
from luna_app_reply.vendor.promptsuite import clipboard

ENGLISH = """Hi Tarkan,

Priya from Blorvane asked about Kestrel. Call her on +44 20 7946 0958 or
write to priya@blorvane.example. Priya's notes: https://blorvane.example/kestrel?id=7.

Sam"""
TURKISH = """Merhaba Tarkan Bey,

Ayşe Yılmaz dün Blorvane'ye gitti. Işık'ın telefonu 0532 123 45 67, IBAN'ı
TR33 0006 1005 1978 6457 8413 26. Çağrı ve Gökçe'den haber yok, Ayşe bakıyor.

Şule Öztürk"""
WORDS: dict[str, Any] = {
    "mask_words_version": 1,
    "PERSON": ["Priya", "Sam", "Ayşe Yılmaz", "Işık", "Çağrı", "Gökçe", "Şule Öztürk"],
    "ORGANIZATION": [],
    "CUSTOMER": ["Blorvane"],
    "PROJECT": ["Kestrel"],
    "exact": [],
}
# Everything in the two messages that must never leave the computer or reach the log.
SECRET_TEXT = (
    "Tarkan Priya Blorvane blorvane Kestrel kestrel Sam 7946 Ayşe Yılmaz Işık 0532 TR33 Çağrı "
    "Gökçe Şule Öztürk"
).split()


def counter() -> masking.Allocate:
    last: dict[str, int] = {}

    def allocate(labels: Sequence[str]) -> list[int]:
        numbers = []
        for label in labels:
            last[label] = last.get(label, 0) + 1
            numbers.append(last[label])
        return numbers

    return allocate


def mask(*texts: str, words: Sequence[Word] = ()) -> masking.Masked:
    return masking.mask(texts, words, counter(), {}, RuleNames())


class DetectionTest(unittest.TestCase):
    def assert_masked(self, text: str, expected: str, *words: Word) -> None:
        self.assertEqual(mask(text, words=words).texts, [expected])

    def test_patterns(self) -> None:
        for label, items in {
            "PHONE": [
                "0532 123 45 67",
                "+90 532 123 45 67",
                "0090 532 123 45 67",
                "(0532) 123 45 67",
                "0 (532) 123 4567",
                "05321234567",
                "5321234567",
                "532 123 45 67",
                "0532-123-45-67",
                "0532.123.45.67",
                "0532\u00a0123\u00a045\u00a067",
                "0212 555 12 34",
                "212 555 12 34",
                "0850 555 12 34",
                "444 1 234",
                "+44 20 7946 0958",
                "020 7946 0958",
                "(212) 555-0123",
            ],
            "NATIONAL_ID": ["10000000146", "100 000 001 46", "078-05-1120"],
            "IBAN": [
                "TR330006100519786457841326",
                "TR33 0006 1005 1978 6457 8413 26",
                "tr33 0006 1005 1978 6457 8413 26",
                "TR99 0006 1005 1978 6457 8413 26",
                "DE89 3704 0044 0532 0130 00",
            ],
            "CARD": ["4111 1111 1111 1111", "4111-1111-1111-1111"],
            "EMAIL": ["ayse@ornek.example", "ayşe.yılmaz@örnek.com.tr", "a+b@x.co"],
            "URL": [
                "https://ornek.example/a?b=1",
                "www.ornek.example",
                "ornek.com.tr/yol",
                "msteams://call/7",
            ],
            "IP_ADDRESS": ["10.0.0.5"],
            "SECRET": ["şifre: Abc123!", "Parola = gizli", "password=hunter2hunter2"],
        }.items():
            for item in items:
                for before, after in (("Bak ", " tamam"), ("(", ")"), ("", "")):
                    with self.subTest(item=item):
                        result = mask(before + item + after)
                        if label == "SECRET" and after == ")":
                            self.assertNotIn(item, result.texts[0])
                        else:
                            self.assertEqual(result.texts, [f"{before}{label}_1{after}"])

    def test_ordinary_numbers_stay(self) -> None:
        text = "22.12.2026, 14:30, 1.250.000,50 TL, %20, madde 3.2.1, 12345678901, 2026-12-22."
        self.assert_masked(text, text)

    def test_suffix_after_a_number_or_address_stays(self) -> None:
        self.assert_masked("0532 123 45 67'den ara", "PHONE_1'den ara")
        self.assert_masked("ornek.com'da ve a@ornek.com'a", "URL_1'da ve EMAIL_1'a")

    def test_an_iban_does_not_swallow_the_next_word(self) -> None:
        self.assert_masked("DE89 3704 0044 0532 0130 00 ACIL", "IBAN_1 ACIL")

    def test_mask_words_ignore_case_accents_and_spacing(self) -> None:
        word = Word("PERSON", "Işıl Çağrı")
        for text in (
            "Işıl Çağrı",
            "IŞIL ÇAĞRI",
            "ışıl çağrı",
            "Isil Cagri",
            "isil  cagri",
            "Işıl\nÇağrı",
            "Is\u0327\u0131l C\u0327ag\u0306r\u0131",
            "Işıl\u00a0Çağrı",
            "Iş\u200bıl Çağ\u00adrı",
        ):
            with self.subTest(text=ascii(text)):
                self.assert_masked(text, "PERSON_1", word)
        self.assert_masked(
            "İpek, ipek, IPEK, i\u0307pek", "PERSON_1, " * 3 + "PERSON_1", Word("PERSON", "İpek")
        )

    def test_first_and_last_names_are_found_alone(self) -> None:
        self.assert_masked(
            "Ayşe Yılmaz, Ayşe ve Yılmaz",
            "PERSON_1, PERSON_2 ve PERSON_3",
            Word("PERSON", "Ayşe Yılmaz"),
        )

    def test_a_word_inside_a_longer_word_is_reported(self) -> None:
        result = mask("BlorvaneCRM blorvane_plan", words=[Word("CUSTOMER", "Blorvane")])
        self.assertEqual(result.texts, ["BlorvaneCRM CUSTOMER_1_plan"])
        self.assertEqual(result.leftovers, ["BlorvaneCRM"])

    def test_turkish_suffixes(self) -> None:
        for text, expected in {
            "Ayşe'ye": "PERSON_1'ye",
            "Ayşe’nin": "PERSON_1’nin",
            "AYŞE'YE": "PERSON_1'YE",
            "Ayşeye": "PERSON_1'ye",
            "ayşenin": "PERSON_1'nin",
            "Ayşeden": "PERSON_1'den",
            "Ayşelere": "PERSON_1'lere",
            "Ayşeciğim": "PERSON_1'ciğim",
            "Ayşegül": "Ayşegül",
        }.items():
            with self.subTest(text=text):
                self.assert_masked(text, expected, Word("PERSON", "Ayşe"))

    def test_short_and_exact_words(self) -> None:
        self.assert_masked(
            "Şen geldi, sen gel. Sen de.", "PERSON_1 geldi, sen gel. Sen de.", Word("PERSON", "Şen")
        )
        self.assert_masked(
            "Can, can you ask Can'a?",
            "PERSON_1, can you ask PERSON_1'a?",
            Word("PERSON", "Can", exact=True),
        )

    def test_the_users_label_wins(self) -> None:
        self.assert_masked(
            "Dear Priya,\nPriya", "Dear CUSTOMER_1,\nCUSTOMER_1", Word("CUSTOMER", "Priya")
        )

    def test_overlapping_items_leave_nothing_readable(self) -> None:
        words = [Word("CUSTOMER", "Blorvane Kestrel"), Word("PROJECT", "Kestrel Plan")]
        self.assert_masked("Blorvane Kestrel Plan", "CUSTOMER_1", *words)

    def test_greetings_titles_and_companies(self) -> None:
        for text, expected in {
            "Merhaba Ayşe,": "Merhaba PERSON_1,",
            "Merhaba Ayşe Hanım,": "Merhaba PERSON_1 Hanım,",
            "Dün Ayşe Yılmaz Hanım'ı gördüm": "Dün PERSON_1 Hanım'ı gördüm",
            "Sayın Yılmaz'ın notu": "Sayın PERSON_1'ın notu",
            "Hi Priya,\nThanks Priya": "Hi PERSON_1,\nThanks PERSON_1",
            "Ask Dr. O'Brien": "Ask Dr. PERSON_1",
            "Acme Ltd. ve Zorva A.Ş.": "ORGANIZATION_1 Ltd. ve ORGANIZATION_2 A.Ş.",
            "Merhaba ekip,": "Merhaba ekip,",
            "Hi all,": "Hi all,",
            "It works as planned": "It works as planned",
        }.items():
            with self.subTest(text=text):
                self.assert_masked(text, expected)

    def test_possible_names_are_listed(self) -> None:
        result = mask("Yesterday Tom met Zeynep on Monday. Then we left.\n\nThanks,\nMert")
        self.assertEqual(masking.possible_names(result.texts), ["Tom", "Zeynep", "Mert"])

    def test_hidden_characters_are_removed(self) -> None:
        hidden = "a\x1b[8mb\x07c\u202ed\U000e0041e\rf\x00"
        self.assertEqual(masking.clean(hidden), "a[8mbcde\nf")

    def test_long_text_is_quick(self) -> None:
        start = time.monotonic()
        for piece in ("a", "1 ", "a.", "Aa ", "token_", "a@", "+1 "):
            mask(piece * 5000, words=[Word("PERSON", "Ayşe Yılmaz")])
        self.assertLess(time.monotonic() - start, 20)


class RestoreTextTest(unittest.TestCase):
    NAMES = {
        "CUSTOMER_1": "Blorvane",
        "CUSTOMER_10": "Zorva",
        "PERSON_1": "PERSON_2",
        "PERSON_2": "Işık",
    }

    def restored(self, text: str) -> str:
        return masking.restore(text, self.NAMES).text

    def test_numbers_and_names_are_not_mixed_up(self) -> None:
        self.assertEqual(self.restored("CUSTOMER_10 CUSTOMER_1"), "Zorva Blorvane")
        self.assertEqual(self.restored("PERSON_1 PERSON_2"), "PERSON_2 Işık")

    def test_what_ai_tools_do_to_placeholders(self) -> None:
        for text in (
            "PERSON\\_2",
            "Person_2",
            "person_2",
            "PERSİON_2".replace("İ", ""),
            "**PERSON_2**",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.restored(text).strip("*"), "Işık")
        self.assertEqual(self.restored("_PERSON_2_"), "_Işık_")

    def test_suffix_spots(self) -> None:
        result = masking.restore("CUSTOMER_1'e\nPERSON_2’in CUSTOMER_1's\nPERSON_2e", self.NAMES)
        self.assertEqual(result.text, "Blorvane'e\nIşık’in Blorvane's\nIşık'e")
        self.assertEqual(result.spots, [(1, "Blorvane'e"), (2, "Işık’in"), (3, "Işık'e")])

    def test_unknown_placeholders_stay(self) -> None:
        result = masking.restore("PERSON_2 PERSON_99", self.NAMES)
        self.assertEqual((result.text, result.unknown), ("Işık PERSON_99", ["PERSON_99"]))


class FakeTerminal(terminal.Terminal):
    def __init__(self, answers: Sequence[str]) -> None:
        self.answers = list(answers)
        self._marks = False

    def ask(self, question: str) -> str:
        print(question)
        return self.answers.pop(0)


class CommandTest(LogTest):
    def setUp(self) -> None:
        super().setUp()
        self.board = "untouched"
        self.write_words(WORDS)
        for name, fake in (("read", lambda: self.board), ("write", self.copy)):
            patch = mock.patch.object(clipboard, f"{name}_clipboard", fake)
            patch.start()
            self.addCleanup(patch.stop)

    def copy(self, text: str) -> None:
        self.board = text

    def write_words(self, data: object) -> None:
        text = json.dumps(data, ensure_ascii=False)
        (self.root / "private" / "mask-words.json").write_text(text, encoding="utf-8")

    def run_with(self, answers: Sequence[str], *args: str) -> tuple[int, str]:
        @contextlib.contextmanager
        def fake() -> Iterator[terminal.Terminal]:
            yield FakeTerminal(answers)

        with (
            mock.patch.object(terminal, "open_terminal", fake),
            mock.patch("sys.stdin", mock.Mock(isatty=lambda: True)),
        ):
            return self.run_cli(*args)

    def mask(self, text: str, *answers: str, args: Sequence[str] = ()) -> tuple[int, str]:
        self.board = text
        return self.run_with(answers, "mask", "--source", "email", *args)

    def restore(self, text: str, *answers: str) -> tuple[int, str]:
        self.board = text
        return self.run_with(answers, "restore")

    def copied(self) -> str:
        """Return the one text that was copied, without the lines around it."""
        found = FRAME.fullmatch(self.board)
        assert found is not None, self.board
        return found["text"]

    def mappings(self) -> list[Path]:
        return list((self.root / "private" / "mappings").glob("*"))

    def checks(self) -> list[dict[str, Any]]:
        return [r["payload"] for r in self.state().records if r["kind"] == "data_check"]


# The lines around a text, with the same code at both ends.
FRAME = re.compile(
    r"--- Reply (?P<code>[0-9a-f]{8}): text 1 of 1, \w+ ---\n(?P<text>.*)\n"
    r"--- Reply (?P=code): end ---",
    re.S,
)


class MaskCommandTest(CommandTest):
    def setUp(self) -> None:
        super().setUp()
        self.grant()

    def test_round_trip(self) -> None:
        for text in (ENGLISH, TURKISH):
            with self.subTest(text=text[:10]):
                code, out = self.mask(text, "yes")
                self.assertEqual(code, 0, out)
                self.assertIn(self.board, out, "the user sees exactly what is copied")
                masked = self.copied()
                for item in SECRET_TEXT:
                    self.assertNotIn(item, masked)
                code, out = self.restore(masked)
                self.assertEqual(code, 0, out)
                self.assertEqual(self.board, text)
                self.assertEqual(self.mappings(), [])
        self.assertIn("line 3: Blorvane'ye", out)
        self.assertIn("line 4: Gökçe'den", out)

    def test_only_a_typed_yes_copies(self) -> None:
        for answer in ("", "no", "y", "yes please", "evet", "always", "edit it"):
            with self.subTest(answer=answer):
                code, out = self.mask(ENGLISH, answer)
                self.assertEqual(code, 1)
                self.assertEqual(self.board, cli.CLEARED, "nothing was copied")
                self.assertIn("Nothing was copied", out)
                self.assertEqual(self.mappings(), [])
                self.assertEqual(self.checks()[-1]["answer"], "no")
        self.assertEqual(
            self.mask(ENGLISH, " YES")[0], 1, "the terminal strips, the check does not"
        )
        self.assertEqual(self.mask(ENGLISH, "yes")[0], 0)
        self.assertEqual(self.mask(ENGLISH, "no")[0], 1, "a yes never carries over")

    def test_the_log_holds_no_text(self) -> None:
        self.mask(ENGLISH, "yes")
        masked = self.copied()
        self.mask(TURKISH, "no")
        entry = self.checks()[0]
        self.assertEqual(entry["characters"], len(masked))
        self.assertEqual(
            entry["masked_items"],
            {"PERSON": 3, "CUSTOMER": 1, "PROJECT": 1, "PHONE": 1, "EMAIL": 1, "URL": 1},
        )
        self.assertEqual((entry["reduction"], entry["source"]), ("automatic", "email"))
        for file in (self.root / "log").rglob("*"):
            if file.is_file():
                data = without_random(file.read_bytes().decode("utf-8", "replace"))
                for item in (*SECRET_TEXT, "asked about", "haber yok"):
                    self.assertNotIn(item, data)
                    self.assertNotIn(json.dumps(item)[1:-1], data)

    def test_nothing_is_copied_if_the_log_fails(self) -> None:
        with mock.patch.object(activity, "append", side_effect=OSError(28, "No space left")):
            code, _ = self.mask(ENGLISH, "yes")
        self.assertEqual(code, 1)
        self.assertEqual(self.board, cli.CLEARED)
        self.assertEqual(self.mappings(), [])

    def test_the_log_entry_comes_before_the_copy(self) -> None:
        seen = []
        with mock.patch.object(
            clipboard, "write_clipboard", lambda text: seen.append(self.checks())
        ):
            self.mask(ENGLISH, "yes")
        self.assertEqual([c["answer"] for c in seen[0]], ["yes"])

    def test_a_failing_clipboard_leaves_no_mapping(self) -> None:
        with mock.patch.object(
            clipboard, "write_clipboard", side_effect=clipboard.ClipboardError("x")
        ):
            code, out = self.mask(ENGLISH, "yes")
        self.assertEqual(code, 1)
        self.assertIn("Nothing was copied", out)
        self.assertEqual(self.mappings(), [])

    def test_a_masking_error_stops_and_shows_no_text(self) -> None:
        with mock.patch.object(masking, "mask", side_effect=ValueError(ENGLISH)):
            code, out = self.mask(ENGLISH, "yes")
        self.assertEqual(code, 1)
        self.assertEqual(self.board, cli.CLEARED)
        for word in ("Priya", "self-redacted"):
            self.assertNotIn(word, out)
        self.assertEqual(self.checks()[-1]["answer"], "error")
        self.assertEqual(self.checks()[-1]["masked_items"], {})

    def test_a_broken_word_list_stops_without_quoting_it(self) -> None:
        for data in (
            WORDS | {"PERSON": ["Priya", 7]},
            WORDS | {"PERSON": "Priya"},
            WORDS | {"PERSONS": ["Priya"]},
            WORDS | {"PERSON": ["P"]},
            {"PERSON": ["Priya"]},
            ["Priya"],
        ):
            with self.subTest(data=data):
                self.write_words(data)
                code, out = self.mask(ENGLISH, "yes")
                self.assertEqual(code, 1)
                self.assertEqual(self.board, ENGLISH)
                self.assertNotIn("Priya", out)

    def test_consent_is_needed(self) -> None:
        self.answer("yes\n", "consent", "revoke")
        code, out = self.mask(ENGLISH, "yes")
        self.assertEqual(code, 1)
        self.assertIn("consent grant", out)
        self.assertEqual(self.checks(), [])

    def test_the_source_must_be_covered(self) -> None:
        note = self.home / "Priya.txt"
        note.write_text("Kestrel", encoding="utf-8")
        for args in (["--source", "document"], ["--document", str(note)]):
            code, out = self.mask(ENGLISH, "yes", args=args)
            self.assertEqual(code, 1)
            self.assertIn('does not cover the source "document"', out)
        code, _ = self.run_with(["document"], "mask")
        self.assertEqual(code, 1)

    def test_several_inputs_share_placeholders(self) -> None:
        path = self.profile / "profile.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        self.write_profile(data | {"data_sources": ["email", "document"]})
        self.grant()
        note = self.home / "Priya.txt"
        note.write_text("Priya owns Kestrel.", encoding="utf-16")
        code, out = self.mask("Ask Priya.", "yes", args=["--document", str(note)])
        self.assertEqual(code, 0, out)
        code = self.board[len("--- Reply ") :][:8]
        self.assertRegex(code, "^[0-9a-f]{8}$")
        self.assertEqual(
            self.board,
            f"--- Reply {code}: text 1 of 2, email ---\nAsk PERSON_1.\n\n"
            f"--- Reply {code}: text 2 of 2, document ---\nPERSON_1 owns PROJECT_1.\n"
            f"--- Reply {code}: end ---",
        )
        self.assertEqual([c["source"] for c in self.checks()], ["email", "document"])
        self.assertEqual(self.checks()[1]["masked_items"], {"PERSON": 1, "PROJECT": 1})

    def test_edit_adds_a_word_and_shows_the_check_again(self) -> None:
        code, out = self.mask("Dün Mert aradı.", "edit", "m", "Mert", "p", "EDİT", "x", "yes")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.copied(), "Dün PERSON_1 aradı.")
        self.assertEqual(out.count("Are you sure"), 3)
        self.assertEqual([c["answer"] for c in self.checks()], ["yes"], "logged once")
        self.assertIn(Word("PERSON", "Mert"), private_store.load_words())

    def test_edit_replaces_text_and_masks_it_again(self) -> None:
        answers = ("edit", "r", "PERSON_1", "a colleague of Priya", "edit", "r", " Bye", "", "yes")
        code, out = self.mask("Sam wrote. Bye", *answers)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.copied(), "a colleague of PERSON_2 wrote.")
        _, out = self.restore("Hello PERSON_2")
        self.assertEqual(self.board, "Hello Priya")

    def test_self_redacted_text_still_needs_consent_and_a_yes(self) -> None:
        self.assertEqual(self.mask("Hi P.", "", args=["--self-redacted"])[0], 1)
        code, out = self.mask("Hi Priya", "yes", args=["--self-redacted"])
        self.assertEqual((code, self.copied()), (0, "Hi Priya"))
        self.assertIn("NOT masked anything", out)
        self.assertEqual(self.checks()[-1]["reduction"], "self-redacted")
        # It has no names, but `restore` must know that this message is the latest one.
        self.assertEqual([m.names for m in private_store.open_mappings()], [{}])

    def test_the_whole_warning_is_shown(self) -> None:
        _, out = self.mask(ENGLISH, "no")
        for text in (
            "about to send to claude-code (Anthropic, Example 1):",
            "Your profile and 0 examples are sent with it: ~",
            "You are responsible for privacy compliance.",
            "does not guarantee that all sensitive data is removed",
            "safe to send? (yes / no / edit)",
            "no language model for names",
        ):
            self.assertIn(text, out)

    def test_empty_and_badly_encoded_input(self) -> None:
        self.assertEqual(self.mask(" \n\u200b", "yes")[0], 1)
        note = self.home / "Priya.txt"
        note.write_bytes("Işık".encode("cp1254"))
        code, out = self.mask("", "yes", args=[str(note)])
        self.assertEqual(code, 1)
        self.assertIn("UTF-8", out)
        self.assertNotIn("Priya", out)
        self.assertEqual(self.checks(), [])


class RestoreCommandTest(CommandTest):
    def setUp(self) -> None:
        super().setUp()
        self.grant()

    def test_two_open_messages_are_not_mixed_up(self) -> None:
        self.mask("Ask Priya.", "yes")
        first = self.copied()
        self.mask("Ask Sam.", "yes")
        second = self.copied()
        self.assertNotEqual(first, second)
        self.assertEqual(self.restore(first, "yes")[0], 0)
        self.assertEqual(self.board, "Ask Priya.")
        self.assertEqual(self.restore(second)[0], 0)
        self.assertEqual(self.board, "Ask Sam.")

    def test_an_old_draft_never_gets_new_names(self) -> None:
        self.mask("Ask Priya.", "yes")
        first = self.board
        self.restore(first)
        self.mask("Ask Sam.", "yes")
        code, out = self.restore(first)
        self.assertEqual(code, 1)
        self.assertEqual(self.board, first)
        self.assertIn("no names for PERSON_1", out)

    def test_a_draft_that_mixes_messages_is_reported(self) -> None:
        self.mask("Ask Priya.", "yes")
        self.mask("Ask Sam.", "yes")
        code, out = self.restore("PERSON_1 and PERSON_2", "yes")
        self.assertEqual(code, 1)
        self.assertIn("mixes names from different messages", out)
        self.assertEqual(len(self.mappings()), 2)

    def test_a_placeholder_in_the_message_is_kept_apart(self) -> None:
        self.mask("Ask Priya.", "yes")
        self.mask("Sam wrote PERSON_1.", "yes")
        self.assertEqual(self.copied(), "PERSON_2 wrote PERSON_3.")
        self.assertEqual(self.restore(self.copied())[0], 0)
        self.assertEqual(self.board, "Sam wrote PERSON_1.")

    def test_unknown_and_missing_placeholders(self) -> None:
        self.mask("Priya and Sam", "yes")
        code, out = self.restore("PERSON_1 PERSON_9")
        self.assertEqual(code, 1)
        self.assertIn("no name for them: PERSON_9", out)
        self.assertIn("not in the draft: PERSON_2 (Sam)", out)
        self.assertEqual(len(self.mappings()), 1)
        self.assertEqual(self.restore("PERSON_1")[0], 0)
        self.assertEqual(self.mappings(), [])
        self.assertEqual(self.restore("no placeholders")[0], 1)

    def test_a_failing_copy_keeps_the_names(self) -> None:
        self.mask("Ask Priya.", "yes")
        with mock.patch.object(
            clipboard, "write_clipboard", side_effect=clipboard.ClipboardError("x")
        ):
            self.assertEqual(self.restore(self.board)[0], 1)
        self.assertEqual(len(self.mappings()), 1)

    def test_old_mappings_are_deleted(self) -> None:
        self.mask("Ask Priya.", "yes")
        self.mask("Ask Sam.", "yes")
        old, recent = self.mappings()
        now = datetime.now(timezone.utc)
        for path, days in ((old, 7.1), (recent, 6.9)):
            stamp = (now - timedelta(days=days)).timestamp()
            os.utime(path, (stamp, stamp))
        self.mask("Hello", "no")
        self.assertEqual(self.mappings(), [recent])

    def test_numbers_are_unique_across_threads(self) -> None:
        numbers: list[int] = []

        def work() -> None:
            for _ in range(10):
                numbers.extend(private_store.allocate(["PERSON", "PERSON"]))

        threads = [threading.Thread(target=work) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(numbers), list(range(1, 81)))

    def test_a_damaged_number_file_stops(self) -> None:
        (self.root / "private" / "placeholder-numbers.json").write_text('{"PERSON": "x"}')
        self.assertEqual(self.mask("Ask Priya.", "yes")[0], 1)
        self.assertEqual(self.board, cli.CLEARED)


class TerminalTest(CommandTest):
    def test_captured_output_is_refused(self) -> None:
        """An AI tool captures the output, so it can neither approve nor read names."""
        self.grant()
        for args in (["mask", "--source", "email"], ["restore"]):
            result = subprocess.run(
                [sys.executable, "-EP", "-m", "luna_app_reply", *args, "-"],
                input="yes\nPriya PERSON_1\nyes\n",
                capture_output=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("your own terminal", result.stderr)
            self.assertNotIn("Priya", result.stdout + result.stderr)
        self.assertEqual(self.checks(), [])

    @unittest.skipIf(sys.platform == "win32", "needs a POSIX terminal")
    def test_piped_text_and_a_typed_answer(self) -> None:
        """The text comes from a pipe that also says yes. Only the keyboard counts."""
        import pty

        self.grant()
        program = (
            "import sys; from luna_app_reply import cli; "
            "from luna_app_reply.vendor.promptsuite import clipboard; "
            "clipboard.write_clipboard = lambda t: open(sys.argv.pop(), 'w', encoding='utf-8')"
            ".write(t); target = sys.argv[-1]; "
            "sys.exit(cli.main(['mask', '--source', 'email']))"
        )
        target = self.home / "copied.txt"
        for typed, copied in ((b"no\n", False), (b"yes\n", True)):
            pid, screen = pty.fork()
            if pid == 0:  # The child: its keyboard and screen are the new terminal.
                read, write = os.pipe()
                os.write(write, "Priya, Işık\nyes\n".encode())
                os.close(write)
                os.dup2(read, 0)
                os.execv(sys.executable, [sys.executable, "-c", program, str(target)])
            os.write(screen, b"yes\n")  # Typed before the text is shown: must not count.
            seen = b""
            with contextlib.suppress(OSError):
                while chunk := os.read(screen, 4096):
                    seen += chunk
                    if b"> " in seen.split(b"(yes / no / edit)")[-1] and typed:
                        time.sleep(0.2)
                        os.write(screen, typed)
                        typed = b""
            _, status = os.waitpid(pid, 0)
            os.close(screen)
            shown = seen.decode()
            self.assertIn("\033[1;7mPERSON_", shown, "placeholders are highlighted")
            self.assertEqual(os.waitstatus_to_exitcode(status), 0 if copied else 1, shown)
            self.assertEqual(target.exists(), copied, shown)
        found = FRAME.fullmatch(target.read_text(encoding="utf-8"))
        assert found is not None
        self.assertRegex(found["text"], r"^PERSON_\d, PERSON_\d\nyes\n$")
        self.assertEqual([c["answer"] for c in self.checks()], ["no", "yes"])


class FilesTest(CommandTest):
    def test_init_creates_the_word_list_and_never_replaces_it(self) -> None:
        self.assertEqual(len(private_store.load_words()), 9)
        self.setup_reply()
        self.assertEqual(len(private_store.load_words()), 9)
        private_store.words_path().unlink()
        self.setup_reply()
        self.assertEqual(private_store.load_words(), [])

    @unittest.skipIf(sys.platform == "win32", "POSIX file modes")
    def test_private_files_are_only_for_the_user(self) -> None:
        self.grant()
        self.mask("Ask Priya.", "yes")
        for path in (self.root / "private").rglob("*"):
            self.assertEqual(path.stat().st_mode & 0o077, 0, path.name)


@unittest.skipUnless(os.environ.get("CI"), "would replace what is on your clipboard")
class ClipboardTest(unittest.TestCase):
    def test_turkish_letters_survive(self) -> None:
        if sys.platform not in ("win32", "darwin") and not clipboard._write_cmd():
            self.skipTest("no clipboard tool")
        for text in ("ı ş ğ İ ç ö ü Ş Ğ\nikinci satır 🙂 ’", "x" * 200_000, "son"):
            clipboard.write_clipboard(text)
            self.assertEqual(clipboard.read_clipboard(), text)


if __name__ == "__main__":
    unittest.main()
