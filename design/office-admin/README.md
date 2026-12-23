# Office Admin & Coops (`office-admin`)

- **Status:** `approved`
- **Active revision:** `v1`
- **Tokens:** [../../docs/DESIGN-TOKENS.md](../../docs/DESIGN-TOKENS.md)
- **Editable source:** Captured from live `OfficeAdminViews.tsx` (backfill standalone HTML `src/` only when proposing `v2`).

## Target PNGs (`v1/`)
- [`web-1440-dark-agents.png`](v1/web-1440-dark-agents.png) — Roster admin actions (`Pause` / `Resume` / typed-name `Retire`, lead & infrastructure protected).
- [`web-1440-dark-hire-modal.png`](v1/web-1440-dark-hire-modal.png) — Hire agent dialog (CLI, port type, advertised models, effort on live ports, queued state).
- [`web-1440-dark-coops-showonce.png`](v1/web-1440-dark-coops-showonce.png) — Coops show-once token dialog with copy action and mandatory acknowledgement checkbox.
- [`web-1440-light-nonadmin.png`](v1/web-1440-light-nonadmin.png) — Non-admin token view (Admin sidebar section absent; calm note in Settings).

## Component Mapping
- Capability-gated secondary `Admin` sidebar group → Web `OfficeAdminViews.tsx`, revision-bound `ConfirmModal`.

## Revision Log
- `v1` (approved): Baseline capability-gated Admin and Coops flows.
