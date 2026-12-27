"""Find sensitive items in text, replace them with placeholders, and put them back.

`mask` is the only function that masks. Every way to bring text into Reply goes through it.
It is a helper: it can miss names, which is why the user reads the result before every send.

Nothing here reads or writes files, and no error message quotes the text.
"""

from __future__ import annotations

import functools
import ipaddress
import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from luna_app_reply.vendor.promptsuite import rules, secrets

# The labels a user can give a mask word.
WORD_LABELS = ("PERSON", "ORGANIZATION", "CUSTOMER", "PROJECT")
# A fixed list, so a label in the log can never be a name.
MASK_LABELS = (
    *WORD_LABELS,
    "EMAIL",
    "PHONE",
    "URL",
    "CARD",
    "IBAN",
    "NATIONAL_ID",
    "IP_ADDRESS",
    "SECRET",
)

# ---- text ------------------------------------------------------------------

# Joiners and the emoji style, which some scripts and emoji need. Kept only where they do.
_JOINERS = "\u200c\u200d\ufe0f"
# Characters that show nothing, or only a gap, although Unicode calls them letters or marks.
_INVISIBLE = re.compile(
    "[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2065\u3164\ufe00-\ufe0e\uffa0"
    "\ufff0-\ufff8\U000e0000-\U000e0fff]"
)
# Scripts in which a joiner changes how a word looks: Arabic, Syriac and those of India and nearby.
_JOINING_SCRIPTS = re.compile("[\u0600-\u08ff\u0900-\u0dff\u1000-\u109f\u1780-\u17ff\u1800-\u18af]")
_QUOTES = "'\u2018\u2019\u02bc\u00b4`"
_DASHES = "-\u2010\u2011\u2012\u2013\u2014"


def _clean_char(char: str) -> str:
    if char in "\n\t" or char in _JOINERS:
        return char
    if _INVISIBLE.match(char):
        return ""
    if char == "\u2800":  # An empty Braille cell looks like a space.
        return " "
    category = unicodedata.category(char)
    if category == "Zs":
        return " "
    if category in ("Zl", "Zp"):
        return "\n"
    # Control, format and unpaired surrogate characters.
    if category in ("Cc", "Cf", "Cs"):
        return ""
    return char


def _is_symbol(char: str) -> bool:
    """True for emoji and the like, also for those that this Python does not know yet."""
    return bool(char) and (
        unicodedata.category(char) in ("So", "Sm") or char in "‼⁉〰〽" or char >= "\U0001f000"
    )


def _joins(char: str, before: str, after: str) -> bool:
    if char == "\ufe0f":
        return _is_symbol(before) or (before in tuple("0123456789#*") and after == "\u20e3")
    if _JOINING_SCRIPTS.match(before):
        return True
    return char == "\u200d" and (before == "\ufe0f" or _is_symbol(before)) and _is_symbol(after)


def _visible(text: str) -> str:
    text = "".join(map(_clean_char, text))
    if not any(char in text for char in _JOINERS):
        return text
    kept: list[str] = []
    for index, char in enumerate(text):
        before = kept[-1] if kept else ""
        if char not in _JOINERS or _joins(char, before, text[index + 1 : index + 2]):
            kept.append(char)
    return "".join(kept)


def _lines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def hidden_characters(text: str) -> int:
    """Count what `clean` removes. The mark at the start of a file does not count."""
    text = _lines(text).removeprefix("\ufeff")
    return len(text) - len(_visible(text))


def clean(text: str) -> str:
    """Remove characters that the user cannot see.

    They could hide text from the user during the check, change what the terminal shows, or
    split a name so that it is not found.
    """
    text = unicodedata.normalize("NFC", _visible(_lines(text)))
    # What is left when software without Turkish rules changes the case of a dotted I.
    return text.replace("i\u0307", "i").replace("\u0131\u0307", "i")


def _same_case(char: str) -> str:
    """Ignore case only. All forms of the letter i count as one, because Turkish pairs I with ı."""
    if char in "Iıİ":
        return "i"
    if char in _QUOTES:
        return "'"
    if char in _DASHES:
        return "-"
    lower = char.lower()
    return lower if len(lower) == 1 else char


