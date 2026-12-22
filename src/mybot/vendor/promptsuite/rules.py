"""Text rules copied from PromptSuite Shield. See README.md in this folder."""

from __future__ import annotations

import math
import re

PHONE = re.compile(r"(?<!\w)(?:\+\d{1,3}[\s.\-]?)?(?:\(\d{3}\)|\d{3})[\s.\-]\d{3}[\s.\-]\d{4}\b")
IPV4 = re.compile(
    r"(?<![\w.])(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}"
    r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?![\w.])"
)
ENTROPY_TOKEN = re.compile(r"(?<![A-Za-z0-9_/\-.])[A-Za-z0-9+/_=\-]{20,128}(?![A-Za-z0-9_/\-.])")


def _shannon_entropy(s: str) -> float:
    counts: dict[str, int] = {}
    for ch in s:
        counts[ch] = counts.get(ch, 0) + 1
    return -sum((c / len(s)) * math.log2(c / len(s)) for c in counts.values())


def high_entropy(token: str) -> bool:
    classes = sum(
        [
            any(c.islower() for c in token),
            any(c.isupper() for c in token),
            any(c.isdigit() for c in token),
        ]
    )
    return classes == 3 and _shannon_entropy(token) >= 4.5
