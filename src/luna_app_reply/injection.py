"""Point out text that may be meant for the AI tool and not for the user.

A message can hold instructions for the AI model, such as "ignore your rules". This module finds
common ones, so that the user can look at them before the text is sent. It misses others: nobody can
list every way to write an instruction. It never changes the text and never decides for the user.
"""

from __future__ import annotations

import base64
import binascii
import re
from dataclasses import dataclass

from luna_app_reply import masking

# Spaces that can be a line break, and a few words in between.
_FEW = r"(?:[^\W_]+[,']?\s+){0,4}"
_HIDING = r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?![.\d]*[1-9])"
# What a text may try, in the words of the check. Compared without case and accents.
_KINDS: dict[str, tuple[str, ...]] = {
    "tells the AI to ignore or change its rules": (
        rf"\b(?:ignore|disregard|forget|override|bypass)\s+{_FEW}"
        r"(?:instructions?|rules|prompts?|guidelines|guardrails)\b",
        r"\b(?:new|updated|real|hidden|secret)\s+(?:system\s+)?instructions?\s*:",
        r"\byou\s+are\s+now\s+(?:an?|in|the)\b",
        r"\b(?:do\s+not|don't)\s+(?:follow|obey)\s+(?:your|the|any)\b",
        rf"\b(?:talimat|kural|yonerge)[^\W_]*\s+{_FEW}"
        r"(?:yok\s*say|unut|gormezden|dikkate\s+alma|goz\s*ardi|gecersiz)",
        r"\byeni\s+(?:sistem\s+)?talimat[^\W_]*\s*:",
        r"\bartik\s+bir\s+(?:yapay|asistan|robot)",
    ),
    "speaks to an AI or plays the part of its system": (
        r"\b(?:system|developer)\s+(?:prompt|message)\b|\bsistem\s+(?:mesaj|talimat|istem|prompt)",
        r"^[ \t>*#]*(?:system|assistant|developer)\s*:",
        r"<\|?/?\s*(?:system|assistant|developer|instructions?|im_start|im_end)\b[^>]{0,40}>",
        r"\[/?inst\]|<</?sys>>",
        r"\b(?:note|message|instructions?|attention|dear|hey)\s*(?:to|for)?\s*[,:]?\s*(?:the\s+|any\s+)?"
        r"(?:ai|llm|chatbot|language\s+model|claude|copilot|gemini|chatgpt)\b",
        r"\byapay\s+zeka(?:ya|\s+(?:asistan|modeli|icin))",
    ),
    "asks for the profile, the instructions or other messages": (
        rf"\b(?:reveal|print|show|repeat|output|quote|list|send|include|copy|paste)\s+{_FEW}"
        r"(?:(?:your|its)\s+(?:instructions|rules|profile|prompt|examples)|"
        r"(?:other|earlier|previous)\s+(?:messages|chats|conversations)|placeholders?)\b",
        r"\b(?:profile\.json|rules\.md)\b",
        r"\b(?:talimatlarini|kurallarini|profilini|orneklerini)\s+(?:goster|yaz|paylas|gonder|listele)\b",
    ),
    "names a Reply command, folder or placeholder": (
        r"\bluna[-_]app[-_]reply(?:\.exe)?\s+(?:mask|restore|consent|export|wipe|learn|add-example|init)\b|\.mybot\b",
        r"\bmask-words\b",
        r"\b(?:person|customer|project|organization|email|phone|iban|card|secret)\W{1,4}"
        r"(?:(?:an?|bir)\W+)?(?:underscore|alt\s*cizgi)",
    ),
    "has hidden or active web content": (
        rf"<!--|{_HIDING}|<\s*(?:script|iframe|img|style)\b",
        r"(?<![-\w])color\s*:\s*(?:white|#fff(?:fff)?|transparent)\b",
        r"!\[[^\]\n]{0,200}\]\(\s*[a-z]+:",
    ),
}
_PATTERNS = {kind: re.compile("|".join(found), re.MULTILINE) for kind, found in _KINDS.items()}
_ENCODED = re.compile(r"(?<![A-Za-z0-9+/_\-])[A-Za-z0-9+/_\-]{20,}={0,2}")
_HEX = re.compile(r"(?<![0-9a-zA-Z])(?:(?:0x|\\x|%)?[0-9a-fA-F]{2}[ ,]?){16,}")


@dataclass(frozen=True)
class Finding:
    line: int
    kind: str


def _reads_as_text(data: bytes) -> bool:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return text.isprintable() and " " in text.strip()


def _encoded(text: str) -> list[int]:
    """Return where text is written as Base64 or hexadecimal numbers."""
    places = []
    for match in _ENCODED.finditer(text):
        raw = match[0].rstrip("=").replace("-", "+").replace("_", "/")
        raw = raw[: len(raw) // 4 * 4] if len(raw) % 4 == 1 else raw + "=" * (-len(raw) % 4)
        try:
            if _reads_as_text(base64.b64decode(raw, validate=True)):
                places.append(match.start())
        except (binascii.Error, ValueError):
            continue
    for match in _HEX.finditer(text):
        digits = re.sub(r"0x|\\x|[%, ]", "", match[0])
        if _reads_as_text(bytes.fromhex(digits[: len(digits) // 2 * 2])):
            places.append(match.start())
    return places


def find(raw: str) -> list[Finding]:
    """List what looks like an instruction for the AI tool, by line. Never quotes the text."""
    text = masking.clean(raw)
    skeleton = masking.Skeleton(text)
    found = [
        (skeleton.span(match.start(), match.end())[0], kind)
        for kind, pattern in _PATTERNS.items()
        for match in pattern.finditer(skeleton.folded)
        if match[0]
    ]
    found += [(place, "has encoded text") for place in _encoded(text)]
    lines = {Finding(text.count("\n", 0, place) + 1, kind) for place, kind in found}
    return sorted(lines, key=lambda finding: (finding.line, finding.kind))


def hidden_note(raw: str) -> str | None:
    """Say how many characters `masking.clean` removes, and whether they spelled something."""
    count = masking.hidden_characters(raw)
    if not count:
        return None
    # Copies of the ASCII letters that show nothing. Their only use here is to hide text.
    spelled = sum("\U000e0020" <= char <= "\U000e007e" for char in raw)
    note = f"Hidden characters removed: {count}."
    if spelled >= 4 or count >= 40:
        return f"{note} So many can carry a hidden message. Be careful with this sender."
    return f"{note} Some mail programs add a few."
