# h-ui Design-First Process ("Draw Models")

**Core rule: No PNG, no build.** Every user-facing feature or layout change starts as an approved PNG target set ("draw model"). That PNG set is the single visual contract for every client platform (**Web**, **macOS**, **iPadOS**, **iOS**, and future **Windows/Linux** desktop clients).

---

## 1. What a Draw Model Contains

Each feature lives in its own folder under `design/<feature>/` and ships:

1. **Target PNGs** covering every applicable surface, theme, and state:
   - **Surfaces:** Web (`1440×900` desktop, `1024×768` narrow, `390×844` mobile), macOS (`1440×900`), iPad (`1024×768`), iPhone (`390×844`). Future Windows/Linux clients follow the `1440` and `1024` desktop targets.
   - **Themes:** `dark` and `light`.
   - **States:** `idle`, `working`, `empty`, `error` (plus feature-specific popovers, sheets, or confirmations).
2. **Editable sources (`src/`):** the HTML/CSS/SVG files that render the PNGs, stored directly beside the PNGs so any revision can be regenerated cleanly without redrawing from scratch.
3. **Feature `README.md`:**
   - Top status line: `Status: proposed | approved | built | drifted` and active revision (`v1`, `v2`, …).
   - **Component mapping:** each drawn element mapped to its Web component, native SwiftUI/OS control, and shared design token in [DESIGN-TOKENS.md](DESIGN-TOKENS.md).
   - **Revision log** and **Intentional deviations** (OS-specific idioms accepted during review).

## 2. Folder Layout & Stable Filenames

Everything is self-contained inside `design/` using **relative paths only** (no external host URLs and no gallery-only dependencies), so the folder stays relocatable across git hosts or repositories:

```text
design/
  <feature>/
    README.md                               # Status, active version, component map, revision log
    v1/
      <surface>-<width>-<theme>-<state>.png # Stable, direct-download filenames (e.g. web-1440-dark-idle.png)
      macos-1440-dark-idle.png
      ipad-1024-dark-idle.png
      iphone-390-dark-idle.png
      src/                                  # Editable HTML/CSS/SVG sources used to render v1 PNGs
    markup/
      YYYY-MM-DD-<short-note>.png           # Unmodified operator-annotated PNGs (intake archive)
    v2/                                     # Created only when revising an approved set
      ...
```

## 3. Approval, Operator Markup Co-Operation & Versioning

1. **Propose (`Status: proposed`):** Designer commits `design/<feature>/v1/` (PNGs + `src/` + `README.md`) and exposes direct file links for review.
2. **Operator Co-Operation (Markup Loop):**
   - The operator may approve directly, comment in text, **or edit/annotate any PNG** (arrows, callouts, redraws in an image editor) and send it back through the lead (`send-file`).
   - Designer stores the unmodified original in `design/<feature>/markup/YYYY-MM-DD-<slug>.png`.
   - Designer inspects the markup, produces a clean next revision (`v2/`) across **all affected surfaces** (or asks **one** precise clarifying question if ambiguous), and records `derived from operator markup markup/YYYY-MM-DD-<slug>.png` in the feature `README.md` revision log.
3. **Approve (`Status: approved`):** Only the **operator** approves a target set. Once approved, `v1/` PNGs are **immutable**—never overwrite an approved PNG in place. Any later change creates `v2/` with a one-line change note and marks `v1` as `superseded` in `README.md` and [CATALOGUE.md](design/CATALOGUE.md).

## 4. Build, Reference & Post-Build Acceptance

- **In tickets:** cite the relative target path and commit or tag:
  - `Target: design/<feature>/v<N>/ @ design-YYYY-MM-DD` (or commit SHA)
- **In commits:** include a trailer line:
  - `Design-Target: design/<feature>/v<N>/ (<tag-or-commit>)`
- **Acceptance step:**
  1. Builder renders screenshots of the built UI on each target surface/theme and posts them next to the target PNGs.
  2. Designer compares built vs target and signs off **`matches`** (updates feature status to `built`) or posts a concrete drift list (status `drifted`).
  3. Any intentional platform deviation (e.g., native window chrome, Dynamic Type, OS sheet grabber) is written down under `Intentional Deviations` in `design/<feature>/README.md`.

## 5. Cross-Repo Relocatable Packaging (Proposal)

Because the client repositories (Web/Telegram in `h-ui`, native Apple apps in the app repo, and future desktop clients) may move to private hosting independently:

- **Now (lightweight):** keep `design/` in this repository with relative links only, and cut an annotated git tag (`design-YYYY-MM-DD`) whenever a target set is approved. External repos reference the tag or import `design/` via `git submodule` / `git subtree` using a host-agnostic remote config.
- **Later (if multi-repo traffic grows):** lift `design/` verbatim into a dedicated `h-design` repository (zero link rewrites required because all internal paths are relative) pinned by tag in every client repo.
