"""Tests for codeql_plan.py."""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import codeql_plan


class CodeqlPlanTests(unittest.TestCase):
    def test_auto_follows_visibility(self) -> None:
        self.assertTrue(codeql_plan.should_run("auto", private=False))
        self.assertFalse(codeql_plan.should_run("auto", private=True))

    def test_overrides(self) -> None:
        self.assertTrue(codeql_plan.should_run("on", private=True))
        self.assertFalse(codeql_plan.should_run("off", private=False))
        self.assertTrue(codeql_plan.should_run("off", private=False, event="pull_request"))
        self.assertFalse(codeql_plan.should_run("off", private=True, event="pull_request"))
        with self.assertRaises(SystemExit):
            codeql_plan.should_run("yes", private=False)

    def test_languages(self) -> None:
        def names(*files: str, extra: tuple[str, ...] = ()) -> dict[str, str]:
            return {i["language"]: i["build"] for i in codeql_plan.languages(list(files), extra)}

        self.assertEqual(names("README.md"), {"actions": "none"})
        self.assertEqual(
            names("a.py", "b.java", "docs/site.js"),
            {"actions": "none", "python": "none"},
        )
        java = ("java-kotlin",)
        self.assertEqual(
            names("a.py", "b.java", extra=java),
            {
                "actions": "none",
                "python": "none",
                "java-kotlin": "none",
            },
        )
        self.assertEqual(names("b.java", "c.kt", extra=java)["java-kotlin"], "autobuild")
        self.assertEqual(names("prompts/a.md", extra=java), {"actions": "none"})
        with self.assertRaises(SystemExit):
            names("a.py", extra=("cobol",))

    def test_unscanned_code_is_named(self) -> None:
        files = ["a.py", "src/a.ts", "docs/site.js"]
        self.assertEqual(codeql_plan.not_scanned(files), ["javascript-typescript"])
        self.assertEqual(codeql_plan.not_scanned(files, ["javascript-typescript"]), [])
        self.assertEqual(codeql_plan.not_scanned(["prompts/a.md", "docs/site.js"]), [])

    def test_main_cli_outputs_and_errors(self) -> None:
        for bad_argv in (
            ["codeql_plan.py"],
            ["codeql_plan.py", ".", "maybe"],
            ["codeql_plan.py", ".", "false", "--wrong", "pull_request"],
        ):
            with self.assertRaises(SystemExit):
                codeql_plan.main(bad_argv)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            identity = ("-c", "user.name=t", "-c", "user.email=t@example.com")
            subprocess.run(["git", *identity, "-C", str(root), "init", "-q"], check=True, capture_output=True)
            (root / "app.py").write_text("print('hi')\n", encoding="utf-8")
            subprocess.run(["git", *identity, "-C", str(root), "add", "app.py"], check=True, capture_output=True)

            with self.assertRaises(FileNotFoundError):
                codeql_plan.main(["codeql_plan.py", str(root), "false"])

            cfg = root / codeql_plan.CONFIG
            cfg.parent.mkdir(parents=True)
            cfg.write_text("{not json", encoding="utf-8")
            with self.assertRaises(json.JSONDecodeError):
                codeql_plan.main(["codeql_plan.py", str(root), "false"])

            def run_main(*args: str) -> tuple[int, str]:
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    code = codeql_plan.main(["codeql_plan.py", str(root), *args])
                return code, out.getvalue()

            cfg.write_text(json.dumps({"codeql": "auto"}), encoding="utf-8")
            code, out = run_main("false")
            self.assertEqual(code, 0)
            self.assertIn("run=true\n", out)
            matrix_line = [line for line in out.splitlines() if line.startswith("matrix=")][0]
            matrix = json.loads(matrix_line.removeprefix("matrix="))
            self.assertEqual(
                matrix["include"],
                [{"language": "actions", "build": "none"}, {"language": "python", "build": "none"}],
            )

            _, out = run_main("true")
            self.assertIn("run=false\n", out)

            cfg.write_text(json.dumps({"codeql": "off"}), encoding="utf-8")
            _, out = run_main("false", "--event", "pull_request")
            self.assertIn("run=true\n", out)
            _, out = run_main("true", "--event", "pull_request")
            self.assertIn("run=false\n", out)


if __name__ == "__main__":
    unittest.main()
