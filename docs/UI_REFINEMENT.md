# The second black-workspace design pass

The working edit has four visible tracks, a monitor with its own transport, and an Inspector that keeps the selected shot and unfinished field edits across workspace changes. In a new project the Library gives the strongest emphasis to **Import media**. Once footage is present the Library exposes search, view and management controls, and Export regains its primary treatment. The selected shot, caption, field-recording waveform, markers and landscape clips below are generated local test material.

## Installed before and after

Open either image at full size to inspect the controls. Both columns use the same project, media, selection, playhead and physical Windows window. The actual WebView client measured 1467 × 864 CSS pixels at 175% scaling.

| Workflow | Starting PR #33 installation | Refined PR #33 installation |
|---|---|---|
| New project | [![Empty before](images/workspace-refinement/before-empty.webp)](images/workspace-refinement/before-empty.webp) | [![Empty after](images/workspace-refinement/after-empty.webp)](images/workspace-refinement/after-empty.webp) |
| Editing a captioned sequence | [![Edit before](images/workspace-refinement/before-edit.webp)](images/workspace-refinement/before-edit.webp) | [![Edit after](images/workspace-refinement/after-edit.webp)](images/workspace-refinement/after-edit.webp) |

At this window size the old fourth track ended at y=889, below the timeline viewport bottom at y=828. The new fourth track ends at y=791 within the viewport bottom at y=829. Default tracks are 56 CSS pixels high. Users can resize them, and previously saved heights take precedence. In the baseline capture the audio track had a blank strip even after the waveform cache had been generated. The ready job now supplies the waveform version to the mounted clip. The installed music strip contained 23,207 waveform-colored pixels. Both track types keep their own colors.

| What to inspect | Installed view |
|---|---|
| Canvas and frame rate together, duration and storage separately | [Project Inspector](images/workspace-refinement/project.webp) |
| Selected shot, grade and available technical controls | [Color workspace](images/workspace-refinement/color.webp) |
| Track mastering and final mix | [Audio workspace](images/workspace-refinement/audio.webp) |
| Output settings after encoder discovery | [Export setup](images/workspace-refinement/export.webp) |
| Caption draft restored with its original text range | [Caption Inspector](images/workspace-refinement/caption-draft.webp) |
| Constrained physical window with scrollable controls | [Minimum window](images/workspace-refinement/minimum.webp) |
| Searching and managing removed assets | [No matches](images/workspace-refinement/filtered-library.webp) · [Removed items](images/workspace-refinement/removed-library.webp) |
| Placement, trimming and project navigation | [Source monitor](images/workspace-refinement/source.webp) · [Trim interaction](images/workspace-refinement/trim.webp) · [Project switcher](images/workspace-refinement/switcher.webp) |
| A decision that can change the project | [AI approval](images/workspace-refinement/approval.webp) |
| Recovery outside the WebView | [Native recovery](images/workspace-refinement/native-recovery.webp) |

## Interaction and evidence corrections

- The original primary focus rail changed the light button edge by 1.18:1. The replacement shows 16.28:1 on both sampled edges of both installed actions. The interior rails stay within the control's clipping rectangle. Keyboard focus returned after dismissal. Forced colors and reduced motion were exercised using WebView emulation. [Command bar before](images/workspace-refinement/before-export-focus.webp) · [Command bar after](images/workspace-refinement/export-focus.webp) · [Dialog before](images/workspace-refinement/before-dialog-focus.webp) · [Dialog after](images/workspace-refinement/dialog-focus.webp)
- Unavailable buttons keep their disabled attribute, quiet fill and foreground when hovered or pressed. The installed test held and released the actual encoder-discovery response to exercise the pending action. It also checked disabled preview recommendations, AI approval and motion analysis. [Loading encoders](images/workspace-refinement/export-busy-disabled.webp) · [Recommendation](images/workspace-refinement/recommendation-disabled.webp) · [Approval](images/workspace-refinement/approve-disabled.webp) · [Analysis](images/workspace-refinement/motion-disabled.webp)
- The tracking dialog uses a hollow light and dark outline. Selection was within 0.44 CSS pixels of the requested normalized point in each quadrant. Switching operation hid the point, and cancellation preserved the sequence. Each detail below comes from an actual selection over decoded chart video. [Tracking dialog](images/workspace-refinement/tracking-dialog.webp)

