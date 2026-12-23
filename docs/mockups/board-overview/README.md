# Office Ticket Board Overview — Web & Native SwiftUI Spec (`h-ui-mac`)

Design specification and PNG-first mockups for the merged Ticket Board `All` tab and Office Overview Tickets Summary across **Office Web**, **macOS**, **iPadOS**, and **iPhone**.

## Logic Contract (Shared Across Web & `h-ui-mac`)

1. **Single Read Call:** Poll `GET /board` (without `agent`) once to retrieve all per-agent boards (`agents[]: { agent, todo, doing, hold, done }`). Keep `Polled Ns ago`, `Refresh`, and `R` shortcut.
2. **Ticket Board `All` Tab (Default):**
   - First tab in the board switcher (`All` + total count), followed by one tab per colleague (`pane`, `coder`, `reviewer`, `qa`, …).
   - Merges all colleague lanes client-side (read-only) into four lanes: `todo`, `doing`, `hold`, `done`.
   - Each card shows: **assignee Matte pill** (agent colour dot + name), **short title**, **age** (`started_ts` / `done_ts` / `created_ts` / latest note `ts` formatted compactly as `14m`, `2h`, `3d`), optional priority, and outcome Matte pill on `done` (`completed`, `passed`, `failed`, `cancelled`).
   - Filter bar above the lanes: inline search over loaded tickets (`title`, `id`, `agent`, `notes`), **agent filter chips**, and **state filter chips** (selecting a single state expands/focuses that lane cleanly, especially on mobile).
   - Clicking any card opens the existing **Ticket Detail** inspector/sheet targeting **that ticket's own `agent`**; all mutations (`note`, `hold`, `reopen`, `cancel`) and `+ New ticket` (with an assignee picker when created from `All`) continue to call the per-agent `ticket` action with revision confirmation.
3. **Office Overview — Compact Tickets Summary:**
   - **Per-agent counts per lane:** compact matrix using Matte pills (`todo`, `doing`, `hold`, `done`) per colleague; tapping a row opens the Ticket Board filtered to that agent.
   - **`Doing` list:** every active `doing` ticket across colleagues showing assignee pill, title, and elapsed age; tapping opens Ticket Detail.
   - **Last 5 `Done`:** five most recent completed tickets across colleagues showing assignee pill, title, and outcome Matte pill (`completed` green, `passed` green, `failed` red, `cancelled` neutral); tapping opens Ticket Detail.
4. **Sidebar Badge Counts & Mobile Layout:**
   - Keep total open ticket count (`todo + doing + hold`) on the Ticket Board sidebar/tab badge.
   - On iPhone (`390 pt`), stack the Overview Tickets Summary vertically (compact 4-lane pill counts per colleague, `Doing` list, last 5 `Done`) and use horizontal scrollable state/agent filter chips on the Ticket Board `All` tab.
