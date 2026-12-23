# Office Core Views (`office-views`)

- **Status:** `approved`
- **Active revision:** `v1`
- **Tokens:** [../../docs/DESIGN-TOKENS.md](../../docs/DESIGN-TOKENS.md)
- **Editable source:** [`v1/src/`](v1/src/)

## Target PNGs (`v1/`)
- Web: [`web-1440-dark-overview.png`](v1/web-1440-dark-overview.png), [`web-1440-dark-chat.png`](v1/web-1440-dark-chat.png), [`web-1440-dark-conversations.png`](v1/web-1440-dark-conversations.png), [`web-1440-dark-alerts.png`](v1/web-1440-dark-alerts.png), [`web-390-dark-office.png`](v1/web-390-dark-office.png), [`web-390-dark-chat.png`](v1/web-390-dark-chat.png)
- Native: [`macos-1440-dark-home.png`](v1/macos-1440-dark-home.png), [`iphone-390-dark-home.png`](v1/iphone-390-dark-home.png)

## Component Mapping
- Roster sidebar with API-driven `LEAD` badge (never inferred from colleague name), Overview KPIs + colleague cards, Direct Chat using shared `IntegratedComposer`, client-grouped Conversations feed (`Loaded messages only`) with read-only Delivery Custody Lookup, and structured Watchdog Alerts (`blocked`, `stalled`, `credential`).

## Revision Log
- `v1` (approved): Baseline Office shell and core views; chat composer superseded by [`../composer/v2/`](../composer/v2/) and Ticket Board overview proposed in [`../board-overview/v1/`](../board-overview/v1/).
