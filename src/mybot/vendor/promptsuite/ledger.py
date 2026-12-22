"""Hash chain helpers copied from PromptSuite Flightlog. See README.md in this folder."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

GENESIS = "0" * 64
RECORD_VERSION = 1
_SEG_RE = re.compile(r"^seg-(\d{6})\.jsonl$")


def canonical_json(obj: Any) -> str:
    """Deterministic ASCII JSON serialization without insignificant whitespace."""
    return json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def compute_payload_hash(payload: dict[str, Any]) -> str:
    return sha256_text(canonical_json(payload))


def compute_event_hash(rec: dict[str, Any]) -> str:
    envelope = [rec["v"], rec["seq"], rec["ts"], rec["kind"], rec["payload_hash"]]
    return sha256_text(canonical_json(envelope))


def compute_chain_hash(prev_hash: str, event_hash: str) -> str:
    return hashlib.sha256(f"{prev_hash}\n{event_hash}".encode("ascii")).hexdigest()


def list_segments(seg_dir: Path) -> list[Path]:
    """Return all segment JSONL paths in ascending numeric order."""
    if not seg_dir.is_dir():
        return []
    found: list[tuple[int, Path]] = []
    for entry in seg_dir.iterdir():
        m = _SEG_RE.match(entry.name)
        if m and entry.is_file():
            found.append((int(m.group(1)), entry))
    found.sort(key=lambda item: item[0])
    return [p for _, p in found]


def segment_path(seg_dir: Path, num: int) -> Path:
    return seg_dir / f"seg-{num:06d}.jsonl"