| Luminance under the point | Before | After |
|---|---|---|
| Black | ![Before black](images/workspace-refinement/before-target-black.webp) | ![After black](images/workspace-refinement/target-black.webp) |
| White (the starting marker was invisible and its crop is solid white) | ![Before white](images/workspace-refinement/before-target-white.webp) | ![After white](images/workspace-refinement/target-white.webp) |
| Gray | ![Before gray](images/workspace-refinement/before-target-gray.webp) | ![After gray](images/workspace-refinement/target-gray.webp) |
| Pattern | ![Before checker](images/workspace-refinement/before-target-pattern.webp) | ![After checker](images/workspace-refinement/target-pattern.webp) |

The earlier installer image consisted entirely of RGB 240 gray. The original interaction had reached the Welcome dialog, but its capture did not show the artwork. The capture now waits for the dark artwork rail, colored logo, white text area and painted foreground, checks its own window, then exercises Cancel. The old gallery path contains a fresh capture from the exact earlier MSI. Windows supplies the wizard controls, title bar and taskbar. [Earlier MSI recapture](images/black-workspace/installer.webp) · [Refined MSI](images/workspace-refinement/installer.webp)

The first refinement MSI passed the four native-disabled action checks. An additional installed check of **Edit → Duplicate** found that its transparent background still changed to the enabled hover fill under the pointer. Accessible menus keep unavailable actions focusable so users can read the reason. The correction retains focus and the command guard while keeping the unavailable background steady on hover and press. The final check also exercises Paste in the timeline context menu. [Duplicate](images/workspace-refinement/duplicate-disabled.webp) · [Paste](images/workspace-refinement/paste-disabled.webp)

## Reproduction and identities

- Tested source `3eceecf61fec8523e52413660204445f1e1b6460`. The 287,140,224-byte per-user development MSI is `VlogCraft-Studio-3.6.0-Workspace-Refinement-3eceecf6-x64.msi`. SHA-256 `1e245bdeca07054080df646e70efe3319917e059d01c693052b74388aa834f7e`. Installed EXE `09ed3d0f00fe31c2f0a25bbc3ae3fc1de0d81fdb3a55d92029cb90d4ea6d3d24`. Bundled FFmpeg `589e50b766d251afdf181dd664d40bd94407e200b019989fd7468c7d118a28d0`.
- Starting branch checkpoint `ea97108802de446c13813a622bae3cb9aa12ae25`, installed application source `384eeb2c9113f273a5f1b7a2914e957576ab06c4`.
- Starting MSI SHA-256 `72ec043f0702d3f48ce2670d0015da7296c28c4a39916a4d27e87f5e63becb66`. Installed EXE `370dedd71fc0b75cc127722e2dc30f38a8766640e51f45e0ff7c153fdbdd1785`.
- Intermediate application `d139334f5bd43749aad83e90ade25785d5bd2058`, MSI SHA-256 `d49cc4711969c49d081494f94a782dceaeb17da8883ab35b65426fa728af1973`. Its three resource pairs and masked-Inspector diagnostic are preserved with that identity. The unavailable-menu defect required a new build for final acceptance. [Intermediate resource observations](benchmarks/workspace-refinement-interim.json)
- Reproduce the visual checkpoints with `tests/windows_refinement_scene.py` and `tests/windows_refinement_controls.py`. Use a new result directory for every installed session. The synthetic footage, temporary projects and local paths stay outside the published record. The gallery uses lossless WebP checked against captured RGB pixels.

## Resource comparison

The immediate control was the installed PR #33 starting application. The earlier PR #32 comparison measured approximately 287 MiB more settled private allocation on PR #33, mostly in the WebView GPU process, after three seconds of natural idle. The earlier equivalent-sRGB trial is retained. [Original measurements and limitations](UI_QUALIFICATION.md#responsiveness-and-resource-use)

