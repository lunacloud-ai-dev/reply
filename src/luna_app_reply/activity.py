"""The consent and activity log: metadata only, append-only, tamper-evident.

Layout:
  ~/.mybot/log/<number>/seg-000001.jsonl   the entries, one JSON object per line
  ~/.mybot/private/log/keys.json           one key per log, and the anchor setting
  ~/.mybot/private/log/head-<number>.json  the latest position of each log, signed with its key

The last log in keys.json is the current one. A damaged log is never changed or removed:
new consent starts a new log with the next number and its own key.

Reading takes no lock and writes nothing, so `consent check` works where the home folder is
read-only. It stays correct during a write because the position is read before the entries,
and entries after that position still need a valid HMAC.
"""

from __future__ import annotations

import contextlib
import hmac
import json
import os
import secrets
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypeVar

from luna_app_reply import config, terminal
from luna_app_reply.config import ReplyError, display
from luna_app_reply.masking import MASK_LABELS
from luna_app_reply.profile import DATA_SOURCES
from luna_app_reply.vendor.promptsuite import filelock, ledger

SOURCES = (*DATA_SOURCES, "example")
ANSWERS = ("yes", "no", "error")
REDUCTIONS = ("automatic", "self-redacted")
CHECK_COMMANDS = ("mask", "add-example", "learn")
MAX_SEGMENT_BYTES = 5 * 1024 * 1024
LOCK_TIMEOUT_S = 10.0
_KEYS_VERSION = 1
_RECORD_FIELDS = {
    "v",
    "seq",
    "ts",
    "kind",
    "payload",
    "payload_hash",
    "prev_hash",
    "event_hash",
    "chain_hash",
    "hmac",
}

T = TypeVar("T")


class LogDamaged(ReplyError):
    """The log failed its check. Nothing may be drafted until there is new consent."""


# ---- what an entry may hold ------------------------------------------------


