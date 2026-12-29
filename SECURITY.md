# Security policy

## Reporting a vulnerability

Please do not open a public issue for a security problem. Use
[private vulnerability reporting](https://github.com/lunacloud-ai-dev/reply/security/advisories/new)
instead: only the maintainers see it.

Do not put real messages, names or company data in a report. Helpful details: the commit you use,
your operating system, your AI tool, the steps, and what an attacker gains.

## What counts

- Text that reaches an AI tool or the clipboard unmasked, or without your "yes".
- Message text, names, mask words or usernames in the activity log.
- A message or a file in the open folder that makes Reply run code, or reach the network.

## Known limits

Masking is a helper. It can miss names and other data, so check the text before you type "yes".
Reply is not proof against prompt injection. Fixes go into the next release; older releases are not updated.