def _without_accents(char: str) -> str:
    base, *marks = list(unicodedata.normalize("NFD", char))
    # Only accents may go. Korean, for example, splits into letters, not into a letter and marks.
    return base if all(map(unicodedata.combining, marks)) else char


@functools.cache
def _fold_char(char: str) -> str:
    return _same_case(_without_accents(_same_case(char)))


def fold(text: str) -> str:
    """Ignore case and accents, so "AYŞE" and "Ayse" both match "Ayşe". Keeps the length."""
    return "".join(map(_fold_char, text))


# Letters of other alphabets that look like a Latin one.
_LOOKALIKES = {
    ord(char): latin
    for latin, others in {
        "a": "АаΑαɑ",
        "b": "ВвΒβ",
        "c": "СсϹϲ",
        "d": "Ԁԁ",
        "e": "ЕеΕε",
        "g": "ɡ",
        "h": "НнҺһΗ",
        "i": "ІіΙιɩ",
        "j": "Јј",
        "k": "КкΚκ",
        "l": "Ӏӏʟ",
        "m": "МмΜ",
        "n": "Νη",
        "o": "ОоΟοσ",
        "p": "РрΡρ",
        "q": "Ԛԛ",
        "s": "Ѕѕ",
        "t": "ТтΤτ",
        "u": "υ",
        "v": "ν",
        "w": "Ԝԝ",
        "x": "ХхΧχ",
        "y": "УуҮүΥγʏ",
        "z": "Ζ",
    }.items()
    for char in others
}


@functools.cache
def _skeleton_char(char: str) -> str:
    """What is left of a character when only its look counts. "" means that it does not count."""
    if char in "\n\t":
        return char
    category = unicodedata.category(char)
    if category in ("Mn", "Me", "Cc", "Cf", "Cs", "Co", "Cn"):
        return ""
    look = char
    kind = unicodedata.decomposition(char).partition(" ")[0]
    if kind in ("<super>", "<sub>") and category == "No":
        return ""  # A footnote after a name.
    if kind.startswith("<") and char not in "™℠":  # Such as a full-width or bold letter.
        look = unicodedata.normalize("NFKC", char)
    return "".join(_fold_char(_without_accents(c).translate(_LOOKALIKES)) for c in look)


class Skeleton:
    """A text for comparing: without case, accents, lone marks and look-alike letters.

    It can be shorter or longer than the text, so it knows where each character came from.
    """

    def __init__(self, text: str) -> None:
        self._text = text
        pieces = [_skeleton_char(char) for char in text]
        self.folded = "".join(pieces)
        self._origin = [index for index, piece in enumerate(pieces) for _ in piece]
        self._origin.append(len(text))

    def span(self, start: int, end: int) -> tuple[int, int]:
        """Return the same span in the text, with the marks that belong to its last letter."""
        first = self._origin[start]
        last = self._origin[end]
        # Half of a character such as "ﬁ" cannot be masked, so take all of it.
        return first, max(last, self._origin[end - 1] + 1)


@functools.cache
def _plain_char(char: str) -> str:
    if char in _DASHES:
        return "-"
    if char.isascii() or not unicodedata.decomposition(char).startswith("<"):
        return char
    look = unicodedata.normalize("NFKC", char)
    return look if len(look) == 1 else char


def _plain(text: str) -> str:
    """Write full-width and similar letters, digits and dashes the usual way. Keeps the length."""
    return "".join(map(_plain_char, text))


@functools.cache
def _alphabet(char: str) -> str:
    name = unicodedata.name(char, "").partition(" ")[0] if char.isalpha() else ""
    return name if name in ("LATIN", "CYRILLIC", "GREEK") else ""


def mixed_words(texts: Sequence[str]) -> list[str]:
    """List words with letters of two alphabets, which can look like an ordinary word."""
    found = []
    for text in texts:
        for match in re.finditer(r"[^\W\d_]{2,}", text):
            if not match[0].isascii() and len({*map(_alphabet, match[0])} - {""}) > 1:
                found.append(match[0])
    return list(dict.fromkeys(found))


def _same_letters(a: str, b: str) -> bool:
    return [_same_case(c) for c in a if not c.isspace()] == [
        _same_case(c) for c in b if not c.isspace()
    ]


# ---- mask words ------------------------------------------------------------


