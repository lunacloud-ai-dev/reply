"""The optional name model, with small stand-ins for the model and its packages.

To test the real one, set REPLY_NAME_MODEL to a folder with its files and install the packages.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import types
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from home import HomeTest
from test_milestone3 import CommandTest

from luna_app_reply import masking, name_model
from luna_app_reply.config import ReplyError

CONTENT = {"model.onnx": b"model", "tokenizer.json": b"{}"}
FILES = {name: (len(data), hashlib.sha256(data).hexdigest()) for name, data in CONTENT.items()}
# What the stand-in model knows. It wants capitals, as the real one does.
KNOWN = {"Mert": "B-PER", "Uygun": "I-PER", "Corvessa": "B-ORG", "Ankara": "B-LOC"}


class Row(list[float]):
    def argmax(self) -> int:
        return self.index(max(self))


class FakeTokenizer:
    """Splits words into pieces of at most four letters, and gives each piece a number."""

    words: list[str] = []

    @classmethod
    def from_file(cls, path: str) -> FakeTokenizer:
        if Path(path).read_bytes() != CONTENT["tokenizer.json"]:
            raise ValueError("bad file")
        return cls()

    def no_truncation(self) -> None:
        pass

    def token_to_id(self, token: str) -> int:
        return {"[CLS]": 1, "[SEP]": 2}[token]

    def encode(self, text: str, add_special_tokens: bool) -> types.SimpleNamespace:
        FakeTokenizer.words = []
        ids, offsets = [], []
        for word in re.finditer(r"\w+|[^\w\s]", text):
            for start in range(word.start(), word.end(), 4):
                ids.append(3 + len(FakeTokenizer.words))
                # Only the first piece is recognized. The rest must follow from the word.
                FakeTokenizer.words.append(word[0] if start == word.start() else "")
                offsets.append((start, min(start + 4, word.end())))
        return types.SimpleNamespace(ids=ids, offsets=offsets)


class FakeSession:
    sizes: list[int] = []

    def __init__(self, path: str, providers: list[str]) -> None:
        if Path(path).read_bytes() != CONTENT["model.onnx"]:
            raise ValueError("bad file")

    def run(self, _: None, inputs: dict[str, list[list[int]]]) -> list[list[list[Row]]]:
        ids = inputs["input_ids"][0]
        FakeSession.sizes.append(len(ids))
        rows = []
        for number in ids:
            word = FakeTokenizer.words[number - 3] if number > 2 else ""
            label = name_model._LABELS.index(KNOWN.get(word, "O"))
            rows.append(Row(float(i == label) for i in range(7)))
        return [[rows]]


def fake_packages() -> tuple[object, object]:
    return (
        types.SimpleNamespace(InferenceSession=FakeSession),
        types.SimpleNamespace(Tokenizer=FakeTokenizer),
    )


class ModelTest(CommandTest):
    def setUp(self) -> None:
        super().setUp()
        self.grant()
        for name, value in (("_packages", fake_packages), ("FILES", FILES)):
            patch = mock.patch.object(name_model, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.source = self.home / "download"
        self.source.mkdir()
        for name, data in CONTENT.items():
            (self.source / name).write_bytes(data)
        self.model = self.root / "name-model"

    def install(self) -> tuple[int, str]:
        return self.run_cli("names", "install", "--from", str(self.source))

    def found(self, text: str) -> list[tuple[str, str]]:
        return list(dict.fromkeys(name_model.ModelNames().names(text)))

    def test_mask_uses_the_installed_model(self) -> None:
        _, out = self.mask("Dün Mert aradı.", "no")
        self.assertIn("no language model for names", out)
        self.assertEqual(self.install()[0], 0)
        code, out = self.mask("Dün Mert Uygun'u aradı, mert Corvessa'da.", "yes")
        self.assertEqual(code, 0, out)
        self.assertRegex(self.copied(), r"^Dün PERSON_\d'u aradı, PERSON_\d ORGANIZATION_\d'da\.$")
        self.assertIn("still misses some", out)

    def test_names_cover_whole_words_and_places_are_left(self) -> None:
        self.install()
        self.assertEqual(self.found("Corvessa, Ankara"), [("ORGANIZATION", "Corvessa")])
        self.assertEqual(self.found("Mert Uygun geldi"), [("PERSON", "Mert Uygun")])
        self.assertEqual(self.found("mert uygun geldi"), [("PERSON", "mert uygun")])

    def test_a_long_text_is_read_in_windows(self) -> None:
        self.install()
        FakeSession.sizes = []
        for position in (0, 400, 459, 460, 509, 510, 930, 1999):
            words = ["abc"] * 2000
            words[position] = "Mert"
            self.assertEqual(self.found(" ".join(words)), [("PERSON", "Mert")], position)
        self.assertLessEqual(max(FakeSession.sizes), 512)

    def test_a_model_that_does_not_work_stops_mask(self) -> None:
        self.install()
        (self.model / "model.onnx").write_bytes(b"damaged")
        code, out = self.mask("Dün Mert aradı.", "yes")
        self.assertEqual((code, self.board), (1, "Dün Mert aradı."))
        self.assertIn("names install", out)
        self.assertEqual(self.run_cli("names", "remove")[0], 0)
        self.assertEqual(self.mask("Dün Mert aradı.", "yes")[0], 0)

    def test_missing_packages_stop_mask_and_install(self) -> None:
        self.install()
        with mock.patch.object(name_model, "_packages", side_effect=ReplyError("needs packages")):
            self.assertEqual(self.mask("Dün Mert aradı.", "yes")[0], 1)
            self.assertEqual(self.board, "Dün Mert aradı.")
            self.assertEqual(self.install()[0], 1)
        self.assertTrue(self.model.exists(), "a failed installation keeps the old model")

    def test_a_changed_file_is_refused(self) -> None:
        for data in (b"modeX", b"mode", b"model and more"):
            (self.source / "model.onnx").write_bytes(data)
            code, out = self.install()
            self.assertEqual(code, 1)
            self.assertIn("not the expected file", out)
            self.assertEqual(list(self.root.glob("name-model*")), [])

    def test_download(self) -> None:
        asked = []

        def answer(url: str, timeout: int) -> io.BytesIO:
            asked.append(url)
            return io.BytesIO(CONTENT[url.rpartition("/")[2]])

        with mock.patch("urllib.request.urlopen", answer):
            self.assertEqual(self.run_cli("names", "install")[0], 0)
        self.assertTrue(all(url.startswith("https://huggingface.co/") for url in asked))
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("proxy.x")):
            code, out = self.run_cli("names", "install")
        self.assertEqual(code, 1)
        self.assertIn("--from FOLDER", out)
        self.assertNotIn("proxy.x", out)
        self.assertTrue(self.model.exists())

    def test_wipe_keeps_the_model_and_says_so(self) -> None:
        self.install()
        code, out = self.run_with(["wipe"], "wipe")
        self.assertEqual(code, 0, out)
        self.assertIn("names remove", out)
        self.assertNotIn("Not everything is deleted", out)
        self.assertTrue((self.model / "model.onnx").exists())
        self.assertEqual(self.run_cli("names", "remove")[0], 0)
        self.assertFalse(self.model.exists())

    def test_mask_never_uses_the_network(self) -> None:
        self.install()
        with mock.patch("socket.socket", side_effect=AssertionError("network used")):
            self.assertEqual(self.mask("Dün Mert aradı.", "yes")[0], 0)


class TrimTest(unittest.TestCase):
    def test_trim_name(self) -> None:
        for name, expected in {
            "Ayşe Yılmaz'ın": "Ayşe Yılmaz",
            "Selin Hanım": "Selin",
            "Dr. O'Brien,": "O'Brien",
            "Hanım": "",
            "A.": "",
        }.items():
            self.assertEqual(masking.trim_name(name), expected)


@unittest.skipUnless(os.environ.get("REPLY_NAME_MODEL"), "needs the 440 MB model")
class RealModelTest(HomeTest):
    def test_real_model(self) -> None:
        source = os.environ["REPLY_NAME_MODEL"]
        self.assertEqual(self.run_cli("names", "install", "--from", source)[0], 0)
        names = dict(
            (name, label)
            for label, name in name_model.detector().names(
                "Dün Mert Karaca aradı, raporu selin hazırlamış. Fatura Kordena Gıda adına."
            )
        )
        self.assertEqual(names.get("Mert Karaca"), "PERSON")
        self.assertEqual(names.get("selin"), "PERSON")
        self.assertEqual(names.get("Kordena Gıda"), "ORGANIZATION")
