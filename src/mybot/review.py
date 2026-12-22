"""The check before every send: mask, show the exact text, ask, log, and only then copy."""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from mybot import activity, config, masking, private_store
from mybot.config import MybotError, display
from mybot.terminal import Terminal

QUESTION = (
    "You are responsible for privacy compliance. MyBot's data reduction is only a helper and "
    "does not guarantee that all sensitive data is removed. Use any other tools or checks your "
    "company provides to make sure the data is safe.\n"
    "\n"
    "Are you sure this data is safe to send? (yes / no / edit)"
)
_SELF_REDACTED = (
    "MyBot has NOT masked anything, because you chose --self-redacted. "
    "Every name you left in the text will be sent."
)
_NO_NAME_MODEL = (
    "MyBot has no language model for names. It finds the names on your list and a few others, "
    "such as in greetings. Read the text and look for names yourself."
)


@dataclass(frozen=True)
class Part:
    """One input: what kind of source it is, and its raw text."""

    source: str
    text: str


@dataclass
class Review:
    """One run of the check. `run` returns the approved texts, or None if nothing may be sent."""

    terminal: Terminal
    terms: dict[str, Any]
    command: str
    parts: list[Part]
    words: list[masking.Word]
    self_redacted: bool = False
    # A language model can take this place later.
    detector: masking.NameDetector = masking.RuleNames()

    def run(self, deliver: Callable[[str], None]) -> bool:
        """Return True after a typed yes. `deliver` gets the text once the answer is logged."""
        known: dict[tuple[str, str], str] = {}
        while True:
            try:
                masked = self._mask(known)
            except Exception as exc:
                # The error may quote the text, so it is not shown and not chained.
                reason = str(exc) if isinstance(exc, MybotError) else type(exc).__name__
                self._log("error", None)
                raise MybotError(f"Masking failed, so nothing was copied: {reason}") from None
            text = joined(masked.texts)
            self._show(masked, text)
            answer = masking.fold(self.terminal.ask("> "))
            if answer == "edit":
                self._edit(masked)
                continue
            if answer != "yes":
                self._log("no", masked)
                return False
            self._approve(masked, text, deliver)
            return True

    def _mask(self, known: dict[tuple[str, str], str]) -> masking.Masked:
        texts = [part.text for part in self.parts]
        if self.self_redacted:
            return masking.Masked(
                [masking.clean(text) for text in texts], counts=[{} for _ in texts]
            )
        return masking.mask(texts, self.words, private_store.allocate, known, self.detector)

    def _show(self, masked: masking.Masked, text: str) -> None:
        show = self.terminal.show
        settings = config.load_config()
        examples = sum(1 for _ in (settings.profile_dir / "examples").glob("*/*.md"))
        tool = "{tool} ({provider}, {model})".format(**self.terms)
        show(f"\nThis is the data you are about to send to {tool}:\n")
        show(masking.highlight(text, self.terminal.mark) if not self.self_redacted else text)
        show(
            f"\nYour profile and {examples} examples are sent with it: "
            f"{display(settings.profile_dir)}\n"
        )
        if self.self_redacted:
            show(_SELF_REDACTED)
        else:
            total: dict[str, int] = {}
            for placeholder in masked.names:
                label = placeholder.rpartition("_")[0]
                total[label] = total.get(label, 0) + 1
            items = ", ".join(f"{label} {count}" for label, count in total.items())
            show(f"Masked: {items or 'nothing'}")
            if not self.detector.finds_all_kinds:
                show(_NO_NAME_MODEL)
            if masked.leftovers:
                show(f"NOT masked, but like a word on your list: {', '.join(masked.leftovers)}")
            possible = masking.possible_names(masked.texts)
            if possible:
                show(f"Could be names: {', '.join(possible)}")
        show(f"\n{QUESTION}")

    def _edit(self, masked: masking.Masked) -> None:
        """Change the raw texts or the word list. The whole check then runs again."""
        ask, show = self.terminal.ask, self.terminal.show
        if self.self_redacted:
            choice = "r"
        else:
            choice = masking.fold(ask("Mask a word (m) or replace some text (r)? "))
        if choice in ("m", "mask"):
            word = " ".join(masking.clean(ask("Word or name to mask: ")).split())
            problem = masking.word_problem(word)
            if problem:
                show(f"Nothing changed. The word {problem}.")
                return
            kinds = dict(zip("poct", masking.WORD_LABELS, strict=True))
            answer = masking.fold(
                ask("Is it a person (p), an organization (o), a customer (c) or a project (t)? ")
            )
            if answer not in kinds:
                show("Nothing changed.")
                return
            private_store.add_word(kinds[answer], word)
            self.words = private_store.load_words()
            show(f"Added to {display(private_store.words_path())}.")
        elif choice in ("r", "replace"):
            old = masking.clean(ask("Text to replace, as shown above: "))
            if not old or not any(old in text for text in masked.texts):
                show("Nothing changed. The text above does not contain that.")
                return
            new = masking.clean(ask("Replace it with (Enter to remove it): "))
            # Back to the real names, so the result is masked again as a whole.
            self.parts = [
                Part(part.source, masking.restore(text.replace(old, new), masked.names).text)
                for part, text in zip(self.parts, masked.texts, strict=True)
            ]
        else:
            show("Nothing changed.")

    def _approve(self, masked: masking.Masked, text: str, deliver: Callable[[str], None]) -> None:
        mapping = private_store.save_mapping(masked.names) if masked.names else None
        try:
            self._log("yes", masked)
            deliver(text)
        except BaseException:
            if mapping:
                mapping.delete()
            raise

    def _log(self, answer: str, masked: masking.Masked | None) -> None:
        """Write one entry for each kind of source."""
        for source in dict.fromkeys(part.source for part in self.parts):
            characters = 0
            items: dict[str, int] = {}
            for index, part in enumerate(self.parts):
                if part.source != source:
                    continue
                characters += len(masked.texts[index] if masked else part.text)
                for label, count in (masked.counts[index] if masked else {}).items():
                    items[label] = items.get(label, 0) + count
            note = activity.append(
                "data_check",
                {
                    "source": source,
                    "command": self.command,
                    **{n: self.terms[n] for n in ("tool", "provider", "model", "warning_version")},
                    "reduction": "self-redacted" if self.self_redacted else "automatic",
                    "characters": characters,
                    "masked_items": items,
                    "answer": answer,
                },
            )
            if note:
                print(f"Note: {note}", file=sys.stderr)


def joined(texts: list[str]) -> str:
    """Join several texts under neutral headings. A file name could hold a real name."""
    if len(texts) == 1:
        return texts[0]
    return "\n\n".join(
        f"--- Text {number} of {len(texts)} ---\n{text}" for number, text in enumerate(texts, 1)
    )