@dataclass(frozen=True)
class Word:
    """A name to mask wherever it appears.

    exact: match only as written, for names that are also ordinary words, such as "Can".
    capital: match only where the text starts with a capital letter.
    """

    label: str
    text: str
    exact: bool = False
    capital: bool = False


def word_problem(text: object) -> str | None:
    """Return what is wrong with a mask word, or None."""
    if not isinstance(text, str) or not clean(text).isprintable():
        return "must be text on a single line"
    if sum(char.isalnum() for char in text) < 2:
        return "must have at least two letters or digits"
    return None


# Turkish case, plural, possessive and similar endings after `fold`. In chat they are often
# written without the apostrophe, as in "Ayşeye".
_SUFFIX = (
    r"(?:c[iu](?:g[iu])?m)?(?:l[ae]r)?"
    r"(?:[ynsm]?[aeiu]|[yn]?[iu]n|n?[dt][ae](?:n|ki)?|y?l[ae]|l[iu]|s[iu]z|[dt][iu]r|c[ae]|s)?"
)
_START = r"(?<![^\W_])"
_END = r"(?![^\W_])"
# Parts of a full name that are not names by themselves.
_NOT_A_PART = {"van", "von", "der", "den", "bey", "hanim", "the", "and"}


def _with_parts(word: Word) -> list[Word]:
    """Add the first and last name of a full name, because messages rarely use both."""
    parts = word.text.split()
    if word.label != "PERSON" or len(parts) < 2:
        return [word]
    return [word] + [
        Word("PERSON", part, word.exact, capital=True)
        for part in parts
        if len(part) >= 3 and fold(part) not in _NOT_A_PART
    ]


@dataclass(frozen=True)
class _Span:
    start: int
    end: int
    label: str
    value: str
    joined_suffix: bool = False  # The next letter is a suffix written without an apostrophe.


def _word_spans(
    text: str, skeleton: Skeleton, word: Word, spelling: dict[Word, str]
) -> list[_Span]:
    folded = skeleton.folded
    words = Skeleton(word.text).folded.split()
    if not words or not all(part in folded for part in words):  # Much faster than the pattern.
        return []
    body = r"\s+".join(map(re.escape, words))
    pattern = re.compile(rf"{_START}({body})({_SUFFIX}){_END}")
    spans = []
    for match in pattern.finditer(folded):
        start, end = skeleton.span(match.start(), match.end(1))
        found = text[start:end]
        suffix = bool(match[2])
        capital = found[0].isupper()
        if word.exact and (suffix or " ".join(found.split()) != word.text):
            continue
        if word.capital and not (capital or found[0].isdigit()):
            continue
        # Short names are often one letter away from ordinary words: "Şen" and "sen" (you).
        if len(word.text) < 4 and ((suffix and not capital) or not _same_letters(found, word.text)):
            continue
        value = word.text
        if value == value.lower():  # Typed without capitals. Use what the text has.
            value = spelling.setdefault(word, " ".join(found.split()))
        spans.append(_Span(start, end, word.label, value, suffix))
    return spans


# ---- names without a language model ----------------------------------------


class NameDetector(Protocol):
    """Finds names that are not on the user's list. A language model can take this place."""

    note: str  # What the user must know before relying on it. Shown at every check.

    def names(self, text: str) -> Iterable[tuple[str, str]]:
        """Return pairs of a label from WORD_LABELS and a name as it is written in the text."""
        ...


_W = r"(?<![^\W_])[^\W\d_]{1,40}(?:['.-][^\W\d_]{1,40}){0,4}"
_NAME = rf"{_W}(?: +{_W}){{0,2}}"
_GREETING = re.compile(
    r"^[ \t>]*(?:hi|hello|hey|dear|good (?:morning|afternoon|evening)|merhaba(?:lar)?|"
    r"selam(?:lar)?|sevgili|gunaydin|iyi (?:gunler|aksamlar|calismalar))[ ,]+"
    rf"({_NAME})(?=[ \t]*(?:[,!:;.-]|$))",
    re.MULTILINE,
)
_TITLE_BEFORE = re.compile(rf"{_START}(?:mr|mrs|ms|miss|dr|prof|sayin|sn)\.? +({_NAME})")
_TITLE_AFTER = re.compile(rf"({_NAME}) +(?:hanim|bey|hoca|hocam){_SUFFIX}{_END}")
_COMPANY = re.compile(
    rf"({_NAME}) +(?:a\.s\.|as{_END}|ltd{_END}|gmbh{_END}|inc{_END}|llc{_END}|plc{_END}|corp{_END})"
)
_NOT_A_NAME = set(
    "mr mrs ms miss dr prof sayin sn hanim bey hoca hocam sir madam all team everyone everybody "
    "there both colleagues friends herkes herkese arkadaslar ekip hepinize yetkili ilgili the a "
    "an hi hello hey dear good morning afternoon evening merhaba merhabalar selam selamlar "
    "sevgili gunaydin iyi gunler aksamlar calismalar and ve ile thanks regards tesekkurler "
    "saygilarimla dun bugun yarin sonra lutfen ama fakat ancak yesterday today tomorrow then "
    "please but".split()
)


