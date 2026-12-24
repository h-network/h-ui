# h-ui Shared Design-Tokens Specification (1-Page Reference)

Canonical token contract for **h-agent Web**, **h-mesh Office Web**, **macOS / iPadOS (SwiftUI)**, and **iPhone (SwiftUI)**. CSS source of truth: `web-ui/src/styles/tokens.css` + `web-ui/src/styles/composer.css`.

## 1. Semantic Colour Tokens

| Token (CSS / SwiftUI) | Dark (Desktop / Web) | Dark (iPhone OLED) | Light (All Clients) | Role |
| --- | --- | --- | --- | --- |
| `--bg-canvas` / `canvasBg` | `#1C1C1E` | `#000000` | `#FFFFFF` | Primary chat stage background |
| `--bg-rail` / `sidebarBg` | `rgba(34,34,38,0.84)` + blur | Sheet `#1C1C1E` | `rgba(242,243,247,0.86)` + blur | Translucent sidebar vibrancy |
| `--bg-surface` / `surfaceBg` | `#262629` | `#1C1C1E` / `#262629` | `#F5F5F7` (composer: `#FFFFFF`) | Elevated cards & dark composer container |
| `--bg-control` / `controlBg` | `#2C2C30` | `#2C2C30` | `#F2F3F6` | Matte chips, buttons, segmented controls |
| `--bg-control-hover` / `controlHover` | `#35353A` | `#35353A` | `#E5E7EC` | Hover / pressed control surface |
| `--bg-inset` / `insetBg` | `#1F1F22` | `#141416` | `#FFFFFF` | Code blocks, filter fields, light composer card |
| `--text-primary` / `textPrimary` | `rgba(255,255,255,0.92)` | `rgba(255,255,255,0.92)` | `rgba(0,0,0,0.88)` | Primary body, titles, prompt text |
| `--text-secondary` / `textSecondary` | `rgba(235,235,245,0.76)` | `rgba(235,235,245,0.76)` | `rgba(60,60,67,0.78)` | Secondary labels, chip copy |
| `--text-muted` / `textMuted` | `rgba(235,235,245,0.56)` | `rgba(235,235,245,0.56)` | `rgba(60,60,67,0.60)` | Timestamps, section headers, subtitles |
| `--text-dim` / `textDim` | `rgba(235,235,245,0.38)` | `rgba(235,235,245,0.38)` | `rgba(60,60,67,0.42)` | Placeholders, disabled icons |
| `--border` / `borderSubtle` | `rgba(255,255,255,0.095)` | `rgba(255,255,255,0.10)` | `rgba(0,0,0,0.09)` | Hairline dividers |
| `--border-strong` / `borderStrong` | `rgba(255,255,255,0.15)` | `rgba(255,255,255,0.16)` | `rgba(0,0,0,0.15)` | Card, composer, and Matte chip borders |
| `--accent` / `accent` | `#0A84FF` | `#0A84FF` | `#007AFF` | Primary action, user bubble, active focus |
| `--ok` / `statusOk` | `#30D158` | `#30D158` | `#28CD41` | Connected / settled pill |
| `--warn` / `statusWarn` | `#FF9F0A` | `#FF9F0A` | `#FF9500` | Uncertain / stalled / warning |
| `--danger` / `statusDanger` | `#FF453A` | `#FF453A` | `#FF3B30` | Stop button, failed pill, destructive actions |

## 2. Official H-Network Brand Logo Tokens (Never System Accent)

| Token | Dark | Light | Rule |
| --- | --- | --- | --- |
| `--hnet-logo-ink` | `#F8FAFC` | `#0A0E1A` | Mandatory fill/stroke for `H-NETWORK` pill wordmark & `H` mark |
| `--hnet-logo-muted` | `rgba(248,250,252,0.56)` | `rgba(10,14,26,0.54)` | Optional quiet separator beside the `H-NETWORK` mark (never `"h-ui"` text next to the logo) |
| `--hnet-dock-border` | `rgba(248,250,252,0.22)` | `rgba(10,14,26,0.18)` | Compact favicon/dock mark outline |

## 3. Per-CLI Counterpoint Palette (Left Half of Mascot & CLI Dots)

