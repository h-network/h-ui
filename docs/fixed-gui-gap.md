# Fixed-session Telegram feature boundary

The [fixed client](TELEGRAM-FIXED.md) targets h-agent `431ae3a`.
The earlier rich client is archived at `archive/rich-standalone` (`b33161b`).

## Included

| Behavior | Verification |
| --- | --- |
| One authorized private chat, silent denial of unauthorized updates | `test_telegram_access.py`, `test_telegram_fixed.py` |
| Prompt receipt, live edits, 12-step Activity, separate tool-run answer, Stop and partial text | `test_telegram_bubble.py`, `test_telegram_fixed.py` |
| Lossless UTF-16 splitting, rate limits and ambiguous delivery | `test_telegram_api.py`, `test_telegram_bubble.py` |
| SSE resume, expired replay recovery, busy and uncertain outcomes | `test_telegram_fixed.py` |
| Tier 1 restart deduplication, persisted Activity toggle, start, help and status | `test_telegram_fixed.py` |
| Launcher import, configuration, shutdown and offline demo | `test_telegram_fixed.py` |

## Awaiting operator approval

The persistent reply keyboard, usage display and a user-triggered run
status check remain outside this build. The existing `/status` command
reports the current session, run and Activity setting. Automatic run
lookup during recovery remains enabled.

## Backend limits

The service reports a fixed session and provider and accepts a prompt
as its only run input. It offers no session management or history
browsing endpoints. CLI switching, model, effort, memory, recall,
profiles and session controls would require backend support.
Office menus and multi-chat routing are outside this client.