def trim_name(name: str) -> str:
    """Remove titles, Turkish suffixes and punctuation around a name. "" means no name is left."""
    words = [word.strip('.,;:!?()[]"*') for word in name.split()]
    while words and fold(words[0]) in _NOT_A_NAME | {""}:
        words.pop(0)
    while words and fold(words[-1]) in _NOT_A_NAME | {""}:
        words.pop()
    if words:  # "Yılmaz'ın" holds the name Yılmaz, but O'Brien is whole.
        stem = re.split(rf"[{_QUOTES}]", words[-1])[0]
        words[-1] = stem if len(stem) >= 3 else words[-1]
    return "" if word_problem(" ".join(words)) else " ".join(words)


class RuleNames:
    """Finds a few names from greetings, titles and company endings. It misses most names."""

    note = (
        "Reply has no language model for names. It finds the names on your list and a few others, "
        "such as in greetings. Read the text and look for names yourself."
    )

    def names(self, text: str) -> Iterable[tuple[str, str]]:
        folded = fold(text)
        for pattern, label, from_end in (
            (_GREETING, "PERSON", False),
            (_TITLE_BEFORE, "PERSON", False),
            (_TITLE_AFTER, "PERSON", True),
            (_COMPANY, "ORGANIZATION", True),
        ):
            for match in pattern.finditer(folded):
                if label == "ORGANIZATION" and not text[match.end(1) :].lstrip()[0].isupper():
                    continue  # "Kestrel as planned" is not a company.
                words = text[match.start(1) : match.end(1)].split()
                if from_end:
                    name = self._capital_run(words[::-1])[::-1]
                else:
                    name = self._capital_run(words)
                found = trim_name(" ".join(name))
                if found:
                    yield label, found

    @staticmethod
    def _capital_run(words: list[str]) -> list[str]:
        """Return the capitalized words next to the title or greeting."""
        run: list[str] = []
        for word in words:
            if fold(word) in _NOT_A_NAME:
                if run:
                    break
            elif word[0].isupper():
                run.append(word)
            else:
                break
        return run


# ---- patterns --------------------------------------------------------------

