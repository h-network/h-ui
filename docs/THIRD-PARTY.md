# Third-party material adapted in h-ui

## OpenBot adaptations (PolyForm Noncommercial 1.0.0)

| Our file | Adapted from (OpenBot, openbot-hub/openbot) | Source commit | Nature of change |
| --- | --- | --- | --- |
| `web-ui/src/styles/tokens.css` | `packages/brand/src/tokens.css`, `packages/brand/src/tokens-light.css` | `b6ae3951ca72c6dd0ade3dd8777ea6d38085773b` | Adapted dark/light token structure and easing curves; re-tuned to H-Network maritime navy/sky brand palette (`h-network.nl`), per-CLI counterpoint tokens, signature pill outline, and in-memory `[data-theme]` switcher. |
| `web-ui/src/styles/workspace.css` | `packages/ui/src/features/conversation/styles/{messages.css,composer.css,agent-steps.css,code-preview.css}` | `b6ae3951ca72c6dd0ade3dd8777ea6d38085773b` | Adapted bubble entrance motion, collapsible `grid-template-rows` Activity drawer transition, sliding segmented preview/code switch styling, capsule composer focus/spacing patterns, and reduced-motion rules into the H-Network A+B single-agent workspace (Activity Bottle, Usage Pill Chambers, Split-Pill recovery card, Frosted Quick Controls popover, strict CSP). |
| `web-ui/src/components/ActivityTimeline.tsx` | `packages/ui/src/features/conversation/AgentSteps.tsx` | `b6ae3951ca72c6dd0ade3dd8777ea6d38085773b` | Adapted collapsible live tool-step disclosure UX for `h-agent`'s rolling 12-step `TurnProgress` names-and-states-only contract with swappable `pill` (capsule steps) and `round` (tool cards) presentation. |
| `web-ui/src/components/RichContent.tsx` | `packages/ui/src/features/conversation/{CodeBlock.tsx,CodePreview.tsx,DataTable.tsx}` | `b6ae3951ca72c6dd0ade3dd8777ea6d38085773b` | Adapted Preview/Code/Copy/Expand toolbar and lightbox UX using a zero-`innerHTML` text-only Markdown/table/Mermaid renderer for strict CSP. |
| `web-ui/src/components/ContextPanel.tsx` | `packages/ui/src/features/conversation/AgentSettingsPanel.tsx` | `b6ae3951ca72c6dd0ade3dd8777ea6d38085773b` | Adapted right-hand inspector card hierarchy for single-agent CLI/Model/Effort/Memory/Activity controls, Mascot (`pill` / `round`) and Theme appearance switches, live 12-step Activity Bottle / Ledger, Usage Bottle Fill pill chambers, and read-only Host Settings & History. |
| `web-ui/src/App.tsx` | `src/renderer/src/WorkspaceShell.tsx`, `packages/ui/src/features/conversation/DirectConversation.tsx` | `b6ae3951ca72c6dd0ade3dd8777ea6d38085773b` | Adapted 3-zone layered workspace shell and streaming conversation rhythm for `h-agent`'s loopback gateway protocol with H-Network pill logo (`BrandMarks.tsx`), swappable original Pill/Round SVG mascots (`AgentAvatar.tsx`), Frosted Quick Controls popover, and Split-Pill uncertain-outcome recovery card (no Electron, no multi-bot sidebar, no session switcher, no telemetry, no browser storage). |

## Permissive open-source runtime & build dependencies (`web-ui/package.json`)

| Package | Version | Licence | Use |
| --- | --- | --- | --- |
| `solid-js` | `1.9.5` | MIT | Fine-grained reactive UI runtime bundled into `h_ui/surfaces/web/static/app.js`. |
| `lucide-solid` | `0.511.0` | ISC | Clean stroke icons bundled as tree-shaken inline SVG components. |
| `vite` | `6.3.5` | MIT | Build-time static bundler (devDependency; not required at Python install/runtime). |
| `vite-plugin-solid` | `2.11.6` | MIT | SolidJS JSX transform for Vite (devDependency). |
| `typescript` | `5.8.3` | Apache-2.0 | Build-time type checking (devDependency). |

Rules: list every adapted file before it is merged; keep the `Required Notice:`
lines in `LICENSE`; anything adapted from OpenBot is under PolyForm Noncommercial 1.0.0
and may not be used commercially without a licence from the OpenBot licensor.
No OpenBot brand assets (name, logos, mascots/avatars, marketplace artwork, screenshots, or fonts) are included.
