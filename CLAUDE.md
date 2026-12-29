# CLAUDE.md

Guidance for Claude Code when working in this repository.

Reply is a tool that drafts replies to email and chat messages (e.g., Teams) in each user's own style. The user reviews and sends every message. It is mostly prompts (skills), with a small Python layer for masking, consent and logging.

**The full specification (`build-spec.md`) and the architecture decision record are not in this repository.** The owner keeps them privately. Ask for the specification before the first change in a session. If it conflicts with this file, stop and ask. "Spec section" and "ADR decision" below refer to these documents.

## Current state

- All nine milestones are built. Milestones 1 (config, folders, profile format), 2 (consent and activity log), 3 (masking, check before sending, restore), 4 (examples, learn, compact, wipe), 5 (setup and draft skills in Claude Code), 6 (Gemini CLI and Copilot wrappers), 7 (no-Python mode), 8 (paste guard) and 9 (Microsoft 365 Copilot) are approved and merged. No further milestone is planned.
- Only Claude Code is supported. Gemini CLI, GitHub Copilot in VS Code and Microsoft 365 Copilot are experimental. The product owner decided this on 2026-12-22 (ADR decision 89).
- Milestone 5 was tried in a signed-in Claude Code on 2026-12-22 (Linux, invented data): all 16 fixtures passed after one fix to the draft skill, and setup, mask, draft, restore and learn worked from start to finish. The README section "What was tried" has the results; keep it current. No person has used Reply with real messages. The trial was before the new name and command, and was not repeated.
- Open in milestone 6: neither wrapper was tried in a signed-in tool, and Google limits Gemini CLI to company licenses and paid API keys (spec section 15).
- Open in milestone 7: the mode is only skill text, so nothing technical enforces it. Its six conversations are part of the 16 fixtures, tried in Claude Code only.
- Open in milestone 8: the guard works in Claude Code and Gemini CLI only, because GitHub Copilot cannot block a prompt (spec section 8). It was tried on Linux, not on Windows or macOS.
- Open in milestone 9: no agent was made in a real Microsoft 365 account. The limits come from Microsoft's documentation (spec section 10).
- A security review on 2026-12-22 led to one pull request with fixes for all its findings. Its tests are in `tests/test_security.py`. Reply is not proof against prompt injection, and no text may say so.
- The first release, 0.1.0, is a pre-release that the owner asked for on 2026-12-29. Before a full release: the open questions in spec section 15, and a trial by a real user. An experimental tool needs a signed-in trial before it is called supported.
- The product owner changed the name from MyBot to Reply, and the command to `luna-app-reply`, on 2026-12-27 (ADR decisions 90 to 94).
- Work on one milestone at a time. Stop for review after each.
- Update this section when a milestone is approved.

## Documents

- `docs/` holds the project page (`docs/index.html`). It is written to be published with GitHub Pages, so treat everything in it as public.
- This repository is public. Never commit the specification or the architecture decision record, or quote them in code, commits, issues or pull requests.
- Update the README, the project page and the owner's copy of the spec together, so they never disagree.

## Rules that must never be broken

1. All content is masked locally before it goes to any LLM. The only exceptions are the two in the spec: `--self-redacted` and confirmed no-Python mode.
2. If masking or logging fails, stop. Never fall back to raw text.
3. Nothing reaches the clipboard for the AI tool until the user has seen the exact text and typed "yes". Never add a way to skip this.
4. Never log message text, names, mask words, usernames, hostnames or a hash of any text.
5. Never describe masking as complete or guaranteed. It is a helper.
6. No network calls at run time. The only exception is `names install`, which the user runs once. No telemetry, server or update check.
7. Updates never change or delete user data.
8. Reply never sends a message.

## When working in this repository

- Never run `mask`, `restore`, `add-example`, `learn` or `export` on real user data, and never read `~/.mybot/`. In tests, use a temporary home folder and invented data.
- Never put real names, emails or company data in code, tests, commits or issues.
- Ask the owner before pushing, making the repository public, publishing a release or adding a dependency.
- A new way to read text must go through `_read_parts` and `review.Review`. `InputPathTest` in `tests/test_milestone4.py` runs every command and fails if one does not.
- Do not weaken a test or a rule above to make something pass. Report it instead.

## Conventions

- Python 3.11 or later, standard library only. The name model (`names` extra: onnxruntime, tokenizers) is optional, so import those packages only in `name_model.py`.
- Must work on Windows, macOS and Linux.
- The command is `luna-app-reply <command>`. `python -EP -m luna_app_reply command install` makes it (`launcher.py`), and it runs `python -EP -m luna_app_reply`, which must keep working by itself. Never start Python without `-EP`: a file in the open folder could otherwise replace a module. For this reason, no entry point in `pyproject.toml` and no `.cmd` file. No `shell=True`, `eval` or `exec`.
- A rule for an AI tool that matches a command must match both forms.
- Commands that an AI tool may run must not show whether a word is on the mask list, not even as a count.
- Exact versions with hashes are in `requirements/`. CI installs only from there. See its README to update them.
- Always set `encoding="utf-8"` for files and subprocesses. Test with `ı ş ğ İ ç ö ü`.
- `src/luna_app_reply/vendor/promptsuite/` holds modules copied from PromptSuite. Record the source commit and every change in its README. Required changes are in spec section 5.
- Skills, and the instructions for Microsoft 365 Copilot, have one source copy in `skills/`. Run `python scripts/build_wrappers.py` after a change; never edit `wrappers/` or `.claude-plugin/` by hand.
- A new command that only the user may run has "User only" in its help text, and goes into `USER_ONLY` in that script and into both skills.
- Check the vendor's current documentation before writing or changing a wrapper.
- Write the product name as "Reply" in text and messages. It is also an ordinary word, so write "the tool Reply" where a reader or a model could take it for a verb or for an answer. The package is `luna-app-reply`, the module `luna_app_reply`, and the plugins and skills are `reply`, `reply-setup`, `reply-draft` and `reply-paste-guard`. The repository is `lunacloud-ai-dev/reply` and the page is `https://lunacloud-ai-dev.github.io/reply/`. Only the data folder `~/.mybot` and the names of its files keep `mybot`, so existing data keeps working.
- Use Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`).

## Commands

```sh
python -m pip install -e ".[dev]"          # once, in a virtual environment
python -m unittest discover -s tests       # tests
ruff check . && ruff format --check .      # lint
mypy                                       # types
python scripts/build_wrappers.py           # wrappers, after changing skills/ or the version
python scripts/eval_drafts.py              # drafts with a real model; costs money, ask first
bash scripts/check.sh                      # lint, types and tests, as CI and the Stop hook run them
```

GitHub Actions runs the same checks on every pull request and on `main`; the tests run on Windows, macOS and Linux. `validate` is the job that sums them up. The repository follows `lunacloud-repo-template`: change its managed files (guard scripts, `release.yml`, the ruleset) there, and list each difference with its reason in `.github/repo-standard.json`. CI also runs the guards in `.github/scripts/`. Pull request titles use Conventional Commits, and user-visible changes go under "Unreleased" in `CHANGELOG.md`. Every merge to `main` publishes a release, built by `scripts/build-release.sh`; put `[skip release]` in the merge commit message to skip it.

## Definition of done

- The "Done when" column for the milestone is covered by tests, including the failure cases.
- Tests, lint and type checks pass, and the actual results are reported.
- The README, this file and the spec still match the code.
- Anything not tested, such as a specific operating system or AI tool, is stated plainly.
