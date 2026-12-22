# UI Review: Happier vs. `h-ui` — One-Page Recommendations

- **Subject:** Happier (`github.com/happier-dev/happier`, MIT, commit `20b43f7f`) — "multi-device control room" (Expo/React Native + Tauri desktop). UI/UX comparison only; zero code or assets copied; relay/E2E architecture ignored.
- **Visual Gallery (9 side-by-side moments + Top-3 mockups):** `http://172.16.1.79:8081/design/happier-review/` *(Happier's screenshots live in the VM gallery only with source citations and are not committed to `h-ui`.)*

---

## 1. Area-by-Area Comparison

| Area | What Happier Does Better | What `h-ui` Does Better | Irrelevant to Single-Agent `h-ui` |
|---|---|---|---|
| **1. Session View** | Groups consecutive tool calls inline (`Tool calls · 3`) with 1-line command summaries + collapsible `Thinking` preview; floating **`6 Jump to bottom ⌄`** unread pill while scrolled up. | True native Apple HIG typography & vibrancy (calm open prose vs. React Native dark-grey chrome); warm **Hybrid Gel+Matte Pill** identity. | Context compaction banners tied to multi-session cloud sync. |
| **2. Approvals & Recovery** | Inline `PermissionFooter` inside the tool card separating `Allow` / `Deny (keep running)` / `Stop`; pending-message queue (`queue.png`) while busy. | Clear **uncertain-outcome recovery** (`Check status` / `Retry`) and explicit `Busy` / `Pin mismatch` / `Token refused` safety states. | Multi-session approval inbox popover across 10+ repos. |
| **3. Diff / Code Review** | Collapsible **`Turn Diff`** summary footer under replies + syntax-highlighted unified diffs with `+N / -M` badges. | Clean native hairline Code / Table / Mermaid cards with `Preview / Code / Copy / Expand`. | Full IDE review drawer (`Included / Pending / Combined`), line comments, git branch/PR UI. |
| **4. Terminal / Activity** | Shows exact 1-line shell command/file path inside grouped tool rows. | **12-pill Activity Bottle** + **`Working · N pills`** Gel header chip + composer progress strip — dramatically faster to glance at than terminal scrollback. | Embedded PTY terminal emulator, project file tree, git status badges (`+69464 -844`). |
| **5. Navigation & History** | Date-grouped list headers (`TODAY`, `13 DAYS AGO`) with compact relative times (`2m`, `33m`). | **One agent, one session, no session list** — zero "596 stale sessions" anxiety; clean trailing History inspector (desktop/iPad) + sheet (iPhone). | Session list (`Needs Attention / Working / Pinned / Inactive`), swipe-between-sessions bar (`h-mesh` Office is our multi-agent answer). |
| **6. Composer & Controls** | `"Applies from your next message"` hint in model switcher + searchable model list; queued follow-up prompt chip (`Pending messages (1)`). | Cleaner, less crowded **4-chip Matte quick row** (`+` / `CLI` / `Effort` / `History`) with `44×44 pt` native SwiftUI targets & AX Dynamic Type scroll (Happier clips trailing icons on narrow screens). | Inline `@` file mention picker, MCP server toggle, git branch/diff pill inside composer. |
| **7. Settings & Usage** | Glanceable horizontal quota bars with human countdowns (`35% left · resets in 12m`). | Lean, safe, single-screen Status/Controls sheet & read-only Host Settings (no 25-section settings maze). | Multi-machine daemon settings, account pools, credits, automations, pets, plugins. |
| **8. Onboarding / Connect** | **QR-code phone pairing** avoids typing URLs/secrets on a mobile keyboard. | Honest, zero-account, direct-to-agent `Server URL + Keychain Token + TLS Cert Pin` sheet. | Cloud relay sign-in, multi-server profiles, account linking. |
| **9. Notifications** | Lock Screen iOS notifications include a **2–3 line answer snippet** so you know whether to open the app. | Simple single opt-in toggle right on Connect sheet; calm notification footprint. | Cross-session push fanout via relay servers. |

---

## 2. Ranked Adoptable Ideas for Single-Agent `h-ui`

| Rank | Concrete Idea | Effort | Clients | Mockup PNG |
|---|---|---:|---|---|
| **#1** | **Inline Grouped Tool-Call Card + Floating `↓ N new · Jump to bottom` Pill:** Expand the existing inline `4 pills ›` chip into an optional collapsible step card (tiny Gel pill + 1-line step title) and float a Matte `↓ 2 new · Jump to bottom` pill above the composer when scrolled up during streaming. *Zero API change.* | **S** | macOS, iOS, Web | `top1-grouped-tools-jump-{dark,light}.png` |
| **#2** | **Syntax-Highlighted Diff Card + Collapsible `Turn Diff` Footer:** Render ```` ```diff ```` blocks with green/red gutters, dual line numbers, `+N / -M` Matte badges, and `Copy Patch`; summarize multi-diff replies with a collapsible `Turn Diff · 2 files (+43 / -5)` pill at the foot of the turn. *Zero API change.* | **S** | macOS, iOS, Web | `top2-diff-card-{dark,light}.png` |
| **#3** | **Zero-Relay QR Direct Connect (`Scan QR Code`):** Add a one-tap `Scan QR Code` button to iPhone/iPad `ConnectView` (paired with `Show Mobile Pairing QR` in macOS/CLI) that fills `Server URL`, `Token`, and `SHA-256 Certificate Pin` in one scan before Keychain confirmation. | **M** | iOS (+ macOS/CLI QR) | `top3-qr-connect-{dark,light}.png` |
| **#4** | **Date-Grouped History + Relative Timestamps:** Group History turns under `TODAY` / `YESTERDAY` / `EARLIER` headers with compact `2m` / `1h` stamps for faster visual scanning. | **S** | macOS, iOS, Web | — |
| **#5** | **Rich Notification Snippets:** Include state + 2-line reply preview (`Done · 4 pills — All CSP gates pass…`) in local Mac / foreground-ready alerts instead of generic "Finished" text. | **S** | macOS, iOS | — |
| **#6** | **Queued Follow-Up Message While Working:** Allow drafting & queueing 1 follow-up message above the composer (`Queued · Send after this run` with `Edit / Cancel`) instead of blocking input until Idle. | **M** | macOS, iOS, Web | — |
| **#7** | **Model Picker Search + `"Applies on next prompt"` Micro-Copy:** Add a subtle subtitle inside the CLI/Model/Effort menus clarifying that switches apply cleanly to the next turn (plus filter input when a CLI exposes 6+ models). | **S** | macOS, iOS, Web | — |

---

## 3. What Is Clearly Stronger in `h-ui` — Protect These

1. **Hybrid Pill Identity (Gel + Matte):** Instantly communicates CLI + live state (`idle / working / done / failed / stalled`) in peripheral vision with real warmth — far more legible and memorable than Happier's monochrome icon chrome.
2. **The 12-Pill Activity Bottle & `Working · N pills` Strip:** Gives immediate rhythm and progress at a glance on every screen size without exposing raw PTY noise.
3. **True Native SwiftUI Craft (macOS / iPadOS / iOS) + Clean Web Parity:** Real system materials, crisp hierarchy, `44×44 pt` targets, Dynamic Type safety, and zero clipped composer badges.
4. **Calm Single-Agent Focus:** No session-inbox fatigue, no 25-screen settings labyrinth, and direct-to-agent TLS + cert-pinning trust transparency.

---

## 4. Honest Limits of This Review

- **Not run live:** Evaluated from Happier's official repo screenshots (`.github/`, `apps/website/public/images/`), public docs (`docs.happier.dev`), and static inspection of `apps/ui/sources/components/` at commit `20b43f7f` — **not** a running Happier app/daemon.
- **Unverified runtime qualities:** Live streaming frame rate, keyboard-lift smoothness, VoiceOver/Dynamic Type behavior, voice dictation latency, and real push-notification delivery on Happier could not be directly tested.
