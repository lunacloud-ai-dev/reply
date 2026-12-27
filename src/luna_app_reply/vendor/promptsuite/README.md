# Code copied from PromptSuite

Source: https://github.com/lunacloud-ai-dev/prompt-suite, commit `e4c494a`. MIT license, see [LICENSE](LICENSE).

Fixes made in PromptSuite do not arrive here by themselves. Copy them by hand and update the commit above.

| File | Copied from | Changes |
|---|---|---|
| `secrets.py` | `tools/_shared/secrets.py` | `has_secret_or_pii` and the telemetry pattern were left out. One long line was split |
| `rules.py` | `tools/shield/promptsuite_shield/rules.py` | Only the phone and IPv4 patterns and the high-entropy test were taken. The test masks paths and hashes too, because Reply can restore them |
| `clipboard.py` | `tools/_shared/clipboard.py` | Windows uses the system's own clipboard functions instead of `clip.exe` and tkinter, so Turkish letters survive. macOS and Linux always use UTF-8. On Windows, each write asks the system to keep the text out of the clipboard history and off other devices. Writing no longer waits for `xclip`, which keeps running. The Wayland tools are used only under Wayland |
| `config.py` | `tools/flightlog/promptsuite_flightlog/config.py` | Only `atomic_write_text` was taken. The temporary file prefix is `.mybot-` instead of `.flightlog-` |
| `filelock.py` | `tools/flightlog/promptsuite_flightlog/filelock.py` | None, except the first line about PromptSuite's own copying |
| `ledger.py` | `tools/flightlog/promptsuite_flightlog/ledger.py` | Only the hash, JSON and segment name helpers were taken. `compute_event_hash` leaves out `event_id`, `flight_id`, `client`, `actor` and `meta`, so no username or hostname has a place. `list_segments` and `segment_path` take the folder as an argument |

`hook.py` and `launcher.py` from Shield were not copied. The paste guard in `src/luna_app_reply/guard.py` follows their pattern, but is new and blocks when it fails.

Writing, checking, the index, anchors, the report and the export follow the PromptSuite pattern, but are written for Reply in `src/luna_app_reply/activity.py` and `src/luna_app_reply/logview.py`. They add an HMAC to every entry, never remove entries and use no network. Masking follows Shield, but `src/luna_app_reply/masking.py` uses numbered placeholders, joins overlapping findings instead of dropping one, and adds the Turkish rules.
