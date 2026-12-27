"""The optional paste guard: block a prompt that still holds what `mask` would replace.

It is off until the user installs it as a separate plugin or extension. The AI tool then runs
`paste_guard.py` before every prompt, and that script calls `run`.

Every problem blocks the prompt. The answer holds kinds and numbers, never the text that was found.
"""

from __future__ import annotations

import json
import sys
from typing import Any

from luna_app_reply import masking, private_store
from luna_app_reply.config import ReplyError, display

# The event in which each tool sends a prompt, before the model gets it.
EVENTS = {"claude-code": "UserPromptSubmit", "gemini-cli": "BeforeAgent"}
_KINDS = {
    **dict.fromkeys(masking.WORD_LABELS, "mask words"),
    "SECRET": "secrets",
    "EMAIL": "email addresses",
    "PHONE": "phone numbers",
    "CARD": "card numbers",
    "IBAN": "IBANs",
    "NATIONAL_ID": "national ID numbers",
}


def _prompt(data: bytes, event: str) -> str:
    try:
        payload = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError):
        payload = None
    prompt = payload.get("prompt") if isinstance(payload, dict) else None
    if not isinstance(prompt, str) or payload.get("hook_event_name") != event:
        raise ReplyError("The AI tool sent something that the guard does not know.")
    return prompt


def problem(data: bytes, event: str) -> str | None:
    """Return why the prompt is blocked, or None."""
    prompt = _prompt(data, event)
    path = private_store.words_path()
    if not path.is_file():
        raise ReplyError(f"{display(path)} is missing. Run init in your own terminal.")
    kinds: dict[str, int] = {}
    for label, number in masking.count_found(prompt, private_store.load_words()).items():
        if label in _KINDS:
            kinds[_KINDS[label]] = kinds.get(_KINDS[label], 0) + number
    if not kinds:
        return None
    found = ", ".join(f"{kind}: {number}" for kind, number in kinds.items())
    return (
        f"The Reply paste guard blocked this prompt. Found: {found}. Nothing was sent to the AI "
        "model. Run `luna-app-reply mask` in your own terminal and paste the masked text."
    )


def run(tool: str) -> int:
    """Check one prompt from standard input, and answer in the format of the tool."""
    try:
        reason = problem(sys.stdin.buffer.read(), EVENTS[tool])
    except BaseException as exc:  # Also Ctrl+C and a lack of memory. Nothing may pass.
        why = str(exc) if isinstance(exc, ReplyError) else f"{type(exc).__name__}."
        reason = f"The Reply paste guard could not check this prompt, so it is blocked. {why}"
    answer: dict[str, Any] = {}
    if reason:
        answer = {"decision": "block", "reason": reason}
        if tool == "claude-code":  # Else Claude Code repeats the prompt in its message.
            answer["hookSpecificOutput"] = {
                "hookEventName": EVENTS[tool],
                "suppressOriginalPrompt": True,
            }
    print(json.dumps(answer), flush=True)  # ASCII only, so no encoding can break it.
    return 0
