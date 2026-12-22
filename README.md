# MyBot

MyBot drafts replies to email and chat messages (e.g., Teams) in your own style, using your examples and sources. You review and send every message.

**Status:** Early development. The local commands for consent, the activity log, masking, restoring, storing examples and deleting your data exist. MyBot cannot draft replies yet, so it is not ready to use.

> **Your responsibility**
>
> MyBot's data reduction is only a helper. It can miss names and does not guarantee privacy. You are fully responsible for how you use MyBot, including complying with your company's policies and checking every draft before you send it. MyBot does not check or guarantee compliance.

## What it will do (planned)

- Draft replies in your tone for each audience, such as your manager or a customer.
- Mask names on your computer before text goes to your AI tool, and restore them in the draft.
- Show you the exact text first, and copy it only after you type `yes`.
- Mark missing facts as `[CONFIRM: ...]` instead of inventing them.
- Summarize topics you set as red lines, without drafting a position.

MyBot will never send messages. Version 1 will have no Outlook or Teams connector; you will copy and paste.

## How to install

There is no release yet. To try the first parts, run this in a copy of this repository:

```sh
python -m pip install .
python -m mybot init --tool claude-code --provider "Anthropic" --model "MODEL"
python -m mybot profile check
python -m mybot consent grant
python -m mybot mask --source email
python -m mybot restore
python -m mybot add-example --audience boss
python -m mybot learn --audience boss
python -m mybot compact
python -m mybot log verify
```

