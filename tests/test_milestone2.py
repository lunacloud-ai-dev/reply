"""Consent and the activity log. Each test uses a temporary home and invented data."""

from __future__ import annotations

import getpass
import hashlib
import io
import json
import os
import platform
import shutil
import subprocess
import sys
import threading
import unittest
import zipfile
from pathlib import Path
from typing import Any
from unittest import mock

from home import HomeTest

from luna_app_reply import activity, cli, consent, logview
from luna_app_reply.config import ReplyError
from luna_app_reply.vendor.promptsuite import ledger

GRANT = ("consent", "grant")
CHECK = ("consent", "check", "--tool", "claude-code")
DATA_CHECK: dict[str, Any] = {
    "source": "email",
    "command": "mask",
    "tool": "claude-code",
    "provider": "Anthropic",
    "model": "Örnek ışğİçöü",
    "reduction": "automatic",
    "characters": 840,
    "masked_items": {"PERSON": 3, "CUSTOMER": 2},
    "answer": "yes",
    "warning_version": 1,
}


class LogTest(HomeTest):
    def setUp(self) -> None:
        super().setUp()
        self.setup_reply()
        self.keys = self.root / "private" / "log" / "keys.json"
        self.head = self.root / "private" / "log" / "head-1.json"
        self.segment = self.root / "log" / "1" / "seg-000001.jsonl"

    def answer(self, text: str, *args: str) -> tuple[int, str]:
        """Run a command as if the user typed `text` in a terminal."""
        with (
            mock.patch.object(cli, "_require_terminal"),
            mock.patch("sys.stdin", io.StringIO(text)),
        ):
            return self.run_cli(*args)

    def grant(self) -> None:
        code, out = self.answer("yes\n", *GRANT)
        self.assertEqual(code, 0, out)

    def add(self, count: int = 1, **change: Any) -> None:
        for _ in range(count):
            self.assertIsNone(activity.append("data_check", DATA_CHECK | change))

    def state(self) -> activity.LogState:
        state = activity.read_log()
        assert state is not None
        return state

    def lines(self) -> list[bytes]:
        return self.segment.read_bytes().splitlines(keepends=True)

    def assert_damaged(self, message: str = "") -> None:
        before = self.segment.read_bytes() if self.segment.exists() else None
        code, out = self.run_cli("log", "verify")
        self.assertEqual(code, 1, out)
        self.assertIn("failed its check", out)
        self.assertIn(message, out)
        code, out = self.run_cli(*CHECK)
        self.assertEqual(code, 1)
        self.assertIn("consent grant", out)
        with self.assertRaises(activity.LogDamaged):
            activity.append("data_check", DATA_CHECK)
        after = self.segment.read_bytes() if self.segment.exists() else None
        self.assertEqual(before, after, "a damaged log is kept as it is")