Each arm used a fresh installed editor session, private preferences, the same six generated source slates, a 36-shot video track, linked timeline content, two markers, the same selected clip, WebView runtime, native window and physical display. In each session Color, Audio and Edit ran in that order twelve times. Snapshots distinguish cold launch from the populated timeline, each first workspace, cycles two, six and twelve, then three and sixty seconds of natural idle. The timings include every first switch. “Visible” is the interval to the second WebView animation-frame callback. Physical display scanout and native video throughput were outside this test. The diagnostic used the same mounted Inspector logic with its children hidden in both builds. Normal comparisons used all shipped controls. Per-role allocations are Windows process private bytes. Working set includes shared pages; GPU-process private bytes do not measure dedicated VRAM.

The earlier baseline scene observer waited for an interactive-only frame in a composited caption view. A first focus observer did not reliably establish keyboard modality. A diagnostic-only first attempt finished its timing loop and then timed out clicking an Inspector kept hidden for the screenshot. The observers were corrected before accepting their respective evidence. The first implementation of the waveform check also caught a visible clip that still had no waveform ink. It was corrected before the candidate MSI was built.

### As-shipped installed sessions

| Pair / build | Cold launch s | Sync p50 ms | Sync max ms | Visible p50 ms | Visible max ms | 60 s private MiB | 60 s working set MiB | 60 s GPU private MiB | 60 s renderer private MiB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 starting | 5.19 | 11.45 | 15.00 | 27.05 | 37.80 | 1125.8 | 640.7 | 175.8 | 55.6 |
| 1 refined | 4.53 | 10.70 | 16.20 | 26.15 | 59.30 | 1100.7 | 610.0 | 145.3 | 60.9 |
| 2 starting | 5.22 | 10.00 | 13.90 | 24.35 | 37.80 | 1127.8 | 642.8 | 177.3 | 57.3 |
| 2 refined | 2.79 | 13.10 | 25.90 | 29.60 | 53.20 | 1116.8 | 623.3 | 147.9 | 73.9 |
| 3 starting | 2.43 | 8.00 | 10.70 | 21.70 | 24.50 | 1142.3 | 648.6 | 179.1 | 69.8 |
| 3 refined | 4.41 | 11.10 | 18.10 | 25.50 | 38.80 | 1099.3 | 608.1 | 144.4 | 60.0 |

### Process and WebView variation across the three pairs

| Stage | Private MiB, starting / refined | GPU private MiB, starting / refined | Renderer private MiB, starting / refined | JS used MiB, starting / refined | Documents, starting / refined | DOM nodes, starting / refined | Listeners, starting / refined |
| --- | --- | --- | --- | --- | --- | --- | --- |
| cold | 1249–1300 / 1279–1281 | 331–381 / 358–360 | 34–37 / 35–37 | 2.5–2.5 / 2.5–2.5 | 4–4 / 4–4 | 2181–2181 / 2244–2244 | 208–208 / 208–208 |
| post_import | 1439–1594 / 1477–1510 | 492–641 / 521–563 | 52–61 / 54–62 | 2.9–3.2 / 3.0–3.4 | 2–4 / 2–4 | 6857–10873 / 5490–9733 | 840–1387 / 563–1013 |
| first_color | 1526–1667 / 1483–1513 | 578–712 / 525–565 | 53–63 / 54–64 | 3.0–3.3 / 3.1–3.5 | 2–4 / 2–4 | 7517–11533 / 5512–9755 | 929–1476 / 563–1013 |
| first_audio | 1562–1688 / 1557–1619 | 612–731 / 608–669 | 54–64 / 55–65 | 3.0–3.4 / 3.2–3.6 | 2–4 / 2–4 | 8002–12018 / 6046–10289 | 959–1506 / 590–1040 |
| first_edit | 1662–1745 / 1627–1667 | 711–787 / 676–705 | 55–65 / 57–68 | 3.1–3.4 / 3.2–3.7 | 2–4 / 2–4 | 8239–12255 / 6702–10945 | 965–1512 / 651–1101 |
| cycles_2 | 1665–1749 / 1638–1671 | 711–787 / 684–705 | 59–69 / 61–71 | 3.2–3.5 / 3.4–3.9 | 2–4 / 2–4 | 9624–13640 / 7914–12157 | 1090–1637 / 739–1189 |
| cycles_6 | 1672–1764 / 1654–1692 | 711–787 / 696–713 | 64–83 / 62–88 | 2.6–3.9 / 2.8–4.5 | 2–4 / 2–4 | 2724–19180 / 4954–17005 | 248–2137 / 417–1541 |
| cycles_12 | 1674–1761 / 1664–1716 | 710–762 / 694–712 | 68–104 / 73–112 | 3.0–4.4 / 2.6–2.9 | 2–4 / 2–2 | 10783–27490 / 3196–11595 | 992–2887 / 302–940 |
| idle_3s | 1670–1734 / 1658–1710 | 705–736 / 689–707 | 69–104 / 73–112 | 3.1–4.4 / 2.6–2.9 | 2–4 / 2–2 | 10785–27492 / 3196–11595 | 992–2887 / 302–940 |
| idle_60s | 1126–1142 / 1099–1117 | 176–179 / 144–148 | 56–70 / 60–74 | 2.6–2.7 / 2.7–2.7 | 2–2 / 2–2 | 2744–2751 / 3195–3195 | 248–248 / 302–302 |

