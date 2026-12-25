# Office Ticket Board Overview (`board-overview`)

- **Status:** `approved` (operator, 2026-12-25; condition: one board layout for every agent, see Rules)
- **Active revision:** `v1`
- **Tokens:** [../../docs/DESIGN-TOKENS.md](../../docs/DESIGN-TOKENS.md)
- **Editable source:** [`v1/src/`](v1/src/)

## Target PNGs (`v1/`)
- Web: [`web-1440-dark-board-all.png`](v1/web-1440-dark-board-all.png), [`web-1440-light-board-all.png`](v1/web-1440-light-board-all.png), [`web-1440-dark-overview.png`](v1/web-1440-dark-overview.png), [`web-390-dark-board-all.png`](v1/web-390-dark-board-all.png), [`web-390-dark-overview.png`](v1/web-390-dark-overview.png)
- Native: [`macos-1440-dark-board-all.png`](v1/macos-1440-dark-board-all.png), [`ipad-1024-dark-overview.png`](v1/ipad-1024-dark-overview.png), [`iphone-390-dark-board-all.png`](v1/iphone-390-dark-board-all.png), [`iphone-390-light-overview.png`](v1/iphone-390-light-overview.png)

## Component Mapping
- Default `All` tab merging colleague boards read-only from one `GET /board` call into four lanes (`todo` / `doing` / `hold` / `done`) with assignee Matte pill, short title, relative age, outcome pill (`completed`/`passed`/`failed`/`cancelled`), per-agent & per-state filter chips, inline search, `Polled Ns ago` + `Refresh` + `R`, and per-agent Ticket Detail + revision-bound writes.
- Office Overview compact `Tickets Summary`: per-agent lane counts (Matte pills), `Doing Now` list, and `Last 5 Done` with outcome pills on desktop and mobile.

## Rules
- The board has one layout. A per-agent tab is the same four-lane board filtered to one agent, with the same cards, assignee pill, outcome pill, filters and search. No per-agent variant exists.

## Revision Log
- `v1` (`approved`): Initial cross-platform draw model and live web build.
