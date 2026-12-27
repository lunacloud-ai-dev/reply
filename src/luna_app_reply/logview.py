"""Reading the log: filters, totals, the report and the export.

Everything shown comes from entries that passed the check in activity.read_log. The SQLite
index only finds them. It can be deleted at any time and is rebuilt when it is out of date.
"""

from __future__ import annotations

import contextlib
import hashlib
import html
import io
import json
import os
import sqlite3
import tempfile
import zipfile
from collections import Counter
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from luna_app_reply import __version__, activity, config
from luna_app_reply.activity import LogState
from luna_app_reply.config import ReplyError, display
from luna_app_reply.vendor.promptsuite import ledger

GROUPS = ("source", "answer", "tool", "day")
LIMITS = (
    "The log is tamper-evident, not tamper-proof. Its key is on the user's computer, so the "
    "owner could forge entries. Stronger proof needs an anchor in a place the user cannot edit. "
    "A yes proves that the user approved the text, not that they pasted it."
)

_SCHEMA = """
CREATE TABLE entries (
  seq INTEGER PRIMARY KEY, ts TEXT NOT NULL, kind TEXT NOT NULL, source TEXT, answer TEXT
);
CREATE TABLE built_from (hmac TEXT NOT NULL);
"""


# ---- index -----------------------------------------------------------------


def _index_path() -> Path:
    return config.log_dir() / "index.db"


def _fill(db: sqlite3.Connection, state: LogState) -> None:
    with db:
        db.executescript(_SCHEMA)
        db.executemany(
            "INSERT INTO entries VALUES (?, ?, ?, ?, ?)",
            (
                (
                    r["seq"],
                    r["ts"],
                    r["kind"],
                    r["payload"].get("source"),
                    r["payload"].get("answer"),
                )
                for r in state.records
            ),
        )
        db.execute("INSERT INTO built_from VALUES (?)", (state.hmac,))


def reindex(state: LogState) -> None:
    """Build the index beside the old one, then replace it."""
    fd, name = tempfile.mkstemp(dir=config.log_dir(), prefix=".index-", suffix=".tmp")
    os.close(fd)
    try:
        with contextlib.closing(sqlite3.connect(name)) as db:
            _fill(db, state)
        os.replace(name, _index_path())
    finally:
        with contextlib.suppress(OSError):
            os.unlink(name)


def _open_index(state: LogState) -> sqlite3.Connection:
    """Open an index that matches the log, or build one in memory if none can be written."""
    for attempt in range(2):
        try:
            if attempt:
                reindex(state)
            db = sqlite3.connect(f"{_index_path().resolve().as_uri()}?mode=ro", uri=True)
            try:
                if db.execute("SELECT hmac FROM built_from").fetchall() == [(state.hmac,)]:
                    return db
            except sqlite3.Error:
                pass
            db.close()
        except (OSError, sqlite3.Error):
            continue
    db = sqlite3.connect(":memory:")
    _fill(db, state)
    return db


def select(
    state: LogState,
    *,
    days: int | None = None,
    source: str | None = None,
    answer: str | None = None,
) -> list[dict[str, Any]]:
    since = None
    if days is not None:
        since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with contextlib.closing(_open_index(state)) as db:
        rows = db.execute(
            "SELECT seq FROM entries WHERE (:since IS NULL OR ts >= :since) "
            "AND (:source IS NULL OR source = :source) "
            "AND (:answer IS NULL OR answer = :answer) ORDER BY seq",
            {"since": since, "source": source, "answer": answer},
        ).fetchall()
    return [state.records[seq - 1] for (seq,) in rows if 1 <= seq <= state.seq]


# ---- text ------------------------------------------------------------------


