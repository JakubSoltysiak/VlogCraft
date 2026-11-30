# Experimental integrated Windows editor

## Current development baseline

[Replacement MSI identity, regression and physical acceptance](DEVELOPMENT_3_6_BASELINE.md) · [Branch audit and promotion gates](DEVELOPMENT_3_6_AUDIT.md). The records below describe earlier package revisions.


| Component | Source used for this package |
|---|---|
| Native playback, proxy timing and shared-device default | `11c102f861879c19ae414f183ab66cf2155a0d1e` from #21 |
| HDR10+ mixed delivery and original audio | `625600d59ef12e47a3ddae98d3a384e04eb87b8a` from #22, including independently checked portrait camera verification |
| VC-EDIT-001 | `fddcf9b50c8447819c1e830418b93c77d7e28cb3` from #23 |
| VC-EDIT-002 | `d1e081f97000c528990a3648da1fa2ac7d50dc06` from #25 |
| Windows source bootstrap | `6262d5f143a0285c317eef1a8c5daa12a8c808f3` from #24 |

Both local packaging options are enabled. Native playback and GPU project rendering remain opt-in. The latest Phase 3B recorder/fence experiment failed its ordinary comparison and remains in #21. The integration keeps the earlier native worker shipped in the previously tested editor. The experimental project worker keeps the known strict output verification and FFmpeg fallback. Windows packaging uses the qualified full FFmpeg 9.0.2 tools and WiX 3.14.1.

The integration commits combine the editor and exporter in a separate development branch. The bundle verifier checks packaged Python code from both lines, every web asset, the runtime manifest and the deployed executable. This worktree's generated files stay outside version control. The existing hosted workflow checks installation and packaging. External binary distribution still requires review of the bundled dependencies' corresponding source.

## Local Windows image

The interactive tests used the executable deployed from a clean experimental x64 MSI built at `36b4f484cafbff3fe4cd04335a997e0dec5e429b`. An administrative installation on Windows 11 Pro build 26300 preserved the workstation’s registered editor. The hosted Windows Server 2022 job separately exercises registered installation, uninstall, reinstall, shortcut targets and bundle contents with a protected project sentinel. Its first installation runs on a clean runner. An upgrade from a previously registered older release, Windows 10, and calibrated HDR display acceptance remain open for this candidate.

| Artifact in the local build | SHA-256 |
|---|---|
| x64 MSI, 286,405,207 bytes | `F97B752832EDA00FB39BDA3B152455748D201206F993590AB6279150DFB2EEA1` |
| Deployed VlogCraftStudio.exe | `19AF8034E529F38BBF9A95087CB849BF4451A18F7C9EDAF816A26BD0F0A9722A` |
| Native playback worker | `152866b9a0ba6d9b4722e7e567ad1299d8a10a2cba6cd7b3160117c1178452f3` |
| Native project worker | `22536eb51e5b62abb34c03f89a90c0cd8d9f8b74e3cdd32a82c8dc24911094b4` |
| HDR statistics DLL | `C2FBE31113D6BCD5707DF038761B191099C423631CA59BE810AAC03A0ABEF13A` |

## What the physical acceptance covered

