# OfficeAction and TargetAction in contract v1

The string values below are the frozen wire vocabulary for mesh discovery.
An office grant applies to the office. A target grant applies only to the
named agent. Unknown keys never grant an action. Transport support, caller
permission and release enablement are all required at dispatch.

| OfficeAction | Meaning |
| --- | --- |
| `overview` | Read roster presence and current work summaries. |
| `agents_read` | List agents and read agent details for selection. |
| `agents_admin` | Hire, pause, resume or retire agents. |
| `providers` | Discover named providers for hiring. |
| `board_read` | Read task boards. |
| `board_write` | Create or change tickets. |
| `documents` | Use the office document store. |
| `usage` | Read usage reports. |
| `alerts` | Read alerts and subscribe to the alert feed. |
| `messages_feed` | Read office-wide forwarded messages. |
| `broadcast` | Address a message to the whole office. |
| `offices` | Access the office address book. |
| `coops` | Manage cooperation grants. |
| `terminal_watch` | Access the office terminal viewing service. |

| TargetAction | Meaning |
| --- | --- |
| `submit` | Send text through an available turn path. |
| `cancel` | Request cancellation of a supported run. |
| `contexts` | Continue, inspect or forget this agent's memory contexts. |
| `attachments` | Send a file envelope. |
| `activity_stream` | Follow the agent's activity feed independently of a turn. |
| `terminal_watch` | View this target's terminal when office access also permits. |

The core enables `overview`, `board_read`, `alerts` and read-only `usage`
when granted. It derives `select_target` from
`agents_read` in office mode. `submit` and `cancel` require path support.
`activity` reflects inline progress or permitted activity feeds.
`new_session` requires memory and `contexts` on mesh. Standalone
`list_sessions`, `select_session`, `new_session`, `rename_session` and
`delete_session` use the private index. Confirm deletion of the active
session before dispatch.
Standalone target actions also include `usage` and capability-gated
`model`, `effort` and `memory`. These are local UI actions. The mesh
`usage` grant applies only to the whole office.

With explicit confirmation, `board_write` enables ticket creation and
`agents_admin` enables pause, resume and typed-name retirement.
Hire requires both `agents_admin` and `providers`. The client only reads
the provider catalog. The separate `broadcast` grant
enables a confirmed office-wide Message. Other operations covered by these
grants remain disabled. See [confirmed office writes](POC.md#confirmed-office-writes).
The remaining office operations and terminal viewing are disabled in this
release. Mailbox reply correlation is separate from office-wide monitoring.
