# Changelog

Versions follow [Semantic Versioning](https://semver.org/). 
## Unreleased

## 0.1.0

First release, published as a pre-release.

- Drafts replies to email and chat messages in your own style in Claude Code. Gemini CLI, GitHub
  Copilot in VS Code and Microsoft 365 Copilot are experimental.
- Not tried in a signed-in AI tool since the tool was renamed. Nobody has used it with real messages.
  The responsibility statement and license terms have had no legal review.

- The tool MyBot is now called Reply, and its command is `luna-app-reply`.
- The repository follows the lunacloud standard: one required `validate` check, repository guards,
  a Claude Code Stop hook that runs the checks, Dependabot and a security policy.
- CodeQL runs from the template's workflow.
- The project page keeps its styles and scripts in separate files.
