# Native macOS / iPadOS / iOS App Mockups (SwiftUI Idiom)

Static visual mockups and native component mapping for a genuine Apple-platform **h-ui** client (SwiftUI + AppKit / UIKit where appropriate) — designed in native Mac/iPad/iPhone idiom rather than wrapping or reskinning the web UI.

- **Product facts (unchanged):** One agent, one session (no conversation/session list). Consumes the existing gateway contract (`/api/connections/agent/*`, SSE stream, `/history?limit=5&before=...`, `/usage`, `/settings`, `/cli`, `/model`, `/effort`, `/memory`, `/activity`, `/stop`, `/check`).
- **Pill identity (restrained & native):** Preserves the H-Network pill logo, the two-tone Pill mascot (CLI color left half + live state right half), and the 12-step Activity Bottle — expressed with Apple HIG materials, system semantic colors, SF Pro / SF Mono typography, and continuous rounded geometry rather than a dark-navy web skin.
- **Gallery:** `http://172.16.1.79:8081/design/mac/` (11 PNGs, dark + light across macOS `1440×900`, iPadOS `1194×834`, and iOS `390×844`).

## Mockup Screens

| File | Platform | Theme | What it shows |
|---|---|---|---|
| `mac-01-desktop-dark-main.png` | macOS `1440×900` | Dark | Full desktop: menu bar + working status pill, SwiftUI `NavigationSplitView` with vibrancy sidebar (Pill mascot, Activity Bottle 4/12, Usage pill meter, Session settings), full unified toolbar (CLI picker, Quick Controls, Voice, History, Stop), native overlay scrollbar, rich Code / Table / Mermaid cards, native bottom composer, Dock icon + badge |
| `mac-02-desktop-light-main.png` | macOS `1440×900` | Light | Same native Mac workspace in Apple Light Mode |
| `mac-03-desktop-dark-menus-history.png` | macOS `1440×900` | Dark | Open `Agent` menu bar dropdown (with shortcuts), open `MenuBarExtra` status popover, and trailing native History `.inspector` with `NSSearchField` + newest-first rows + `Load older…` |
| `mac-04-desktop-light-connect-sheet.png` | macOS `1440×900` | Light | Native Connect `.sheet` (Server URL + Keychain Token + TLS), interactive top-right macOS Notification Banner (`h-agent finished` with `Reply`/`Open`), plus System Chrome spec strip (Menu-bar pill states: `Idle` / `Working 4` / `Error`; Notification banners: `finished` & `needs you`; Dock icon + badge) |
| `mac-05-desktop-dark-connect-sheet.png` | macOS `1440×900` | Dark | Native Connect `.sheet` + System Chrome spec strip in Dark Mode |
| `ipad-01-landscape-dark.png` | iPadOS `1194×834` | Dark | Expanded `NavigationSplitView` (sidebar + detail transcript + bottom composer) |
| `ipad-02-landscape-light-history.png` | iPadOS `1194×834` | Light | Collapsed `NavigationSplitView` sidebar toggle + native History modal `.sheet` |
| `iphone-01-dark-chat.png` | iOS `390×844` | Dark | Collapsed `NavigationStack`, Dynamic Island, translucent nav bar, native Code / Table / Mermaid cards, bottom composer |
| `iphone-02-light-chat.png` | iOS `390×844` | Light | Native iPhone chat in iOS Light Mode |
| `iphone-03-dark-history-sheet.png` | iOS `390×844` | Dark | Native History `.sheet` (`presentationDetents`) with grabber, search bar, inset grouped list, `Load older…` |
| `iphone-04-light-sidebar-sheet.png` | iOS `390×844` | Light | Collapsed sidebar presented as iOS inset-grouped status & controls `.sheet` (Pill mascot, Activity Bottle, Usage, CLI/Effort/Memory) |

## Native Component List (SwiftUI / AppKit / UIKit)