The desktop test sessions used isolated project storage and WebView loopback access. Only generated slates appear in the [workspace screenshot pairs](VC_EDIT_002.md#windows-verification). The workstation’s configured OS scaling was 175 percent. The native video window matched the Program Monitor bounds to zero physical pixels on all four edges at initial size, after resizing, and after collapsing the Media Library. Opening a menu hid that native window and closing it restored the picture. Separately, WebView emulation tested 100, 125, 150 and 200 percent. Screenshot viewport sizes were 1366×768, 1920×1080 and 2560×1440.

| Workflow | Observed result |
|---|---|
| Workspace and Inspector | Menus, disabled reasons, keyboard access and focus, four reversible presets, multiple selection, precise clip groups and fresh-host preference persistence passed. |
| Media Library | 252 generated assets, grid/list and resizer, archive/restore with thumbnail cleanup, selection and in-use source protection passed. Separating camera audio preserved all 38,400 decoded PCM bytes in the comparison. |
| Linked timeline and switcher | A snapped photo at frame 360 moved the linked camera pair to 660 while the independent soundtrack kept its position. Undo, redo and reopen passed. New, Save As, Locate, recent/pinned projects and Save/Discard/Cancel passed. All 240 exported pictures decoded after a project switch during an encode. |
| Real-project picture | Three timeline positions were checked with Automatic and Original selected. The live paused monitor, active playback, Source Monitor, and composited preview returned pictures. Reference checks covered Automatic mode. These checks establish functional monitor routing on the saved edit. The separate Phase 3B three-layer performance gate remains open. |
| First HDR10+ delivery | The mixed 48-picture UHD60 excerpt passed without a comparison file supplied to the editor. All 48 decoded pictures and HDR10+ associations qualified, minimum 51.830 dB against the canonical Main10 raster; 38,400 PCM sample positions per channel. Independent comparison followed publication. A second active native job cancelled without publishing. |
| Original integrity | Pre/post SHA-256 matched for both project documents and their accessible linked files, 33 total. Private hashes, documents, clips, thumbnails and local media paths stay outside Git. |

## Defects retained during integration

The first MSI from `17010f2f3be4625453d7ee84efeae88bc3c30452` exposed a real clip-construction regression. The programmatically assembled camera fixture lost the requested positions and created an invalid native playback plan. The editor correctly reported a fallback, but the test could not qualify native monitor geometry. Restoring the legacy position argument and making the destination track role explicit repaired the multi-cut fixture. The 252-asset test also still looked for a removed width slider and stale card text; it now operates the keyboard-accessible separator and checks the actual selection controls. Both failures are retained as observations of the earlier image.

Two physical fallback exports of an unsupported contrast edit passed. The reference-required and first-export routes each matched all 12 managed pictures, 12 HDR10+ associations and decoded PCM. The supplemental File/Edit/Timeline/View menu session exercised native file dialogs, linked/copy import, undoable edits, audio settings and actual reference/scopes output. Across the nine packaged workflows, 14 isolated host sessions left zero owned processes and zero new visible terminal windows.

Two additional packaged sessions verified Space to open the Clip menu, Enter to activate Trim and source timing, and Edit menu source insertion. With the native worker actually presenting a paused frame, switching through Color, Audio, Export and Edit preserved its generation, sequence picture, playhead, selection, transport and engine. Both sessions closed with zero owned survivors.

The source-matched local loopback-only regression passed 304 Python tests in 121.561 s with zero skips. All 38 Node tests and 59 bundle checks passed. [Sanitized machine-readable results](benchmarks/studio-3.6.0-unified-workspace.json).

The original workspace CI also observed a continuous-preview frame-17 mean RGB error of 7.941 with the acceptance ceiling at 7. The final local suite and five extra clean-process repetitions passed the same fixture and threshold. The cause of the earlier intermittent failure remains open. [Earlier failed run](https://github.com/JakubSoltysiak/VlogCraft/actions/runs/46453081706).

The separate [complete roadmap](../TODO.md#milestone-roadmap) includes export, playback, reliability, display and distribution gates.

## Independent encoder and playback results

After the physical build, export draft #22 published a documentation and measurement update at `f5ec398d25ee15a9c1cfd8a77784c9f47a1009dd`. The integration includes that evidence. Its exporter implementation is identical to the physically tested build. On the same original 600-picture range, one contiguous checkpoint saved 61.425 s through publication against five 120-picture checkpoints on the same implementation. The five-slot master reproduced the archived five-slot master byte for byte. Across different grid sizes the encoded and decoded bytes can differ; each output independently passed picture, timestamp, audio, and HDR10+ verification. [Timing, resource and recovery measurements](phase3a-original-timeline.md#matched-120--and-600-picture-checkpoint-grids).

The independently published playback probe at `0bce25d716ca6fc7710a0bc72e6f3d2ac648cd42` recorded 59.278 distinct FPS, 36 skipped frames and a maximum 372.032 ms active gap for the shared-device control. The fence experiment recorded 43.788 FPS, 945 skips and 648.758 ms. Both ended at frame 3,599 with 2,880,000 audio sample frames and zero underruns. Both missed the ordinary gate. The unified image retains its earlier compatible worker. [Playback report and exact timing evidence](https://github.com/JakubSoltysiak/VlogCraft/blob/0bce25d716ca6fc7710a0bc72e6f3d2ac648cd42/docs/STUDIO_3_6_0_PHASE3B_PLAYBACK.md#fenced-copy-command-reduction-and-timing).
