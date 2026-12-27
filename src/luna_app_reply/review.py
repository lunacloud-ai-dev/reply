"""The check before every send: mask, show the exact text, ask, log, and only then deliver it.

`mask` copies the text. An example is stored instead, and sent later with the user's drafts. An
export is stored too, and sent when the user uploads it.
"""

from __future__ import annotations

import secrets
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from luna_app_reply import (
    activity,
    config,
    examples,
    export,
    injection,
    masking,
    name_model,
    private_store,
)
from luna_app_reply.config import ReplyError, display
from luna_app_reply.terminal import Terminal

_RESPONSIBILITY = (
    "You are responsible for privacy compliance. Reply's data reduction is only a helper and "
    "does not guarantee that all sensitive data is removed. Use any other tools or checks your "
    "company provides to make sure the data is safe."
)
_ASK_SEND = "Are you sure this data is safe to send? (yes / no / edit)"
_ASK_STORE = "Are you sure this data is safe to store and to send later? (yes / no / edit)"
_SELF_REDACTED = (
    "Reply has NOT masked anything, because you chose --self-redacted. "
    "Every name you left in the text will be sent."
)


@dataclass(frozen=True)
class Part:
    """One input: what kind of source it is, and its raw text."""

    source: str
    text: str


@dataclass
class Review:
    """One run of the check. `run` returns False if the user did not approve the text."""

    terminal: Terminal
    terms: dict[str, Any]
    command: str
    parts: list[Part]
    words: list[masking.Word]
    self_redacted: bool = False
    # Set for an example.
    audience: str | None = None
    # The number of examples in an export.
    examples: int = 0
    detector: masking.NameDetector = field(default_factory=name_model.detector)
    # Marks where the text starts and ends. The sender cannot know it, so cannot fake an end.
    code: str = field(default_factory=lambda: secrets.token_hex(4))

    @property
    def _stores(self) -> bool:
        """True for an example or export. It gets no numbers, and its names are never saved."""
        return self.command != "mask"

    def run(self, deliver: Callable[[str], None]) -> bool:
        """Return True after a typed yes. `deliver` gets the text once the answer is logged."""
        known: dict[tuple[str, str], str] = {}
        done = "stored" if self._stores else "copied"
        while True:
            try:
                masked = self._mask(known)
            except Exception as exc:
                # The error may quote the text, so it is not shown and not chained.
                reason = str(exc) if isinstance(exc, ReplyError) else type(exc).__name__
                self._log("error", None)
                raise ReplyError(f"Masking failed, so nothing was {done}: {reason}") from None
            text = self._whole(masked)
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
        # The numbers of an example are never shown or stored, so none are used up.
        allocate = _count_from(len(known)) if self._stores else private_store.allocate
        return masking.mask(texts, self.words, allocate, known, self.detector)

    def _whole(self, masked: masking.Masked) -> str:
        """Return exactly what is copied or stored."""
        if self._stores:
            return self._final(masked.texts[0])
        return framed(
            [(p.source, t) for p, t in zip(self.parts, masked.texts, strict=True)], self.code
        )

    def _final(self, text: str) -> str:
        """Return one masked text without the lines around it."""
        return masking.unnumbered(text) if self._stores else text

    def _show(self, masked: masking.Masked, text: str) -> None:
        show = self.terminal.show
        folder = config.load_config().profile_dir
        tool = f"{config.tool_name(self.terms['tool'])} ({self.terms['provider']}, "
        tool += f"{self.terms['model']})"
        if not self._stores:
            number, _ = examples.count(folder)
            show(f"\nThis is the data you are about to send to {tool}:\n")
            show(masking.highlight(text, self.terminal.mark) if not self.self_redacted else text)
            show(f"\nYour profile and {number} examples are sent with it: {display(folder)}\n")
            for line in examples.warnings(folder, self.words):
                show(f"WARNING: {line}")
        elif self.audience is None:
            show(f"\nThis is the data you are about to export for {tool}:\n")
            show(masking.unnumbered(masked.texts[0], self.terminal.mark))
            show(
                f"\nIt holds your profile and {self.examples} examples. It is written to "
                f"{display(export.path())}. Nothing is sent now, but {tool} receives it when you "
                "upload it, and so does everyone who can use your agent. An edit here does not "
                "change your profile.\n"
            )
        else:
            show("\nThis is the data you are about to store as an example:\n")
            show(masking.unnumbered(masked.texts[0], self.terminal.mark))
            show(
                f"\nIt is stored in {display(folder / 'examples' / self.audience)}. Nothing is "
                f"sent now, but {tool} receives it later, when you draft for this audience.\n"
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
            show(self.detector.note)
            if masked.leftovers:
                show(f"NOT masked, but like a word on your list: {', '.join(masked.leftovers)}")
            possible = masking.possible_names(masked.texts)
            if possible:
                show(f"Could be names: {', '.join(possible)}")
        self._warn(masked)
        show(f"\n{_RESPONSIBILITY}\n\n{_ASK_STORE if self._stores else _ASK_SEND}")

    def _warn(self, masked: masking.Masked) -> None:
        """Point out what may be there to mislead the user or the AI tool."""
        show = self.terminal.show
        mixed = masking.mixed_words(masked.texts)
        if mixed:
            show(f"WARNING: letters of two alphabets in one word: {', '.join(mixed)}")
        for number, part in enumerate(self.parts, 1):
            where = f"Text {number}: " if len(self.parts) > 1 else ""
            hidden = injection.hidden_note(part.text)
            if hidden:
                show(f"{where}{hidden}")
            findings = injection.find(part.text)
            if findings:
                show(
                    f"WARNING: {where}this may hold instructions for the AI tool. Read these "
                    "lines. If they do not belong there, type edit to remove them, or no to stop:"
                )
                for finding in findings:
                    show(f"  - line {finding.line} {finding.kind}")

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
            if not old or not any(old in self._final(text) for text in masked.texts):
                show("Nothing changed. The text above does not contain that.")
                return
            new = masking.clean(ask("Replace it with (Enter to remove it): "))
            if self._stores:
                texts = [masking.replace_unnumbered(text, old, new) for text in masked.texts]
            else:
                texts = [text.replace(old, new) for text in masked.texts]
            # Back to the real names, so the result is masked again as a whole.
            self.parts = [
                Part(part.source, masking.restore(text, masked.names).text)
                for part, text in zip(self.parts, texts, strict=True)
            ]
        else:
            show("Nothing changed.")

    def _approve(self, masked: masking.Masked, text: str, deliver: Callable[[str], None]) -> None:
        mapping = None if self._stores else private_store.save_mapping(masked.names)
        try:
            self._log("yes", masked)
            deliver(text)
        except BaseException:
            if mapping:
                mapping.delete()
            raise

    def _log(self, answer: str, masked: masking.Masked | None) -> None:
        """Write one entry for each kind of source, or one for an export."""
        ai_tool = {n: self.terms[n] for n in ("tool", "provider", "model", "warning_version")}
        for source in dict.fromkeys(part.source for part in self.parts):
            characters = 0
            items: dict[str, int] = {}
            for index, part in enumerate(self.parts):
                if part.source != source:
                    continue
                characters += len(self._final(masked.texts[index]) if masked else part.text)
                for label, count in (masked.counts[index] if masked else {}).items():
                    items[label] = items.get(label, 0) + count
            entry = {**ai_tool, "characters": characters, "masked_items": items, "answer": answer}
            if self.command == "export":
                note = activity.append("export", {**entry, "examples": self.examples})
            else:
                reduction = "self-redacted" if self.self_redacted else "automatic"
                entry |= {"source": source, "command": self.command, "reduction": reduction}
                note = activity.append("data_check", entry)
            if note:
                print(f"Note: {note}", file=sys.stderr)


def _count_from(used: int) -> masking.Allocate:
    # One counter for all labels is enough, because the numbers only have to differ.
    return lambda labels: range(used + 1, used + 1 + len(labels))


def framed(texts: list[tuple[str, str]], code: str) -> str:
    """Put each text between lines with a code, so the AI tool can tell where the data ends.

    A text can hold a line that looks like one of these, but not with the code of this message.
    """
    blocks = [
        f"--- Reply {code}: text {number} of {len(texts)}, {source} ---\n{text}"
        for number, (source, text) in enumerate(texts, 1)
    ]
    return "\n\n".join(blocks) + f"\n--- Reply {code}: end ---"