_SEP = r"[ .\-/()]"
_EMAIL = re.compile(
    r"(?<![\w.%+\-])(?:[\w.%+\-]{1,64}')?[\w.%+\-]{1,64}(?:@|%40)"
    r"[\w.\-]{1,190}\.(?:xn--[a-z0-9\-]{2,59}|[^\W\d_]{2,24})"
    # A mail address inside a company network: ayse@mailhost
    r"|(?<![\w.%+\-/@])[^\W\d_][\w.%+\-]{0,63}@[^\W\d_][\w\-]{1,62}(?![\w@])"
)
_TOP_LEVEL = (
    "com|net|org|edu|gov|mil|info|biz|io|co|ai|dev|app|cloud|tech|online|site|bel|pol|k12|eu|uk|tr|"
    "de|fr|nl|es|ch|se|dk|cz|pl|ru|ua|gr|ro|hu|az|intranet|internal|local|localdomain|corp|lan"
)
_URL = re.compile(
    r"\b[a-z][a-z0-9+.\-]{1,30}://[^\s<>\"'\u2018\u2019|]+"
    r"|\bwww\.[^\s<>\"'\u2018\u2019|]+"
    rf"|(?<![\w@.\-])(?:[\w\-]{{1,63}}\.){{1,6}}(?:{_TOP_LEVEL})(?![\w\-])"
    r"(?:[/?#:][^\s<>\"'\u2018\u2019|]*)?",
    re.IGNORECASE,
)
_PHONES = (
    # Turkish numbers after 0, 90, +90 or 0090, however the digits are grouped.
    re.compile(
        rf"(?<![\w+])[+(]{{0,2}}(?:(?:00)?90|0){_SEP}{{0,3}}[2-58](?:{_SEP}{{0,3}}\d){{9}}(?!\d)"
    ),
    # Turkish numbers without a prefix: mobile, area code with separators, and 444 lines.
    re.compile(rf"(?<!\w)\(?5\d{{2}}(?:{_SEP}{{0,2}}\d){{7}}(?!\d)"),
    re.compile(r"(?<!\w)\(?[2-48]\d{2}[ )\-]{1,2}\d{3}[ \-]\d{2}[ \-]?\d{2}(?!\d)"),
    re.compile(r"(?<!\w)444[ \-]\d(?:[ \-]?\d){3}(?!\d)"),
    # Other countries: +, or a leading 0 as in "020 7946 0958".
    re.compile(rf"\+\d{{1,3}}(?:{_SEP}{{0,3}}\d){{6,14}}(?!\d)"),
    re.compile(rf"(?<![\w+])\(?0\d{{2,4}}\)?(?:{_SEP}?\d){{6,8}}(?!\d)"),
    re.compile(r"(?<![\w+.,\-])0[1-9](?:([ .\-])\d\d)(?:\1\d\d){3}(?![\w])"),  # 01 23 45 67 89
    re.compile(r"(?<![\w+])0\d[ \-]\d{8}(?!\d)"),  # 06-12345678
    rules.PHONE,
)
_TURKISH_ID = re.compile(r"(?<!\d)[1-9](?:[ .\-]?\d){10}(?!\d)")
_CARD = re.compile(r"(?<!\d)[2-6](?:[ .\-]?\d){12,18}(?!\d)")
_IPV4_AT_END = re.compile(rules.IPV4.pattern.removesuffix(r"(?![\w.])") + r"(?!\w|\.\w)")
_IPV6 = re.compile(r"(?<![\w:.])[0-9a-f:]{2,39}(?![\w:])", re.IGNORECASE)
_SHORT_SECRET = re.compile(
    r"(?<![^\W_])(?:password|passwd|pwd|passcode|pin|token|secret)[ \t]*[:=][ \t]*"
    r"(?=\S*\d)[^\s\"'`,;]{4,}"
)
_TURKISH_IBAN = re.compile(r"(?<![^\W_])TR[ .\-]?\d{2}(?:[ .\-]?\d){16,24}(?!\d)", re.IGNORECASE)
_IBAN = re.compile(r"(?<![^\W_])[A-Z]{2}\d{2}(?:[ .\-]?[A-Z0-9]){11,30}", re.IGNORECASE | re.ASCII)
_TURKISH_SECRET = re.compile(r"(?<![^\W_])(?:sifre|parola)[a-z]*\s*[:=]\s*\S+")


def _turkish_id_valid(raw: str) -> bool:
    d = [int(char) for char in raw if char.isdigit()]
    tenth = (sum(d[0:9:2]) * 7 - sum(d[1:8:2])) % 10
    return d[9] == tenth and d[10] == sum(d[:10]) % 10


def _is_ipv6(raw: str) -> bool:
    if raw.count(":") < 2 or not any(char.isdigit() for char in raw):
        return False
    try:
        ipaddress.IPv6Address(raw)
    except ValueError:
        return False
    return True


def _iban_valid(raw: str) -> bool:
    text = re.sub(r"[ .\-]", "", raw)
    if not 15 <= len(text) <= 34:
        return False
    return int("".join(str(int(char, 36)) for char in text[4:] + text[:4])) % 97 == 1


# How long an IBAN is in each country. In others, only one in capitals is found.
_IBAN_LENGTHS = {
    pair[:2]: int(pair[2:])
    for pair in (
        "AE23 AL28 AT20 AZ28 BA20 BE16 BG22 CH21 CY28 CZ24 DE22 DK18 EE20 ES24 FI18 FR27 GB22 "
        "GE22 GR27 HR21 HU28 IE22 IL23 IS26 IT27 KW30 KZ20 LI21 LT20 LU20 LV21 MC27 MD24 MK19 "
        "MT31 NL18 NO15 PL28 PT25 QA29 RO24 RS22 SA24 SE24 SI19 SK24 SM27 TR26 UA29"
    ).split()
}