| UI Element | macOS Control | iPadOS / iOS Control | Notes |
|---|---|---|---|
| **App Shell** | `WindowGroup` + `NavigationSplitView` (`.navigationSplitViewStyle(.balanced)`) | `NavigationSplitView` → automatic `NavigationStack` collapse on compact width | Single-session app; no conversation list column |
| **Translucent Sidebar** | `NavigationSplitView` sidebar column with `.ultraThinMaterial` / `NSVisualEffectView(.sidebar)` | iPad: collapsible sidebar column; iPhone: `.sheet` (`.presentationDetents([.medium, .large])`) | Hosts agent/session header, Pill mascot, Activity Bottle, Usage, and Session Settings |
| **Unified Toolbar** | `.toolbar` + `.windowToolbarStyle(.unified)` (`navigationTitle` + `navigationSubtitle`) | `.navigationBarTitleDisplayMode(.inline)` + `.toolbar` (`ToolbarItemGroup`) | Title, CLI `Picker(.menu)`, Quick Controls `.popover`, Voice, History toggle, Stop |
| **CLI Picker** | `Picker` with `.pickerStyle(.menu)` (`NSPopUpButton` idiom) | `Menu` / `Picker(.menu)` in toolbar or inset grouped row | Colored dot per CLI (`claude`, `codex`, `agy`, `grok`); shortcuts `⌘1`–`⌘4` |
| **Effort / Recall Controls** | `Picker(.segmented)` (`NSSegmentedControl`), `Toggle` (`NSSwitch`), `Form` rows | Inset grouped `List` / `Section` rows with `Picker` & `Toggle` | Mirrors gateway next-prompt controls without extra chrome |
| **Activity Bottle (12 steps)** | Custom SwiftUI `Canvas` / rounded container in sidebar `Section` | Same shared SwiftUI view inside sidebar (iPad) or status `.sheet` (iPhone) | Restrained capsule chips (`falling`, `settled`, `failed`), tabular count `N / 12` |
| **Usage & Recall Meter** | Compact `LabeledContent` / `Grid` + 16-segment SwiftUI capsule `Gauge` bar | Same compact `Grid` + capsule bar | Fits cleanly at any sidebar width without horizontal overflow |
| **Transcript & Scrollbar** | `ScrollView` + `LazyVStack` (native macOS overlay scrollers, zero custom CSS track) | `ScrollView` + `LazyVStack` (native `UIScrollView` momentum & overlay indicator) | Native text selection (`.textSelection(.enabled)`), top-of-scroll older history load |
| **Code Block Card** | `GroupBox` / hairline rounded card (`10pt` continuous), `Text` in `.monospaced`, `Button("Copy", systemImage: "doc.on.doc")` | Same native card with horizontal code `ScrollView` | Copies via `NSPasteboard` / `UIPasteboard`; escaped plain text only |
| **Table Card** | Native SwiftUI `Table` (macOS) / compact `Grid` inside hairline card | Compact native `Grid` card | Alternating row shading, tabular numerals, system green/blue status indicators |
| **Mermaid Diagram Card** | Hairline card + `Picker(.segmented)` (`Preview \| Code`) + rendered `Image` + Quick Look (`QLPreviewPanel` / `.quickLookPreview`) | Same card + tap-to-zoom Quick Look sheet | Diagrams rendered to native image/SVG; zero inline web execution |
| **Bottom Composer** | `.safeAreaInset(edge: .bottom)` with `.bar` material, native `TextEditor` / `NSTextView`, Voice (`SFSpeechRecognizer`), Send (`arrow.up.circle.fill`) / Stop (`stop.circle.fill`) | `.safeAreaInset(edge: .bottom)` with `.bar` material + `TextField(..., axis: .vertical)` | Shows compact running pill strip when active; `⌘↩` Send, `⌘.` Stop, `⌥Space` Voice |
| **History Panel** | Native trailing `.inspector(isPresented:)` (or `.sheet`) with `.searchable` (`NSSearchField`), `List`, and `Load older…` | `.sheet` with `.searchable`, `List(.insetGrouped)`, and `Load older…` | Explicitly states search covers loaded pages only; uses existing `GET /history` |
| **Connect Dialog** | Native `.sheet` (`Form` with `TextField` URL, `SecureField` Token, TLS badge, `Cancel` + `.keyboardShortcut(.defaultAction)` `Connect`) | Native `.sheet` (`Form` in `NavigationStack`) | Credentials persisted in Apple **Keychain** (`SecItemAdd` / `SecItemCopyMatching`), never plaintext |
| **Menu Bar Commands** | `Commands` (`File`, `Edit`, `View`, `Agent`, `Window`, `Help`) | iPadOS hardware keyboard shortcuts via `Commands` | `⌘↩` Send, `⌘.` Stop, `⌘1–4` Switch CLI, `⇧⌘H` History, `⇧⌘K` Connect, `⌘R` Check Status |
| **Menu-Bar Status Pill** | `MenuBarExtra` (`.menuBarExtraStyle(.window)`) with compact capsule status label (`Idle`, `Working N`, `Error`) | N/A (iOS uses Live Activity / Dynamic Island optional follow-up) | Shows live pill count and quick Stop / Open Window actions |
| **Dock Icon & Badge** | App icon squircle (`H-Network` navy + two-tone Pill mascot) + `NSApp.dockTile.badgeLabel` | SpringBoard app icon + `UNUserNotificationCenter.setBadgeCount` | Badges unread completion or needs-attention state |
| **Notifications** | `UserNotifications` (`UNUserNotificationCenter`) with `UNNotificationAction` (`Reply`, `Open`) | `UserNotifications` native banner + lock screen alert | Fires when a turn completes or enters uncertain/needs-you state |

## Viewing Locally

Open any of the static HTML mockups directly in a browser with query parameters:
- `mac.html?theme=dark&view=main` (`theme`: `dark` | `light`; `view`: `main` | `menus` | `connect`)
- `ipad.html?theme=dark&view=split` (`theme`: `dark` | `light`; `view`: `split` | `history`)
- `iphone.html?theme=dark&view=chat` (`theme`: `dark` | `light`; `view`: `chat` | `history` | `sidebar`)

No framework, no build step, no external network calls.