The paired changes in total private allocation at sixty seconds were -25.0 MiB, -11.0 MiB, -43.0 MiB. The starting and refined sessions had 4 and 36 visible Inspector controls at that point. All three raw comparisons, with all 36 switches per arm and each process role, are in the [numeric receipt](benchmarks/workspace-refinement.json).

### Separate diagnostic with zero visible Inspector controls

| Build | Sync median / max ms | Visible median / max ms | 3 s / 60 s GPU private MiB | 60 s tree private MiB | 60 s renderer private MiB | 60 s nodes / listeners |
| --- | --- | --- | --- | --- | --- | --- |
| Starting | 9.65 / 17.50 | 24.55 / 34.90 | 652.0 / 173.6 | 1136.3 | 68.4 | 2747 / 250 |
| Refined | 10.35 / 16.10 | 24.45 / 40.60 | 654.9 / 138.8 | 1109.4 | 76.4 | 3198 / 304 |

### Interpretation

The refined workspace used fewer tree private bytes and a smaller working set in every pair after a minute of ordinary idle. The GPU process accounts for much of the difference. Its private allocation was already high after two cycles, moved relatively little through cycle twelve, then fell by hundreds of MiB during the longer idle in both versions. Live document counts returned to two. The refined editor settled at 3,195 DOM nodes and 302 listeners with 36 visible Inspector controls. The starting editor settled at 2,744–2,751 nodes and 248 listeners with four visible controls. Renderer private memory varied independently of the GPU step. One minute establishes that a substantial part of the observed allocation fell naturally on this host. It cannot establish a long-session ceiling or identify a driver cause.

Editing a clip now retains bounded field values and view state. An unchanged Inspector render returns early. A workspace change with the same markup moves existing groups and preserves their event bindings. The unit checks exercise node identity, draft invalidation, focus, scroll and selection. Both builds still perform work when the Inspector contents actually change.

Two of three pairs had slower refined median switches. All three had slower worst cases. In the zero-visible-control diagnostic the median to the second animation frame was 24.55 ms starting and 24.45 ms refined, with maxima of 34.90 and 40.60 ms. Hiding the contents changes paint and leaves the render handlers active. One diagnostic pair cannot assign the entire timing change to Inspector paint. Keep the higher tails and earlier PR #32 allocation finding open. No cache limit, source-resolution reduction or forced collection was used.

## Installed editing and delivery

The separate Development installation ran on Windows 11 Pro 26H2 build 26300.10075, Ryzen AI 9 HX 370, integrated Radeon 890M driver 32.0.32029.2010 and a 2880 × 1800 display. The physical window DPI was 168. The host minimum request of 960 × 640 produced a 947 × 604 CSS-pixel client. Its timeline had 73 CSS pixels of vertical scroll range and the last track could be scrolled fully into view. Resolutions of 1366 × 768, 1920 × 1080 and 2560 × 1440 were separate WebView viewport overrides.

