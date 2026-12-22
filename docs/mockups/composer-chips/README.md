# Composer Quick-Button Row (`+` / CLI / Effort / History) — Design Spec

PNG-first design mockups for ticket `8b133712` (`h-ui-design/composer-chips-mockups`, off `pill-hybrid-mockups` `94512f6`). No production code changed.

- **Gallery:** `http://172.16.1.79:8081/design/composer-chips/`
- **Visual System:** Approved native Apple HIG SwiftUI layout + **Hybrid Pill System** (`Gel` for identity/live-motion pills; `Matte Soft-Touch Ceramic` for dense composer quick buttons and status badges).

---

## 1. What Leaves vs. What Stays on iPhone

### Nav Bar (`.toolbar` in `PhoneShell.swift`)

| Slot | Before | After | Why |
|---|---|---|---|
| `.topBarLeading` | `sidebar.left` button → `PhoneStatusSheet` | **STAYS** | Keeps Agent Hero Card, Activity Bottle, Usage, Model, Memory, Activity, and Host Settings one tap away. |
| `.principal` | Gel `PillMascot` + `h-agent` + `demo · Claude · Idle` | **STAYS (cleaner)** (`demo · Idle` or `demo · Working · 4 pills`) | Drops redundant CLI word from the tiny subtitle now that `Claude ▾` sits right under the composer. |
| `.topBarTrailing` | `clock` History button → `PhoneHistorySheet` | **LEAVES** (intentionally empty in normal states) | Eliminates top-right thumb stretch and prevents duplicate History triggers. Slot stays calm and reserved only for transient recovery controls (e.g., `Reconnect`) if ever disconnected. |

### Composer Input (`ComposerView` in `ConversationView.swift`)

- **Passive `Claude · High` hint inside the text field LEAVES.** Removing that read-only trailing text reclaims ~95 pt of typing width on 390 pt iPhone screens and replaces passive text with active, tappable controls directly underneath.

---

## 2. Quick-Button Row Layout & Native SwiftUI Controls

Docked directly **under the text input bar** inside `.safeAreaInset(edge: .bottom)` so the entire stack (Working progress strip → Text input + Send/Stop → Quick-button row) lifts cleanly above the iOS/iPadOS software keyboard with `0 pt` gap.

Order (left to right):

1. **`+` Attach (reserved future slot)** — `Button` + `.popover` (or compact inline callout)
   - Visual: `34×32 pt` dashed muted Matte capsule (`plus` SF Symbol, ~62% opacity) inside a **`44×44 pt`** hit target.
   - Behavior: Intentionally **tappable** (not `.disabled(true)`), presenting a compact native popover anchored right above the chip: **`Attachments coming soon`** — *"Attach files, screenshots, or logs right from this reserved slot once gateway uploads land."*
2. **CLI Switch (`[● Claude ▾]`)** — native SwiftUI `Menu` with radio `Toggle`/`Picker` items
   - Visual: Matte soft-touch capsule with active CLI Matte dot (`claude #d97757`, `codex #9670ff`, `agy #38bdf8`, `grok #2ec990`), current CLI name (`Claude`), and subtle downward chevron.
   - Menu items (opens upward above the chip): `Claude`, `Codex`, `AGY`, `Grok` with availability subtitle (`claude-opus-4 · Available`, `Not installed on host` disabled row) and Matte CLI dot.
   - Respects gateway `model.actions.contains("cli")`.
3. **Effort (`[⏱ High ▾]`)** — native SwiftUI `Menu`
   - Visual: Matte soft-touch capsule with `gauge.with.dots.needle.67percent` SF Symbol, current effort (`High`, or `Auto` / `Low` / `Med` / `XHigh` / `Max`), and subtle downward chevron.
   - Menu items: `Auto`, `Low`, `Medium`, `High` (checked), `XHigh`, `Max` filtered by `selectedProvider.efforts`; shows `Auto` muted if provider does not expose effort controls.
4. **`Spacer(minLength: 2)`** (pushes History cleanly to the trailing thumb edge on standard Dynamic Type).
5. **History (`[◷ History]`)** — native SwiftUI `Button`
   - Visual: Matte soft-touch capsule with `clock` SF Symbol + `History`. Shifts to tinted active blue surface when the History inspector/sheet is open (visible on iPad).
   - Behavior: Toggles `model.showHistory` (`PhoneHistorySheet` on iPhone, `.inspector` on iPad). Remains usable even while the agent is working.

---

## 3. Touch Targets, Dynamic Type & Hybrid Pill Rules

- **Minimum `44×44 pt` hit targets:** Every chip renders a `32 pt` visual Matte capsule centered inside a `.frame(minWidth: 44, minHeight: 44).contentShape(Rectangle())` slot. At `390 pt` width with `12 pt` horizontal padding (`366 pt` inner width), the 4 chips occupy ~`322 pt` at default Dynamic Type (`Large`), leaving `44 pt` of clean breathing room before `History`.
- **Dynamic Type (`Large` → `AX3`):** Wrap the row in `ViewThatFits(in: .horizontal)`:
  - Default / Large / XL: single `HStack` with `Spacer()` separating the left cluster (`+`, `CLI`, `Effort`) from trailing `History`.
  - Accessibility sizes (`AX1`–`AX3`, or narrow split-screen): seamlessly falls back to `ScrollView(.horizontal, showsIndicators: false)` with `42 pt` tall chips inside `48 pt` touch slots and zero label truncation.
