# Code copied from PromptSuite

Source: https://github.com/lunacloud-ai-dev/prompt-suite, commit `e4c494a`. MIT license, see [LICENSE](LICENSE).

Fixes made in PromptSuite do not arrive here by themselves. Copy them by hand and update the commit above.

| File | Copied from | Changes |
|---|---|---|
| `config.py` | `tools/flightlog/promptsuite_flightlog/config.py` | Only `atomic_write_text` was taken. The temporary file prefix is `.mybot-` instead of `.flightlog-` |
