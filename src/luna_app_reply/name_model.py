"""The optional language model that finds names. It runs on the user's computer.

`install` is the only code in Reply that uses the network, and only when the user runs it. It
fetches two fixed files and checks them. Everything else here works offline.
"""

from __future__ import annotations

import hashlib
import importlib
import re
import shutil
import urllib.request
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any, BinaryIO

from luna_app_reply import config
from luna_app_reply.config import ReplyError, display
from luna_app_reply.masking import NameDetector, RuleNames, trim_name

MODEL = "akdeniz27/bert-base-turkish-cased-ner"
_REVISION = "99995f7d2be4b3a28c74f0d36ee97f8c04ee0571"
SOURCE = f"https://huggingface.co/{MODEL}/resolve/{_REVISION}/"
# File name, size and SHA-256. A changed file is refused.
FILES = {
    "model.onnx": (440394743, "a8f8a685d1a3dbf4a22a0c3ec9810f12a7035062fd61d79cadb759c24ace4482"),
    "tokenizer.json": (497438, "9fe651b08086b38c51e2dece708586ecaadc8b7ad876eba6a6cccbcb24a9f95a"),
}
_LABELS = ("O", "B-PER", "I-PER", "B-ORG", "I-ORG", "B-LOC", "I-LOC")
_KINDS = {"PER": "PERSON", "ORG": "ORGANIZATION"}
# The model reads at most 512 tokens, two of which mark the start and the end.
_WINDOW = 510
_OVERLAP = 100
_PACKAGES = (
    'The name model needs two more packages. Install Reply again with its "names" extra. In a '
    'copy of the repository:\n  python -m pip install ".[names]"'
)


def folder() -> Path:
    return config.home_dir() / "name-model"


def _packages() -> tuple[Any, Any]:
    try:
        runtime = importlib.import_module("onnxruntime")
        tokenizers = importlib.import_module("tokenizers")
    except ImportError:
        raise ReplyError(_PACKAGES) from None
    runtime.disable_telemetry_events()  # Some Windows versions of the package report usage.
    return runtime, tokenizers


# ---- installing ------------------------------------------------------------


def _open(source: Path | None, name: str) -> BinaryIO:
    if source is not None:
        return (source / name).open("rb")
    stream: BinaryIO = urllib.request.urlopen(SOURCE + name, timeout=60)
    return stream


def install(source: Path | None, progress: Callable[[int, int], None]) -> None:
    """Download the model, or copy it from a folder, and check every byte."""
    _packages()  # Before a long download that could not be used.
    new = folder().with_name("name-model.new")
    if new.exists():
        shutil.rmtree(new)
    config.ensure_private_folder(config.home_dir())
    config.ensure_private_folder(new)
    total = sum(size for size, _ in FILES.values())
    done = 0
    try:
        for name, (size, expected) in FILES.items():
            digest = hashlib.sha256()
            received = 0
            with _open(source, name) as stream, (new / name).open("wb") as file:
                while chunk := stream.read(1 << 20):
                    received += len(chunk)
                    if received > size:
                        break
                    digest.update(chunk)
                    file.write(chunk)
                    done += len(chunk)
                    progress(done, total)
            if received != size or digest.hexdigest() != expected:
                raise ReplyError(f"{name} is not the expected file. Nothing was installed.")
        remove()
        new.rename(folder())
    except OSError as exc:
        # A URL error is an OSError too. Its text can hold a proxy address, so leave it out.
        raise ReplyError(
            f"The name model could not be installed ({type(exc).__name__}). If your network "
            f"blocks the download, get {' and '.join(FILES)} from\n  {SOURCE}\nin another way and "
            "run:\n  luna-app-reply names install --from FOLDER"
        ) from None
    finally:
        if new.exists():
            shutil.rmtree(new)


def remove() -> bool:
    if not folder().exists():
        return False
    shutil.rmtree(folder())
    return True


# ---- finding names ---------------------------------------------------------


def _capitalized(text: str) -> str:
    """Start every word with a capital, the Turkish way. Keeps the length."""

    def capital(match: re.Match[str]) -> str:
        upper = "İ" if match[0] == "i" else match[0].upper()
        return upper if len(upper) == 1 else match[0]

    return re.sub(r"(?<![\w'\u2019])[^\W\d_]", capital, text)


class ModelNames:
    """Finds names with the language model and with the rules."""

    note = (
        "Reply also uses a language model to find names. It still misses some, above all in "
        "small letters. Read the text and look for names yourself."
    )

    def __init__(self) -> None:
        runtime, tokenizers = _packages()
        try:
            self._tokenizer = tokenizers.Tokenizer.from_file(str(folder() / "tokenizer.json"))
            self._tokenizer.no_truncation()
            self._session = runtime.InferenceSession(
                str(folder() / "model.onnx"), providers=["CPUExecutionProvider"]
            )
        except Exception:
            raise ReplyError(
                f"The name model in {display(folder())} cannot be used. Install it again with "
                "`luna-app-reply names install`, or remove it with "
                "`luna-app-reply names remove`."
            ) from None
        self._start = self._tokenizer.token_to_id("[CLS]")
        self._end = self._tokenizer.token_to_id("[SEP]")
        self._rules = RuleNames()

    def names(self, text: str) -> Iterable[tuple[str, str]]:
        yield from self._rules.names(text)
        yield from self._find(text, text)
        # The model expects capitals. Chat messages often have none, so it reads the text again
        # with a capital on every word.
        capitals = _capitalized(text)
        if capitals != text:
            yield from self._find(capitals, text)

    def _find(self, read: str, text: str) -> Iterator[tuple[str, str]]:
        """Read one version of the text and return the names as the other one has them."""
        for kind, start, end in self._spans(read):
            name = trim_name(text[start:end])
            if name and kind in _KINDS:
                yield _KINDS[kind], name

    def _spans(self, text: str) -> list[tuple[str, int, int]]:
        encoded = self._tokenizer.encode(text, add_special_tokens=False)
        labels = self._labels(list(encoded.ids))
        spans: list[tuple[str, int, int]] = []
        for label, (start, end) in zip(labels, encoded.offsets, strict=True):
            kind = label[2:]
            if spans:
                last_kind, last_start, last_end = spans[-1]
                # The model reads pieces of words. A name always covers the whole word.
                same_word = last_end == start and text[start - 1 : start + 1].isalnum()
                if same_word or (label[0] == "I" and kind == last_kind and last_kind):
                    spans[-1] = (last_kind or kind, last_start, end)
                    continue
            spans.append((kind, start, end))
        return [span for span in spans if span[0]]

    def _labels(self, ids: list[int]) -> list[str]:
        """Read a long text in overlapping windows, so every token is seen with its context."""
        labels: list[str] = []
        start = 0
        while len(labels) < len(ids):
            window = ids[start : start + _WINDOW]
            count = len(window) + 2
            scores = self._session.run(
                None,
                {
                    "input_ids": [[self._start, *window, self._end]],
                    "attention_mask": [[1] * count],
                    "token_type_ids": [[0] * count],
                },
            )[0][0]
            best = [_LABELS[int(row.argmax())] for row in scores[1:-1]]
            last = start + len(window) >= len(ids)
            keep = len(window) if last else len(window) - _OVERLAP // 2
            labels += best[len(labels) - start : keep]
            start += _WINDOW - _OVERLAP
        return labels


def detector() -> NameDetector:
    """Return the best detector that is installed.

    A model that is there but does not work is an error. Going on without it would hide fewer
    names than the user expects.
    """
    return ModelNames() if folder().exists() else RuleNames()
