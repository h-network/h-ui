# History Drawer & Tabs (`history`)

- **Status:** `approved`
- **Active revision:** `v1`
- **Tokens:** [../../docs/DESIGN-TOKENS.md](../../docs/DESIGN-TOKENS.md)
- **Editable source:** Captured from live `HistoryDrawer.tsx` / `HistoryStageView.tsx` (backfill standalone HTML `src/` only when proposing `v2`).

## Target PNGs (`v1/`)
- Web: [`web-1440-dark-drawer.png`](v1/web-1440-dark-drawer.png), [`web-1440-light-drawer.png`](v1/web-1440-light-drawer.png), [`web-390-dark-drawer.png`](v1/web-390-dark-drawer.png)
- Native: [`macos-1440-dark-history.png`](v1/macos-1440-dark-history.png), [`ipad-1024-light-history.png`](v1/ipad-1024-light-history.png), [`iphone-390-dark-sheet.png`](v1/iphone-390-dark-sheet.png)

## Component Mapping
- Trailing inspector column on desktop (`HistoryDrawer`), full-height sheet on mobile, date-grouped sections (`TODAY` / `YESTERDAY` / `EARLIER`) with compact relative times (`2m`, `1h`), search over loaded exchanges, `Open as tab`, and infinite scroll.

## Revision Log
- `v1` (approved): Baseline History drawer, date grouping, and open-as-tab behavior across desktop and mobile.
