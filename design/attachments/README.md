# Attachments (`attachments`)

- **Status:** `approved` (operator, 2026-12-25; single-agent Web implementation merged, office Web implementation in review)
- **Active revision:** `v1`
- **Tokens:** [../../docs/DESIGN-TOKENS.md](../../docs/DESIGN-TOKENS.md)
- **Process:** [../../docs/DESIGN-PROCESS.md](../../docs/DESIGN-PROCESS.md)
- **Editable source:** [`v1/src/`](v1/src/)

## Target PNGs (`v1/`)

### Web (h-agent)
- [`web-1440-dark-composer-menu-staged.png`](v1/web-1440-dark-composer-menu-staged.png) — Active `+` (`Photos` / `Files`) popover, 3 staged chips (ready raster thumb, uploading 48% bar, failed chip with `Retry`), disabled Send while uploading, `Pending upload expires in 15 min`, inbound (`in`) + outbound (`out`) file cards, `SVG` download-only card, and `attachment_error` callout.
- [`web-1440-light-composer-staged.png`](v1/web-1440-light-composer-staged.png) — Light theme parity for staged chips, inbound/outbound cards, and `attachment_error` banner.
- [`web-1440-dark-dropzone-errors.png`](v1/web-1440-dark-dropzone-errors.png) — Desktop drag-and-drop / paste (`⌘V`/`Ctrl+V`) overlay + all 4 error toasts (`10 MiB` limit, `16 pending` quota, unsupported/non-previewable type, retry-safe upload failure).
- [`web-1440-dark-history-evicted.png`](v1/web-1440-dark-history-evicted.png) — History right inspector comparing retained attachments (last 4 jobs, downloadable) vs evicted attachments (`No longer available`, metadata preserved).
- [`web-390-dark-staged.png`](v1/web-390-dark-staged.png) — Mobile web (`390×844`) integrated composer with scrollable staged chips, `+` menu, and inbound/outbound file cards.

### Office Web
- [`office-1440-dark-chat-staged.png`](v1/office-1440-dark-chat-staged.png) — Direct colleague chat (`pane LEAD`) using the exact same integrated composer staged tray, `+` menu, inbound/outbound cards, and `attachment_error` callout.
- [`office-1440-light-chat-staged.png`](v1/office-1440-light-chat-staged.png) — Light theme parity for Office colleague chat attachments.
- [`office-1440-dark-conversations-files.png`](v1/office-1440-dark-conversations-files.png) — Conversations feed showing agent-to-agent file message envelopes (filename, size, safe raster preview or type icon, `delivered` / `delivering` / `queued` delivery custody states) and read-only Delivery Custody inspector.
- [`office-390-dark-chat-staged.png`](v1/office-390-dark-chat-staged.png) — Mobile Office Web (`390×844`) colleague chat with staged attachments inside the integrated composer.

### Native (macOS, iPadOS, iOS)
- [`macos-1440-dark-attachments.png`](v1/macos-1440-dark-attachments.png) · [`macos-1440-light-attachments.png`](v1/macos-1440-light-attachments.png) — macOS unified-toolbar window with translucent sidebar, staged tray inside `IntegratedComposerView`, and inbound/outbound cards.
- [`ipad-1024-dark-attachments.png`](v1/ipad-1024-dark-attachments.png) — iPadOS (`1024×768`) split view with open History inspector showing retained vs `No longer available` evicted jobs alongside staged composer chips.
- [`iphone-390-dark-attachments.png`](v1/iphone-390-dark-attachments.png) · [`iphone-390-light-attachments.png`](v1/iphone-390-light-attachments.png) — iOS (`390×844`) native composer with active `+` menu (`Photos` / `Files`), staged chips, and full-width inbound/outbound attachment cards.

### Telegram
- [`telegram-390-dark-attachments.png`](v1/telegram-390-dark-attachments.png) · [`telegram-390-light-attachments.png`](v1/telegram-390-light-attachments.png) — Telegram message layouts: sent user document bubble, `Activity · 3 pills settled` bubble, final answer bubble with returned file download + inline `attachment_error` warning, and `10 MiB` file-too-large error bubble.

## Component Mapping