| CLI | Top Highlight | Mid Body (`--cli-accent`) | Bottom Shade |
| --- | --- | --- | --- |
| `claude` | `#F5A587` | `#D97757` | `#9F4328` |
| `codex` | `#C9B5FF` | `#9670FF` | `#5D39C7` |
| `agy` / `gemini` | `#8BE0FF` | `#38BDF8` | `#0B74B8` |
| `grok` | `#7BF0C4` | `#2EC990` | `#117A55` |

## 4. Hybrid Pill Material Recipes

- **Liquid Gel (`.gel`) — focal identity & live motion ONLY** (hero/sidebar mascot, `Working · N pills` header chip, Activity Bottle vial, attached composer progress strip):
  - **Dark fill:** `linear-gradient(180deg, rgba(122,198,255,0.26) 0%, rgba(10,132,255,0.16) 55%, rgba(0,77,179,0.18) 100%)`
  - **Light fill:** `linear-gradient(180deg, rgba(114,194,255,0.30) 0%, rgba(0,122,255,0.14) 58%, rgba(0,90,210,0.10) 100%)`
  - **Border:** `rgba(122,198,255,0.52)` dark / `rgba(0,122,255,0.38)` light.
  - **Depth:** `inset 0 1px 0 rgba(255,255,255,0.34)` specular top lip + soft ambient glow; drop drop-shadow blur below `24 px` (`xs`/`sm` icons).
  - **Mascot posture:** horizontal in sidebar/toolbar/transcript; `-8.5°` leaning tilt on empty/start-page hero only.
- **Matte Soft-Touch Ceramic (`.matte`) — dense status & controls** (composer chips, `N pills >` tool triggers, status/ticket badges, `Usage Bottle Fill` segments):
  - **Surface overlay:** `linear-gradient(180deg, rgba(255,255,255,0.10) 0%, rgba(0,0,0,0.06) 100%)` dark; `rgba(255,255,255,0.80) → rgba(0,0,0,0.03)` light.
  - **Bevel:** `inset 0 1px 0 rgba(255,255,255,0.17), inset 0 -1px 0 rgba(0,0,0,0.18), 0 1px 2px rgba(0,0,0,0.18)` dark; crisp subtle bevel in light. **Never apply backdrop-filter blur inside scrolling rows.**

## 5. Radii, Spacing, Layout Measures & Type Scale

- **Radii:** `--r-xs: 6 px`, `--r-sm: 8 px`, `--r-md: 10 px`, `--r-card: 11 px`, `--r-modal: 14 px`, `--r-bubble: 18 px` (user tail corner `5 px`), **Composer card: `20 px` desktop / `18 px` mobile**, `--r-pill: 9999 px`.
- **Measures & Alignment:** Transcript and composer share `max-width: 840 px/pt`, `24 px/pt` horizontal desktop inset (`14 px` on mobile `≤768 px`), `0.0 px` left/right edge delta across all panel states.
- **Integrated Composer Rhythm:**
  - Desktop/iPad idle height: **`92 px/pt`** (`12 px` padding, `8 px` gap, `24 px` 1-line input growing smoothly to `164 px` / ~7 lines, `28 px` Matte chips, `36 px` round Send/Stop).
  - Mobile (`≤768 px`) idle height: **`78 px/pt`** (`8 px 10 px` padding, `6 px` gap, `22 px` 1-line `15 px` input, `28 px` Matte chips, `32 px` round Send/Stop).
  - Touch hit-area: **`≥44 × 44 px/pt`** via transparent hit-area insets (`-8 px` on `28 px` chips, `-6 px` on `32 px` Send/Stop) without inflating visual chip height.
- **Type Scale (`SF Pro / Inter` sans; `SF Mono / IBM Plex Mono` mono):**
  - Hero title `22 px / 650` · Toolbar title `14 px / 650` · Body & prompt `14–14.5 px` (`15 px` mobile input) / `line-height 1.48–1.55` · Controls & chips `12 px / 560` · Section overlines `10.5 px / 700 uppercase +0.06em` · Mono counts/badges `10.5–11.5 px` tabular numerals.
