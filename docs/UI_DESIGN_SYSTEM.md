# VlogCraft Studio interface

The owner's preferred working surface is OLED black. The Program Monitor shows the picture against black, the timeline carries edit state, and supporting panels stay quiet until needed. Use the same controls for the same operation across workspaces. Layout is an editor preference. Switching workspaces, resizing panels and opening dialogs do not create project edits.

## Anatomy

The command bar contains the approved Studio mark, seven menus, the project switcher and Export. The workspace row contains Edit, Color, Audio and Export. Narrow layouts use a workspace selector. Library and Inspector flank the Program Monitor. The timeline keeps transport time and selection distinct from the playhead marker and edit handles. File, Edit, Timeline and Clip retain the existing command registry. The View menu owns workspace visibility and reset. Tools groups local diagnostics, storage and AI review.

Use Segoe UI Variable Text with Segoe UI and system fallbacks. Body copy is 13 CSS pixels, supporting copy generally 12, section headings 14–17. Use tabular numbers for time, measurements and values. Use sentence case for actions. Reserve monospace for time, identifiers and technical output. Keep titles, button verbs and units specific. A control that cannot run should explain the missing input when the user can supply it.

Use a 4-pixel spacing scale with optical adjustments for dense controls. Most commands are 28–32 pixels tall. Timeline handles use a larger interaction target than their painted mark. Feature dialogs share heading, fields, body and action-row conventions. Keep footer actions reachable while long bodies scroll. Use the built-in SVG sprite and local assets. Preserve the approved logo's color and transparency.

## Palette and states

| Role | Display sRGB fallback | Use |
| --- | --- | --- |
| Foundation | `#000000` | Host background, monitor surround, gutters |
| Working / raised | `#0A0A0A` / `#141414` | Panels, surfaces, headers, dialogs |
| Hover / press | `#202020` / `#303030` | Immediate pointer feedback |
| Selected | `#39342E` | Modest warm fill with edge or marker |
| Text / secondary / muted | `#EEEEEE` / `#B7B7B7` / `#999999` | Principal, supporting and contextual copy |
| Essential edge | `#777777` | Default field outline |
| Accent / focus | `#D4BC98` / `#F2D9AD` | Current task / keyboard focus |
| Warning / error / success | `#E2C48F` / `#FFAAA0` / `#A5CAB2` | State plus an explicit message, symbol or action |

The browser stylesheet specifies resolved sRGB fallbacks and equivalent OKLCH colors. Neutral steps have zero chroma. Canvas and WinForms use resolved values. Review contrast on the actual composited background. Use at least 4.5:1 for ordinary text and 3:1 for meaningful non-text indicators. Reserve thin subdued lines for grouping. Hover, current selection, keyboard focus, disabled controls and invalid input each need distinct treatment. Use a stronger edge, shape, label, check or focus outline in addition to hue. Native forced-color mode uses system colors.

## Craft rules

| Principle | Implementation and reason |
| --- | --- |
| Nested corners | Media tiles derive the image well's radius from its parent radius, inset and border. Menu rows sit inside the padded popover. Use square edges for the picture. |
| Translucent borders | Panel and section dividers composite white at low alpha over neutral surfaces. Inputs and keyboard focus have separate essential-edge tokens. |
| Perceptual palette | OKLCH defines neutral lightness steps and a low-chroma warm accent. The fallback table also serves native chrome and test fixtures. |
| Gradients | The timeline uses hard stops for its time grid and state hatching. Color wheels and scopes retain their technical definitions. Decorative gradients would compete with footage. |
| Optical balance | One local outline icon family uses rounded joins, consistent strokes and 15–16px glyphs beside text. Timeline affordances use smaller glyphs inside larger targets. |
| Scroll edges | Native scrollbars and visible scroll tracks identify overflow. Dialog headers and action footers remain outside the scrolling body where appropriate. Ordinary scrolling keeps focused fields and end rows readable without overlays. |
| Icon feedback | Short opacity feedback affects only the pressed glyph. Reduced-motion mode suppresses transitions. Feedback and hit targets remain immediate. |
| Dark depth | Black, working, raised, hover and selected surfaces communicate elevation. Backdrops dim the surrounding interface while dialogs stay opaque. |
| Viewport sizing | The Windows WebView has a stable client area. Flex/grid, container queries and the measured preview rectangle size the editor. Browser emulation is identified separately from physical window measurements. |
| Asset compositing | The transparent approved mark composites normally. Multiply would lose its color against black. Media uses normal compositing except for explicitly authored project effects. |

## Ownership and extension

`web/style.css` owns semantic tokens, shared fields, dialogs, grading and workflow surfaces. `web/workspace.css` owns editor layout, timeline, transport and contextual panels. `web/project_switcher.css` and `web/markers.css` share those tokens. Use the existing command handler when placing an action in a menu or workspace. Keep application decisions keyboard-operable. For destructive, remote or project-mutating actions, preserve the explicit choice and await its result before acting.

The media pipeline owns preview and export pixels, color interpretation, wheels, scopes, user-defined track colors and text styling. Keep theme filters, opacity changes and blends away from media-bearing ancestors. A missing or unsupported route must retain its original admission check and explanation.

The desktop host requests the Windows dark title bar and uses the black startup background. The independent recovery panel uses neutral WinForms controls and system high-contrast colors. Installer bitmaps use the approved logo with a white region behind the native wizard text. Windows owns system pickers, UAC, caption controls and wizard typography. The application does not change Windows appearance preferences. [Windows title bar support](https://learn.microsoft.com/en-us/windows/apps/desktop/modernize/ui/apply-windows-themes) · [WiX dialog branding](https://docs.firegiant.com/wix3/tutorial/user-interface/ui-wizardry/)

