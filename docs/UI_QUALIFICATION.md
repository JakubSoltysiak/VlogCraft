# Windows workspace redesign

Draft [PR #33](https://github.com/JakubSoltysiak/VlogCraft/pull/33) is stacked on PR #32 at `aa70e2ea14e183b5006cdd950b41e048aab8e358`. PR #26 remains the daily installation. This page records the UI branch's installed evidence. The [design system](UI_DESIGN_SYSTEM.md) describes the palette, component ownership and ten craftsmanship rules.

## Second design pass

The subsequent refinement compares against this installed application at `384eeb2`. It reorganizes control emphasis, the Library, Inspector and timeline, corrects the actual painted focus and tracking indicators, and measures three fresh build pairs. The original published installer screenshot was a uniform gray frame. The replacement at the original gallery path is a fresh capture from the same starting MSI. The refinement report records the failed evidence and both installer identities. [Second-pass qualification](UI_REFINEMENT.md)

## What moved

The command bar keeps project switching and Export available beside the existing menus. A separate row selects Edit, Color, Audio and Export. The Program Monitor retains its aspect ratio between the resizable Library and Inspector. The timeline groups snapping, insertion and track actions. Follow and zoom stay with the timeline. Color brings the selected shot's grade to the top of the Inspector. Audio opens track mastering and the final mix. Switching workspaces preserves the project, edit history and selected clips.

## Installed Windows gallery

Both Edit captures use the same six generated source slates, selected shot, playhead and 1366 × 768 WebView viewport. The images preserve the installed WebView pixels. The selected slate in the monitor provides a reference for separating interface changes from media changes.

| PR #32 | Redesign |
| --- | --- |
| ![Earlier Edit workspace with six slates and a selected timeline clip](images/black-workspace/before-edit.webp) | ![Redesigned Edit workspace with the same selection, playhead and slates](images/black-workspace/edit.webp) |

| Task | Captures |
| --- | --- |
| Workspace and media | [Audio](images/black-workspace/audio.webp) · [Color](images/black-workspace/color.webp) · [Minimum physical window](images/black-workspace/minimum.webp) · [Empty sequence](images/black-workspace/empty.webp) · [Project Switcher with local paths masked](images/black-workspace/project-switcher.webp) · [Source Monitor](images/black-workspace/source-monitor.webp) |
| Cutting | [Timeline edit dialog](images/black-workspace/editing.webp) · [Selected clip, thumbnail and trim handles](images/black-workspace/clip-detail.webp) · [Trim feedback during a drag](images/black-workspace/trim.webp) · [Markers](images/black-workspace/markers.webp) · [Motion](images/black-workspace/motion.webp) · [Boundary transition](images/black-workspace/transitions.webp) |
| Finishing | [Caption list](images/black-workspace/captions.webp) · [Caption in the monitor](images/black-workspace/caption-monitor.webp) · [Legacy SDR grade](images/black-workspace/legacy-grade.webp) · [Managed grade](images/black-workspace/managed-grade.webp) · [Recoverable preview error](images/black-workspace/preview-error.webp) |
| Commands and decisions | [Shortcut conflict](images/black-workspace/shortcut-conflict.webp) · [Keyboard guide](images/black-workspace/guide.webp) · [Diagnostics](images/black-workspace/diagnostics.webp) · [Explicit AI edit approval](images/black-workspace/approval.webp) |
| Delivery and host | [Export setup](images/black-workspace/delivery.webp) · [Running](images/black-workspace/export-running.webp) · [Complete](images/black-workspace/export-complete.webp) · [Native recovery](images/black-workspace/native-recovery.webp) · [Development installer](images/black-workspace/installer.webp) |

At capture scale, the Library tile inset keeps its image corners inside the card outline. The selected clip has a continuous light border and visible trim handles against its track color. The native fallback uses a separate Windows control that remains available after browser failure. [Library detail](images/black-workspace/library-detail.webp) · [Selected clip detail](images/black-workspace/clip-detail.webp) · [Recovery detail](images/black-workspace/recovery-detail.webp)

## Surface and state coverage

| Surface | Implementation and evidence |
| --- | --- |
| Window, startup and menus | Black WebView startup, system-themed title bar, command menus with keyboard navigation, disabled reasons, focus return, layout reset and resizable panes. Installed tests open all seven menus and restore saved splitter widths and timeline height. |
| Projects | Switcher groups new/open/save-as, search, pins and recent projects. Installed verification covers current project, unsaved save/discard/cancel, native picker cancellation, missing files, Locate and separate project windows. Published switcher captures conceal local paths. |
| Library | Styled Grid/List, search, media type, removed filter, import actions, progress, source, add and relink. Active/restored thumbnail identity, archived entries, waveforms, 33-asset library, removal protection and linked PCM tested. Existing path-based native file drop and streaming copy handlers remain shared. |
| Program / Source | Program transport, original/proxy selectors, resolution, source ranges, placement, scope controls and Reference. Installed checks compare the visible child HWND to the stage rectangle, including resize, workspace, maximize/restore and return from Export. Native and composited route restrictions remain in force. |
| Timeline | Ruler, user track colors, waveform, picture thumbnail, playhead, trim handles, markers, transition badges, missing/hidden/muted/locked states and drag guides. Tests exercise mouse trim, snapping, linked selection, move/ripple, insert/overwrite, split, undo/redo, frame-accurate marker navigation, Copy/Cut/Paste and reopen. |
| Inspector and animation | Clip, project, multi-selection, nested selection, transform/effects, track settings, keyframes and motion use shared fields and focus. Track names support keyboard rename. The animation canvas can remain unallocated while its controls are closed. Motion/transition dialogs retain their existing render semantics. |
| Color | Numeric/pointer curves, wheels, LUT strength/import, grade clipboard, saved/draft comparison and managed luminance share the new dialog and neutral surround. Installed fixtures cover late responses, retry after failure, one-step Apply/Undo, unsupported native routes, legacy SDR output and managed audition. |
| Audio | Volume, fades, EQ, compressor, normalization, ducking, limiter, measurement status and stale/unsupported messages share field and status treatments. The installed mastering study exercises analysis, bypass, linked edits, stale measurements and the manual gain envelope. Existing contributor and channel limits apply. |
| Titles and captions | Title/lower-third Inspector, caption style, list, keyboard navigation, subtitle errors, SRT/VTT controls and burn-in. Installed authoring and delivery checks include Unicode, fractional-rate cue timing, saved state and decoded pictures/audio. |
| Export | Destination, codec and color controls, checkpoint and experimental options, job progress, cancel/resume, failure, completion and folder action. Witness runs use an SDR UHD60 delivery and an independently verified, 12-picture HDR10+ checkpoint export. |
| Settings and secondary tools | Shortcut editor, conflicts, keyboard guide, storage, diagnostics, AI proposals and API settings use the same local chrome. Automation opens diagnostics and storage, checks shortcut conflict/edit/reopen and exercises local proposal decisions. Cloud settings and their existing opt-in behavior remain available. |
| Native recovery and installer | The independent WinForms overlay keeps the project recoverable when WebView2 has failed. Fault injection covers renderer/browser restarts, stale-save rejection, recovery budget and manual Retry. The per-user MSI embeds branded WiX bitmaps and the approved icon. OS pickers, UAC, assistive technology and system theme remain Windows boundaries. |

Default, hover, pressed, selected, focused, checked, disabled, invalid and dragging treatments are shared. Interaction evidence samples representative controls. State coverage does not imply exhaustive traversal of every combination of data, display mode and input device.

## Scope of verification

The host is Windows 11 Pro 26H2 build 26300.10075. Its window DPI is 168, corresponding to 175%. The installed WebView reported a 1467 × 864 CSS-pixel client initially, 1646 × 958 maximized and 947 × 604 at the host minimum. The existing minimum outer-window request is 960 × 640. WebView viewport overrides exercised 1366 × 768, 1920 × 1080 and 2560 × 1440. An additional command-menu check emulated 100%, 125%, 150% and 200% against a 1366 × 768 reference. Those overrides do not represent other physical monitors. Forced colors and reduced motion were exercised using WebView emulation. System-wide display preferences stayed under the owner's control.

The tests use generated slates, picture charts, audio and disposable projects. Window, library and project paths in public screenshots are cropped or masked where needed. Process working-set figures include shared pages. A process-tree sum cannot establish exclusive memory use or a long-term leak. Workspace switch timings include a two-animation-frame wait. They do not measure transport FPS or export throughput.

The first installed candidate passed its bounded media tests but visual review found a closed marker dialog still painted behind other controls. Separate thumbnail URLs also allowed a Library thumbnail to appear while its timeline counterpart was missing or stale. The working inspector performed unnecessary live DOM moves and sampled its animation canvas while collapsed. The follow-up fixes are tracked in the review branch.

## Responsiveness and resource use

The physical comparison used the isolated MSI for each build, separate preferences, the same six generated source images and a timeline with 42 clips. The external timing includes command dispatch, two animation frames and client scheduling. A separate in-page profile recorded 12 Color → Audio → Edit cycles. The warm figures exclude the first two cycles from the summary. Every observation, including warm-up and the first candidate, is in the [measurement data](benchmarks/black-workspace-ui.json).

| Installed measurement | PR #32 | First redesign | Corrected redesign |
| --- | ---: | ---: | ---: |
| Nine externally timed switches, median | 34.70 ms | 42.24 ms | 34.34 ms |
| Slowest externally timed switch | 50.92 ms | 89.81 ms | 66.01 ms |
| Slowest warm in-page switch | 20.3 ms | 25.4 ms | 21.0 ms |
| End-of-scene process-tree working set | 1,089 MiB | 1,306 MiB | 1,227 MiB |
| Separate profile, working set after three seconds idle | 934 MiB | 1,225 MiB | 1,215 MiB |
| Separate profile, private bytes after three seconds idle | 1,431 MiB | 1,728 MiB | 1,718 MiB |

Warm two-frame medians for Color, Audio and Edit were 16.8, 16.7 and 16.65 ms on PR #32 and 17.6, 16.75 and 16.75 ms on the corrected build. Median synchronous switch work rose from 3.05, 2.90 and 3.65 ms to 6.95, 6.00 and 6.65 ms. Selecting Color now opens the selected shot's grade controls and Audio opens track/master controls. The matched scene exercises those shipped behaviors. Hover issued zero network requests in the measured panel traversal.

The corrected build's higher settled private allocation included 718 MiB in the WebView GPU process and 104 MiB in its renderer, compared with 474 and 61 MiB on PR #32. Host private bytes stayed near 830 MiB. GPU-process private bytes reached 776 MiB after two cycles and stayed near that level through cycle twelve before settling. The short run does not establish a long-session leak, memory parity or a transport-performance change.

A diagnostic removed only the shipped OKLCH override from the disposable installed WebView. The sRGB fallback produced a maximum difference of zero RGBA byte values across all 16 palette tokens. Settled private allocation was 1,730 MiB, including 724 MiB in the GPU process. Switching palette notation did not remove the increase. The production package retains the perceptual palette; the higher private allocation is an open resource finding.

## Installed media and recovery checks

The SDR export delivered 324 UHD pictures at 60 fps through HEVC AMF. Both streams were 5.4 seconds. The independent small HDR10+ checkpoint exercise cancelled, reopened in a fresh process and verified all 12 pictures, 9,600 original stereo sample positions per channel and a minimum 66.566 dB picture PSNR. The separate fractional-rate legacy grade test verified 285 pictures, 456,456 samples per channel, old frozen and new grades, and four unchanged input files. Managed draft/saved comparison, unsupported native-route rejection, delayed-response discard and retry passed. These checks cover bounded recipes.

Three injected WebView failures recovered automatically in 2.194, 1.974 and 2.622 seconds. Recovery preserved the unsaved draft, paused state and undo/redo each time. The fourth failure exceeded the automatic retry budget and recovered through the actual native Retry button. The tests also rejected a stale save and blocked disallowed navigation. The seven measured native preview rectangles had zero physical-pixel error in position and size. Representative text pairs measured 8.12–18.10:1, the essential field edge 4.42:1 and keyboard focus 14.43:1.

The installed WebView received a native file drop for a valid 4,832,149,891-byte fragmented MP4 with a sparse padding box. FFprobe located the final video packet at byte 4,832,139,194. FFmpeg decoded the late picture identically to the compact reference. VlogCraft linked the original path, left the project media-copy directory empty and sought the original representation to 1.75 seconds. The complete file hash matched before and after. The test exercises 64-bit addressing and real pictures across the boundary. Sustained reading of 4.5 GiB of compressed camera payload is a separate workload.

The tested application source is `384eeb2c9113f273a5f1b7a2914e957576ab06c4`. Its development MSI SHA-256 is `72ec043f0702d3f48ce2670d0015da7296c28c4a39916a4d27e87f5e63becb66`. Installed EXE SHA-256 is `370dedd71fc0b75cc127722e2dc30f38a8766640e51f45e0ff7c153fdbdd1785`. The [measurement data](benchmarks/black-workspace-ui.json) also identifies the baseline MSI and bundled FFmpeg.

## Startup, recovery and installer appearance

The first startup sampler used Win32 window capture and returned black even for a visible gray calibration patch. Its dark readings were discarded. Direct screen reads returned the expected RGB (200, 200, 200), but sequential per-point reads yielded just two samples during one renderer restart. A single bitmap read of the visible owned window region supplied 26 startup and 11 restart observations. At each observation, 25 points in the central area were checked. At most one startup point was bright and no restart point was bright. The largest interval between successive valid samples was 47 ms at startup and 63 ms at restart. Shorter flashes, other parts of the display and OS transitions remain outside that result. The sample contains no captured desktop imagery.

The final build passed 96 JavaScript tests and 490 Python tests. All 490 Python tests passed a second time with the loopback-only network guard. The installed bundle check matched the expected web assets, runtime, EXE and approved icon. MSI inspection verified its actual 493 × 58 banner and 493 × 312 wizard bitmap against the generated installer artwork. The first interactive installer capture reached the preparation screen and timed out during cancellation. The quiet install and subsequent editor checks succeeded. See the [underlying suite and artwork receipts](benchmarks/black-workspace-ui.json).

The interactive retry found that a Win32 close request hid the ready wizard while its MSI action still waited. The corrected harness invoked the actual Cancel button on the Welcome page, confirmed Yes and closed Finish. Windows Installer returned its expected user-cancel result (1602) and registered no product. The separate quiet installation and removal both succeeded. The installed daily product, shortcuts and MSI matched their original receipt, and all eight protected file hashes matched. The test-owned editor, renderer, FFmpeg and installer clients exited. The Windows Installer service runs under Windows service management.

## Existing qualification boundaries

The PR #31 short-export timing finding remains closed on its documented recipe. PR #32's opt-in managed luminance transform retains its measured UHD rendering cost. Broader managed RGB/LUT, Log/HLG interpretation, calibrated HDR monitoring and sustained long-form export are separate milestones. The remaining audio cold-seek, proxy seam, pause/seek tail, routing and owner-listening gates remain recorded. Phase 3A, 3B and 3C remain partially qualified and deferred. Owner visual acceptance, additional physical DPI configurations and a full accessibility audit with assistive technology are open.