def details(record: dict[str, Any]) -> str:
    """One line that says what an entry records."""
    data = record["payload"]
    if record["kind"] == "new_log":
        return f"log {data['log']} started, because log {data['replaces']} failed its check"
    if record["kind"] == "wipe":
        return (
            f"deletion of all user data confirmed; examples: {data['examples']}, "
            f"open name mappings: {data['mappings']}"
        )
    ai_tool = f"{data['tool']} ({data['provider']}, {data['model']})"
    if record["kind"] in ("grant", "revoke"):
        what = "consent given" if record["kind"] == "grant" else "consent withdrawn"
        return f"{what} for {ai_tool}; data sources: {', '.join(data['data_sources'])}"
    masked = ", ".join(f"{label} {n}" for label, n in sorted(data["masked_items"].items()))
    if record["kind"] == "export":
        return (
            f"export of the profile, answer {data['answer']}, examples: {data['examples']}, "
            f"{data['characters']} characters, masked: {masked or 'nothing'}, for {ai_tool}"
        )
    return (
        f"{data['command']}, {data['source']}, answer {data['answer']}, "
        f"{data['characters']} characters, reduction {data['reduction']}, "
        f"masked: {masked or 'nothing'}, for {ai_tool}"
    )


def totals(records: Sequence[dict[str, Any]], group: str) -> Counter[str]:
    """Count the checks before sending. Approvals and other entries are not included."""
    return Counter(
        r["ts"][:10] if group == "day" else r["payload"][group]
        for r in records
        if r["kind"] == "data_check"
    )


def stats_lines(records: Sequence[dict[str, Any]], group: str) -> list[str]:
    answers = totals(records, "answer")
    checks = answers.total()
    lines = [f"Checks before sending: {checks}"]
    if checks:
        lines.append(f"You said no: {answers['no']} ({answers['no'] / checks:.0%})")
    counts = totals(records, group)
    # Days read best in order, everything else by size.
    ordered = sorted(counts.items()) if group == "day" else counts.most_common()
    lines += [f"  {name}: {number}" for name, number in ordered]
    kinds = Counter(r["kind"] for r in records)
    if kinds["export"]:
        lines.append(f"Exports of the profile, with any answer: {kinds['export']}")
    lines.append(f"Consent given: {kinds['grant']}, withdrawn: {kinds['revoke']}")
    return lines


def check_lines(state: LogState) -> list[str]:
    """The result of the check, in words."""
    if state.problems:
        lines = [f"Log {state.number} failed its check."]
    else:
        lines = [f"Log {state.number} passed its check. Entries: {state.seq}."]
        if state.anchor is not None and not state.notes:
            lines.append("It also matches the anchor.")
    lines += [f"Problem: {problem}" for problem in state.problems]
    lines += [f"Not checked: {note}" for note in state.notes]
    if state.anchor is None:
        lines.append(
            "There is no anchor, so replacing the log and its key together would not show."
        )
    return lines


# ---- report ----------------------------------------------------------------


def _report_parts(state: LogState) -> tuple[list[str], list[str], list[list[str]]]:
    records = select(state)
    summary = [f"Created: {activity.now()} (all times are UTC)", *check_lines(state)]
    rows = [[str(r["seq"]), r["ts"], r["kind"], details(r)] for r in records]
    return summary, stats_lines(records, "source"), rows


def _markdown_text(text: str) -> str:
    """Show user-given names, such as a model, as plain text."""
    escaped = html.escape(text, quote=False)
    return "".join("\\" + c if c in "\\`*_[]|~" else c for c in escaped)


def report_markdown(state: LogState) -> str:
    summary, stats, rows = _report_parts(state)
    lines = ["# Reply consent and activity log", "", LIMITS, "", "## Check", ""]
    lines += [f"- {_markdown_text(line)}" for line in summary]
    lines += ["", "## Totals", ""]
    lines += [f"- {_markdown_text(line.strip())}" for line in stats]
    lines += ["", "## Entries", "", "| No. | Time | Kind | Details |", "|---:|---|---|---|"]
    lines += ["| " + " | ".join(_markdown_text(cell) for cell in row) + " |" for row in rows]
    return "\n".join(lines) + "\n"