class ConsentTest(LogTest):
    def test_no_consent_at_first(self) -> None:
        code, out = self.run_cli(*CHECK)
        self.assertEqual(code, 1)
        self.assertIn("no consent yet", out)

    def test_only_a_typed_yes_gives_consent(self) -> None:
        for text in ("", "\n", "no\n", "y\n", "yes please\n", "evet\n"):
            with self.subTest(text=text):
                code, out = self.answer(text, *GRANT)
                self.assertEqual(code, 1)
                self.assertIn("No consent was given", out)
                self.assertEqual(self.state().records, [])
        self.assertEqual(self.answer(" YES \n", *GRANT)[0], 0)
        self.assertEqual(self.run_cli(*CHECK)[0], 0)

    def test_the_full_warning_is_shown_and_logged(self) -> None:
        _, out = self.answer("yes\n", *GRANT)
        payload = self.state().records[0]["payload"]
        self.assertIn(payload["warning_text"], out)
        self.assertIn("claude-code, which uses Anthropic and Example 1", payload["warning_text"])
        self.assertIn("You are fully responsible", payload["warning_text"])
        self.assertEqual(payload["data_sources"], ["email", "teams"])

    def test_piped_answers_are_refused(self) -> None:
        for command in ("grant", "revoke"):
            result = subprocess.run(
                [sys.executable, "-EP", "-m", "luna_app_reply", "consent", command],
                input="yes\n",
                capture_output=True,
                encoding="utf-8",
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("your own terminal", result.stderr)
        self.assertEqual(self.state().records, [])

    def test_a_change_needs_new_consent(self) -> None:
        def sources(items: list[str]) -> None:
            path = self.profile / "profile.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            self.write_profile(data | {"data_sources": items})

        changes = [
            (lambda: self.run_cli("init", "--provider", "Other"), "the provider"),
            (lambda: self.run_cli("init", "--model", "Example 2"), "the model"),
            (lambda: sources(["email", "teams", "document"]), "the data sources"),
            (lambda: sources(["email"]), "the data sources"),
        ]
        for change, label in changes:
            with self.subTest(label=label):
                self.grant()
                self.assertEqual(self.run_cli(*CHECK)[0], 0)
                change()
                code, out = self.run_cli(*CHECK)
                self.assertEqual(code, 1)
                self.assertIn(f"Changed: {label}.", out)
        self.grant()
        with mock.patch.object(consent, "WARNING_VERSION", 2):
            self.assertIn("Changed: the warning text.", self.run_cli(*CHECK)[1])

    def test_a_new_tool_needs_new_consent(self) -> None:
        self.grant()
        code, out = self.run_cli("consent", "check", "--tool", "gemini-cli")
        self.assertEqual(code, 1)
        self.assertIn("set up for claude-code", out)
        self.run_cli("init", "--tool", "gemini-cli")
        code, out = self.run_cli("consent", "check", "--tool", "gemini-cli")
        self.assertEqual(code, 1)
        self.assertIn("Changed: the AI tool.", out)

    def test_the_order_of_data_sources_does_not_matter(self) -> None:
        self.grant()
        data = json.loads((self.profile / "profile.json").read_text(encoding="utf-8"))
        self.write_profile(data | {"data_sources": ["teams", "email"]})
        self.assertEqual(self.run_cli(*CHECK)[0], 0)

    def test_unusable_data_sources_stop_consent(self) -> None:
        self.grant()
        data = json.loads((self.profile / "profile.json").read_text(encoding="utf-8"))
        for value in ([], None, ["Zeynep"]):
            with self.subTest(value=value):
                self.write_profile(data | {"data_sources": value})
                for args in (CHECK, GRANT):
                    code, out = self.answer("yes\n", *args)
                    self.assertEqual(code, 1)
                    self.assertIn("data_sources", out)
                    self.assertNotIn("Zeynep", out)

    def test_revoke(self) -> None:
        self.assertIn("no consent to withdraw", self.answer("yes\n", "consent", "revoke")[1])
        self.grant()
        self.assertEqual(self.answer("\n", "consent", "revoke")[0], 1)
        self.assertEqual(self.run_cli(*CHECK)[0], 0)
        self.assertEqual(self.answer("yes\n", "consent", "revoke")[0], 0)
        self.assertEqual(self.run_cli(*CHECK)[0], 1)
        first, last = self.state().records
        self.assertEqual((last["kind"], last["payload"]), ("revoke", first["payload"]))
        self.grant()
        self.assertEqual(self.run_cli(*CHECK)[0], 0)

    def test_a_home_from_milestone_1_can_give_consent(self) -> None:
        shutil.rmtree(self.root / "private" / "log")
        self.assertIn("no consent yet", self.run_cli(*CHECK)[1])
        self.grant()
        self.assertEqual(self.run_cli(*CHECK)[0], 0)


class TamperTest(LogTest):
    def setUp(self) -> None:
        super().setUp()
        self.grant()
        self.add(4)
        self.assertEqual(self.run_cli("log", "verify")[0], 0)
        self.assertEqual(self.run_cli(*CHECK)[0], 0)

    def rechain(self, records: list[dict[str, Any]], key: bytes | None = None) -> None:
        """Recalculate every hash, as someone who knows the format could."""
        previous = ledger.GENESIS
        for seq, rec in enumerate(records, start=1):
            rec["seq"], rec["prev_hash"] = seq, previous
            rec["payload_hash"] = ledger.compute_payload_hash(rec["payload"])
            rec["event_hash"] = ledger.compute_event_hash(rec)
            rec["chain_hash"] = previous = ledger.compute_chain_hash(previous, rec["event_hash"])
            if key:
                rec["hmac"] = activity._mac(key, previous)
        self.segment.write_bytes(
            b"".join(ledger.canonical_json(r).encode() + b"\n" for r in records)
        )

    def test_edited(self) -> None:
        for old, new in ((b'"answer":"yes"', b'"answer":"no"'), (b'"v":1', b'"v":0')):
            with self.subTest(old=old):
                lines = self.lines()
                good = lines[2]
                lines[2] = good.replace(old, new)
                self.assertNotEqual(lines[2], good)
                self.segment.write_bytes(b"".join(lines))
                self.assert_damaged("Entry 3 was changed")
                lines[2] = good
                self.segment.write_bytes(b"".join(lines))

    def test_added_field_or_spacing(self) -> None:
        lines = self.lines()
        for bad in (
            b'{"note":"x",' + lines[2][1:],
            b"{ " + lines[2][1:],
            b'{"seq":9,' + lines[2][1:],
        ):
            with self.subTest(bad=bad[:12]):
                self.segment.write_bytes(b"".join([*lines[:2], bad, *lines[3:]]))
                self.assert_damaged("Entry 3 was changed")

    def test_unreadable(self) -> None:
        lines = self.lines()
        for bad in (b"\n", b"[]\n", b"\xff\xfe\n", b"[" * 100_000 + b"\n"):
            with self.subTest(bad=bad[:5]):
                self.segment.write_bytes(b"".join([*lines[:2], bad, *lines[3:]]))
                self.assert_damaged("Entry 3 is not readable")

    def test_deleted_reordered_or_repeated(self) -> None:
        a, b, c, d, e = self.lines()
        for order in ([a, b, d, e], [b, c, d, e], [a, c, b, d, e], [a, b, b, c, d, e]):
            with self.subTest():
                self.segment.write_bytes(b"".join(order))
                self.assert_damaged("does not follow")

    def test_truncated(self) -> None:
        lines = self.lines()
        for kept in (4, 1, 0):
            with self.subTest(kept=kept):
                self.segment.write_bytes(b"".join(lines[:kept]))
                self.assert_damaged(f"ends at entry {kept}, but 5")
        # Cutting into the last entry must not pass as an interrupted write.
        self.segment.write_bytes(b"".join(lines)[:-10])
        self.assert_damaged("ends at entry 4, but 5")

    def test_whole_log_deleted(self) -> None:
        shutil.rmtree(self.root / "log")
        self.assert_damaged("ends at entry 0, but 5")

    def test_recalculated_without_the_key(self) -> None:
        records = [json.loads(line) for line in self.lines()]
        records[2]["payload"]["answer"] = "no"
        self.rechain(records)
        self.assert_damaged("not written with this log's key")

    def test_recalculated_with_the_key_after_deleting_an_entry(self) -> None:
        records = [json.loads(line) for line in self.lines()]
        del records[2]
        self.rechain(records, self.state().key)
        self.assert_damaged("ends at entry 4, but 5")

    def test_missing_or_broken_key_and_position(self) -> None:
        for path, message in ((self.keys, "key"), (self.head, "latest position")):
            good = path.read_bytes()
            for bad in (None, b"", b"{}", b"[]", good[:-20]):
                with self.subTest(path=path.name, bad=bad):
                    if bad is None:
                        path.unlink()
                    else:
                        path.write_bytes(bad)
                    self.assert_damaged(message)
                    self.assertEqual(self.run_cli("init")[0], 0)
                    self.assert_damaged(message)
                    path.write_bytes(good)

    def test_new_consent_starts_a_new_log_and_keeps_the_damaged_one(self) -> None:
        for number, break_it in enumerate(
            (
                lambda: self.segment.write_bytes(b"".join(self.lines()[:-1])),
                lambda: self.keys.write_bytes(b"broken"),
                lambda: self.keys.unlink(),
            ),
            start=2,
        ):
            with self.subTest(number=number):
                break_it()
                before = {p: p.read_bytes() for p in (self.root / "log").rglob("*.jsonl")}
                code, out = self.answer("no\n", *GRANT)
                self.assertEqual(code, 1)
                self.assertIn("failed its check", out)
                self.assertEqual(self.run_cli(*CHECK)[0], 1)
                self.grant()
                self.assertEqual(self.run_cli(*CHECK)[0], 0)
                self.assertEqual(self.run_cli("log", "verify")[0], 0)
                state = self.state()
                self.assertEqual(state.number, number)
                self.assertEqual([r["kind"] for r in state.records], ["new_log", "grant"])
                self.assertEqual(
                    state.records[0]["payload"], {"log": number, "replaces": number - 1}
                )
                for path, content in before.items():
                    self.assertEqual(path.read_bytes(), content)
        self.assertEqual((self.keys.parent / "keys-damaged-1.json").read_bytes(), b"broken")

    def test_newer_format_is_not_called_damage(self) -> None:
        self.segment.write_bytes(self.segment.read_bytes().replace(b'"v":1', b'"v":2'))
        code, out = self.answer("yes\n", *GRANT)
        self.assertEqual(code, 1)
        self.assertIn("Update Reply", out)


class WriteTest(LogTest):
    def test_only_listed_fields_and_values(self) -> None:
        bad: list[dict[str, Any]] = [
            {"text": "Merhaba Zeynep"},
            {"username": "zeynep"},
            {"hash": "0" * 64},
            {"source": "zeynep@example.com"},
            {"answer": "maybe"},
            {"masked_items": {"ZEYNEP": 1}},
            {"masked_items": {"PERSON": "Zeynep"}},
            {"masked_items": {"PERSON": 0}},
            {"characters": True},
            {"characters": -1},
            {"model": "line\nbreak"},
        ]
        for change in bad:
            with self.subTest(change=change), self.assertRaises(ValueError) as caught:
                activity.append("data_check", DATA_CHECK | change)
            self.assertNotIn("zeynep", str(caught.exception).lower())
        with self.assertRaises(ValueError):
            activity.append("data_check", {k: v for k, v in DATA_CHECK.items() if k != "answer"})
        with self.assertRaises(ValueError):
            activity.append("note", {})
        self.assertEqual(self.state().records, [])

    def test_no_username_hostname_or_home_path(self) -> None:
        names = {"USER": "zeynepuser", "USERNAME": "zeynepuser", "LOGNAME": "zeynepuser"}
        with (
            mock.patch.dict(os.environ, names),
            mock.patch("socket.gethostname", return_value="zeynephost"),
            mock.patch("platform.node", return_value="zeynephost"),
        ):
            self.assertEqual(getpass.getuser(), "zeynepuser")
            self.assertEqual(platform.node(), "zeynephost")
            self.grant()
            self.add()
            self.run_cli("log", "stats")
            self.run_cli("log", "export", "-o", str(self.home / "x.zip"))
        written = [p for p in (self.root / "log").rglob("*") if p.is_file()]
        self.assertGreaterEqual(len(written), 2)
        content = b"".join(p.read_bytes() for p in written)
        with zipfile.ZipFile(self.home / "x.zip") as archive:
            content += b"".join(archive.read(name) for name in archive.namelist())
        for name in (b"zeynepuser", b"zeynephost", str(self.home).encode()):
            self.assertNotIn(name, content)
        fields = set(json.loads(self.lines()[-1]))
        self.assertEqual(fields, activity._RECORD_FIELDS)

    def test_processes_write_at_the_same_time(self) -> None:
        code = (
            "import sys, json; from luna_app_reply import activity; p = json.loads(sys.argv[1])\n"
            "for _ in range(25): activity.append('data_check', p)"
        )
        args = [sys.executable, "-c", code, json.dumps(DATA_CHECK)]
        running = [subprocess.Popen(args, stderr=subprocess.PIPE) for _ in range(3)]
        # Reading takes no lock, so it must never see a half-written log as damaged.
        while any(process.poll() is None for process in running):
            self.assertEqual(self.state().problems, [])
        for process in running:
            _, errors = process.communicate()
            self.assertEqual(process.returncode, 0, errors.decode("utf-8", "replace"))
        state = self.state()
        self.assertEqual((state.seq, state.problems), (75, []))

    def test_a_held_lock_stops_the_write(self) -> None:
        ready, done = threading.Event(), threading.Event()

        def hold() -> None:
            with activity._locked():
                ready.set()
                done.wait(10)

        thread = threading.Thread(target=hold)
        thread.start()
        ready.wait(10)
        try:
            with (
                mock.patch.object(activity, "LOCK_TIMEOUT_S", 0.1),
                self.assertRaisesRegex(ReplyError, "Nothing was logged"),
            ):
                activity.append("data_check", DATA_CHECK)
        finally:
            done.set()
            thread.join()

    def test_a_failed_write_leaves_the_log_intact(self) -> None:
        self.add(2)
        before = self.segment.read_bytes()
        full = OSError(28, "No space left")
        for target in ("os.fsync", "luna_app_reply.config.write_json"):
            with self.subTest(target=target):
                with mock.patch(target, side_effect=full), self.assertRaises(OSError):
                    self.add()
                self.assertEqual(self.segment.read_bytes(), before)
                self.assertEqual(self.state().problems, [])
        self.add()
        self.assertEqual(self.state().seq, 3)

    def test_recovers_after_a_crash(self) -> None:
        self.add(2)
        head = self.head.read_bytes()
        # The computer stopped while the entry was being written.
        with self.segment.open("ab") as file:
            file.write(b'{"chain_hash":"ab')
        self.assertEqual(self.state().problems, [])
        self.add()
        self.assertEqual(self.state().seq, 3)
        # The computer stopped before the latest position was stored.
        self.head.write_bytes(head)
        self.assertEqual(self.state().problems, [])
        self.add()
        self.assertEqual((self.state().seq, self.state().problems), (4, []))

    def test_segments(self) -> None:
        with mock.patch.object(activity, "MAX_SEGMENT_BYTES", 2000):
            self.add(8)
        segments = sorted(self.segment.parent.iterdir())
        self.assertGreater(len(segments), 2)
        self.assertEqual((self.state().seq, self.state().problems), (8, []))
        segments[1].unlink()
        self.assert_damaged("does not follow")

    @unittest.skipIf(sys.platform == "win32", "POSIX permissions")
    def test_files_are_limited_to_the_user(self) -> None:
        self.add()
        for path in (self.segment, self.keys, self.head):
            self.assertEqual(path.stat().st_mode & 0o077, 0)
            self.assertEqual(path.parent.stat().st_mode & 0o077, 0)

    def test_consent_check_writes_nothing(self) -> None:
        self.grant()
        before = {p: p.stat().st_mtime_ns for p in self.root.rglob("*")}
        self.assertEqual(self.run_cli(*CHECK)[0], 0)
        self.assertEqual({p: p.stat().st_mtime_ns for p in self.root.rglob("*")}, before)


class AnchorTest(LogTest):
    def setUp(self) -> None:
        super().setUp()
        self.anchor = self.home / "Paylaşılan" / "anchor.jsonl"
        self.anchor.parent.mkdir()
        self.grant()
        self.set_anchor()

    def set_anchor(self) -> None:
        code, out = self.run_cli("log", "anchor", "set", "--file", str(self.anchor))
        self.assertEqual(code, 0, out)

    def test_follows_every_entry(self) -> None:
        self.add(2)
        rows = [json.loads(line) for line in self.anchor.read_bytes().splitlines()]
        self.assertEqual([row["seq"] for row in rows], [1, 2, 3])
        code, out = self.run_cli("log", "verify")
        self.assertEqual(code, 0, out)
        self.assertIn("matches the anchor", out)

    def test_detects_an_older_copy_of_the_whole_folder(self) -> None:
        copy = self.home / "copy"
        shutil.copytree(self.root, copy)
        self.add(2)
        shutil.rmtree(self.root)
        shutil.move(copy, self.root)
        self.assert_damaged("but the anchor holds entry")
        self.grant()
        self.assertEqual(self.run_cli("log", "verify")[0], 0)

    def test_detects_a_log_rewritten_with_the_key(self) -> None:
        state = self.state()
        self.segment.write_bytes(b"")
        self.head.write_text(json.dumps({"seq": 0, "hmac": activity._mac(state.key, "0" * 64)}))
        forged = activity.LogState(1, state.log_id, state.key)
        activity._write_record(forged, "data_check", DATA_CHECK)
        self.assert_damaged("differs from the copy in the anchor")

    def test_out_of_reach(self) -> None:
        self.anchor.unlink()
        self.assertIn("anchor", activity.append("data_check", DATA_CHECK) or "")
        self.assertFalse(self.anchor.exists(), "a deleted anchor must stay noticeable")
        code, out = self.run_cli("log", "verify")
        self.assertEqual(code, 1)
        self.assertIn("Not checked", out)
        self.assertEqual(self.run_cli(*CHECK)[0], 0)
        self.set_anchor()
        self.assertEqual(self.run_cli("log", "verify")[0], 0)

    def test_unsafe_places_are_refused(self) -> None:
        other = self.home / "notes.txt"
        other.write_text("Merhaba", encoding="utf-8")
        cases = [
            (other, "something other"),
            (self.root / "log" / "a", "must be outside"),
            (self.home / "none" / "a", "does not exist"),
        ]
        for path, message in cases:
            with self.subTest(path=path):
                code, out = self.run_cli("log", "anchor", "set", "--file", str(path))
                self.assertEqual(code, 1)
                self.assertIn(message, out)
        self.assertEqual(other.read_text(encoding="utf-8"), "Merhaba")

    def test_two_logs_can_share_one_anchor(self) -> None:
        row = {"log": "other", "seq": 99, "hmac": "0" * 64, "at": "2026-01-01T00:00:00Z"}
        with self.anchor.open("a", encoding="utf-8") as file:
            file.write(json.dumps(row) + "\n")
        self.assertEqual(self.run_cli("log", "verify")[0], 0)


class ViewTest(LogTest):
    def setUp(self) -> None:
        super().setUp()
        self.grant()
        with mock.patch.object(activity, "now", return_value="2020-01-02T03:04:05Z"):
            self.add(answer="no", source="teams")
        self.add(2)
        self.add(answer="error", masked_items={})

    def shown(self, *args: str) -> list[int]:
        code, out = self.run_cli("log", "show", "--json", *args)
        self.assertEqual(code, 0, out)
        return [entry["seq"] for entry in json.loads(out)]

    def test_show(self) -> None:
        self.assertEqual(self.shown(), [1, 2, 3, 4, 5])
        self.assertEqual(self.shown("--answer", "yes"), [3, 4])
        self.assertEqual(self.shown("--source", "teams"), [2])
        self.assertEqual(self.shown("--days", "1"), [1, 3, 4, 5])
        self.assertEqual(self.shown("--days", "36500", "--source", "example"), [])
        _, out = self.run_cli("log", "show")
        self.assertIn("consent given for claude-code (Anthropic, Example 1)", out)
        self.assertIn("answer no, 840 characters", out)
        self.assertIn("CUSTOMER 2, PERSON 3", out)

    def test_stats(self) -> None:
        _, out = self.run_cli("log", "stats")
        self.assertIn("Checks before sending: 4\nYou said no: 1 (25%)\n  yes: 2\n", out)
        self.assertIn("Consent given: 1, withdrawn: 0", out)
        for group, line in (("source", "teams: 1"), ("tool", "claude-code: 4")):
            self.assertIn(line, self.run_cli("log", "stats", "--by", group)[1])
        self.assertIn("2020-01-02: 1", self.run_cli("log", "stats", "--by", "day")[1])
        self.assertNotIn("2020", self.run_cli("log", "stats", "--by", "day", "--days", "9")[1])

    def test_index_is_rebuilt_when_needed(self) -> None:
        index = self.root / "log" / "index.db"
        self.assertEqual(self.shown("--source", "teams"), [2])
        self.add(source="teams")
        self.assertEqual(self.shown("--source", "teams"), [2, 6])
        index.write_bytes(b"not a database" * 100)
        self.assertEqual(self.shown("--source", "teams"), [2, 6])
        index.unlink()
        self.assertEqual(self.run_cli("log", "reindex")[0], 0)
        self.assertTrue(index.exists())
        index.unlink()
        with mock.patch.object(logview, "reindex", side_effect=PermissionError(13, "Denied")):
            self.assertEqual(self.shown("--source", "teams"), [2, 6])

    def test_a_damaged_log_is_never_shown_as_complete(self) -> None:
        self.segment.write_bytes(b"".join(self.lines()[:3]))
        for args in (["show"], ["stats"], ["report"], ["report", "--format", "html"]):
            with self.subTest(args=args):
                code, out = self.run_cli("log", *args)
                self.assertEqual(code, 1)
                self.assertIn("ends at entry 3, but 5", out)

    def test_report_escapes_names_given_by_the_user(self) -> None:
        self.add(model="<script>|x|</script>")
        for form in ("md", "html"):
            target = self.home / f"rapor.{form}"
            code, out = self.run_cli("log", "report", "--format", form, "-o", str(target))
            self.assertEqual(code, 0, out)
            text = target.read_text(encoding="utf-8")
            self.assertIn("Örnek ışğİçöü", text)
            self.assertIn("tamper-evident, not tamper-proof", text)
            self.assertNotIn("<script>", text)
        self.assertIn("\\|x\\|", (self.home / "rapor.md").read_text(encoding="utf-8"))

    def test_export(self) -> None:
        anchor = self.home / "anchor.jsonl"
        self.run_cli("log", "anchor", "set", "--file", str(anchor))
        target = self.home / "dışa aktarım.zip"
        args = ("log", "export", "-o", str(target))
        code, out = self.run_cli(*args)
        self.assertEqual(code, 0, out)
        with zipfile.ZipFile(target) as archive:
            files = {name: archive.read(name) for name in archive.namelist()}
        manifest = json.loads(files.pop("manifest.json"))
        self.assertEqual(files["entries.jsonl"], self.segment.read_bytes())
        self.assertEqual(
            manifest["sha256"], {n: hashlib.sha256(d).hexdigest() for n, d in files.items()}
        )
        self.assertTrue(manifest["check"]["passed"])
        self.assertEqual(json.loads(files["anchor.jsonl"])["hmac"], manifest["last_hmac"])
        self.assertNotIn(self.state().key.hex(), str(files) + str(manifest))
        code, out = self.run_cli(*args)
        self.assertEqual(code, 1)
        self.assertIn("already exists", out)

    def test_before_init(self) -> None:
        shutil.rmtree(self.root)
        for args in (["show"], ["stats"], ["verify"], ["report"], ["reindex"]):
            with self.subTest(args=args):
                code, out = self.run_cli("log", *args)
                self.assertEqual(code, 1)
                self.assertIn("There is no log yet", out)
        self.assertFalse(self.root.exists())


class WarningTextTest(unittest.TestCase):
    def test_matches_the_specification(self) -> None:
        spec = Path(__file__).parent.parent / "private_docs" / "build-spec.md"
        if not spec.exists():
            self.skipTest("the specification is not in this copy")
        text = spec.read_text(encoding="utf-8")
        quote = text.split("**Warning text (version 1)**\n\n", 1)[1].split("\n\n- ", 1)[0]
        lines = [line.removeprefix(">").removeprefix(" ") for line in quote.splitlines()]
        self.assertEqual("\n".join(lines), consent.WARNING_TEXT)


if __name__ == "__main__":
    unittest.main()
