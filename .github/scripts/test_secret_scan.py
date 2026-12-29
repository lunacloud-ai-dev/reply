"""Tests for secret_scan.py. Sample values are assembled so this file holds no token shapes."""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import secret_scan


class SecretScanTests(unittest.TestCase):
    def test_known_formats_are_found(self) -> None:
        samples = {
            "GitHub token": "ghp_" + "a1" * 18,
            "AWS access key": "AKIA" + "ABCD" * 4,
            "Anthropic key": "sk-" + "ant-" + "a1" * 20,
            "private key": "-----BEGIN RSA " + "PRIVATE KEY-----",
            "GCP service account": '{"type": ' + '"service_account"}',
            "database URI": "postgres://" + "admin:pw" + "@db.example.com/app",
            "JWT token": "eyJ" + "abcDEF1234" + ".eyJ" + "xyz9876543" + "." + "sig12345678",
        }
        for kind, value in samples.items():
            self.assertEqual(secret_scan.scan_text(f"ok\nkey = '{value}'\n"), [(2, kind)])

    def test_anchored_exceptions(self) -> None:
        self.assertTrue(secret_scan.is_exempt("foo", ("foo",)))
        self.assertTrue(secret_scan.is_exempt("foo/bar.txt", ("foo",)))
        self.assertTrue(secret_scan.is_exempt("foo/bar.txt", ("foo/",)))
        self.assertFalse(secret_scan.is_exempt("bar.txt", ("foo/",)))
        self.assertFalse(secret_scan.is_exempt("foobar.txt", ("foo",)))

    def test_history_finds_deleted_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()

            def git(*args: str) -> None:
                identity = ("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false")
                subprocess.run(["git", *identity, "-C", str(root), *args], check=True, capture_output=True)

            def scan(*args: str, where: Path = root) -> tuple[int, str]:
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    code = secret_scan.main(["x", str(where), *args])
                return code, out.getvalue()

            git("init", "-q")
            token = "ghp_" + "a1" * 18
            (root / "old name\u00e9.txt").write_text(f"ok\n{token}\n", encoding="utf-8")
            (root / "big.txt").write_text("x" * (secret_scan.MAX_BYTES + 1), encoding="utf-8")
            git("add", "-A")
            git("commit", "-qm", "one")
            git("rm", "-q", "*.txt")
            (root / "keep.md").write_text("ok\n", encoding="utf-8")
            git("add", "-A")
            git("commit", "-qm", "two")
            self.assertEqual(scan()[0], 0)
            code, out = scan("--history")
            self.assertEqual(code, 1)
            self.assertIn("possible GitHub token in git history: old name\\xe9.txt line 2", out)
            self.assertIn("big.txt", out)
            self.assertNotIn(token, out)

            clone = Path(tmp) / "shallow"
            subprocess.run(["git", "clone", "-q", "--depth=1", root.as_uri(), str(clone)], check=True, capture_output=True)
            code, out = scan("--history", where=clone)
            self.assertEqual(code, 1)
            self.assertIn("full clone", out)

            (root / ".github").mkdir()
            config = {"secret_exceptions": {"old name\u00e9.txt": "test fixture"}}
            (root / ".github" / "repo-standard.json").write_text(json.dumps(config), encoding="utf-8")
            self.assertEqual(scan("--history")[0], 0)

    def test_ordinary_text_is_clean(self) -> None:
        text = "sk-learn, ghp_short, task-force, AKIA, https://github.com/a/b\n"
        self.assertEqual(secret_scan.scan_text(text), [])

    def test_annotation_escaping_in_main(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            identity = ("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false")
            subprocess.run(["git", *identity, "-C", str(root), "init", "-q"], check=True, capture_output=True)
            weird = "a:b,c%d.txt"
            token = "ghp_" + "a1" * 18
            (root / weird).write_text(token + "\n", encoding="utf-8")
            subprocess.run(["git", *identity, "-C", str(root), "add", "-A"], check=True, capture_output=True)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = secret_scan.main(["x", str(root)])
            self.assertEqual(code, 1)
            self.assertIn("file=a%3Ab%2Cc%25d.txt,line=1::", out.getvalue())

    def test_exceptions_validation_and_main_skips(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            cfg = root / ".github" / "repo-standard.json"
            cfg.parent.mkdir(parents=True)
            cfg.write_text(json.dumps({"secret_exceptions": {"a.txt": ""}}), encoding="utf-8")
            with self.assertRaises(SystemExit):
                secret_scan.exceptions(root)
            cfg.write_text(json.dumps({"secret_exceptions": {}}), encoding="utf-8")

            identity = ("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false")
            subprocess.run(["git", *identity, "-C", str(root), "init", "-q"], check=True, capture_output=True)
            (root / "huge.bin").write_text("x" * (secret_scan.MAX_BYTES + 1), encoding="utf-8")
            (root / "deleted.txt").write_text("gone\n", encoding="utf-8")
            subprocess.run(["git", *identity, "-C", str(root), "add", "-A"], check=True, capture_output=True)
            subprocess.run(["git", *identity, "-C", str(root), "commit", "-qm", "init"], check=True, capture_output=True)
            (root / "deleted.txt").unlink()
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = secret_scan.main(["x", str(root)])
            self.assertEqual(code, 0)
            self.assertIn("skipped by secret scan", out.getvalue())
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(secret_scan.scan_history(root, ("deleted.txt",)), 0)
            self.assertIn("history scan:", out.getvalue())

    def test_scan_history_cat_file_errors(self) -> None:
        fake_git = lambda root, *args, stdin="": (
            b"false\n"
            if args[0] == "rev-parse"
            else b":100644 100644 abcdef abcdef A\0a.txt\0"
            if args[0] == "log"
            else b"abcdef 10\n"
        )
        fake_proc = mock.Mock()
        fake_proc.stdin = io.BytesIO()
        fake_proc.stdout = io.BytesIO(b"")
        fake_proc.wait.return_value = 0
        with (
            mock.patch.object(secret_scan, "git", side_effect=fake_git),
            mock.patch.object(secret_scan.subprocess, "Popen", return_value=fake_proc),
            contextlib.redirect_stdout(io.StringIO()),
            self.assertRaisesRegex(RuntimeError, "not complete"),  # a cut-off answer is not a clean history
        ):
            secret_scan.scan_history(Path("."), ())

        fake_proc_fail = mock.Mock()
        fake_proc_fail.stdin = io.BytesIO()
        fake_proc_fail.stdout = io.BytesIO(b"")
        fake_proc_fail.wait.return_value = 1
        fake_proc_fail.args = ["git", "cat-file"]
        with (
            mock.patch.object(secret_scan, "git", side_effect=fake_git),
            mock.patch.object(secret_scan.subprocess, "Popen", return_value=fake_proc_fail),
            self.assertRaises(subprocess.CalledProcessError),
        ):
            secret_scan.scan_history(Path("."), ())


if __name__ == "__main__":
    unittest.main()
