"""Tests for check_site.py."""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_site


class SiteTests(unittest.TestCase):
    def check(self, text: str, publish: bool = False) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "a.css").write_text("", encoding="utf-8")
            page = Path(tmp) / "index.html"
            page.write_text(text, encoding="utf-8")
            return check_site.check_page(page, publish)

    def test_good_page(self) -> None:
        good = '<link rel="stylesheet" href="a.css"><a href="#x">x</a><p id="x"></p>'
        self.assertEqual(self.check(good + '<a href="https://github.com">g</a>', True), [])

    def test_problems(self) -> None:
        for bad in (
            '<a href="#nope">x</a>',
            '<script src="https://cdn.example.com/x.js"></script>',
            '<img src="//example.com/x.png">',
            '<img src="gone.png">',
            '<img src="data:image/svg+xml,%3Csvg/%3E">',
            '<img src="../outside.png">',
            '<object data="x.swf"></object>',
            '<embed src="x.swf">',
            '<audio src="https://example.com/a.mp3"></audio>',
            '<form action="https://example.com/submit"></form>',
            '<meta http-equiv="refresh" content="0;url=https://example.com">',
            '<button onclick="alert(1)">hi</button>',
        ):
            self.assertGreaterEqual(len(self.check(bad)), 1, bad)

    def test_css_and_safe_data_image(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "ok.svg").write_text("<svg/>", encoding="utf-8")
            (root / "bad.css").write_text(
                '@import "https://cdn.example.com/a.css";\n'
                '.a { background: url("data:image/svg+xml,%3Csvg/%3E"); }\n'
                '.b { background: url("../secret.png"); }\n'
                '.c { background: url("ok.svg"); }\n'
                '.d { background: url(""); }\n'
                ".e { clip-path: url(#mask); }\n",
                encoding="utf-8",
            )
            problems = check_site.check_css(root / "bad.css", root)
            self.assertEqual(len(problems), 3)
            html = root / "index.html"
            html.write_text('<img src="data:image/png;base64,AAAA">', encoding="utf-8")
            self.assertEqual(check_site.check_page(html, True, root=root), [])

    def test_unfinished_pages_fail_only_when_publishing(self) -> None:
        self.assertEqual(self.check("<p>FILL-IN</p>"), [])
        self.assertEqual(len(self.check("<p>FILL-IN {{NAME}}</p>", True)), 1)
        self.assertEqual(self.check("<!-- FILL-IN --><p>done</p>", True), [])

    def test_round2_srcset_inline_base_and_svg(self) -> None:
        for bad in (
            '<img srcset="https://evil.example/a.png 2x">',
            '<a href="javascript:alert(1)">x</a>',
            '<a href="data:text/html,hi">x</a>',
            "<script>alert(1)</script>",
            "<style>body{color:red}</style>",
            '<p style="color:red">hi</p>',
            '<base href="https://evil.example/">',
        ):
            self.assertGreaterEqual(len(self.check(bad)), 1, bad)
        self.assertEqual(
            self.check('<link rel="canonical" href="https://example.com/"><img srcset=" , a.css 2x">'),
            [],
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, content in (
                ("s1.svg", "<svg><script>alert(1)</script></svg>"),
                ("s2.svg", '<svg onload="alert(1)"/>'),
                ("s3.svg", '<svg><image href="https://evil.example/a.png"/></svg>'),
                ("s4.svg", '<svg><use xlink:href="javascript:alert(1)"/></svg>'),
            ):
                p = root / name
                p.write_text(content, encoding="utf-8")
                self.assertGreaterEqual(len(check_site.check_svg(p, root)), 1, name)
            ok_svg = root / "ok.svg"
            ok_svg.write_text('<svg><use href="#icon"/></svg>', encoding="utf-8")
            self.assertEqual(check_site.check_svg(ok_svg, root), [])

    def test_main_cli_and_missing_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            docs = root / "docs"
            docs.mkdir()
            (docs / "index.html").write_text('<p id="a">ok</p>', encoding="utf-8")
            (docs / "site.css").write_text("body {}\n", encoding="utf-8")
            (docs / "logo.svg").write_text("<svg/>\n", encoding="utf-8")

            with contextlib.chdir(root), contextlib.redirect_stdout(io.StringIO()) as out:
                code = check_site.main(["check_site.py", "--publish"])
            self.assertEqual(code, 0)
            self.assertIn("site check: 1 page(s), 0 problem(s)", out.getvalue())

            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = check_site.main(["check_site.py", str(root / "missing")])
            self.assertEqual(code, 0)
            self.assertIn("site check: 0 page(s), 0 problem(s)", out.getvalue())

            (docs / "index.html").write_text('<p>FILL-IN</p><a href="#missing">x</a>', encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = check_site.main(["check_site.py", "--publish", str(docs)])
            self.assertEqual(code, 1)
            self.assertIn("no element with id missing", out.getvalue())
            self.assertIn("1 unfinished place(s)", out.getvalue())


if __name__ == "__main__":
    unittest.main()
