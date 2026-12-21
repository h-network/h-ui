# Fixed-session Telegram client

This branch targets `h-agent-dev/single-serve` at `431ae3a`. One h-agent
process serves one conversation with one provider. One Telegram client
connects that conversation to one authorized private chat.

The earlier rich standalone and office PoCs remain in the
`archive/rich-standalone` tag at `b33161b`. The tag also preserves the
earlier `ccb6af7` pin in its history. Neither pin needs to move to use
this branch.

## Process and ownership

The host owns the workspace, session, provider, inference credentials,
tool policy and conversation history. It launches
`h_ui.surfaces.telegram_fixed` separately and supplies the loopback
service URL, bearer and Telegram settings through the environment.
Only one process should poll a given bot.

The client validates its environment, reads the service capabilities
and registers commands before polling. The access gate checks each
update against the configured private chat and sender before dispatch.
The fixed client keeps its recent Telegram update IDs and Activity
preference in a private file. It stores no prompt or response history.

## Turn lifecycle

1. Claim the update ID before submission. A busy chat cannot submit a second run.
2. Send a thinking bubble with Stop. After admission, react once to the
   original prompt. A reaction failure has no effect on the run.
3. Read events from the last sequence. Match parallel tools by call ID.
   Activity shows tool names and states. The answer stays plain text.
4. Send cancellation on a worker so the poll loop stays responsive.
   Use the terminal event or run lookup for the outcome. Never replay a
   prompt whose admission is uncertain.

## Code layout

- `h_ui/surfaces/telegram/` contains the Bot API transport, access gate,
  live bubble, slash-command parser and Stop token generator.
- `h_ui/surfaces/telegram_fixed/` contains the entry point, configuration,
  private state, narrow HTTP adapter and turn handling.
- `tools/` and `tests/` provide local verification outside the installed package.

See [launch and verification](TELEGRAM-FIXED.md) and
[the feature boundary](fixed-gui-gap.md).

## Embedded Web listener

The [Web UI design](DESIGN-web.md) proposes one narrow exception to the
client-only process model. After installer opt-in, h-agent starts
`h_ui.surfaces.web` as a separate child and supplies the exact loopback
bind, backend credentials and an independent one-time browser launch token.
One listener serves both static assets and an authenticated, fixed-action
gateway. The host retains control of the address, port and process lifetime.
The Web surface reuses the existing single-session core. Telegram adds no
listener. Independent hosting and remote backends require a later decision.
