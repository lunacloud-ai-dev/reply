"""Tests for the red-flag scanner and the workflow guard (stdlib unittest).

Run: python3 -I -m unittest discover -s .github/scripts -p 'test_*.py'
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_workflows
import redflag_scan

SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"


def rules(source: str) -> set[str]:
    return {finding.rule for finding in redflag_scan.scan_source("x.py", source)}


class RedFlagScanTests(unittest.TestCase):
    def test_clean_code_has_no_findings(self) -> None:
        self.assertEqual(rules("import json\nprint(json.dumps({'a': 1}))\n"), set())

    def test_eval_and_exec_are_flagged(self) -> None:
        self.assertIn("eval-exec", rules("eval('1+1')\n"))
        self.assertIn("eval-exec", rules("exec('x=1')\n"))

    def test_attribute_eval_is_not_a_builtin_call(self) -> None:
        self.assertNotIn("eval-exec", rules("model.eval()\n"))

    def test_unsafe_loaders_and_os_calls_are_flagged(self) -> None:
        self.assertIn("unsafe-call", rules("import pickle\npickle.loads(b'')\n"))
        self.assertIn("unsafe-call", rules("import os\nos.system('ls')\n"))
        self.assertIn("unsafe-call", rules("import os\nos.popen('ls')\n"))

    def test_shell_true_is_flagged_but_list_form_is_not(self) -> None:
        self.assertIn("shell-true", rules("import subprocess\nsubprocess.run('ls', shell=True)\n"))
        self.assertEqual(rules("import subprocess\nsubprocess.run(['ls'], shell=False)\n"), set())

    def test_subprocess_with_string_is_flagged(self) -> None:
        self.assertIn("subprocess-string", rules("import subprocess\nsubprocess.Popen('ls -l')\n"))
        self.assertEqual(rules("import subprocess\nsubprocess.Popen(['ls', '-l'])\n"), set())

    def test_ctypes_import_is_flagged(self) -> None:
        self.assertIn("ctypes", rules("import ctypes\n"))
        self.assertIn("ctypes", rules("from ctypes import cdll\n"))

    def test_base64_blob_is_flagged_but_plain_text_is_not(self) -> None:
        blob = "QUJD" * 40  # 160 chars, decodes as base64
        self.assertIn("base64-blob", rules(f"X = '{blob}'\n"))
        self.assertEqual(rules("X = 'not-a-blob ' * 20\n"), set())

    def test_unlisted_host_is_flagged_and_listed_host_is_not(self) -> None:
        self.assertIn("host", rules("U = 'https://evil.example.net/x'\n"))
        self.assertEqual(rules("U = 'https://api.github.com/repos'\n"), set())

    def test_credential_paths_are_flagged(self) -> None:
        self.assertIn("credential-path", rules("P = '~/.ssh/id_ed25519'\n"))
        self.assertIn("credential-path", rules("P = '.env'\n"))
        self.assertNotIn("credential-path", rules("P = '.env.example'\n"))

    def test_syntax_error_is_reported(self) -> None:
        self.assertIn("parse", rules("def broken(:\n"))

    def test_scan_tree_skips_tests_and_honours_allowlist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src" / "x").mkdir(parents=True)
            (root / "src" / "x" / "tests").mkdir()
            (root / "src" / "x" / "a.py").write_text("eval('1')\n", encoding="utf-8")
            (root / "src" / "x" / "tests" / "b.py").write_text("eval('1')\n", encoding="utf-8")
            found = [f.path for f in redflag_scan.scan_tree(root)]
            self.assertEqual(found, ["src/x/a.py"])

            (root / ".github").mkdir()
            entry = {"path": "src/x/a.py", "rule": "eval-exec", "reason": "test fixture"}
            config = root / ".github" / "repo-standard.json"
            config.write_text(json.dumps({"redflag_exceptions": [entry]}), encoding="utf-8")
            self.assertEqual(redflag_scan.scan_tree(root), [])

            entry["reason"] = ""
            config.write_text(json.dumps({"redflag_exceptions": [entry]}), encoding="utf-8")
            with self.assertRaises(SystemExit):
                redflag_scan.scan_tree(root)

    def test_extra_hosts_are_allowed(self) -> None:
        source = "U = 'https://example.org/x'\n"
        self.assertEqual(redflag_scan.scan_source("x.py", source, {"example.org"}), [])

    def test_scan_tree_scans_skills_and_detects_aliases_and_dynamic_calls(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "skills" / "demo" / "scripts"
            target.mkdir(parents=True)
            (target / "run.py").write_text("eval('1')\n", encoding="utf-8")
            self.assertEqual([f.path for f in redflag_scan.scan_tree(root)], ["skills/demo/scripts/run.py"])
        self.assertIn("unsafe-call", rules("from os import system\nsystem('ls')\n"))
        self.assertIn("subprocess-string", rules("import subprocess as sp\ncmd = 'ls'\nsp.run(cmd)\n"))
        self.assertIn("subprocess-string", rules("import subprocess\nsubprocess.Popen(cmd)\n"))
        self.assertIn("subprocess-string", rules("from subprocess import run as r\nr(f'ls {x}')\n"))
        self.assertIn("dynamic-code", rules("__import__('os')\n"))
        self.assertIn("dynamic-code", rules("compile('1', 'x', 'eval')\n"))
        self.assertEqual(rules("import re\nre.compile('a')\n"), set())
        self.assertIn("unsafe-call", rules("import os\ngetattr(os, 'system')('ls')\n"))
        self.assertIn("eval-exec", rules("from builtins import eval as e\ne('1')\n"))

    def test_round2_redflag_gaps(self) -> None:
        self.assertIn("unsafe-call", rules("import builtins\nbuiltins.getattr(x, 'system')\n"))
        self.assertIn("unsafe-call", rules("getattr(x, attr_name)\n"))
        self.assertIn("dynamic-code", rules("import importlib\nimportlib.import_module('os')\n"))
        self.assertIn("dynamic-code", rules("from importlib import import_module as im\nim('os')\n"))
        self.assertIn("unsafe-import", rules("from os import *\n"))
        self.assertIn("unsafe-import", rules("from subprocess import *\n"))
        self.assertIn("shell-true", rules("import subprocess\nsubprocess.run(['ls'], shell=1)\n"))
        self.assertIn("shell-true", rules("import subprocess\nsubprocess.run(['ls'], shell='yes')\n"))

    def test_other_ways_to_start_a_program(self) -> None:
        for code in (
            "import os\nos.execv('/bin/sh', [])\n",
            "import os\nos.spawnlp(0, 'sh')\n",
            "import os\nos.posix_spawn('/bin/sh', [], {})\n",
            "import subprocess\nsubprocess.getoutput('id')\n",
            "import asyncio\nasyncio.create_subprocess_shell('id')\n",
            "import runpy\nrunpy.run_path('x')\n",
            "import subprocess\nf = subprocess.run\nf('id')\n",
            "from subprocess import run\nf = run\n",
            "from os import system as s\nx = [s]\n",
            "e = eval\ne('1')\n",
            "import builtins\ne = builtins.exec\n",
        ):
            with self.subTest(code):
                self.assertIn("unsafe-call", rules(code))
        for code in (
            "import subprocess\ndef f(p: subprocess.Popen) -> subprocess.Popen:\n    return p\n",
            "import os\nprint(os.environ, os.path.join('a', 'b'))\n",
            "model.eval()\nx = model.run\n",
        ):
            with self.subTest(code):
                self.assertEqual(rules(code), set())

    def test_repository_is_clean(self) -> None:
        root = Path(__file__).resolve().parents[2]
        self.assertEqual([f.render() for f in redflag_scan.scan_tree(root)], [])

    def test_edge_cases_and_main_cli(self) -> None:
        invalid_b64 = "A" * 121  # length % 4 == 1 fails strict base64 decoding
        self.assertEqual(rules(f"X = '{invalid_b64}'\n"), set())
        self.assertEqual(rules("getattr(x)\ngetattr(x, 'safe_attr')\n"), set())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "src" / "ok.py").write_text("x = 1\n", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = redflag_scan.main(["redflag_scan.py", str(root)])
            self.assertEqual(code, 0)
            self.assertIn("red-flag scan: 0 finding(s)", out.getvalue())

            (root / "src" / "bad.py").write_text("eval('1')\n", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = redflag_scan.main(["redflag_scan.py", str(root)])
            self.assertEqual(code, 1)
            self.assertIn("src/bad.py:1: [eval-exec]", out.getvalue())
            self.assertIn("red-flag scan: 1 finding(s)", out.getvalue())


class WorkflowGuardTests(unittest.TestCase):
    def _check(self, text: str) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "w.yml"
            path.write_text(text, encoding="utf-8")
            return check_workflows.check_file(path)

    def test_compliant_workflow_passes(self) -> None:
        text = (
            "on: push\n"
            "permissions:\n"
            "  contents: read\n"
            "jobs:\n"
            "  a:\n"
            "    steps:\n"
            f"      - uses: actions/checkout@{SHA} # v7\n"
            "        with:\n"
            "          persist-credentials: false\n"
            "      - run: echo hi\n"
        )
        self.assertEqual(self._check(text), [])

    def test_unpinned_action_is_flagged(self) -> None:
        text = "permissions: {}\njobs:\n  a:\n    steps:\n      - uses: actions/setup-python@v5\n"
        self.assertTrue(any("not pinned" in p for p in self._check(text)))

    def test_local_action_is_allowed(self) -> None:
        text = "permissions: {}\njobs:\n  a:\n    uses: ./.github/workflows/x.yml\n"
        self.assertEqual(self._check(text), [])

    def test_pull_request_target_is_flagged(self) -> None:
        text = "on:\n  pull_request_target:\npermissions: {}\n"
        self.assertTrue(any("pull_request_target" in p for p in self._check(text)))

    def test_missing_top_level_permissions_is_flagged(self) -> None:
        self.assertTrue(any("permissions" in p for p in self._check("on: push\njobs: {}\n")))

    def test_reusable_only_workflow_may_omit_top_level_permissions(self) -> None:
        text = "on:\n  workflow_call:\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
        self.assertEqual(self._check(text), [])

    def test_checkout_without_persist_off_is_flagged(self) -> None:
        text = (
            "permissions: {}\n"
            "jobs:\n"
            "  a:\n"
            "    steps:\n"
            f"      - uses: actions/checkout@{SHA}\n"
            "        with:\n"
            "          fetch-depth: 0\n"
            "      - run: echo hi\n"
        )
        self.assertTrue(any("persist-credentials" in p for p in self._check(text)))

    def test_forbidden_triggers_run_interpolation_and_local_action_audit(self) -> None:
        for trigger in ("workflow_run", "issue_comment"):
            text = f"on:\n  {trigger}:\npermissions: {{}}\n"
            self.assertTrue(any(trigger in p for p in self._check(text)), trigger)
        inj = (
            "on: push\npermissions: {}\njobs:\n  a:\n    steps:\n"
            "      - run: |\n          echo \"${{ github.event.issue.title }}\"\n"
        )
        self.assertTrue(any("interpolation" in p for p in self._check(inj)))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            act = root / ".github" / "actions" / "local"
            act.mkdir(parents=True)
            (act / "action.yml").write_text("runs:\n  steps:\n    - uses: actions/checkout@v4\n", encoding="utf-8")
            wf = root / ".github" / "workflows"
            wf.mkdir(parents=True)
            path = wf / "w.yml"
            path.write_text(
                "on: push\npermissions: {}\njobs:\n  a:\n    steps:\n"
                "      - uses: ./.github/actions/local\n",
                encoding="utf-8",
            )
            problems = check_workflows.check_file(path, repo_root=root)
            self.assertTrue(any("not SHA-pinned" in p for p in problems))

    def test_round2_workflow_guard_bypasses(self) -> None:
        # Scalar/flow/quoted forbidden triggers flagged; comment does not trigger false positive
        for trig_line in (
            "on: pull_request_target",
            'on: "workflow_run"',
            'on: [push, "issue_comment"]',
        ):
            self.assertTrue(any("forbidden" in p for p in self._check(f"{trig_line}\npermissions: {{}}\n")), trig_line)
        self.assertEqual(self._check("on: push # pull_request_target:\npermissions: {}\n"), [])
        # Commented persist-credentials: false must NOT satisfy checkout guard
        commented = (
            f"on: push\npermissions: {{}}\njobs:\n  a:\n    steps:\n"
            f"      - uses: actions/checkout@{SHA}\n"
            f"        # persist-credentials: false\n"
        )
        self.assertTrue(any("persist-credentials" in p for p in self._check(commented)))
        # Double-quoted YAML escapes, github.ref, github.base_ref, multiline quoted run, nested braces
        start = "on: push\npermissions: {}\njobs:\n  a:\n    steps:\n"
        for step in (
            r'      - run: "\u0024{{ github.head_ref }}"',
            "      - run: echo ${{ github.ref }}",
            "      - run: echo ${{ github.base_ref }}",
            '      - run: "echo\n      ${{ github.head_ref }}"',
            "      - { env: { A: 1 }, run: 'echo ${{ github.head_ref }}' }",
        ):
            with self.subTest(step):
                self.assertTrue(any("interpolation" in p for p in self._check(f"{start}{step}\n")))
        flow_uses = f"{start}      - {{ env: {{ A: 1 }}, uses: evil/x@v1 }}\n"
        self.assertTrue(any("not pinned" in p for p in self._check(flow_uses)))
        # Recursive local action audit and cycle guard
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a1 = root / ".github" / "actions" / "a1"
            a2 = root / ".github" / "actions" / "a2"
            a1.mkdir(parents=True)
            a2.mkdir(parents=True)
            (a1 / "action.yml").write_text("runs:\n  steps:\n    - uses: ./.github/actions/a2\n", encoding="utf-8")
            (a2 / "action.yml").write_text(
                "runs:\n  steps:\n    - uses: ./.github/actions/a1\n    - uses: evil/x@v1\n", encoding="utf-8"
            )
            wf = root / ".github" / "workflows" / "w.yml"
            wf.parent.mkdir(parents=True)
            wf.write_text("on: push\npermissions: {}\njobs:\n  a:\n    steps:\n      - uses: ./.github/actions/a1\n", encoding="utf-8")
            probs = check_workflows.check_file(wf, repo_root=root)
            self.assertTrue(any("cyclic" in p for p in probs))
            self.assertTrue(any("not SHA-pinned" in p for p in probs))

    def test_untrusted_expressions_in_every_yaml_style(self) -> None:
        start = "on: push\npermissions: {}\njobs:\n  a:\n    steps:\n"
        bad = {
            "head_ref": "- run: echo ${{ github.head_ref }}",
            "ref_name": "- run: echo ${{ github.ref_name }}",
            "brackets": "- run: echo ${{ github['event']['issue']['title'] }}",
            "computed": "- run: echo ${{ github[env.KEY] }}",
            "whole object": "- run: echo '${{ toJSON(github) }}'",
            "whole object, spaced": "- run: echo '${{ toJSON( github ) }}'",
            "upper case": "- run: echo ${{ GitHub.Head_Ref }}",
            "braces in a string": "- run: echo ${{ format('}}', github.head_ref) }}",
            "block with comment": "- run: | # hi\n          echo ${{ github.event.issue.title }}",
            "block with indent": "- run: >2-\n          echo ${{ github.event.issue.title }}",
            "plain, many lines": "- run: echo\n          ${{ github.event.issue.title }}",
            "value on the next line": "- run:\n          echo ${{ github.event.issue.title }}",
            "split expression": "- run: |\n          echo ${{\n            github.head_ref }}",
            "flow": "- { name: x, run: 'echo ${{ github.head_ref }}' }",
            "quoted key": '- "run": echo ${{ github.head_ref }}',
            "second key": "- name: x\n        run: echo ${{ github.head_ref }}",
            "script input": "- with:\n          script: |\n            x('${{ github.event.issue.title }}')",
        }
        for label, step in bad.items():
            with self.subTest(label):
                problems = self._check(f"{start}      {step}\n")
                self.assertEqual(["interpolation" in p for p in problems], [True], problems)
        good = (
            "- run: echo ${{ github.event_name }} ${{ github.sha }} ${{ github.repository }}",
            "- run: echo ${{ steps.x.outputs.github }} ${{ contains(env.A, 'github') }}",
            "- env:\n          T: ${{ github.event.issue.title }}\n        run: echo \"$T\"",
            "- run: echo hi\n        env:\n          T: ${{ github.head_ref }}",
            "- if: github.event.action == 'opened'\n        run: |\n          echo hi",
        )
        for step in good:
            with self.subTest(step):
                self.assertEqual(self._check(f"{start}      {step}\n"), [])

    def test_flow_steps_comments_and_quoted_trigger(self) -> None:
        start = "on: push\npermissions: {}\njobs:\n  a:\n"
        for steps in (
            '    steps: [{ run: "echo ${{ github.head_ref }}" }]',
            "    steps:\n      - { run: 'echo ${{ github.head_ref }}' }",
            '    steps:\n      - { name: "x", run: echo\n          ${{ github.head_ref }} }',
            '    steps:\n      - { run: "a", name: x,\n          script: "${{ github.head_ref }}" }',
        ):
            with self.subTest(steps):
                self.assertEqual(["interpolation" in p for p in self._check(f"{start}{steps}\n")], [True])
        checkout = f"{start}    steps:\n      - uses: actions/checkout@{SHA}\n        with:\n"
        for value in ("it's # persist-credentials: false", 'a "b # persist-credentials: false'):
            with self.subTest(value):
                self.assertEqual(len(self._check(f"{checkout}          ref: {value}\n")), 1)
        flow = f'{start}    steps:\n      - {{ uses: actions/checkout@{SHA}, with: {{ ref: "a # b", persist-credentials: false }} }}\n'
        self.assertEqual(self._check(flow), [])
        self.assertEqual(self._check(f"{start}    steps:\n      - run: 'it''s \"#\" fine' # github.head_ref\n"), [])
        for trigger in ('"on": pull_request_target', "'on': workflow_run"):
            self.assertTrue(any("forbidden" in p for p in self._check(f"{trigger}\npermissions: {{}}\n")), trigger)

    def test_uses_in_other_yaml_styles(self) -> None:
        for step in ('"uses": evil/x@v1', "uses : evil/x@v1", "{ uses: evil/x@v1 }", "{ name: x, uses: evil/x@v1 }",
                     "uses:\n          evil/x@v1"):  # fmt: skip
            with self.subTest(step):
                text = f"on: push\npermissions: {{}}\njobs:\n  a:\n    steps:\n      - {step}\n"
                self.assertEqual(len(self._check(text)), 1)

    def test_repository_workflows_pass(self) -> None:
        root = Path(__file__).resolve().parents[2] / ".github" / "workflows"
        self.assertEqual(check_workflows.main(["x", str(root)]), 0)

    def test_edge_cases_local_action_errors_and_main_cli(self) -> None:
        start = "on: push\npermissions: {}\njobs:\n  a:\n    steps:\n"
        # Single-quoted escaped apostrophe in _strip_comment and _value_end, non-hex YAML escape,
        # unclosed quoted run value, duplicate line in reported set, checkout on non-first step line
        self.assertEqual(self._check(f"{start}      - run: 'it''s # fine'\n"), [])
        self.assertTrue(
            any("interpolation" in p for p in self._check(f'{start}      - run: "a\\nb ${{{{ github.head_ref }}}}"\n'))
        )
        self.assertTrue(
            any("interpolation" in p for p in self._check(f"{start}      - run: 'it''s\n        ${{{{ github.head_ref }}}}'\n"))
        )
        self.assertTrue(
            any("interpolation" in p for p in self._check(f'{start}      - run: "unclosed\n          ${{{{ github.head_ref }}}}\n'))
        )
        self.assertTrue(
            any(
                "persist-credentials" in p
                for p in self._check(f"{start}      - name: get\n        uses: actions/checkout@{SHA}\n")
            )
        )

        # Local action escaping repo, missing action.yml, and SHA-pinned nested action
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            good = root / ".github" / "actions" / "good"
            good.mkdir(parents=True)
            (good / "action.yml").write_text(f"runs:\n  steps:\n    - uses: actions/checkout@{SHA}\n", encoding="utf-8")
            wf_dir = root / ".github" / "workflows"
            wf_dir.mkdir(parents=True)
            wf = wf_dir / "w.yml"
            wf.write_text(
                f"{start}"
                "      - uses: ./../escape\n"
                "      - uses: ./missing\n"
                "      - uses: ./.github/actions/good\n",
                encoding="utf-8",
            )
            probs = check_workflows.check_file(wf, repo_root=root)
            self.assertTrue(any("escapes repository" in p for p in probs))
            self.assertTrue(any("missing action.yml" in p for p in probs))
            self.assertEqual(len(probs), 2)

            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(check_workflows.main(["x", str(wf_dir)]), 1)
            self.assertIn("escapes repository", out.getvalue())

            empty_dir = root / "empty"
            empty_dir.mkdir()
            with contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(check_workflows.main(["x", str(empty_dir)]), 1)
            self.assertIn("no workflows found", err.getvalue())


if __name__ == "__main__":
    unittest.main()