- `init` creates `~/.mybot/`. Running it again changes only the settings you name and never overwrites a profile.
- `--tool` accepts `claude-code`, `gemini-cli`, `copilot-vscode` or `m365`. MyBot does not work inside any of them yet.
- If you move your profile folder, run `python -m mybot init --profile NEW_FOLDER`.
- `profile check` lists what is missing. A new profile is always incomplete, because the setup questions come in milestone 5.
- `consent grant` shows the full warning and asks you to type `yes`. It works only in your own terminal. On Windows, use PowerShell or Windows Terminal instead of Git Bash.
- A new AI tool, provider, model or data source needs new consent.
- `mask` takes the text you copied, or a file, shows the masked text and copies it only after you type `yes`. `restore` puts the real names back in the draft you copied. On Linux, the clipboard needs `wl-clipboard`, `xclip` or `xsel`.
- `add-example` takes one of your real replies, and `learn` your edited final version. Both take the text you copied, or a file, mask it, show it and store it only after you type `yes`. The audience, here `boss`, must be in `profile.json`. Until setup exists, add it there yourself: `"audiences": [{"id": "boss", "label": "My manager", "tone": "short, formal"}]`.
- `add-example --decision` stores a past decision with your reasoning instead of a reply.
- `compact` shows pairs of examples that are almost the same and asks before it removes the older one.
- `python -m mybot wipe` deletes your config, profile, examples, mask words and name mappings after you type `wipe`. See [Deleting your data](#deleting-your-data).
- `log verify` checks that no log entry was changed, removed or added. If the check fails, MyBot stops, keeps the damaged log and asks for new consent in a new one.
- `log anchor set --file PATH` copies the latest log position to a file elsewhere after every entry, such as in a company shared folder.

> **Warning:** Do not run `pip install mybot`. That name on PyPI belongs to a different, unrelated package. This package is named `lunacloud-mybot` and is not on PyPI.

The full plan requires:

- Python 3.10 or later, on Windows, macOS or Linux
- A separately installed Python package. It will use the standard library only, with Presidio as an optional extra.
- A wrapper for your AI tool. The first tools will be Claude Code, Gemini CLI and GitHub Copilot in VS Code. A Microsoft 365 Copilot version is the last milestone.

The install command for the first release will be added here when it exists.

### Your mask words

MyBot has no language model for names yet. It finds the names on your list, and a few others in greetings ("Merhaba Ayşe,"), next to titles ("Ayşe Hanım", "Dr. Kaya") and before company endings ("Ltd.", "A.Ş."). Fill in `~/.mybot/private/mask-words.json`, or type `edit` during the check to add a word:

```json
{
  "mask_words_version": 1,
  "PERSON": ["Ayşe Yılmaz", "Can"],
  "ORGANIZATION": [],
  "CUSTOMER": ["Blorvane"],
  "PROJECT": ["Kestrel"],
  "exact": ["Can"]
}
```

- Capitals, accents and Turkish endings do not matter: "Ayşe" also finds "AYSE" and "Ayşeye". Names of up to three letters need the right accents, so "Şen" does not hide "sen".
- For a full name, the first and last name are also found alone if they start with a capital. To find "ayşe" too, list "Ayşe" by itself.
- Words that are also in `exact` match only as you wrote them. Use it for names that are ordinary words, such as "Can".
- Emails, phone numbers, web addresses, card numbers, IBANs, Turkish ID numbers, IP addresses and common secrets are found by pattern, without a list.

## How to use (planned)

1. Set up once: profile, audiences, tone, red lines, and consent (`init`, `consent grant`, `add-example`).
2. Copy the message and run `python -m mybot mask` in your own terminal. Names become placeholders such as `PERSON_1`.
3. Read the exact text about to be sent and type `yes`. Anything else copies nothing.
4. Paste the masked text into your AI tool and get a draft. Missing facts are marked `[CONFIRM: ...]`; red-line topics get a summary, not a position.
5. Run `python -m mybot restore` to put the real names back.
6. Check the draft, edit it and send it yourself. Optionally run `python -m mybot learn` with your final version.

At step 3, `edit` lets you change the text or add mask words, then show the check again.

### Example

This illustrates the plan. It is not real output, and all names are invented. It assumes that Alex has added the names to the mask-word list and supplied a note saying the export is a CSV file.

**Original message**

```text
Hi Alex,
Priya from Blorvane is asking which file format the export uses,
and who should join the call on Thursday.
Sam
```

**Masked text, after `mask`**

```text
Hi PERSON_1,
PERSON_2 from CUSTOMER_1 is asking which file format the export uses,
and who should join the call on Thursday.
PERSON_3
```

**Draft from the AI tool**

```text
Gaps: who should join the call on Thursday
Audience: colleague

Hi PERSON_3,
The export is a CSV file. For Thursday: [CONFIRM: who should join the call].
I'll let PERSON_2 at CUSTOMER_1 know.
PERSON_1
```

**Restored draft, after `restore`**

```text
Hi Sam,
The export is a CSV file. For Thursday: [CONFIRM: who should join the call].
I'll let Priya at Blorvane know.
Alex
```

Alex then fills the gap, checks the reply and sends it.

### Commands

All commands exist except `export --tool m365`, which is planned.

Every command is written `python -m mybot <command>`. Run the **user only** commands yourself, in your own terminal, never through the AI tool.

| Command | Purpose | Who runs it |
|---|---|---|
| `init` | Create the config and folders, or change a setting | User or agent |
| `consent grant` | Show the warning, require typed confirmation, log it | **User only** |
| `consent check --tool T` | Check that consent is valid, or print the reason it is not | User or agent |
| `consent revoke` | Log a withdrawal | **User only** |
| `mask` | Mask clipboard, file or stdin; copy the result after your `yes` | **User only** |
| `restore` | Restore names in a draft; list the spots to check | **User only** |
| `add-example --audience A [--decision]` | Mask and store a real reply, or a past decision with your reasoning | **User only** |
| `learn --audience A` | Mask and store your edited final version | **User only** |
| `profile check` | Compare the schema version and list missing fields | User or agent |
| `compact` | Propose near-duplicates to remove, then ask | **User only** |
| `log show`, `stats`, `verify`, `report` | List, count, verify and summarize log entries | User or agent |
| `log anchor`, `export`, `reindex` | Copy the latest log position elsewhere, export the log, rebuild its index | **User only** |
| `export --tool m365` | Write the masked profile for upload to Microsoft 365 Copilot | **User only** |
| `wipe` | Delete user data after typed confirmation; keep the log, its key and any anchor setting | **User only** |

## Privacy and limits

- **What your AI tool receives:** MyBot itself will make no network calls at run time (assumption A5), but your AI tool will receive the masked text, your profile and your examples.
- **Names can be missed:** without a language model, MyBot misses most names that are not on your list. The check before sending lists capitalized words that could be names, but not the first word of a sentence. Read the text yourself.
- **Turkish suffixes:** `restore` lists names that carry a suffix, such as `CUSTOMER_1'e`. You fix them by hand.
- **Spelling:** a restored name is written as on your list, even if the message had it in capitals or without accents.
- **The name mapping** stays in `~/.mybot/private/`. It is deleted after a successful restore, or when `mask` or `restore` runs after 7 days. Placeholder numbers are never used again, so a draft cannot get the names of another message.
- **Examples** are stored masked, with placeholders without numbers such as `[PERSON]`, in your profile folder. No name mapping is kept for them. Your AI tool will receive them with later drafts, so a name you miss once is sent again each time. If you find one, delete that file.
- **Log:** it stays in `~/.mybot/log/`, even if you move your profile. It holds your approvals and metadata about each check, such as the time, source type and your answer, but never message text or names. The log is tamper-evident, not tamper-proof. The key is on the user's computer, so its owner could forge entries. Stronger proof needs an anchor in a place the user cannot edit. Without one, putting back an older copy of the whole `~/.mybot/` folder is not detected.
- **No-Python mode:** if your company blocks Python, MyBot will continue only after you explicitly confirm. Nothing will be masked, real names will reach the AI tool, and there will be no verifiable consent log and no activity log.
- **Your own data reduction:** `mask --self-redacted` skips detection if you have already reduced the data yourself. The consent check and the check before sending still run.

### Deleting your data

`python -m mybot wipe` deletes your data on this computer and keeps the consent and activity log, its key and any anchor setting. The log holds no message text or names.

- It deletes only files that MyBot made. Your own files in the profile folder stay.
- It does not follow links. It lists links, and other files it leaves in MyBot's folders, so you can delete them yourself.
- It needs a new consent afterwards, if you set MyBot up again.
- If the log is damaged, MyBot keeps it and records the wipe in a new one. If the log cannot be written at all, nothing is deleted.
- If the config is broken, MyBot does not know where a moved profile is. It tells you, and you delete that folder yourself.
- Placeholder numbers start again after a wipe. Delete old drafts that still have placeholders, because they could get wrong names later.
- It cannot delete copies elsewhere, such as backups, or text your AI tool has received.

## Unconfirmed assumptions

The plan builds on these, but they are not yet confirmed and may change.

| ID | Assumption |
|---|---|
| A1 | The name mapping lives outside the profile folder |
| A2 | Version 1 targets Claude Code, Gemini CLI and GitHub Copilot in VS Code |
| A3 | Default red lines are HR and performance, pricing and contracts, delivery date commitments, and conflicts |
| A4 | First languages are English and Turkish |
| A5 | MyBot makes no network calls of its own while running: no server, no telemetry, no update check. Downloading a language model during installation is the only exception |
| A6 | Python 3.10 or later, on Windows, macOS and Linux |
| A7 | The paste guard, a hook that blocks prompts containing your mask words or detected sensitive data, is included and off by default |
| A8 | The log is never pruned automatically |

## Roadmap (planned)

Milestones 1 to 4 are built; milestone 4 is waiting for review. Milestone 5 is next.

1. Config, folders and profile schema (built)
2. Consent and activity log (built)
3. Mask, check before sending, and restore (built)
4. Examples, learn, compact and wipe (built, waiting for review)
5. Setup and draft skills in Claude Code
6. Gemini CLI and GitHub Copilot wrappers
7. No-Python mode
8. Paste guard
9. Microsoft 365 Copilot version

## Documents

- [Project page](https://lunacloud-ai-dev.github.io/mybot/), published from [docs/](docs/)
- [CLAUDE.md](CLAUDE.md): rules for working on this repository with Claude Code

## License

MIT. See [LICENSE](LICENSE).
