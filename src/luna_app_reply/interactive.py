"""`init --interactive`: the questions of the reply-setup skill, for a tool without that skill.

Each answer is saved before the next question, and a question with a saved answer is not asked
again. Ctrl+C, or Enter without an answer, stops.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from luna_app_reply import config, consent, export, masking, private_store, profile
from luna_app_reply.config import ReplyError, display
from luna_app_reply.terminal import Terminal

COMMAND = "luna-app-reply init --interactive"
_STOPPED = f"Setup stopped. To continue, run:\n  {COMMAND}"
# What to suggest for a tool. The others have a setup skill that knows its own model.
_SUGGESTED = {"m365": ("Microsoft", "Microsoft 365 Copilot")}


def _ask(
    user: Terminal,
    question: str,
    problem: Callable[[str], str | None] = lambda answer: None,
    default: str | None = None,
) -> str:
    """Repeat a question until the answer has no problem."""
    while True:
        answer = masking.clean(user.ask(f"\n{question}\n> ")).strip()
        if not answer:
            if default is None:
                raise ReplyError(_STOPPED)
            return default
        found = problem(answer)
        if found is None:
            return answer
        user.show(f"This {found}.")


def _yes(user: Terminal, question: str) -> bool:
    wrong = "must be yes or no"
    answer = _ask(
        user,
        f"{question} (yes / no)",
        lambda text: None if masking.fold(text) in ("yes", "no") else wrong,
    )
    return masking.fold(answer) == "yes"


def ask_settings(user: Terminal, changes: dict[str, Any]) -> None:
    """Fill in what the first run needs. These answers are saved together, in one config."""
    if "tool" not in changes:
        changes["tool"] = _ask(
            user,
            "Which AI tool does your company policy allow for work messages? If you do not know, "
            "press Enter to stop, and find out first.\n"
            f"Type one of: {', '.join(config.TOOLS)}. For Microsoft 365 Copilot, type m365. "
            "Reply supports claude-code. The others are experimental, never tried signed in.",
            lambda text: None if text in config.TOOLS else "is not one of these tools",
        )
    for name, question, suggested in zip(
        ("provider", "model"),
        ("Which company provides the AI tool?", "Which model does the AI tool use?"),
        _SUGGESTED.get(changes["tool"], (None, None)),
        strict=True,
    ):
        if name not in changes:
            hint = f" Press Enter for: {suggested}" if suggested else ""
            changes[name] = _ask(user, question + hint, config.text_problem, suggested)
    if "profile_path" not in changes:

        def unusable(text: str) -> str | None:
            try:
                config.resolve_profile_path(text)
            except ReplyError as exc:
                return f"cannot be used. {str(exc).rstrip('.')}"
            return None

        changes["profile_path"] = _ask(
            user,
            "In which folder should Reply keep your profile? Give a full path. Press Enter for: "
            f"{config.DEFAULT_PROFILE}",
            unusable,
            config.DEFAULT_PROFILE,
        )


def introduce(user: Terminal) -> None:
    user.show(f"{consent.RESPONSIBILITY}\n")
    user.show(
        "Your answers stay on this computer for now, but your AI tool receives your profile later. "
        'Do not type real names of people, customers or projects. Use a role, such as "my '
        'manager".\nPress Enter without an answer to stop. You can continue later.'
    )


def ask_profile(user: Terminal, folder: Path) -> None:
    """Ask for the missing parts of the profile. A saved answer is never changed."""
    data = profile.load_profile(folder)
    _, problems = profile.check_profile(data)
    if problems:
        raise ReplyError("profile.json needs correcting first:\n  - " + "\n  - ".join(problems))
    words = private_store.load_words()

    def save(**answers: Any) -> None:
        data.update(answers)
        config.write_json(profile.profile_file(folder), data)

    def private(text: str) -> str | None:
        """The AI tool gets the profile, so what `mask` would find may not go into it."""
        problem = config.text_problem(text)
        if problem:
            return problem
        if masking.count_found(text, words):
            return "has a word on your mask-word list, or data such as an address. Use a role"
        return None

    def field_problem(name: str, value: object) -> str | None:
        found = profile.check_profile({**data, name: value})[1]
        return f"cannot be used: {found[0]}" if found else None

    def languages(text: str) -> list[str]:
        return list(dict.fromkeys(re.split(r"[,;\s]+", text.lower().strip(" ,;"))))

    def red_lines(text: str) -> list[str]:
        items = [" ".join(item.split()) for item in text.split(",")]
        return [] if masking.fold(text) == "none" else list(dict.fromkeys(filter(None, items)))

    if not data.get("languages"):
        # Asked before consent, because a later change needs new consent.
        if "document" not in profile.data_sources(data) and _yes(
            user,
            "Besides email and chat messages, do you also want to give Reply documents as sources?",
        ):
            save(data_sources=[*data["data_sources"], "document"])
        answer = _ask(
            user,
            "Which languages do you write in? Give codes, such as: en, tr",
            lambda text: field_problem("languages", languages(text)),
        )
        save(languages=languages(answer))

    if not data.get("audiences") or not data.get("first_move"):
        while not data.get("audiences") or _yes(user, "Is there another audience?"):
            audiences = data.get("audiences") or []
            label = _ask(user, 'Who do you write to? Give one role, such as "My manager".', private)
            tone = _ask(
                user,
                f'What is your tone for "{label}"? For example: short, direct, formal',
                private,
            )
            new = {"id": _audience_id(label, audiences), "label": label, "tone": tone}
            save(audiences=[*audiences, new])
            user.show(f"Saved. The id of this audience is: {new['id']}")

    if not data.get("first_move"):
        first_move = _ask(
            user,
            "What do you do first with a hard question? For example: ask for the deadline",
            private,
        )
        answer = _ask(
            user,
            "On which topics should Reply never draft a position? Press Enter for the default: HR "
            "and performance, pricing and contracts, delivery date commitments, and conflicts.\n"
            "Or type your own list with commas, such as: hr, pricing, legal. For no topics, type: "
            "none",
            lambda text: private(text) or field_problem("red_lines", red_lines(text)),
            ",".join(profile.DEFAULT_RED_LINES),
        )
        # Together, so a saved first move shows that the red lines were confirmed.
        save(first_move=first_move, red_lines=red_lines(answer))


def _audience_id(label: str, audiences: list[dict[str, Any]]) -> str:
    """Make an id from the label. Fall back to a number if the label gives none."""
    base = re.sub(r"[^a-z0-9]+", "-", masking.fold(label)).strip("-")[:30].strip("-")
    names = [base, *(f"{base or 'audience'}-{n}" for n in range(1, len(audiences) + 3))]
    for name in names:
        if not profile.audience_problems([*audiences, {"id": name, "label": "x", "tone": "x"}]):
            return name
    raise AssertionError("one of the numbers is always free")


def next_steps(user: Terminal, settings: config.Config) -> None:
    folder = display(settings.profile_dir)
    steps = [
        f"Open {display(private_store.words_path())} in a text editor and add the names of "
        "people, customers and projects. Reply misses most names that are not on this list.",
    ]
    try:
        consent.check(settings.tool)
    except ReplyError:
        steps.append("Read the warning and give your consent: luna-app-reply consent grant")
    steps += [
        "Add about 5 of your real replies for each audience. Copy one, then run:\n"
        "     luna-app-reply add-example --audience ID",
        "Add 3 to 5 past decisions with your reasoning in the same way, with --decision.",
        f"If you want, write your own rules in {folder}, in a text file named rules.md. Without "
        "it, the AI tool uses your examples only.",
    ]
    if settings.tool in export.TOOLS:
        steps.append(f"Write the file for your agent: {export.COMMAND}")
    user.show("\nYour profile is complete. To change an answer, edit profile.json in " + folder)
    user.show("\nNext, in this terminal:")
    for number, step in enumerate(steps, 1):
        user.show(f"  {number}. {step}")
