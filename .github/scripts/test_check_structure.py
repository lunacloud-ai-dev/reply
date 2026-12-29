"""Tests for check_structure.py."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_structure


def _make_repo(root: Path, config: dict | None = None) -> list[str]:
    for rel in check_structure.REQUIRED:
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("clean\n", encoding="utf-8")
    cfg = {"is_template": False} if config is None else config
    (root / check_structure.CONFIG).write_text(json.dumps(cfg), encoding="utf-8")
    return list(check_structure.REQUIRED)


class CheckStructureTests(unittest.TestCase):
    def test_tracked_files_reads_git_index(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            identity = ("-c", "user.name=t", "-c", "user.email=t@example.com")
            subprocess.run(["git", *identity, "-C", str(root), "init", "-q"], check=True, capture_output=True)
            (root / "README.md").write_text("hi\n", encoding="utf-8")
            (root / "docs").mkdir()
            (root / "docs" / "index.html").write_text("<html/>\n", encoding="utf-8")
            subprocess.run(["git", *identity, "-C", str(root), "add", "-A"], check=True, capture_output=True)
            self.assertEqual(sorted(check_structure.tracked_files(root)), ["README.md", "docs/index.html"])

    def test_missing_config_returns_missing_required(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            problems = check_structure.check(Path(tmp), [], "lunacloud-ai-dev/demo")
            self.assertEqual(len(problems), len(check_structure.REQUIRED))
            self.assertTrue(all(p.startswith("missing required file:") for p in problems))

    def test_folders_docs_and_placeholders(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = _make_repo(root)
            self.assertEqual(check_structure.check(root, files, "lunacloud-ai-dev/demo"), [])

            bad_files = [
                *files,
                "custom/a.txt",
                "docs/whats-new.md",
                "docs/notes.md",
                "docs/adr/0001-test.md",
            ]
            problems = check_structure.check(root, bad_files, "lunacloud-ai-dev/demo")
            self.assertEqual(len(problems), 3)
            self.assertTrue(any("custom/" in p for p in problems))
            self.assertTrue(any("docs/notes.md" in p for p in problems))
            self.assertTrue(any("docs/adr/0001-test.md" in p for p in problems))
            self.assertFalse(any("docs/whats-new.md" in p for p in problems))

            cfg = {"is_template": False, "extra_top_level": {"custom": "test data"}}
            (root / check_structure.CONFIG).write_text(json.dumps(cfg), encoding="utf-8")
            (root / "README.md").write_text("{{PROJECT_NAME}}\n", encoding="utf-8")
            (root / "scripts" / "check.sh").write_text("# TEMPLATE-MARKER\n", encoding="utf-8")
            problems = check_structure.check(root, [*files, "custom/a.txt"], "lunacloud-ai-dev/demo")
            self.assertEqual(len(problems), 1)
            self.assertIn("README.md: template placeholder left", problems[0])
            problems = check_structure.check(root, [*files, "src/app.py"], "lunacloud-ai-dev/demo")
            self.assertEqual(len(problems), 2)
            self.assertTrue(any("scripts/check.sh: the repo has code" in p for p in problems))

    def test_template_repo_handling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = _make_repo(root, config={"is_template": True})
            (root / "README.md").write_text("{{PROJECT_NAME}}\n", encoding="utf-8")
            self.assertEqual(
                check_structure.check(root, files, f"lunacloud-ai-dev/{check_structure.TEMPLATE_REPO}"), []
            )
            self.assertEqual(check_structure.check(root, files, ""), [])
            problems = check_structure.check(root, files, "lunacloud-ai-dev/generated")
            self.assertEqual(len(problems), 1)
            self.assertIn("not initialised", problems[0])

    def test_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("FILL-IN later\n", encoding="utf-8")
            files = ["private_docs/README.md", "private_docs/.gitkeep", "private_docs/notes.md"]
            found = check_structure.warnings(root, files, "false")
            self.assertEqual(len(found), 2)
            self.assertTrue(any("FILL-IN" in w for w in found))
            self.assertTrue(any("private_docs/" in w for w in found))
            self.assertEqual(check_structure.warnings(root, files, "true"), [found[0]])
            (root / "README.md").write_text("Complete\n", encoding="utf-8")
            self.assertEqual(
                check_structure.warnings(root, ["private_docs/README.md", "private_docs/.gitkeep"], "false"), []
            )

    def test_main_exit_codes_and_default_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = _make_repo(root)
            (root / "README.md").write_text("FILL-IN\n", encoding="utf-8")
            env = {"GITHUB_REPOSITORY": "lunacloud-ai-dev/demo", "REPO_IS_PRIVATE": "false"}
            with (
                mock.patch.dict(os.environ, env, clear=False),
                mock.patch("check_structure.tracked_files", return_value=[*files, "private_docs/a.md"]),
                contextlib.chdir(root),
                contextlib.redirect_stdout(io.StringIO()) as out,
            ):
                code = check_structure.main(["check_structure.py"])
            self.assertEqual(code, 0)
            self.assertIn("::warning::README.md still has FILL-IN sections", out.getvalue())
            self.assertIn("::warning::this repo is public", out.getvalue())
            self.assertIn("structure check: 0 problem(s)", out.getvalue())

            (root / "LICENSE").unlink()
            with (
                mock.patch.dict(os.environ, env, clear=False),
                mock.patch("check_structure.tracked_files", return_value=files),
                contextlib.redirect_stdout(io.StringIO()) as out,
            ):
                code = check_structure.main(["check_structure.py", str(root)])
            self.assertEqual(code, 1)
            self.assertIn("missing required file: LICENSE", out.getvalue())
            self.assertIn("structure check: 1 problem(s)", out.getvalue())


if __name__ == "__main__":
    unittest.main()
