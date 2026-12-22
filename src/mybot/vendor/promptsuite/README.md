# Code copied from PromptSuite

Source: https://github.com/lunacloud-ai-dev/prompt-suite, commit `e4c494a`. MIT license, see [LICENSE](LICENSE).

Fixes made in PromptSuite do not arrive here by themselves. Copy them by hand and update the commit above.

| File | Copied from | Changes |
|---|---|---|
| `config.py` | `tools/flightlog/promptsuite_flightlog/config.py` | Only `atomic_write_text` was taken. The temporary file prefix is `.mybot-` instead of `.flightlog-` |
| `filelock.py` | `tools/flightlog/promptsuite_flightlog/filelock.py` | None, except the first line about PromptSuite's own copying |
| `ledger.py` | `tools/flightlog/promptsuite_flightlog/ledger.py` | Only the hash, JSON and segment name helpers were taken. `compute_event_hash` leaves out `event_id`, `flight_id`, `client`, `actor` and `meta`, so no username or hostname has a place. `list_segments` and `segment_path` take the folder as an argument |

Writing, checking, the index, anchors, the report and the export follow the PromptSuite pattern, but are written for MyBot in `src/mybot/activity.py` and `src/mybot/logview.py`. They add an HMAC to every entry, never remove entries and use no network.