def _iban_end(raw: str) -> int:
    """Return the length of the IBAN, which may be followed by other words. 0: none."""
    wanted = _IBAN_LENGTHS.get(raw[:2].upper())
    if wanted is None and raw != raw.upper():
        return 0
    for end in range(len(raw), 0, -1):
        if (end == len(raw) or raw[end] in " .-") and _iban_valid(raw[:end]):
            if wanted is None or sum(map(str.isalnum, raw[:end])) == wanted:
                return end
    return 0


def _pattern_spans(original: str) -> list[_Span]:
    spans = []
    text = _plain(original)
    folded = fold(text)

    def add(label: str, start: int, end: int) -> None:
        if end > start:
            spans.append(_Span(start, end, label, original[start:end]))

    def add_all(label: str, pattern: re.Pattern[str], where: str = text) -> None:
        for match in pattern.finditer(where):
            add(label, *match.span())

    for pattern in (*secrets.PROVIDER_SECRET_PATTERNS, secrets.BEARER_TOKEN):
        add_all("SECRET", pattern)
    add_all("SECRET", secrets.GENERIC_SECRET_ASSIGN)
    add_all("SECRET", _TURKISH_SECRET, folded)
    add_all("SECRET", _SHORT_SECRET, folded)
    for match in rules.ENTROPY_TOKEN.finditer(text):
        if rules.high_entropy(match[0]):
            add("SECRET", *match.span())
    add_all("EMAIL", _EMAIL)
    for match in _URL.finditer(text):
        add("URL", match.start(), match.start() + len(match[0].rstrip(".,;:!?)]}*_")))
    for match in _CARD.finditer(text):
        if secrets.luhn_valid(match[0]):
            add("CARD", *match.span())
    add_all("IBAN", _TURKISH_IBAN)
    for match in _IBAN.finditer(text):
        add("IBAN", match.start(), match.start() + _iban_end(match[0]))
    add_all("NATIONAL_ID", secrets.US_SSN)
    for match in _TURKISH_ID.finditer(text):
        if _turkish_id_valid(match[0]):
            add("NATIONAL_ID", *match.span())
    for pattern in _PHONES:
        for match in pattern.finditer(text):
            around = match[0][0] == "(" and match[0].count("(") > match[0].count(
                ")"
            )  # "(0532 123 45 67)"
            add("PHONE", match.start() + around, match.end())
    add_all("IP_ADDRESS", _IPV4_AT_END)
    for match in _IPV6.finditer(text):
        if _is_ipv6(match[0]):
            add("IP_ADDRESS", *match.span())
    return spans


def _merge(text: str, spans: list[_Span]) -> list[_Span]:
    """Join overlapping spans, so no part of either one stays readable."""
    merged: list[_Span] = []
    # Longer spans come first, and `sorted` keeps the order of equal ones.
    for span in sorted(spans, key=lambda s: (s.start, -s.end)):
        last = merged[-1] if merged else None
        if last is None or span.start >= last.end:
            merged.append(span)
        elif span.end > last.end:
            longest = max(last, span, key=lambda s: s.end - s.start)
            merged[-1] = _Span(
                last.start,
                span.end,
                longest.label,
                text[last.start : span.end],
                span.joined_suffix,
            )
    return merged


# ---- placeholders ----------------------------------------------------------

_LABELS = "|".join(
    label.replace("_", r"\\?_") for label in sorted(MASK_LABELS, key=len, reverse=True)
)
# Also accepts what AI tools and Markdown make of a placeholder: "Person_1" and "PERSON\_1".
_PLACEHOLDER = re.compile(rf"(?<![^\W_])(?:{_LABELS})\\?_\d{{1,9}}(?!\d)", re.IGNORECASE)
_TOKEN = re.compile(rf"(?i:{_PLACEHOLDER.pattern})|\[(?:{'|'.join(MASK_LABELS)})\]|.", re.DOTALL)
_OWN = re.compile(rf"{_PLACEHOLDER.pattern}|\[(?:{'|'.join(MASK_LABELS)})\]", re.IGNORECASE)
_AFTER = re.compile(rf"([{_QUOTES}]?)([^\W\d_]+)")


