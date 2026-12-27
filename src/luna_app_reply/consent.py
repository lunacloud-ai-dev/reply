"""Consent: what the user approved, and whether that still covers the current setup."""

from __future__ import annotations

from typing import Any

from luna_app_reply import activity, config, profile
from luna_app_reply.config import ReplyError

# Changing the text needs a new version, which makes every user consent again. The new name of the
# product did not: the terms are the same, so a consent to "MyBot" stays valid.
WARNING_VERSION = 1
RESPONSIBILITY = (
    "You are fully responsible for how you use Reply, including complying with your company's "
    "policies and checking every draft before you send it. Reply does not check or guarantee "
    "compliance."
)
WARNING_TEXT = (
    "Reply will send your profile, your examples and the text you paste to {tool}, which uses "
    "{provider} and {model}. Masking is only a helper. It can miss names and does not guarantee "
    "privacy.\n"
    "\n"
    f"{RESPONSIBILITY}\n"
    "\n"
    "Do you confirm that your company policy allows this, and do you accept this responsibility?"
)

_GRANT = "Run this in your own terminal:\n  luna-app-reply consent grant"
_MUST_MATCH = {
    "tool": "the AI tool",
    "provider": "the provider",
    "model": "the model",
    "data_sources": "the data sources",
    "warning_version": "the warning text",
}


def current_terms() -> dict[str, Any]:
    """What consent would cover now, in the form of a log entry."""
    settings = config.load_config()
    ai_tool = {
        "tool": settings.tool,
        "provider": settings.provider,
        "model": settings.model,
    }
    return {
        **ai_tool,
        "data_sources": profile.data_sources(profile.load_profile(settings.profile_dir)),
        "warning_version": WARNING_VERSION,
        "warning_text": WARNING_TEXT.format(**{**ai_tool, "tool": config.tool_name(settings.tool)}),
    }


def active_grant(state: activity.LogState | None) -> dict[str, Any] | None:
    """Return the latest approval, or None if there is none. A wipe also ends it."""
    for record in reversed(state.records if state else []):
        if record["kind"] in ("grant", "revoke", "wipe"):
            payload: dict[str, Any] = record["payload"]
            return payload if record["kind"] == "grant" else None
    return None


def check(tool: str) -> list[str]:
    """Return notes for the user if consent is valid. Otherwise raise ReplyError with the reason."""
    terms = current_terms()
    if terms["tool"] != tool:
        raise ReplyError(
            f"Reply is set up for {terms['tool']}, not for {tool}. Use it there, or change the "
            "tool with `luna-app-reply init` and give new consent."
        )
    state = activity.read_log()
    if state is not None:
        state.require_intact()
    grant = active_grant(state)
    if state is None or grant is None:
        raise ReplyError(f"There is no consent yet, or it was withdrawn or wiped. {_GRANT}")
    changed = [label for name, label in _MUST_MATCH.items() if grant[name] != terms[name]]
    if changed:
        raise ReplyError(f"New consent is needed. Changed: {', '.join(changed)}. {_GRANT}")
    return state.notes