def _count(value: object, least: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= least


def _line(value: object) -> bool:
    return config.text_problem(value) is None


def _sources(value: object) -> bool:
    return isinstance(value, list) and bool(value) and all(v in DATA_SOURCES for v in value)


def _masked(value: object) -> bool:
    return isinstance(value, dict) and all(
        label in MASK_LABELS and _count(number, 1) for label, number in value.items()
    )


_AI_TOOL: dict[str, Callable[[object], bool]] = {
    "tool": lambda v: v in config.TOOLS,
    "provider": _line,
    "model": _line,
    "warning_version": lambda v: _count(v, 1),
}
_APPROVAL: dict[str, Callable[[object], bool]] = {
    **_AI_TOOL,
    "data_sources": _sources,
    "warning_text": lambda v: isinstance(v, str) and bool(v.strip()),
}
# Every kind of entry and the only fields it may hold. Anything else is refused.
_KINDS: dict[str, dict[str, Callable[[object], bool]]] = {
    "data_check": {
        **_AI_TOOL,
        "source": lambda v: v in SOURCES,
        "command": lambda v: v in CHECK_COMMANDS,
        "reduction": lambda v: v in REDUCTIONS,
        "characters": lambda v: _count(v, 0),
        "masked_items": _masked,
        "answer": lambda v: v in ANSWERS,
    },
    "grant": _APPROVAL,
    "revoke": _APPROVAL,
    # An export brings in no new text, so it is not a `data_check`. Every answer is logged.
    "export": {
        **_AI_TOOL,
        "examples": lambda v: _count(v, 0),
        "characters": lambda v: _count(v, 0),
        "masked_items": _masked,
        "answer": lambda v: v in ANSWERS,
    },
    # Written before anything is deleted. The numbers say how many there were.
    "wipe": {
        "examples": lambda v: _count(v, 0),
        "mappings": lambda v: _count(v, 0),
    },
    "new_log": {
        "log": lambda v: _count(v, 2),
        "replaces": lambda v: _count(v, 1),
    },
}


def _check_payload(kind: str, payload: dict[str, Any]) -> None:
    """Refuse an entry with a missing, unknown or invalid field, without quoting its value."""
    rules = _KINDS.get(kind)
    if rules is None:
        raise ValueError("unknown kind of log entry")
    if set(payload) != set(rules):
        raise ValueError(f"a {kind} entry must have exactly these fields: {', '.join(rules)}")
    for name, valid in rules.items():
        if not valid(payload[name]):
            raise ValueError(f"a {kind} entry has an invalid {name}")


# ---- files -----------------------------------------------------------------


def _key_dir() -> Path:
    return config.private_dir() / "log"


def _keys_path() -> Path:
    return _key_dir() / "keys.json"


def _head_path(number: int) -> Path:
    return _key_dir() / f"head-{number}.json"


def _segments_dir(number: int) -> Path:
    return config.log_dir() / str(number)


def _patiently(action: Callable[[], T]) -> T:
    """Repeat a file action for up to a second.

    On Windows, replacing a file fails while another process has it open, and the reverse.
    """
    deadline = time.monotonic() + 1.0
    while True:
        try:
            return action()
        except PermissionError:
            if os.name != "nt" or time.monotonic() >= deadline:
                raise
            time.sleep(0.02)


def _write_json(path: Path, data: dict[str, Any]) -> None:
    _patiently(lambda: config.write_json(path, data))


def _log_numbers() -> list[int]:
    """The numbers of all logs that hold at least one byte."""
    folder = config.log_dir()
    if not folder.is_dir():
        return []
    return sorted(
        int(entry.name)
        for entry in folder.iterdir()
        if entry.name.isascii()
        and entry.name.isdigit()
        and any(segment.stat().st_size for segment in ledger.list_segments(entry))
    )


@dataclass
class _Keys:
    logs: list[dict[str, Any]]
    anchor: str | None = None


def _read_keys() -> _Keys | None:
    """Return the keys, or None if there is no key file. Raise ValueError if it is unusable."""
    try:
        data = json.loads(_patiently(lambda: _keys_path().read_bytes()))
    except FileNotFoundError:
        return None
    if isinstance(data, dict) and _count(data.get("version"), _KEYS_VERSION + 1):
        raise ReplyError("The log key was written by a newer version of Reply. Update Reply.")
    try:
        anchor = data["anchor"]
        logs = data["logs"]
        if not logs or not (anchor is None or isinstance(anchor, str)):
            raise ValueError
        for log in logs:
            if not _count(log["number"], 1) or not isinstance(log["id"], str):
                raise ValueError
            if len(bytes.fromhex(log["key"])) != 32:
                raise ValueError
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("the key file is not usable") from exc
    return _Keys(logs, anchor)


def _save_keys(keys: _Keys) -> None:
    _write_json(_keys_path(), {"version": _KEYS_VERSION, "anchor": keys.anchor, "logs": keys.logs})


def _mac(key: bytes, chain_hash: str) -> str:
    return hmac.new(key, chain_hash.encode("ascii"), "sha256").hexdigest()


def _sign_head(state: LogState, seq: int, mac: str) -> str:
    """Sign a position. The HMAC of an entry is in the log, so by itself it proves nothing here."""
    return _mac(state.key, f"latest position\n{state.log_id}\n{seq}\n{mac}")


def _write_head(state: LogState, seq: int, mac: str) -> None:
    head = {"seq": seq, "hmac": mac, "signature": _sign_head(state, seq, mac)}
    _write_json(_head_path(state.number), head)


# ---- reading and checking --------------------------------------------------


@dataclass
class LogState:
    """The current log. `records` holds the entries up to the first problem."""

    number: int
    log_id: str = ""
    key: bytes = b""
    anchor: str | None = None
    signed: bool = True  # False for a log from before positions were signed.
    records: list[dict[str, Any]] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # The log contradicts itself: damaged.
    notes: list[str] = field(default_factory=list)  # Something could not be checked.
    segments: list[Path] = field(default_factory=list)
    unfinished: int = 0  # Bytes of an entry that was cut off while it was being written.

    @property
    def seq(self) -> int:
        return len(self.records)

    @property
    def hmac(self) -> str:
        """The HMAC of the latest entry. It identifies the whole log up to there."""
        return str(self.records[-1]["hmac"]) if self.records else _mac(self.key, ledger.GENESIS)

    @property
    def chain_hash(self) -> str:
        return str(self.records[-1]["chain_hash"]) if self.records else ledger.GENESIS

    def require_intact(self) -> None:
        if self.problems:
            raise LogDamaged(
                "The consent and activity log failed its check, so Reply has stopped:\n  - "
                + "\n  - ".join(self.problems)
                + "\nThe damaged log is kept. To start a new log and give new consent, run this "
                "in your own terminal:\n  luna-app-reply consent grant"
            )


def read_log() -> LogState | None:
    """Read and check the current log. Return None if no log was ever started."""
    try:
        keys = _read_keys()
    except ValueError:
        return LogState(max(_log_numbers(), default=1), problems=["The log key is damaged."])
    if keys is None:
        numbers = _log_numbers()
        if not numbers:
            return None
        return LogState(numbers[-1], problems=["The log key is missing."])

    current = keys.logs[-1]
    state = LogState(
        current["number"],
        current["id"],
        bytes.fromhex(current["key"]),
        keys.anchor,
        current.get("signed") is True,
    )
    head = _read_head(state)
    _read_records(state)
    if head is None:
        state.problems.append("The stored latest position is missing or damaged.")
    elif not state.problems:
        seq, mac = head
        if state.seq < seq:
            state.problems.append(
                f"The log ends at entry {state.seq}, but {seq} entries were written."
            )
        elif mac != _hmac_at(state, seq):
            state.problems.append(f"Entry {seq} is not the one that was written.")
    if not state.problems:
        _check_anchor(state)
        _check_older_logs(state, [log["number"] for log in keys.logs[:-1]])
    return state


def _check_older_logs(state: LogState, numbers: list[int]) -> None:
    """A damaged log is kept, so one that is gone was deleted by somebody."""
    replaced = [r["payload"]["replaces"] for r in state.records if r["kind"] == "new_log"]
    kept = _log_numbers()
    for number in sorted({*numbers, *replaced}):
        if number not in kept:
            state.notes.append(f"Log {number}, which failed its check earlier, is gone.")


def _hmac_at(state: LogState, seq: int) -> str:
    return str(state.records[seq - 1]["hmac"]) if seq else _mac(state.key, ledger.GENESIS)


def _read_head(state: LogState) -> tuple[int, str] | None:
    try:
        data = json.loads(_patiently(lambda: _head_path(state.number).read_bytes()))
        seq, mac = data["seq"], data["hmac"]
    except (FileNotFoundError, KeyError, TypeError, ValueError):
        return None
    if not _count(seq, 0) or not isinstance(mac, str):
        return None
    if state.signed and data.get("signature") != _sign_head(state, seq, mac):
        return None
    return seq, mac


def _read_records(state: LogState) -> None:
    state.segments = ledger.list_segments(_segments_dir(state.number))
    for segment in state.segments:
        *lines, rest = segment.read_bytes().split(b"\n")
        for line in lines:
            problem = _record_problem(state, line)
            if problem:
                state.problems.append(f"Entry {state.seq + 1} {problem}")
                return
        if rest:
            # An entry counts only once its line is complete. Nothing was sent on the strength
            # of this one, and a removed entry would still show in the latest position.
            if segment != state.segments[-1]:
                state.problems.append(f"Entry {state.seq + 1} is cut off.")
                return
            state.unfinished = len(rest)


def _record_problem(state: LogState, line: bytes) -> str | None:
    """Add the entry to the state, or say what is wrong with it."""
    try:
        rec = json.loads(line)
    except (ValueError, RecursionError):
        return "is not readable."
    if not isinstance(rec, dict):
        return "is not readable."
    if _count(rec.get("v"), ledger.RECORD_VERSION + 1):
        raise ReplyError("The log was written by a newer version of Reply. Update Reply.")
    # Comparing the exact line also catches added fields, repeated names and changed spacing.
    if set(rec) != _RECORD_FIELDS or ledger.canonical_json(rec).encode("ascii") != line:
        return "was changed."
    if rec["seq"] != state.seq + 1 or rec["prev_hash"] != state.chain_hash:
        return "does not follow the one before it. An entry was removed, added or moved."
    if (
        rec["payload_hash"] != ledger.compute_payload_hash(rec["payload"])
        or rec["event_hash"] != ledger.compute_event_hash(rec)
        or rec["chain_hash"] != ledger.compute_chain_hash(state.chain_hash, rec["event_hash"])
    ):
        return "was changed."
    if rec["hmac"] != _mac(state.key, rec["chain_hash"]):
        return "was not written with this log's key."
    state.records.append(rec)
    return None


# ---- anchor ----------------------------------------------------------------


def read_anchor(path: Path, log_id: str) -> tuple[list[tuple[int, str]], int]:
    """Return the positions stored for this log, and how many lines are not readable."""
    positions = []
    unreadable = 0
    for line in path.read_bytes().splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            seq, mac, row_id = row["seq"], row["hmac"], row["log"]
        except (KeyError, TypeError, ValueError, RecursionError):
            unreadable += 1
            continue
        if not _count(seq, 0) or not isinstance(mac, str):
            unreadable += 1
        elif row_id == log_id:
            positions.append((seq, mac))
    return positions, unreadable


def _anchor_problems(state: LogState, positions: list[tuple[int, str]]) -> list[str]:
    for seq, mac in positions:
        if seq > state.seq:
            return [f"The log ends at entry {state.seq}, but the anchor holds entry {seq}."]
        if mac != _hmac_at(state, seq):
            return [f"Entry {seq} differs from the copy in the anchor."]
    return []


def _check_anchor(state: LogState) -> None:
    """A contradiction is damage. An anchor that is out of reach or incomplete is only a note."""
    if state.anchor is None:
        return
    try:
        positions, unreadable = read_anchor(Path(state.anchor), state.log_id)
    except OSError:
        state.notes.append("The anchor could not be read, so it was not checked.")
        return
    state.problems += _anchor_problems(state, positions)
    if unreadable:
        state.notes.append(f"The anchor has {unreadable} line(s) that are not readable.")
    if not positions:
        state.notes.append("The anchor holds no position for this log.")


def _write_anchor(path: Path, state: LogState, *, create: bool = False) -> None:
    if not create and not path.is_file():
        raise FileNotFoundError(path)  # A deleted anchor must stay noticeable.
    row = {"log": state.log_id, "seq": state.seq, "hmac": state.hmac, "at": now()}
    with path.open("ab") as file:
        file.write(ledger.canonical_json(row).encode("ascii") + b"\n")


def set_anchor(text: str) -> Path:
    """Start copying the latest position to a file outside Reply's own folder."""
    try:
        path = Path(text).expanduser().absolute().resolve()
    except RuntimeError as exc:
        raise ReplyError("The path starts with ~ but that home folder is unknown.") from exc
    home = config.home_dir().resolve()
    if any(config.same_place(parent, home) for parent in (path, *path.parents)):
        raise ReplyError(f"The anchor must be outside {display(home)}, or it proves nothing.")
    if not path.parent.is_dir():
        raise ReplyError(f"The folder {display(path.parent)} does not exist.")
    with _locked():
        state = read_log()
        if state is None:
            raise ReplyError(f"There is no log yet. Run:\n  {config.INIT_EXAMPLE}")
        state.require_intact()
        if path.exists():
            positions, unreadable = read_anchor(path, state.log_id)
            if unreadable:
                raise ReplyError(
                    f"{display(path)} holds something other than Reply log positions. "
                    "Choose a new file."
                )
            problems = _anchor_problems(state, positions)
            if problems:
                raise ReplyError(f"This anchor does not match the log. {problems[0]}")
        _write_anchor(path, state, create=True)
        keys = _read_keys()
        assert keys is not None
        _save_keys(_Keys(keys.logs, str(path)))
    return path


# ---- writing ---------------------------------------------------------------


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@contextlib.contextmanager
def _locked() -> Iterator[None]:
    """Hold the log's lock, so two processes never write at the same time."""
    for folder in (config.private_dir(), _key_dir(), config.log_dir()):
        config.ensure_private_folder(folder)
    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(filelock.locked(config.log_dir() / ".lock", timeout=LOCK_TIMEOUT_S))
        except TimeoutError as exc:
            raise ReplyError(
                "Another Reply command is using the log. Nothing was logged. Try again."
            ) from exc
        yield


def _start_log(replaces: int | None) -> LogState:
    """Create a key and an empty log. The key file is written last, which makes it current."""
    try:
        keys = _read_keys() or _Keys([])
    except ValueError:
        keys = _Keys([])
        spare = 1
        while (_key_dir() / f"keys-damaged-{spare}.json").exists():
            spare += 1
        _patiently(lambda: os.replace(_keys_path(), _key_dir() / f"keys-damaged-{spare}.json"))
    used = [log["number"] for log in keys.logs] + _log_numbers() + [replaces or 0]
    state = LogState(max(used) + 1, secrets.token_hex(8), secrets.token_bytes(32), keys.anchor)
    _write_head(state, 0, state.hmac)
    entry = {
        "number": state.number,
        "id": state.log_id,
        "key": state.key.hex(),
        "signed": True,
    }
    _save_keys(_Keys([*keys.logs, entry], keys.anchor))
    return state


def prepare() -> None:
    """Create the key and an empty log on first use. Never replace a key that has gone missing."""
    with _locked():
        if read_log() is None:
            _start_log(None)


def append(kind: str, payload: dict[str, Any], *, replace_damaged: bool = False) -> str | None:
    """Write one entry and return a note for the user, if there is one.

    If this raises, nothing was logged and the caller must not go on. Only new consent and a
    wipe may set `replace_damaged`, which starts a new log when the current one fails its check.
    """
    _check_payload(kind, payload)
    if terminal.run_by_agent():
        # A second layer. A program that hides that it is an AI tool still gets past it.
        raise ReplyError("Only the user can add to the log, in their own terminal.")
    with _locked():
        state = read_log() or _start_log(None)
        if state.problems and replace_damaged:
            damaged = state.number
            state = _start_log(damaged)
            _write_record(state, "new_log", {"log": state.number, "replaces": damaged})
        state.require_intact()
        _write_record(state, kind, payload)
        if not state.signed:
            _require_signature(state.number)
    if state.anchor is not None:
        try:
            _write_anchor(Path(state.anchor), state)
        except OSError:
            return "The anchor could not be updated. The entry itself is logged."
    return None


def _require_signature(number: int) -> None:
    """From now on, refuse a position without a signature. The one just written has it."""
    keys = _read_keys()
    assert keys is not None
    for log in keys.logs:
        if log["number"] == number:
            log["signed"] = True
    _save_keys(keys)


def _write_record(state: LogState, kind: str, payload: dict[str, Any]) -> None:
    rec: dict[str, Any] = {
        "v": ledger.RECORD_VERSION,
        "seq": state.seq + 1,
        "ts": now(),
        "kind": kind,
        "payload": payload,
        "payload_hash": ledger.compute_payload_hash(payload),
        "prev_hash": state.chain_hash,
    }
    rec["event_hash"] = ledger.compute_event_hash(rec)
    rec["chain_hash"] = ledger.compute_chain_hash(state.chain_hash, rec["event_hash"])
    rec["hmac"] = _mac(state.key, rec["chain_hash"])

    folder = _segments_dir(state.number)
    config.ensure_private_folder(folder)
    if not state.segments:
        state.segments.append(ledger.segment_path(folder, 1))
    path = state.segments[-1]
    size = path.stat().st_size - state.unfinished if path.exists() else 0
    if size >= MAX_SEGMENT_BYTES and not state.unfinished:
        path = ledger.segment_path(folder, int(path.stem[4:]) + 1)
        state.segments.append(path)
        size = 0

    # Unbuffered, so nothing is written again when the file closes after a failure.
    with open(path, "ab", 0, opener=lambda name, flags: os.open(name, flags, 0o600)) as file:
        file.truncate(size)  # Removes an entry that was cut off by a crash.
        try:
            rest = ledger.canonical_json(rec).encode("ascii") + b"\n"
            while rest:
                rest = rest[file.write(rest) :]
            os.fsync(file.fileno())
            _write_head(state, rec["seq"], rec["hmac"])
        except BaseException:
            file.truncate(size)
            raise
    state.unfinished = 0
    state.records.append(rec)