def _standard(placeholder: str) -> str:
    # Not `upper` alone: some Turkish keyboards turn I into İ or ı.
    return fold(placeholder.replace("\\", "")).upper()


@dataclass
class Masked:
    """The result for one or more texts that share their placeholders."""

    texts: list[str]
    names: dict[str, str] = field(default_factory=dict)  # Placeholder to real name.
    counts: list[dict[str, int]] = field(default_factory=list)  # Different items per text.
    leftovers: list[str] = field(default_factory=list)  # Words that still hold a mask word.


Allocate = Callable[[Sequence[str]], Sequence[int]]


def mask(
    texts: Sequence[str],
    words: Sequence[Word],
    allocate: Allocate,
    known: dict[tuple[str, str], str],
    detector: NameDetector,
) -> Masked:
    """Replace everything that is found. The same name gets the same placeholder in all texts.

    `allocate` returns one unused number for each label. `known` remembers the placeholders, so
    a name keeps its own when the user edits the text and it is masked again.
    """
    texts = [clean(text) for text in texts]
    all_words = [part for word in words for part in _with_parts(word)]
    # The user's own words come first, so their label wins.
    all_words.sort(key=lambda word: word.capital)
    for text in texts:
        for label, name in detector.names(text):
            if label not in WORD_LABELS:
                raise ValueError("a name detector returned an unknown label")
            all_words += _with_parts(Word(label, name, capital=name[0].isupper()))
    all_words = list(dict.fromkeys(all_words))

    found = []
    spelling: dict[Word, str] = {}
    for text in texts:
        skeleton = Skeleton(text)
        spans = [s for word in all_words for s in _word_spans(text, skeleton, word, spelling)]
        spans += _pattern_spans(text)
        # A placeholder that is already in the text would be mixed up with one of Reply's own.
        for m in _PLACEHOLDER.finditer(skeleton.folded):
            start, end = skeleton.span(*m.span())
            label = _standard(m[0]).rpartition("_")[0]
            spans.append(_Span(start, end, label, text[start:end]))
        found.append(_merge(text, spans))

    new = list(
        dict.fromkeys(
            (s.label, s.value) for spans in found for s in spans if (s.label, s.value) not in known
        )
    )
    numbers = allocate([label for label, _ in new]) if new else []
    for (label, value), number in zip(new, numbers, strict=True):
        known[label, value] = f"{label}_{number}"

    result = Masked([])
    for text, spans in zip(texts, found, strict=True):
        parts = []
        position = 0
        used: dict[str, str] = {}
        for span in spans:
            placeholder = known[span.label, span.value]
            used[placeholder] = span.label
            result.names[placeholder] = span.value
            parts.append(text[position : span.start])
            if text[max(span.start - 1, 0) : span.start].isalnum():
                parts.append(" ")  # Without it, the placeholder would not be found again.
            parts += [placeholder, "'" if span.joined_suffix else ""]
            position = span.end
        parts.append(text[position:])
        result.texts.append("".join(parts))
        labels = list(used.values())
        result.counts.append({label: labels.count(label) for label in dict.fromkeys(labels)})
    result.leftovers = _leftovers(result.texts, all_words)
    return result


def _leftovers(texts: list[str], words: list[Word]) -> list[str]:
    """Find mask words that were not masked, such as a name inside a longer word."""
    wanted = {
        "".join(Skeleton(w.text).folded.split()) for w in words if not w.exact and len(w.text) >= 4
    } - {""}
    found = []
    for text in texts:
        text = _PLACEHOLDER.sub(" ", text)
        skeleton = Skeleton(text)
        for match in re.finditer(r"\w+", skeleton.folded):
            if any(word in match[0] for word in wanted):
                start, end = skeleton.span(*match.span())
                found.append(text[start:end])
    return list(dict.fromkeys(found))


_ORDINARY = set(
    "monday tuesday wednesday thursday friday saturday sunday january february march april may "
    "june july august september october november december pazartesi sali carsamba persembe cuma "
    "cumartesi pazar ocak subat mart nisan mayis haziran temmuz agustos eylul ekim kasim aralik "
    "i ok csv pdf".split()
)


