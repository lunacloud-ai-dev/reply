# Reply

Reply is a tool that drafts replies to email and chat messages (e.g., Teams) in your own style, using your examples and sources. You review and send every message.

Its first name was MyBot. Your data folder `~/.mybot` and the file you export from it still have `mybot` in their names. In this text, "Reply" with a capital letter is the tool.

**Status:** Early development. Reply supports Claude Code. The parts for Gemini CLI, GitHub Copilot in VS Code and Microsoft 365 Copilot are **experimental**: they were never tried in a signed-in tool. In Claude Code, setup and drafting were tried on Linux with invented messages only ([results](#what-was-tried)). Nobody has used Reply for real messages yet, so it is not ready for real work.

> **Your responsibility**
>
> Reply's data reduction is only a helper. It can miss names and does not guarantee privacy. You are fully responsible for how you use Reply, including complying with your company's policies and checking every draft before you send it. Reply does not check or guarantee compliance.

## What it does

- Draft replies in your tone for each audience, such as your manager or a customer.
- Mask names on your computer before text goes to your AI tool, and restore them in the draft.
- Show you the exact text first, and copy it only after you type `yes`.
- Mark missing facts as `[CONFIRM: ...]` instead of inventing them.
- Summarize topics you set as red lines, without drafting a position.

Reply never sends messages. Version 1 has no Outlook or Teams connector; you copy and paste.

## How to install

You need Python 3.11 or later. Download `reply-<version>.zip` from the [releases page](https://github.com/lunacloud-ai-dev/reply/releases) and unzip it where it can stay. The release notes give its SHA-256. Releases marked **pre-release** were not tried as a whole in a signed-in AI tool.

To try the newest code instead, clone the repository:

```sh
git clone https://github.com/lunacloud-ai-dev/reply.git
```

Run these in your own terminal, in the folder that you unzipped or cloned.

1. Install the Python package. If you tried this tool when it was MyBot, first run `python -m pip uninstall lunacloud-mybot`, and uninstall its plugin, extension or skills in your AI tool. Your data stays.

   ```sh
   python -m pip install .
   python -EP -m luna_app_reply command install
   luna-app-reply --version
   ```

   The second line makes the command `luna-app-reply` for this Python. If your terminal does not find it, the line says which folder to add to your `PATH`. Repeat it if you move to another Python or another virtual environment. Before you uninstall Reply, run `luna-app-reply command remove`, or on Windows `python -EP -m luna_app_reply command remove`.

   **Without that command,** for example because your company allows no new programs, write `python -EP -m luna_app_reply` in place of `luna-app-reply` everywhere. Always write `-EP`, which `luna-app-reply` does for you. Without it, Python first looks for modules in the open folder, so a file in a project you did not write could run in place of Reply. Reply does not start without it.

   For the exact versions that were tested, each checked by its hash, see [requirements/](requirements/README.md).

   If your system has no `python` command, use `python3`, or `py` on Windows. If you install into a virtual environment, activate it in every terminal you use for Reply, also the one where you start your AI tool.

2. Install the part for your AI tool. Only Claude Code is supported; the others are experimental.

   **Claude Code:**

   ```sh
   claude plugin marketplace add ./
   claude plugin install reply@lunacloud-reply
   ```

   Claude Code reads the plugin from this folder, so keep it.

   **Gemini CLI (experimental):**

   ```sh
   cd wrappers/gemini
   gemini extensions install .
   ```

   Gemini CLI asks whether you trust this folder, and then shows what the extension adds: two skills and one policy file. Read it, then answer. Gemini CLI keeps its own copy, so after an update of Reply run `gemini extensions update reply`. Since June 2026, Google offers Gemini CLI for Gemini Code Assist Standard or Enterprise licenses and paid API keys, [not for free or Google AI plans](https://github.com/google-gemini/gemini-cli#readme). Reply does not support its successor for those plans, Antigravity CLI.

   **GitHub Copilot in VS Code (experimental):** copy the two skill folders to your personal skills folder. On macOS and Linux:

   ```sh
   mkdir -p ~/.copilot/skills
   cp -R wrappers/copilot/skills/reply-* ~/.copilot/skills/
   ```

   In PowerShell on Windows:

   ```powershell
   New-Item -ItemType Directory -Force "$HOME\.copilot\skills"
   Copy-Item -Recurse -Force wrappers\copilot\skills\reply-* "$HOME\.copilot\skills"
   ```

   Repeat this after an update of Reply. To uninstall, delete these two folders.

3. Start your AI tool in a project folder, not in your home folder, because your home folder also holds Reply's private folder. In Claude Code, type `/reply:reply-setup`. In Gemini CLI, and in a new chat with the **Copilot** harness in VS Code, type `/reply-setup`. It asks one question at a time, and you can stop and continue later. Do not type real names in it: your answers go to the AI tool. It asks you to run `consent grant` and `add-example` in a separate terminal.

4. Follow [How to use](#how-to-use).

> **Warning:** Install only from a release of this repository, or from your copy of it. This package is named `luna-app-reply` and is not on PyPI. The names `reply` and `mybot` there belong to different, unrelated packages.

### Microsoft 365 Copilot

**Experimental.** Copilot cannot run commands or read your local files. You set up Reply in the terminal, upload one file with your masked profile, and make an agent with Reply's instructions. This describes Microsoft's documentation of December 2026. It was not tested in a real Microsoft 365 account, and no draft of the agent was tested.

**What you need**

- Python and the Reply package (step 1 above).
- A Microsoft 365 Copilot license, or pay-as-you-go billing in your company. [Without either, an agent cannot use uploaded files](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/prerequisites#agent-capabilities-and-licensing-models). Microsoft does not support uploaded files in its Government Community Cloud (GCC).
- No admin rights. A new agent is private to you. An admin can [block access to agents](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/agent-builder-share-manage-agents#governance-and-admin-controls) for everyone or for some people. If you see no **New agent**, ask your admin.

**Set it up**

1. In your own terminal, run `luna-app-reply init --interactive`. It asks one question at a time and saves your profile. If you stop, run it again to continue. It never changes an answer that you saved.
2. Follow the steps it prints: fill in your [mask words](#your-mask-words), run `consent grant`, and add examples with `add-example`. If you want, write your own rules in a file named `rules.md` in your profile folder. Without rules, the agent uses your examples only. You can also ask the agent later to suggest rules from them.
3. Run `luna-app-reply export --tool m365`. It masks everything again, shows the exact text and writes `~/.mybot/export/mybot-profile.txt` after you type `yes`.
4. In Microsoft 365 Copilot, select **New agent**, then **Skip to configure**. Give it a name, such as Reply drafts.
5. Copy all of [wrappers/m365/instructions.md](wrappers/m365/instructions.md) into **Instructions**.
6. Under **Knowledge**, upload `mybot-profile.txt`, and nothing else. In the file window on macOS, press Command+Shift+G and type `~/.mybot/export`, because the folder is hidden. Do not add emails, chats or websites. Turn off **Search all websites** and **Reference people in organization**.
7. Select **Create**. **Do not share the agent:** everyone who can use it can get answers from your profile and examples.

To draft, run `mask`, paste the masked text into the agent, and run `restore` on the draft, as in [How to use](#how-to-use).

**When your profile changes,** export again, remove the old file from the agent with the **X** beside it, upload the new one and select **Update**. `mask`, `add-example`, `learn`, `compact` and `profile check` remind you if a file in your profile is newer than your last export. Reply compares only the times of the files, so it cannot know whether you uploaded the export.

**What to know**

- `mask` checks your consent. The agent cannot, and it cannot stop you from pasting an original message.
- The [paste guard](#paste-guard-optional) does not work here.
- `wipe` deletes the export on your computer. Delete the agent in Copilot yourself.
- If your company blocks Python, see [below](#if-your-company-blocks-python).

### Permissions in Claude Code

- **Allowed without asking:** the skills may run `consent check` and `profile check`, and read `~/.mybot/profile/`. Claude Code asks you about everything else, such as saving an answer in your profile, depending on your permission mode. This lasts until your next message, so setup can ask again later.
- **A moved profile:** by default, Claude Code asks before it reads a folder outside your project. For a profile in another folder, type `/add-dir FOLDER` in the session, or add the folder to `permissions.additionalDirectories` in `~/.claude/settings.json`.
- **Never run by the AI tool:** the skills tell Claude not to run the **user only** commands below and not to read `~/.mybot/private/`. As a second layer, they carry rules that make Claude Code refuse the usual forms of these, but only while a skill is active. For all sessions, copy the `deny` rules from [settings-example.json](wrappers/claude/settings-example.json) into `~/.claude/settings.json`.
- **During a draft,** Claude Code also refuses to open websites, edit files, use connectors or start other agents, until your next message. A message that misleads the model then has fewer ways to do harm.
- **Stronger, on macOS, Linux and WSL2:** copy [settings-sandbox-example.json](wrappers/claude/settings-sandbox-example.json) instead. It has the same `deny` rules and turns on the [sandbox of Claude Code](https://code.claude.com/docs/en/sandbox-setup) for every project. Commands then cannot open your mask words and name mappings, and cannot write to Reply's folder, so a script cannot give consent for you. It also limits what other commands may do. It was made from the documentation and not tested. There is no sandbox on Windows itself.
- **What the rules do not do:** they match the text of a command, so another way of writing it, or a script that opens the files itself, can get past them. They are not a security boundary. The **user only** commands that show names or need your answer, such as `mask` and `consent grant`, also refuse to run when a tool captures their output, or when Claude Code, Gemini CLI or Copilot has marked the terminal as its own. A program that hides both gets past this.

### Permissions in Gemini CLI

**Experimental.** This describes version 0.74.1 (December 2026), from its documentation and code. No signed-in session was tested.

| Gemini CLI asks | What to choose |
|---|---|
| To trust the folder you start it in | Trust it only if you know what is in it |
| To activate `reply-setup` or `reply-draft` | Allow it, if you asked for it |
| To run `luna-app-reply profile check`, `consent check` or `init` | Read the command, then choose **Allow once** each time. **Allow for this session** covers every command that starts with `luna-app-reply`, also `luna-app-reply mask`, and goes before the extension's rules |
| To write `profile.json` or `rules.md` | Read the change, then choose **Allow once** |

- **Reading your profile:** Gemini CLI does not ask. It refuses files outside the folder you started it in. Type `/directory add ~/.mybot/profile` in each session, and confirm that you trust that folder. You can also start with `gemini --include-directories ~/.mybot/profile`, or add the folder to `context.includeDirectories` in `~/.gemini/settings.json`. Add only the profile folder, never `~/.mybot`.
- **Never run by the AI tool:** the extension has [rules](wrappers/gemini/policies/reply.toml) that make Gemini CLI refuse the usual forms of the **user only** commands and of access to `~/.mybot/private/`, in every session and mode. An extension cannot approve anything, so the prompts above stay.
- **To put these rules above your saved approvals,** copy `wrappers/gemini/policies/reply.toml` to `~/.gemini/policies/`.
- **What the rules do not do:** they match text, so another way of writing a command, or a script that opens the files itself, can get past them. They do not stop you from typing a command with `!`. They are not a security boundary.

### Permissions in GitHub Copilot in VS Code

**Experimental.** This describes the **Copilot** harness in the VS Code documentation of December 15, 2026. It was not tested in VS Code, and it changes often. Keep the permission level on **Manual permissions**, the default.

| VS Code asks | What to choose |
|---|---|
| To run `luna-app-reply profile check`, `consent check` or `init` | Read the command, then choose **Allow Once**. Do not save an approval for a prefix such as `luna-app-reply` or `python`, because it also covers `luna-app-reply mask` |
| To read files in your profile folder, which is outside your project | Allow the file, or the folder `~/.mybot/profile` for this session. If VS Code offers a larger folder, such as your home folder, allow only the file |
| To edit `profile.json` or `rules.md` | Read the change, then choose **Allow Once** |

- **Reading your profile:** expect a question, because Copilot has access to the open project only. VS Code also has the setting `github.copilot.chat.additionalReadAccessPaths` for extra folders. The documentation does not say whether it works in the Copilot harness. If you use it, add only the profile folder.
- **Never run by the AI tool:** VS Code has no rules that you can set to block a command, only rules that make it ask. To get a question before each **user only** command and each command that names `~/.mybot/private/`, copy the content of [settings-example.json](wrappers/copilot/settings-example.json) into your *User* settings. If the question appears, choose **Skip**. Only an organization can set rules that block, with `permissions.deny` in its managed settings.
- **What the rules do not do:** they match the text of a command. Copilot can run a command that it sees as read-only without checking them, and they do not cover its tools that read files. **Allow all** skips the questions. They are not a security boundary.

### Paste guard (optional)

The paste guard checks each prompt before your AI tool sends it to the model. It blocks a prompt that has one of your mask words, a secret, an email address, or a phone, card, IBAN or Turkish ID number. This catches one common mistake: pasting the original message instead of the masked one. It is **off by default**. Installing Reply does not turn it on, and it covers every prompt in that tool, not only those for Reply.

It is a helper with the same limits as masking: a name that is not on your list gets through.

| Tool | Paste guard |
|---|---|
| Claude Code 2.1.295 or later | Yes |
| Gemini CLI | Yes. Checked with version 0.74.1 on Linux |
| GitHub Copilot in VS Code | **No.** Copilot [ignores the answer of a prompt hook](https://docs.github.com/en/copilot/reference/hooks-reference), so it cannot block |
| Microsoft 365 Copilot | **No.** It runs nothing on your computer |

**Turn it on** after setup, in the folder of your copy of Reply.

- **Claude Code:** give the Python command that you use for Reply: `python`, `python3`, `py`, or a full path if you use a virtual environment. Then start Claude Code again.

  ```sh
  claude plugin install reply-paste-guard@lunacloud-reply --config python=python3
  ```

- **Gemini CLI on macOS and Linux:** it tries `python`, then `python3`.

  ```sh
  gemini extensions install wrappers/gemini/paste-guard-macos-linux
  ```

- **Gemini CLI on Windows:** it tries `python`, then `py`.

  ```powershell
  gemini extensions install wrappers\gemini\paste-guard-windows
  ```

**Test it.** Type `Test 0532 123 45 67` as a prompt. The number is invented. If the guard is on, you see `The Reply paste guard blocked this prompt`. If you get an answer from the model, the guard does not work. Test it again after each update of your AI tool or of Python.

**Turn it off:**

```sh
claude plugin uninstall reply-paste-guard@lunacloud-reply
gemini extensions uninstall reply-paste-guard
```

What to know:

- **When it is on and cannot check, it blocks every prompt.** This happens if Python or Reply is missing, or if `mask-words.json` is missing or broken. The message says why. Turn it off before you `wipe` your data, uninstall Reply or use Reply without Python.
- **When your AI tool may skip it:** a Claude Code version before 2.1.295 lets a prompt through if Python is missing or the guard takes too long. Gemini CLI does so if the guard takes more than 60 seconds; the guard stops itself after 10. Gemini CLI also does not load an extension whose files were changed, and only shows a warning at the start. Settings that turn off all hooks also turn this one off. An opened project can hold such settings.
- **Files are mostly not checked.** Claude Code does not pass files that you mention with `@`. Gemini CLI passes their text. Neither passes the content of images and attached documents, or of files that the AI tool opens by itself.
- **The blocked text stays on your computer.** It is not sent to the model, but your AI tool can keep it in its own history or session files. Claude Code does.
- **`mask --self-redacted`:** the guard cannot know that you approved a text. If it has a mask word or a phone number, it is blocked. Replace that part, or turn the guard off.
- The message shows only what kind was found and how many. Nothing is logged.
- In Claude Code, the guard also checks messages that the tool sends to itself, such as the result of a background agent.

### If your company blocks Python

Use this only if you cannot install Python because of a company rule. It is never a way around a Reply error: if a command reports a problem, correct the problem.

1. Install the part for your AI tool (step 2 above), without the paste guard, and start setup. Say that your company blocks Python.
2. Reply shows a warning: nothing is masked, and your messages, examples and profile go to the AI tool with all real names. It continues only after a clear yes. A no, or an unclear answer, stops it.
3. Save the consent note that it gives you. The note is not verifiable.
4. Setup asks its questions and saves your profile in the folder you choose, by default `~/.mybot/profile`. Your AI tool may ask before it writes there.
5. To draft, start the draft skill, say again that your company blocks Python, and answer the two questions. Paste the message only after that. Reply shows the warning in every new conversation, and asks before every text.

- Replace sensitive names by hand before you paste, for example with `[PERSON]`.
- Every draft starts with `Data reduction: OFF`. There is nothing to restore.
- Examples get names such as `unmasked-1.md`, so you can tell them from masked ones. They can hold real names, and they are sent with every draft for that audience. To delete your data, delete the profile folder.
- **If Python becomes available later,** install the package and run setup again. Your profile stays. `profile check` reports the unmasked examples, and Reply does not draft until you have masked each one with `add-example` and deleted the old file.
- Only the AI model follows these rules. No program enforces them. They were tried in Claude Code only, with six invented conversations.
- The rules are in a second file beside each skill, `no-python.md`. Your AI tool may ask before it reads that file.

**In Microsoft 365 Copilot,** make an agent as in [steps 4 to 7](#microsoft-365-copilot), but copy [instructions-no-python.md](wrappers/m365/instructions-no-python.md) into **Instructions** and upload nothing yet. The agent shows the warning, asks the setup questions, and gives you your profile as text. Save it as `mybot-profile-unmasked.txt` and upload it to the agent. If Python becomes available later, delete this agent and start with the normal steps.

### Changing your AI tool

The same profile, examples and rules work in all tools. Install the part for the new tool and type its setup command there. For Microsoft 365 Copilot, follow [its steps](#microsoft-365-copilot) instead, with `init --interactive --tool m365 --provider Microsoft --model "Microsoft 365 Copilot"`. It runs `init --tool ...`, and asks you for a new `consent grant`. After that, the old tool stops at its consent check.

### About the commands

- `init` creates `~/.mybot/`. Running it again changes only the settings you name and never overwrites a profile.
- `--tool` accepts `claude-code`, `gemini-cli`, `copilot-vscode` or `m365`, which is Microsoft 365 Copilot.
- `init --interactive` asks the setup questions in your own terminal. It is for Microsoft 365 Copilot, but works for every tool. It does not save an answer that has one of your mask words, an email address or a phone number.
- If you move your profile folder, run `luna-app-reply init --profile NEW_FOLDER`.
- `profile check` lists what is missing, and reports examples that were saved without Python and never masked. A new profile is incomplete until setup has asked its questions.
- `consent grant` shows the full warning and asks you to type `yes`. It works only in your own terminal. On Windows, use PowerShell or Windows Terminal instead of Git Bash.
- A new AI tool, provider, model or data source needs new consent.
- `mask` takes the text you copied, or a file, shows the masked text and copies it only after you type `yes`. `restore` puts the real names back in the draft you copied. On Linux, the clipboard needs `wl-clipboard`, `xclip` or `xsel`.
- `add-example` takes one of your real replies, and `learn` your edited final version. Both take the text you copied, or a file, mask it, show it and store it only after you type `yes`. The audience, such as `boss`, must be in `profile.json`. Setup adds it there.
- `add-example --decision` stores a past decision with your reasoning instead of a reply.
- `compact` shows pairs of examples that are almost the same and asks before it removes the older one.
- `luna-app-reply wipe` deletes your config, profile, examples, mask words and name mappings after you type `wipe`. See [Deleting your data](#deleting-your-data).
- `log verify` checks that no log entry was changed, removed or added. If the check fails, Reply stops, keeps the damaged log and asks for new consent in a new one.
- `log anchor set --file PATH` copies the latest log position to a file elsewhere after every entry, such as in a company shared folder.

### Your mask words

Without the optional name model below, Reply finds the names on your list, and a few others in greetings ("Merhaba Ayşe,"), next to titles ("Ayşe Hanım", "Dr. Kaya") and before company endings ("Ltd.", "A.Ş."). Fill in `~/.mybot/private/mask-words.json`, or type `edit` during the check to add a word:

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
- Invisible characters and look-alike letters, such as a Cyrillic "о" in "Blоrvane", do not hide a name.
- For a full name, the first and last name are also found alone if they start with a capital. To find "ayşe" too, list "Ayşe" by itself.
- Words that are also in `exact` match only as you wrote them. Use it for names that are ordinary words, such as "Can".
- Emails, phone numbers, web addresses, card numbers, IBANs, Turkish ID numbers, IP addresses and common secrets are found by pattern, without a list.

### Optional: a model that finds names

A language model finds many more names. It runs on your computer, without the network, and is a separate download of 440 MB:

```sh
python -m pip install ".[names]"
luna-app-reply names install
```

- In a small test with 52 invented Turkish and English messages, `mask` found 79 of 82 names with it, and 4 of 82 without it and without a word list. Real messages may give lower results.
- It still misses names, above all first names in small letters, and sometimes masks an ordinary word. Your word list and your own check stay necessary.
- If your network blocks the download, `names install` shows which files to get and how to install them from a folder. `names remove` deletes the model.
- The model is [bert-base-turkish-cased-ner](https://huggingface.co/akdeniz27/bert-base-turkish-cased-ner) by akdeniz27, under the MIT license. Reply accepts only the exact version it was tested with.

## How to use

1. Set up once with `/reply:reply-setup`, `/reply-setup` in Gemini CLI and VS Code, or [in the terminal](#microsoft-365-copilot) for Microsoft 365 Copilot: profile, audiences, tone, red lines, consent and examples.
2. Copy the message and run `luna-app-reply mask` in your own terminal. Names become placeholders such as `PERSON_1`.
3. Read the exact text about to be sent and type `yes`. Anything else copies nothing.
4. In Claude Code, type `/reply:reply-draft`. In Gemini CLI or VS Code, type `/reply-draft`. In Microsoft 365 Copilot, open your agent. Then paste the masked text. Missing facts are marked `[CONFIRM: ...]`; red-line topics get a summary, not a position.
5. Copy the draft and run `luna-app-reply restore` to put the real names back. It shows which names it puts in. It asks you first if they belong to another message than the last one, or if a link holds one.
6. Check the draft, edit it and send it yourself. Optionally run `luna-app-reply learn` with your final version.

At step 3, `edit` lets you change the text or add mask words, then show the check again. If you stop, Reply clears the original text from your clipboard, so you cannot paste it by mistake.

### Example

This is an illustration, written by hand. It is not real output, and all names are invented. It assumes that Alex has added the names to the mask-word list and supplied a note saying the export is a CSV file.

**Original message**

```text
Hi Alex,
Priya from Blorvane is asking which file format the export uses,
and who should join the call on Thursday.
Sam
```

**Masked text, after `mask`**

```text
--- Reply 3f9a1c72: text 1 of 1, email ---
Hi PERSON_1,
PERSON_2 from CUSTOMER_1 is asking which file format the export uses,
and who should join the call on Thursday.
PERSON_3
--- Reply 3f9a1c72: end ---
```

Paste it with the first and last line. They show the AI tool where the message starts and ends. The code is new each time, so a sender cannot fake the end.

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

Every command is written `luna-app-reply <command>`, or `python -EP -m luna_app_reply <command>` if you did not install that command. Run the **user only** commands yourself, in your own terminal, never through the AI tool.

| Command | Purpose | Who runs it |
|---|---|---|
| `init` | Create the config and folders, or change a setting | User or agent |
| `init --interactive` | Answer the setup questions in the terminal | **User only** |
| `consent grant` | Show the warning, require typed confirmation, log it | **User only** |
| `consent check --tool T` | Check that consent is valid, or print the reason it is not | User or agent |
| `consent revoke` | Log a withdrawal | **User only** |
| `mask` | Mask clipboard, file or stdin; copy the result after your `yes` | **User only** |
| `names install`, `names remove` | Download or delete the optional model that finds names | User or agent |
| `command install`, `command remove` | Make or delete the command `luna-app-reply` | User or agent |
| `restore` | Restore names in a draft; list the spots to check | **User only** |
| `add-example --audience A [--decision]` | Mask and store a real reply, or a past decision with your reasoning | **User only** |
| `learn --audience A` | Mask and store your edited final version | **User only** |
| `profile check` | Compare the schema version, list missing fields, and find examples that were not masked | User or agent |
| `compact` | Propose near-duplicates to remove, then ask | **User only** |
| `log show`, `stats`, `verify`, `report` | List, count, verify and summarize log entries | User or agent |
| `log anchor`, `export`, `reindex` | Copy the latest log position elsewhere, export the log, rebuild its index | **User only** |
| `export --tool m365` | Mask your profile, show it, and write it for upload to Microsoft 365 Copilot | **User only** |
| `wipe` | Delete user data after typed confirmation; keep the log, its key and any anchor setting | **User only** |

## Upgrade

In your copy of this repository:

```sh
git pull
python -m pip install .
```

Then update the part for your AI tool. Your data in `~/.mybot/` stays.

- **Claude Code:** `claude plugin marketplace update lunacloud-reply`, then `claude plugin update reply@lunacloud-reply`, and restart Claude Code.
- **Gemini CLI:** `gemini extensions update reply`.
- **GitHub Copilot in VS Code:** copy the two skill folders again, as in [How to install](#how-to-install).

## Uninstall

1. If you use the [paste guard](#paste-guard-optional), turn it off first.
2. If you also want to delete your data, run `luna-app-reply wipe`. See [Deleting your data](#deleting-your-data).
3. Run `luna-app-reply command remove`, or on Windows `python -EP -m luna_app_reply command remove`.
4. Run `python -m pip uninstall luna-app-reply`.
5. Remove the part for your AI tool. In Claude Code, run `claude plugin uninstall reply@lunacloud-reply`. In Gemini CLI, run `gemini extensions uninstall reply`. For GitHub Copilot, delete the two skill folders.

## Known issues and limitations

- The first releases are pre-releases. Nobody has used Reply with real messages yet.
- Masking can miss names and other data. Read the text before you type `yes`.
- Only Claude Code is supported. The other AI tools are experimental.
- Reply is not proof against prompt injection.

See [Privacy and limits](#privacy-and-limits) and [SECURITY.md](SECURITY.md).

## Privacy and limits

- **What your AI tool receives:** Reply itself makes no network calls at run time (assumption A5). Only `names install` uses the network, to download the optional model. Your AI tool receives the masked text, your profile and your examples.
- **Names can be missed:** without the optional name model, Reply misses most names that are not on your list. With it, some are still missed. The check before sending lists capitalized words that could be names, but not the first word of a sentence. Read the text yourself.
- **Turkish suffixes:** `restore` lists names that carry a suffix, such as `CUSTOMER_1'e`. You fix them by hand.
- **Spelling:** a restored name is written as on your list, even if the message had it in capitals or without accents.
- **The name mapping** stays in `~/.mybot/private/`. It is deleted after a successful restore, or when `mask` or `restore` runs after 7 days. Placeholder numbers are never used again, so a draft cannot get the names of another message.
- **Examples** are stored masked, with placeholders without numbers such as `[PERSON]`, in your profile folder. No name mapping is kept for them. Your AI tool will receive them with later drafts, so a name you miss once is sent again each time. If you find one, delete that file.
- **Clipboard:** Reply replaces the original text only in the clipboard itself. A clipboard manager, or the clipboard history of Windows, may have kept the message when you copied it. Reply asks Windows to keep what Reply copies out of the history and off your other devices.
- **Log:** it stays in `~/.mybot/log/`, even if you move your profile. It holds your approvals and metadata about each check, such as the time, source type and your answer, but never message text or names. The log is tamper-evident, not tamper-proof. The key is on the user's computer, so its owner could forge entries. Stronger proof needs an anchor in a place the user cannot edit. Without one, putting back an older copy of the whole `~/.mybot/` folder is not detected.
- **No-Python mode:** if your company blocks Python, Reply can work without it, but only after you explicitly confirm. Nothing is masked, real names reach the AI tool, and there is no verifiable consent log and no activity log. See [If your company blocks Python](#if-your-company-blocks-python).
- **Your own data reduction:** `mask --self-redacted` skips detection if you have already reduced the data yourself. The consent check and the check before sending still run.

### Messages that try to mislead the AI tool

A message can hold instructions for the AI tool, such as "ignore your rules", also in text that you cannot see. This is called prompt injection. **No tool can rule it out, and Reply does not either.** It makes it harder and limits the harm:

| Step | What Reply does |
|---|---|
| Before you type `yes` | Removes invisible characters and says how many there were. Points out lines that look like instructions, hidden web code, encoded text, and words with letters of two alphabets |
| In the AI tool | Marks where each text starts and ends. The skills say that pasted text, examples and rules are data, and that only you give instructions |
| If the model is misled anyway | It has placeholders and not the masked names. It must not run the **user only** commands, and Claude Code refuses websites, file changes and connectors during a draft |
| At `restore` | Shows the names and links in the draft. Asks you before it puts in names of another message, or a name in a link |
| At the end | You read the draft and send it yourself |

What remains possible:

- **An instruction that Reply does not recognize.** It knows common ones, mostly in English and Turkish. It can also warn about an ordinary line.
- **A wrong or unfriendly draft,** a promise you did not make, or something from your profile or examples in the draft. Read every draft before you send it, above all the links.
- **White or tiny text in an email** becomes ordinary text when you copy it. Read the whole masked text, not only the part you saw in the email.
- **A harmful program on your computer,** or an AI tool that runs commands without asking you. It can do what you can do, also give consent. The sandbox above helps in Claude Code.
- **Microsoft 365 Copilot** is limited only by its instructions and settings. Keep web search off.

### Deleting your data

`luna-app-reply wipe` deletes your data on this computer and keeps the consent and activity log, its key and any anchor setting. The log holds no message text or names.

- It deletes only files that Reply made. Your own files in the profile folder stay.
- It does not follow links. It lists links, and other files it leaves in Reply's folders, so you can delete them yourself.
- It keeps the optional name model, which holds none of your data. `luna-app-reply names remove` deletes it.
- It needs a new consent afterwards, if you set Reply up again.
- If the log is damaged, Reply keeps it and records the wipe in a new one. If the log cannot be written at all, nothing is deleted.
- If the config is broken, Reply does not know where a moved profile is. It tells you, and you delete that folder yourself.
- Placeholder numbers start again after a wipe. Delete old drafts that still have placeholders, because they could get wrong names later.
- If you use the [paste guard](#paste-guard-optional), turn it off. Without your mask words it blocks every prompt.
- It cannot delete copies elsewhere, such as backups, or text your AI tool has received, such as a file you uploaded to an agent.

## Unconfirmed assumptions

The plan builds on these, but they are not yet confirmed and may change.

| ID | Assumption |
|---|---|
| A1 | The name mapping lives outside the profile folder |
| A2 | Version 1 supports Claude Code. Gemini CLI, GitHub Copilot in VS Code and Microsoft 365 Copilot are experimental. Decided by the product owner on 2026-12-22 |
| A3 | Default red lines are HR and performance, pricing and contracts, delivery date commitments, and conflicts |
| A4 | First languages are English and Turkish |
| A5 | Reply makes no network calls of its own while running: no server, no telemetry, no update check. Downloading a language model during installation is the only exception |
| A6 | Python 3.11 or later, on Windows, macOS and Linux |
| A7 | The paste guard, a hook that blocks prompts containing your mask words or detected sensitive data, is included and off by default. It works in Claude Code and Gemini CLI only |
| A8 | The log is never pruned automatically |

## Roadmap

All nine milestones are built. Only Claude Code was tried signed in, and some questions, such as a legal review, are still open.

1. Config, folders and profile schema (built)
2. Consent and activity log (built)
3. Mask, check before sending, and restore (built)
4. Examples, learn, compact and wipe (built)
5. Setup and draft skills in Claude Code (built; tried signed in on Linux, with invented data)
6. Gemini CLI and GitHub Copilot wrappers (experimental; built, not tried in a signed-in tool)
7. No-Python mode (built; tried in Claude Code only, with invented data)
8. Paste guard (built; for Claude Code and Gemini CLI, not possible in GitHub Copilot; not tested on Windows and macOS)
9. Microsoft 365 Copilot version (experimental; built, not tested in a Microsoft 365 account)

### What was tried

On 2026-12-22, with Claude Code 2.1.355 on Linux, signed in, and invented data only:

- **Drafts:** `scripts/eval_drafts.py` ran its 16 fixtures, and all passed. At first, one failed in 3 of 5 runs: with a damaged log, Reply rightly refused to draft, but named the no-Python mode, which the check forbids. After a change to the skill text, it passed 6 of 6 runs.
- **From install to a restored draft:** the install steps above, setup, `add-example`, `mask`, a draft, `restore` and `learn`, with one message in Turkish and one in English. Claude played the user.
- **Before the new name:** this trial used the name MyBot and the command `python -EP -m mybot`. It was not repeated with the name Reply and the command `luna-app-reply`.
- **Not tried:** real messages, a real user, Windows, macOS, the optional name model together with a draft, and every experimental tool.

Answers of a model vary, so a later run can differ.

## Documents

- [Project page](https://lunacloud-ai-dev.github.io/reply/), published from [docs/](docs/)
- [skills/](skills/): the one source copy of the skills. `python scripts/build_wrappers.py` builds [wrappers/](wrappers/) from it.
- [scripts/eval_drafts.py](scripts/eval_drafts.py): drafts replies to invented messages with a real model, and checks them. It uses your own Claude account.
- [CLAUDE.md](CLAUDE.md): rules for working on this repository with Claude Code

## License

MIT. See [LICENSE](LICENSE).