| UI Element | Shared Spec & Behavior | Target Components |
| --- | --- | --- |
| **Active `+` Button & Menu** | Replaces disabled placeholder. Opens popover anchored above the composer (`Photos` for safe raster images, `Files` for documents/code/logs/archives). Shows `max 4 · ≤10 MiB` header. | Web: `IntegratedComposer.tsx` + `composer.css` · Native: `IntegratedComposerView` (`Menu` / `PhotosPicker` + `.fileImporter`) |
| **Desktop Drag & Drop / Paste** | Dragging files over the stage shows full-stage dashed drop overlay (`Up to 4 files per message · Max 10 MiB each`) with `Drag & drop` and `Paste (⌘V / Ctrl+V)` hints. Pasting clipboard image/file stages directly into the tray. | Web: `ChatStage` drop/paste handlers · macOS/iPadOS: `.onDrop` + paste command |
| **Staged Attachment Tray** | Lives **above the text field inside the same integrated composer container** (zero extra bar). Max `4` staged chips. Each chip shows safe raster thumbnail or type icon, filename, size, and state: ready, per-file upload progress bar (`%`), or failed red chip with inline `Retry` button and `×` remove button. | Web: `StagedAttachmentsTray` inside `IntegratedComposer.tsx` · Native: `StagedAttachmentStrip` inside `IntegratedComposerView` |
| **Composer Status & Send Lock** | Meta line directly below staged chips shows `N / 4 files staged · Send unlocks once uploads finish` on the left and `Pending upload expires in 15 min` on the right (`limits.attachment_ttl_s = 900`). `Send` stays disabled while any staged file is uploading or failed; once all staged files are ready, **file-only turns** (`attachment_ids` with empty prompt text) are allowed. A busy refusal leaves staged uploads available; `run.started` claims them once (even if the run later fails). | Web: `IntegratedComposer.tsx` · Native: `IntegratedComposerView` |
| **4 Error Toasts** | Dismissible top-right stack (or top banner on compact viewports): (1) `File exceeds 10 MiB limit` (`413` / `limits.attachment_bytes = 10485760`, `1 byte` min), (2) `Pending upload quota reached (16 pending)` (`429 attachment_quota` / `limits.attachment_pending = 16`), (3) `Unsupported file type` (`415` invalid media type / `400` invalid basename >200 bytes, leading dot/dash, separators, or non-previewable scriptable type), (4) `Upload failed — retry is safe` (`503`/network failure; re-upload creates a fresh `attachment_id`; expired/claimed returns `404 attachment_not_found`, discarding claimed returns `409 attachment_claimed`). | Web: `ToastStack` · Native: `NotificationBannerStack` |
| **Inbound & Outbound File Cards** | Sent user prompt renders inbound cards (`direction: "in"`) above the blue prompt bubble. Agent reply (submitted with `return_attachments: true`) renders up to `4` outbound cards (`direction: "out"`) with explicit `Download` button (`GET /attachments/{id}`) below prose. | Web: `AttachmentCard` inside `TranscriptView` · Native: `AttachmentCardView` |
| **`attachment_error` Callout** | Amber warning callout attached to `run.completed` whenever outbound capture reports `attachment_error` (`invalid_reply_file`, `too_many_files`, or `outbox_unavailable`) without discarding the text reply. | Web: `AttachmentErrorBanner` · Native: `AttachmentErrorCallout` |
| **History Retention & Eviction** | Retained jobs (last `4` jobs) show a `retained` badge and active download button; older jobs show an `evicted` badge and disabled `No longer available` pill while preserving filename metadata. | Web: `HistoryPanel` · Native: `HistoryInspectorView` / `HistorySheet` |
| **Office Conversations & Custody** | Agent-to-agent Conversations feed renders attachment message envelopes with filename, size, safe preview/icon, and switch delivery custody pills (`delivered`, `delivering`, `queued`) + read-only Delivery Custody inspector. | Web: `OfficeConversationsView` · Native: `OfficeConversationsView` |
| **Telegram Message Layout** | Two-bubble split preserved (`Activity` bubble + final reply bubble with returned file + `attachment_error` notice), plus concise rejection bubble when an inbound file exceeds `10 MiB`. | Telegram bot formatter (`h_ui/surfaces/telegram/`) |

## Safe Image Preview Security Rule

- **Thumbnails ONLY for safe client-decoded raster images:** `PNG`, `JPEG`, `WebP`, and `GIF` (rendered via `<img>` / native `UIImage`/`NSImage` after MIME/magic verification, never executed).
- **NEVER preview SVG, HTML, or scriptable formats inline:** `SVG`, `HTML`, `XHTML`, `PDF`, scripts, and archives always render as a static type-icon tile (`no inline preview`) and rely on server download headers (`Content-Disposition: attachment`, `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`) rather than rendering in an `<iframe>`, `<object>`, `<embed>`, or raw HTML sink.
- **Text safety:** All filenames, sizes, MIME labels, and `attachment_error` descriptions are rendered as plain text (`textContent` / SwiftUI `Text`), never parsed as HTML.

## Accessibility & Touch Targets

- **Touch targets (`≥44 × 44 px` / `≥44 × 44 pt`):**
  - Composer `+` button, `Send/Stop` button, and `History` button keep `28–36 px` visual pill chrome with transparent `≥44 × 44` hit-areas on touch viewports.
  - Every staged chip `×` remove button and failed-chip `Retry` control expands to a `≥44 × 44` touch hit-area on iOS/iPadOS/mobile web without inflating visual pill height.
  - Inbound/outbound `Download` buttons maintain `≥44 px` vertical hit-area on touch devices.
- **Explicit labels (`aria-label` / VoiceOver `.accessibilityLabel`):**
  - `+` button: `"Add attachment (up to 4 files, 10 MiB each)"`
  - Menu items: `"Attach photos (PNG, JPEG, WebP, GIF)"`, `"Attach files"`
  - Staged chip: `"<filename>, <size>, <ready | uploading N percent | upload failed>"`
  - Remove chip button: `"Remove attachment <filename>"`
  - Retry chip button: `"Retry uploading <filename>"`
  - Send button (disabled during upload): `"Send disabled while attachments finish uploading"`
  - Download button: `"Download returned file <filename>, <size>"`
  - Evicted chip: `"<filename>, no longer available (only last 4 jobs retained)"`
- **Live announcements & keyboard navigation:**
  - Upload progress completion, upload failure, and all 4 error toasts announce via `aria-live="polite"` (or `assertive` on blocking failure) and VoiceOver announcement notifications.
  - `Tab` order inside the composer follows: staged chip remove/retry actions → prompt textarea → `+` menu → session/office chips → `History` → `Send`. `Escape` closes the `+` menu and returns focus to `+`.
  - Respects `prefers-reduced-motion` / Reduce Motion for progress bar fills and popover entrance.

## Revision Log

- `v1` (`approved`): Initial cross-platform attachments draw model (16 PNGs + editable `src/`) covering Web h-agent, Office Web, macOS, iPadOS, iPhone, and Telegram in Dark and Light themes.

## Build Notes
- Staged-tray thumbnails come from the local file the user picked (raster types only, never SVG); they are not served by the gateway.
- Inbound and history attachment rows show the type icon with filename, size and a download action. Inline raster previews of received files are a later pass; the gateway serves attachments as downloads only.