| Installed path | Observed result |
|---|---|
| Import, removal and switching | Native link and project copy, local dialogs, cancellation and switching passed. The 33-asset Library checked search, keyboard clear with restored focus, in-use refusal, removal, restoration and thumbnail recreation. Mixing embedded or separated camera audio produced identical 38,400 decoded PCM bytes. |
| Timeline, history and shortcuts | A 32-asset sequence passed a 600-frame pointer trim, live guide, Undo/Redo, portrait/custom reopen and preserved transforms. The separate linked-clipboard, marker and shortcut edit exported 120 pictures and 192,192 mono samples. |
| Captions and Inspector drafts | The caption exercise delivered 291 pictures and 466,066 audio samples with matching decoded AAC and at least 42.51 dB Reference PSNR. A separate installed draft retained its text and caret selection through Audio and Edit while the project and Undo/Redo signatures stayed identical. Custom canvas dimensions also survived workspace switching before Apply. |
| Grading and mastering | Legacy SDR grading delivered 285 pictures and 456,456 samples per channel. Managed luminance draft and saved neutral patches measured 117 and 93 respectively. The composited comparison measured 56.36 dB with zero patch error. Unsupported native grading remained refused. The existing clip, track and final-mix mastering exercise passed. |
| Export | Regular 3840 × 2160 at 60 fps HEVC AMF export decoded 324 pictures, with 5.4 seconds each of audio and video. A separate HDR10+ checkpoint exercise cancelled, reopened and verified the twelve-picture output at minimum 66.566 dB and 9,600 samples per channel. |
| Native preview and recovery | The child window matched the measured monitor rectangle within zero physical pixels across seven checks covering resizing, maximizing, restoration, workspace switches and dialog dismissal. Renderer and browser fault injection preserved the durable draft and Undo/Redo. The recovery budget, native Retry, navigation guard and stale-save rejection passed. |

The large-file native-drop fixture measured 4,832,149,891 bytes. Its last video packet starts at byte 4,832,139,194. The first run linked and sought the original, then exceeded the twenty-second close timeout. It returned exit code 1 and the test job released its remaining host and seven WebView processes. The first run did not capture the dialog. On the instrumented repeat, the proxy job was still rendering and the owned Windows dialog asked “Stop active jobs and close this project?” The observer clicked its OK button. The editor closed normally, with zero forced members. The complete file hash matched before and after the late original-backed seek, the copy directory stayed empty and a late picture decoded identically to the compact reference. The sparse MP4 exercises the 64-bit offset boundary. Sustained reading of gigabytes of compressed payload retains its separate qualification.

The final application passed 101 JavaScript tests and 490 backend tests in 259.123 seconds. All 490 passed again in 320.515 seconds with the external Python socket guard active. The guard logged 55 blocked external resolutions and 54 startup self-test completions. Its log records event types only. It cannot attribute the extra blocked resolution. All 40 final installed-session ownership receipts and 24 intermediate/pilot receipts reported zero remaining owned processes, zero unrelated processes targeted and zero new visible terminals at cleanup. The failed first drop is included in those counts. The separately rehashed original from that attempt matched the successful file's SHA-256 as well.

The final Development MSI was removed after testing. The pre-existing Development MSI was then restored to its original product and EXE identity. The daily PR #26 product, executable, shortcuts and MSI were verified separately, and all eight protected file hashes matched. [Installed checks, timings, cleanup and regression receipts](benchmarks/workspace-refinement-verification.json)

## Open qualification

Owner aesthetic review is pending. Additional physical display scales, physical high-contrast settings, calibrated HDR and assistive-technology review retain their own gates. Broader managed RGB/LUT follows this design pass. The current managed luminance and legacy creative SDR routes retain their published admission restrictions. The canonical roadmap records Log/HLG, audio limitations, sustained export and the deferred Phase 3 campaigns. [Complete roadmap](../TODO.md)
