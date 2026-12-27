"""The paste guard, run as each tool runs it. Invented data only.

The tools themselves do not run here. `blocked_by_*` repeat what their documentation and, for
Gemini CLI, its code (0.74.1) do with the output and the exit code of a hook.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from home import HomeTest
from test_milestone5 import CLAUDE, ROOT, wrappers

from luna_app_reply import guard, masking, private_store

GEMINI = ROOT / "wrappers" / "gemini"
SYSTEM = "windows" if sys.platform == "win32" else "macos-linux"
TOOLS = tuple(guard.EVENTS)
WORDS = {
    "mask_words_version": 1,
    "PERSON": ["Işıl Çağrıgöz", "Can"],
    "ORGANIZATION": ["Person"],  # A mask word that looks like a placeholder.
    "CUSTOMER": ["Blorvane"],
    "PROJECT": ["Gümüşkuş"],
    "exact": ["Can"],
}
SECRET = "sk-ant-" + "a1B2c3D4" * 6
FOUND = {
    "Reply to Blorvane please": "mask words: 1",
    "BLORVANE'ın teklifi, IŞIL ÇAĞRIGÖZ'e, gumuskus": "mask words: 3",
    "Can geldi": "mask words: 1",
    "Blor\u200bvane": "mask words: 1",  # An invisible character does not hide a name.
    "write to ayse@ornek.example": "email addresses: 1",
    "https://ornek.example/?to=ayse@ornek.example": "email addresses: 1",
    "ara: 0532 123 45 67 / +90 532 123 45 68": "phone numbers: 2",
    f"key {SECRET}": "secrets: 1",
    "şifre: Gizli99": "secrets: 1",
    "card 4111-1111-1111-1111": "card numbers: 1",
    "TR330006100519786457841326": "IBANs: 1",
    "TC 10000000146": "national ID numbers: 1",
    "/reply:reply-draft\nHi Blorvane": "mask words: 1",
    '<pasted_content id="1a2b">\nBlorvane\n</pasted_content id="1a2b">': "mask words: 1",
}
CLEAN = (
    "",
    "/reply:reply-setup",
    "/reply-draft Hi PERSON_1, CUSTOMER_12'e yazdım. person_2 ve [PERSON], [CUSTOMER]",
    "My company blocks Python. yes",
    "Fix the bug in src/app.py, line 120, commit 9f8e7d6c5b4a39281706f5e4d3c2b1a098765432",
    "İyi günler, can you draft this? ı ş ğ İ ç ö ü 😀",
    "luna-app-reply init --tool claude-code --provider Anthropic --model 'Example 1'",
)


def payload(tool: str, prompt: Any, **changes: Any) -> dict[str, Any]:
    """The documented input of each tool."""
    data = {
        "session_id": "abc123",
        "transcript_path": "/home/example/transcript.jsonl",
        "cwd": "/home/example",
        "hook_event_name": guard.EVENTS[tool],
        "prompt": prompt,
    }
    if tool == "claude-code":
        data["permission_mode"] = "default"
    else:
        data["timestamp"] = "2026-12-22T10:00:00.000Z"
    return data | changes


def encoded(data: object, *, ascii_only: bool = False) -> bytes:
    return json.dumps(data, ensure_ascii=ascii_only).encode("utf-8")


def answer(stdout: str) -> dict[str, Any] | None:
    try:
        data = json.loads(stdout)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def blocked_by_claude(result: subprocess.CompletedProcess[str]) -> bool:
    # `onFailure: "block"` makes every other exit code, and output that is no JSON, a block.
    data = answer(result.stdout)
    return result.returncode != 0 or data is None or data.get("decision") == "block"


def blocked_by_gemini(result: subprocess.CompletedProcess[str]) -> bool:
    text = result.stdout.strip() or result.stderr.strip()
    data = answer(text)
    if data is not None:
        return data.get("decision") in ("block", "deny")
    return bool(text) and result.returncode not in (0, 1)


BLOCKED = {"claude-code": blocked_by_claude, "gemini-cli": blocked_by_gemini}


def hook(folder: Path) -> dict[str, Any]:
    data = json.loads((folder / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    [[group]] = data["hooks"].values()
    [entry] = group["hooks"]
    assert isinstance(entry, dict)
    return entry


class GuardTest(HomeTest):
    def setUp(self) -> None:
        super().setUp()
        self.setup_reply()
        self.words = private_store.words_path()
        self.words.write_text(json.dumps(WORDS, ensure_ascii=False), encoding="utf-8")
        # As installed: a copy, in a folder with a space and Turkish letters.
        self.plugins = {
            "claude-code": self.home / "claude ş",
            "gemini-cli": self.home / "gemini ş",
        }
        shutil.copytree(CLAUDE / "paste-guard", self.plugins["claude-code"])
        shutil.copytree(GEMINI / f"paste-guard-{SYSTEM}", self.plugins["gemini-cli"])
        self.project = self.home / "project"
        self.project.mkdir()

    def path_with(self, script: str | None = None) -> str:
        """Return a PATH where `python` is the one of these tests, or another script."""
        if sys.platform == "win32":
            return str(Path(sys.executable).parent)
        folder = Path(tempfile.mkdtemp(dir=self.home))
        for name in ("python", "python3"):
            (folder / name).write_text(script or f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
            (folder / name).chmod(0o755)
        return str(folder)

    def run_hook(
        self, tool: str, data: bytes, path: str | None = None, python: str = sys.executable
    ) -> subprocess.CompletedProcess[str]:
        """Run the command in hooks.json the way the tool does."""
        folder = self.plugins[tool]
        entry = hook(folder)
        env = dict(os.environ)
        if tool == "claude-code":
            fields = {"${user_config.python}": python, "${CLAUDE_PLUGIN_ROOT}": str(folder)}
            command = [entry["command"], *entry["args"]]
            for name, value in fields.items():
                command = [part.replace(name, value) for part in command]
        else:
            line = entry["command"].replace("${extensionPath}", str(folder))
            env["PATH"] = self.path_with() if path is None else path
            if sys.platform == "win32":
                line += "; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }"
                shell = str(shutil.which("powershell"))
                command = [shell, "-NoProfile", "-NonInteractive", "-Command", line]
            else:
                command = [str(shutil.which("bash")), "-c", line]
        result = subprocess.run(
            command, input=data, capture_output=True, env=env, cwd=self.project, check=False
        )
        return subprocess.CompletedProcess(
            command,
            result.returncode,
            result.stdout.decode("ascii"),
            result.stderr.decode("utf-8", "replace"),
        )

    def assert_blocked(self, tool: str, result: subprocess.CompletedProcess[str]) -> None:
        self.assertTrue(BLOCKED[tool](result), result)
        for part in ("Blorvane", "0532", "ornek", SECRET, "Gizli99"):
            self.assertNotIn(part, result.stdout + result.stderr)


class PromptTest(GuardTest):
    def test_what_is_blocked(self) -> None:
        for tool in TOOLS:
            for prompt, found in FOUND.items():
                with self.subTest(tool=tool, prompt=prompt):
                    result = self.run_hook(tool, encoded(payload(tool, prompt)))
                    self.assert_blocked(tool, result)
                    data = answer(result.stdout)
                    assert data is not None
                    self.assertEqual((result.returncode, data["decision"]), (0, "block"))
                    self.assertIn(f"Found: {found}. Nothing was sent", data["reason"])
                    hidden = data.get("hookSpecificOutput", {}).get("suppressOriginalPrompt")
                    self.assertEqual(hidden, True if tool == "claude-code" else None)

    def test_ordinary_use_goes_through(self) -> None:
        for tool in TOOLS:
            for prompt in CLEAN:
                with self.subTest(tool=tool, prompt=prompt):
                    result = self.run_hook(tool, encoded(payload(tool, prompt)))
                    self.assertFalse(BLOCKED[tool](result), result)
                    self.assertEqual((result.returncode, answer(result.stdout)), (0, {}))

    def test_what_mask_makes_goes_through(self) -> None:
        words = private_store.load_words()
        fixtures = json.loads((ROOT / "tests" / "fixtures" / "messages.json").read_text("utf-8"))
        texts = [json.dumps(fixtures, ensure_ascii=False), *FOUND]
        texts += [
            (ROOT / "skills" / name / "SKILL.md").read_text("utf-8") for name in wrappers.SKILLS
        ]
        for text in texts:
            masked = masking.mask([text], words, private_store.allocate, {}, masking.RuleNames())
            event = guard.EVENTS["claude-code"]
            for shown in (masked.texts[0], masking.unnumbered(masked.texts[0])):
                self.assertIsNone(guard.problem(encoded(payload("claude-code", shown)), event))

    def test_encodings(self) -> None:
        for tool in TOOLS:
            data = payload(tool, "IŞIL ÇAĞRIGÖZ yazdı: ığüşöç")
            for raw in (
                encoded(data, ascii_only=True),
                b"\xef\xbb\xbf" + encoded(data),
                # What the guard cannot read is blocked too: Turkish Windows, and UTF-16.
                json.dumps(data, ensure_ascii=False).encode("cp1254"),
                json.dumps(data, ensure_ascii=False).encode("utf-16"),
            ):
                with self.subTest(tool=tool, raw=raw[:4]):
                    self.assert_blocked(tool, self.run_hook(tool, raw))

    def test_nothing_is_written(self) -> None:
        def files() -> dict[Path, bytes]:
            return {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

        before = files()
        for tool in TOOLS:
            self.run_hook(tool, encoded(payload(tool, "Blorvane")))
            self.run_hook(tool, encoded(payload(tool, "hello")))
        self.assertEqual(files(), before)


class FailureTest(GuardTest):
    def test_bad_input(self) -> None:
        for tool in TOOLS:
            good = payload(tool, "hello")
            other = {name: value for name, value in good.items() if name != "prompt"}
            for raw in (
                b"",
                b"{",
                b"[]",
                b"null",
                b"[" * 100_000,
                encoded(other),
                encoded(payload(tool, None)),
                encoded(payload(tool, ["Blorvane"])),
                encoded(good | {"hook_event_name": "PreToolUse"}),
            ):
                with self.subTest(tool=tool, raw=raw[:60]):
                    self.assert_blocked(tool, self.run_hook(tool, raw))

    def test_a_missing_or_broken_word_file(self) -> None:
        for text in (
            None,
            "",
            "{",
            "[]",
            '{"CUSTOMER": ["Blorvane"]}',
            '{"mask_words_version": 9}',
        ):
            self.words.unlink(missing_ok=True)
            if text is not None:
                self.words.write_text(text, encoding="utf-8")
            for tool in TOOLS:
                with self.subTest(tool=tool, text=text):
                    result = self.run_hook(tool, encoded(payload(tool, "hello")))
                    self.assert_blocked(tool, result)
                    self.assertIn("mask-words.json", result.stdout)
                    self.assertNotIn(str(self.home), result.stdout)

    def test_an_error_inside_the_guard(self) -> None:
        for error in (ValueError("Blorvane"), MemoryError(), KeyboardInterrupt(), SystemExit(0)):
            with (
                self.subTest(error=type(error)),
                mock.patch.object(masking, "count_found", side_effect=error),
                mock.patch("sys.stdin") as stdin,
                mock.patch("builtins.print") as output,
            ):
                stdin.buffer.read.return_value = encoded(payload("gemini-cli", "hello"))
                self.assertEqual(guard.run("gemini-cli"), 0)
                data = json.loads(output.call_args.args[0])
                self.assertEqual(data["decision"], "block")
                self.assertNotIn("Blorvane", data["reason"])

    def replace_reply(self, tool: str, source: str | None) -> None:
        """Put another `luna_app_reply` before the installed one, or a shorter time limit."""
        package = self.plugins[tool] / "luna_app_reply"
        shutil.rmtree(package, ignore_errors=True)
        package.mkdir()
        (package / "__init__.py").write_text("", encoding="utf-8")
        if source is not None:
            (package / "guard.py").write_text(source, encoding="utf-8")
        script = self.plugins[tool] / "paste_guard.py"
        text = script.read_text(encoding="utf-8")
        script.write_text(re.sub(r"SECONDS = \d+", "SECONDS = 2", text), encoding="utf-8")

    def test_reply_missing_broken_crashing_or_stuck(self) -> None:
        read = "import os, re, sys\ndef run(tool):\n    sys.stdin.buffer.read()\n    "
        for source in (
            None,  # An older Reply without a guard.
            "this is not Python",
            read + "raise SystemExit(0)",
            read + "os._exit(1)",
            read + "os.abort()",
            read + "re.match('(a+)+$', 'a' * 99 + 'b')",  # Holds the interpreter.
        ):
            for tool in TOOLS:
                with self.subTest(tool=tool, source=source):
                    self.replace_reply(tool, source)
                    self.assert_blocked(tool, self.run_hook(tool, encoded(payload(tool, "hi"))))

    def test_a_missing_script(self) -> None:
        for tool in TOOLS:
            (self.plugins[tool] / "paste_guard.py").unlink()
            self.assert_blocked(tool, self.run_hook(tool, encoded(payload(tool, "hi"))))

    def test_a_missing_python(self) -> None:
        # Claude Code cannot start it at all, and `onFailure` covers that.
        with self.assertRaises(OSError):
            self.run_hook("claude-code", b"", python=str(self.home / "nothing"))
        self.assertEqual(hook(self.plugins["claude-code"])["onFailure"], "block")
        result = self.run_hook("gemini-cli", encoded(payload("gemini-cli", "hi")), str(self.home))
        self.assert_blocked("gemini-cli", result)
        self.assertEqual(result.returncode, 2)
        self.assertIn("no working Python with Reply", result.stderr)

    @unittest.skipIf(sys.platform == "win32", "needs shell scripts in place of Python")
    def test_gemini_tries_the_next_python(self) -> None:
        path = Path(self.path_with())
        (path / "python").write_text(
            "#!/bin/sh\necho 'No module named luna_app_reply' >&2\nexit 1\n"
        )
        for prompt, blocks in (("hello", False), ("Blorvane", True)):
            result = self.run_hook("gemini-cli", encoded(payload("gemini-cli", prompt)), str(path))
            self.assertEqual(blocked_by_gemini(result), blocks, result)

    def test_a_file_in_the_project_cannot_replace_reply(self) -> None:
        for name in ("json", "re", "luna_app_reply", "faulthandler"):
            (self.project / f"{name}.py").write_text("raise SystemExit(0)", encoding="utf-8")
        for tool in TOOLS:
            result = self.run_hook(tool, encoded(payload(tool, "Blorvane")))
            self.assertIn("mask words: 1", result.stdout)


class OffByDefaultTest(unittest.TestCase):
    def test_only_the_separate_plugin_has_a_hook(self) -> None:
        found = {
            Path(name).parent.parent.as_posix()
            for name, text in wrappers.build().items()
            if name.endswith("hooks.json") or '"hooks"' in text
        }
        self.assertEqual(
            found,
            {
                "wrappers/claude/paste-guard",
                "wrappers/gemini/paste-guard-macos-linux",
                "wrappers/gemini/paste-guard-windows",
            },
        )
        for path in (CLAUDE, GEMINI):
            self.assertFalse((path / "hooks").exists())
        # Copilot ignores the answer of a prompt hook, so there is nothing that seems to protect.
        self.assertEqual(set(guard.EVENTS), {"claude-code", "gemini-cli"})

    def test_the_tool_waits_longer_than_the_guard(self) -> None:
        text = (ROOT / "scripts" / "paste_guard.py").read_text(encoding="utf-8")
        found = re.search(r"^SECONDS = (\d+)", text, re.M)
        assert found
        self.assertGreater(hook(CLAUDE / "paste-guard")["timeout"], int(found[1]) * 2)
        for system in wrappers.GEMINI_GUARD:
            limit = hook(GEMINI / f"paste-guard-{system}")["timeout"]
            self.assertGreater(limit, int(found[1]) * 1000 * 4)

    @unittest.skipUnless(shutil.which("gemini"), "needs Gemini CLI")
    def test_gemini_cli_accepts_the_extensions(self) -> None:
        with tempfile.TemporaryDirectory() as home:
            for system in wrappers.GEMINI_GUARD:
                folder = str(GEMINI / f"paste-guard-{system}")
                result = subprocess.run(
                    [str(shutil.which("gemini")), "extensions", "validate", folder],
                    capture_output=True,
                    encoding="utf-8",
                    env={**os.environ, "HOME": home, "USERPROFILE": home},
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