def report_html(state: LogState) -> str:
    summary, stats, rows = _report_parts(state)

    def items(lines: list[str]) -> str:
        return "".join(f"<li>{html.escape(line.strip())}</li>" for line in lines)

    table = "".join(
        "<tr>" + "".join(f"<td>{html.escape(cell)}</td>" for cell in row) + "</tr>\n"
        for row in rows
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Reply consent and activity log</title>
<style>
:root {{ color-scheme: light dark; }}
body {{ margin: 2rem auto; padding: 0 1rem; max-width: 70rem;
  font: 1rem/1.5 system-ui, sans-serif; }}
.scroll {{ overflow-x: auto; }}
table {{ border-collapse: collapse; }}
th, td {{ padding: .4rem .6rem; border-bottom: 1px solid #8886;
  text-align: left; vertical-align: top; }}
</style>
</head>
<body>
<h1>Reply consent and activity log</h1>
<p>{html.escape(LIMITS)}</p>
<h2>Check</h2>
<ul>{items(summary)}</ul>
<h2>Totals</h2>
<ul>{items(stats)}</ul>
<h2>Entries</h2>
<div class="scroll"><table>
<thead><tr><th>No.</th><th>Time</th><th>Kind</th><th>Details</th></tr></thead>
<tbody>
{table}</tbody>
</table></div>
</body>
</html>
"""


# ---- export ----------------------------------------------------------------


def write_new_file(text: str, content: bytes) -> Path:
    """Write a file the user asked for. Never replace one that exists."""
    try:
        path = Path(text).expanduser().absolute()
    except RuntimeError as exc:
        raise ReplyError("The path starts with ~ but that home folder is unknown.") from exc
    try:
        with path.open("xb") as file:
            file.write(content)
    except FileExistsError as exc:
        raise ReplyError(f"{display(path)} already exists. Choose another name.") from exc
    except FileNotFoundError as exc:
        raise ReplyError(f"The folder {display(path.parent)} does not exist.") from exc
    return path


def export_zip(state: LogState) -> bytes:
    """The entries with their hashes, the anchor's positions and a manifest. Never the key."""
    files = {
        "entries.jsonl": "".join(ledger.canonical_json(r) + "\n" for r in state.records),
        "report.md": report_markdown(state),
        "report.html": report_html(state),
    }
    if state.anchor is not None:
        with contextlib.suppress(OSError):
            positions, _ = activity.read_anchor(Path(state.anchor), state.log_id)
            files["anchor.jsonl"] = "".join(
                ledger.canonical_json({"log": state.log_id, "seq": seq, "hmac": mac}) + "\n"
                for seq, mac in positions
            )
    encoded = {name: text.encode("utf-8") for name, text in files.items()}
    manifest = {
        "export_version": 1,
        "mybot_version": __version__,
        "exported_at": activity.now(),
        "log": state.log_id,
        "log_number": state.number,
        "entries": state.seq,
        "last_chain_hash": state.chain_hash,
        "last_hmac": state.hmac,
        "check": {"passed": not state.problems, "problems": state.problems, "notes": state.notes},
        "limits": LIMITS,
        "how_to_check": [
            "Hashes are SHA-256 in lower-case hex. JSON is written with sorted keys, no spaces and "
            "only ASCII characters.",
            "payload_hash is the hash of payload as JSON.",
            "event_hash is the hash of [v, seq, ts, kind, payload_hash] as JSON.",
            "chain_hash is the hash of prev_hash, a line feed and event_hash. prev_hash is the "
            "chain_hash of the entry before, or 64 zeros for the first.",
            "hmac is HMAC-SHA-256 of chain_hash with the log's key, which is never exported. "
            "Compare the hmac of an entry with your own copy of the anchor instead.",
        ],
        "sha256": {name: hashlib.sha256(data).hexdigest() for name, data in encoded.items()},
    }
    encoded["manifest.json"] = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in encoded.items():
            archive.writestr(name, data)
    return buffer.getvalue()