def possible_names(texts: Sequence[str]) -> list[str]:
    """List capitalized words that are left, to help the user spot a missed name.

    The first word of a sentence always has a capital, so it is listed only on a short line of
    its own, such as a signature.
    """
    found = []
    for text in texts:
        for line in _PLACEHOLDER.sub(" \u0000 ", text).splitlines():
            words = list(re.finditer(r"[^\W\d_]{2,}|\u0000", line))
            short = len(words) <= 3 and all(m[0][0].isupper() or m[0] == "\0" for m in words)
            for match in words:
                before = line[: match.start()].rstrip(" \t>*\"'(\u201c\u2018\u2022-")
                starts = not before or before[-1] in ".!?:"
                if match[0][0].isupper() and (short or not starts):
                    if fold(match[0]) not in _ORDINARY | _NOT_A_NAME:
                        found.append(match[0])
    return list(dict.fromkeys(found))


@dataclass
class Restored:
    text: str
    used: set[str] = field(default_factory=set)
    unknown: list[str] = field(default_factory=list)
    spots: list[tuple[int, str]] = field(default_factory=list)  # Line, and name with its suffix.


def restore(text: str, names: dict[str, str]) -> Restored:
    """Put the real names back in one pass, so a restored name is never replaced again."""
    result = Restored("")
    parts = []
    position = 0
    for match in _PLACEHOLDER.finditer(text):
        placeholder = _standard(match[0])
        parts.append(text[position : match.start()])
        position = match.end()
        name = names.get(placeholder)
        if name is None:
            result.unknown.append(placeholder)
            parts.append(match[0])
            continue
        result.used.add(placeholder)
        parts.append(name)
        after = _AFTER.match(text, position)
        if after:
            if not after[1]:
                parts.append("'")
            if after[2].lower() != "s":  # An English possessive fits every name.
                line = "".join(parts).count("\n") + 1
                result.spots.append((line, f"{name}{after[1] or chr(39)}{after[2]}"))
    parts.append(text[position:])
    result.text = "".join(parts)
    result.unknown = list(dict.fromkeys(result.unknown))
    return result


def links(text: str) -> list[str]:
    """Return the web addresses in a draft, as they are written."""
    found = [m[0].rstrip(".,;:!?)]}*_") for m in _URL.finditer(text)]
    return list(dict.fromkeys(found))


def has_placeholder(text: str) -> bool:
    return _PLACEHOLDER.search(text) is not None


def highlight(text: str, mark: Callable[[str], str]) -> str:
    return _PLACEHOLDER.sub(lambda match: mark(match[0]), text)


def unnumbered(text: str, mark: Callable[[str], str] = str) -> str:
    """Turn PERSON_1 into [PERSON], for stored examples. `mark` can highlight each one."""
    return _PLACEHOLDER.sub(lambda match: mark(f"[{_standard(match[0]).rpartition('_')[0]}]"), text)


def replace_unnumbered(text: str, old: str, new: str) -> str:
    """Replace `old`, typed as `unnumbered` shows it, in a text that still has the numbers."""
    tokens = [match[0] for match in _TOKEN.finditer(text)]
    shown = [unnumbered(token) for token in tokens]
    wanted = [match[0] for match in _TOKEN.finditer(old)]
    result = []
    position = 0
    while position < len(tokens):
        if shown[position : position + len(wanted)] == wanted:
            result.append(new)
            position += len(wanted)
        else:
            result.append(tokens[position])
            position += 1
    return "".join(result)


# ---- the paste guard -------------------------------------------------------


def count_found(text: str, words: Sequence[Word]) -> dict[str, int]:
    """Count the different items of each label, without replacing anything.

    Reply's own placeholders do not count, not even if "Person" is a mask word.
    """
    text = clean(text)
    skeleton = Skeleton(text)
    parts = dict.fromkeys(part for word in words for part in _with_parts(word))
    spans = [span for word in parts for span in _word_spans(text, skeleton, word, {})]
    spans += _pattern_spans(text)
    own = [match.span() for match in _OWN.finditer(text)]
    spans = [
        span
        for span in spans
        if not any(start <= span.start and span.end <= end for start, end in own)
    ]
    counts = {}
    for label in MASK_LABELS:
        # Join only within a label, or a link would swallow the email address inside it.
        merged = _merge(text, [span for span in spans if span.label == label])
        if merged:
            counts[label] = len({fold(text[span.start : span.end]) for span in merged})
    return counts