- **Working State:**
  - **Gel** progress strip sits **above** the text input (`[pill][pill][pill] Working · 4/12 — Verify CSP` + red `Stop`).
  - The primary circular action next to the text field switches from blue `↑` to red `■` (`stop.circle.fill`).
  - The **Matte** quick-button row below stays visible and usable (`History` and `+` work immediately; `CLI` and `Effort` reflect gateway `actions` — queued for next prompt or subtly dimmed if locked mid-run).
- **Hybrid Gel vs. Matte Discipline:**
  - **Gel:** Nav bar mascot, Status Sidebar/Sheet Hero mascot, 12-pill Activity Bottle, Working progress strip above the composer.
  - **Matte Soft-Touch Ceramic:** All 4 composer quick-button chips (`+`, `CLI`, `Effort`, `History`) and in-menu CLI dots — zero blur filters so keyboard animations stay locked at 60/120 fps.

---

## 4. iPad & Mac / Web Variant Recommendation

### iPad (Regular Width `NavigationSplitView`)
- **Recommendation: YES — include the exact same 4-chip row under the iPad composer.**
- Touch-first parity with iPhone; stays anchored directly above the iPad on-screen keyboard; keeps muscle memory identical when moving between iPhone and iPad.
- **Toolbar cleanup on iPad:** Remove redundant `CLI` and `History` buttons from the iPad top toolbar, leaving only `Model & Memory` (`slider.horizontal.3` popover), `Dictate` (`mic`), and prominent red `Stop` when working.

### macOS & Web Desktop (`≥ 768 px`)
- **Recommendation: KEEP the unified top toolbar — do NOT add the 4-chip row under the desktop composer.**
- **Why:** Desktop already exposes full Session Controls in the **left sidebar** AND quick CLI / Quick Controls / History / Stop in the **top toolbar** (plus `⌘K`, `⇧⌘H`, `⌘↩`, `⌘.`). Adding a third CLI/Effort/History strip beneath the desktop input creates triple redundancy and costs ~44 px of vertical transcript space on 720p–900p screens.
- **One surgical addition on Desktop:** Reserve the future **`+` Attach** slot as a single compact leading icon button inline to the left of the desktop text field (greyed with `"Attachments coming soon"` tooltip/popover), matching macOS Messages.

### Web Mobile (`≤ 768 px`, `390×844`)
- **Recommendation: YES — adopt the exact iPhone 4-chip row under the Web Mobile composer** and remove History from the mobile web header, giving Safari Mobile and the native iPhone app one unified thumb-zone ergonomics model.

---

## 5. Screenshot Index (`~/shots/composer-chips/`)

| # | Dark | Light | View / State |
|---|---|---|---|
| 01 | `01-iphone-idle-dark.png` | `01-iphone-idle-light.png` | iPhone `390×844` Idle — current values (`Claude`, `High`), History moved from nav bar |
| 02 | `02-iphone-keyboard-dark.png` | `02-iphone-keyboard-light.png` | iPhone Keyboard Up — quick-button row anchored above keyboard |
| 03 | `03-iphone-working-dark.png` | `03-iphone-working-light.png` | iPhone Agent Working — Gel progress strip above, Stop visible, row usable |
| 04 | `04-iphone-cli-menu-dark.png` | `04-iphone-cli-menu-light.png` | iPhone CLI Menu Open — Claude / Codex / AGY / Grok with availability |
| 05 | `05-iphone-effort-menu-dark.png` | `05-iphone-effort-menu-light.png` | iPhone Effort Menu Open — Auto / Low / Medium / High / XHigh / Max |
| 06 | `06-iphone-attach-soon-dark.png` | `06-iphone-attach-soon-light.png` | iPhone `+` Tapped — `'Attachments coming soon'` reserved-slot popover |
| 07 | `07-iphone-dynamic-type-dark.png` | `07-iphone-dynamic-type-light.png` | iPhone 44pt Touch Target Audit + Dynamic Type AX2 scroll rail |
| 08 | `08-ipad-idle-dark.png` | `08-ipad-idle-light.png` | iPad Split View Idle — quick-button row + de-duplicated top toolbar |
| 09 | `09-ipad-keyboard-dark.png` | `09-ipad-keyboard-light.png` | iPad Split View Keyboard Up — composer + row anchored above keyboard |
| 10 | `10-ipad-working-dark.png` | `10-ipad-working-light.png` | iPad Split View Working — Gel progress strip, Stop, row usable |
| 11 | `11-ipad-cli-menu-dark.png` | `11-ipad-cli-menu-light.png` | iPad Split View CLI Menu Open + active History inspector |
| 12 | `12-ipad-effort-menu-dark.png` | `12-ipad-effort-menu-light.png` | iPad Split View Effort Menu Open |
| 13 | `13-ipad-attach-soon-dark.png` | `13-ipad-attach-soon-light.png` | iPad Split View `+` Tapped (`Attachments coming soon`) |
| 14 | `14-mac-web-recommendation-dark.png` | `14-mac-web-recommendation-light.png` | Mac/Web Desktop (toolbar stays + inline `+`) vs Web Mobile (4-chip row) |
