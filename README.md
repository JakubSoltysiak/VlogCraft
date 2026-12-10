# VlogCraft Studio for Windows

On [development draft #37](https://github.com/JakubSoltysiak/VlogCraft/pull/37), the Composited monitor can show the current picture before preparing playback. Camera and grade tools are offline-capable. The [milestone guide and verification record](docs/RESPONSIVE_STUDIO.md) describes the candidate and its qualification limits. PR #26 remains the daily installation.


Choose **Import media** to link local originals, or **Import a copy** to keep a copy in the project. In a populated edit, **Color** brings the shot’s grade forward and **Audio** opens track mastering and the final mix. The project name opens the switcher. **View** restores the workspace layout. [Installed before and after](docs/UI_REFINEMENT.md) · [Interface guide](docs/UI_DESIGN_SYSTEM.md).

Select a shot and choose **Clip → Color grade…** to adjust curves, blend an embedded LUT and compare the paused frame with the saved grade. [Supported SDR workflow and verification](docs/GRADING_CURVES_AND_LUTS.md).

The editing feature branch adds titles, lower thirds and manually timed captions. [Author captions, import a local subtitle file and export sidecars or burned-in video](docs/TITLES_AND_CAPTIONS.md).

For a Windows source ZIP, extract the whole archive and run `INSTALL_WINDOWS_DEPS.cmd` once, then `START_WINDOWS.cmd`. Setup installs runtime packages in the extracted folder. Subsequent starts work offline. See [English setup](README_EN.md) or [instrukcja po polsku](README_PL.md).


The canonical 3.6 development branch is `codex/studio-3.6.0-unified` ([draft #26](https://github.com/JakubSoltysiak/VlogCraft/pull/26)). It combines the compact workspace, Malta proxy repair and optional HDR10+ exporter. [Installer identity and feature inclusion](docs/DEVELOPMENT_3_6_BASELINE.md) · [Component provenance](docs/DEVELOPMENT_3_6_AUDIT.md). [Before and after at three window sizes](docs/VC_EDIT_002.md#windows-verification).

> **[MASTER TO-DO LIST & PRODUCT ROADMAP](TODO.md)** — shared living backlog for the owner, Codex and ChatGPT. Check priorities and update it with each feature PR.

The separate Phase 3B research branch tests native playback across frequent cuts. It reuses compatible decoders and prepares upcoming sources within a fixed texture budget. On the Radeon workstation, all three 125-second rapid-cut trials delivered every UHD60 sequence frame and audio sample. Three simultaneous UHD layers still stalled in one of three protected runs. [Phase 3B playback report](docs/STUDIO_3_6_0_PHASE3B_PLAYBACK.md) · [Draft PR #21](https://github.com/JakubSoltysiak/VlogCraft/pull/21).

A separate experimental exporter processes short HEVC camera ranges on the Radeon 890M using the actual project's x265 Slow setting. The upright SDR and rotated Main10 PQ trials delivered 4K60 HDR10+ and passed independent decoded-picture and audio checks. Whole-vlog export continues to use the managed reference renderer. [Camera-range measurements](docs/phase3a-camera-range.md) · [Draft PR #22](https://github.com/JakubSoltysiak/VlogCraft/pull/22).

The **P0 HDR color foundation** is a development draft on [PR #8](https://github.com/JakubSoltysiak/VlogCraft/pull/8), stacked on unmerged PR #7. It adds explicit source/working/output color contracts, float32 linear composition and a first supported HDR10 HEVC workflow. Supported operations and measured precision, display, export and recovery limits are in the [color report](docs/HDR_COLOR_FOUNDATION.md). HLG, Samsung Log, HDR10+ authoring, calibrated monitoring and complete HDR effect parity remain unfinished. This is not a stable release or Kenya-project readiness approval.

The preserved **3.4.10 stabilization checkpoint** on [draft PR #7](https://github.com/JakubSoltysiak/VlogCraft/pull/7) includes the verified PCM preparation lock correction and reduced meter allocation churn. Historical long stalls, intermittent underruns and active memory growth remain acceptance blockers. [Measured findings](docs/ROOT_CAUSE_3_4_10.md).

The **3.4.9 development candidate** provides bounded WebView recovery, exact80-state draft/undo restoration, compressed checkpoints, explicit audio-worklet disposal and Windows process cleanup. It is [draft PR #6](https://github.com/JakubSoltysiak/VlogCraft/pull/6), stacked on PR #5. **Qualification remains incomplete:** long playback tails, a diagnostic audio failure and continuing WebView growth block production HDR adoption. [Actual results and every retained failure](docs/RELIABILITY_MEMORY_3_4_9.md), [verification](VERIFICATION.md), [feature matrix](FEATURES.md).

An offline development **QA progress viewer** reads persistent build/qa/status.json without opening another terminal. Double-click tools/qa_status.pyw or run it with the local pythonw interpreter. [Exact commands, counting and heartbeat semantics](docs/QA_PROGRESS.md). It is separate from the production editor.

The earlier 3.4.8 development candidate improves repeated playback consistency while preserving the approved icon in a separate asset commit. [Measured results and remaining gates](docs/PERFORMANCE_CONSISTENCY_3_4_8.md) include every failed attempt. Native preview remains experimental.

Windows 11 x64 development project. The local development installer is **release/VlogCraft-Studio-3.4-x64.msi**, currently version 3.4.9 (experimental development candidate; scoped qualification). The installer adds VlogCraft Studio to the Start menu and offers a desktop shortcut. Python, FFmpeg, FFprobe and OpenCV are bundled. WebView2 is required and was present on the qualification machine. Source and preserved tags are on the public repository, with 3.4 development reviewed in pull request 1. [GitHub repository](https://github.com/JakubSoltysiak/VlogCraft), [development PR](https://github.com/JakubSoltysiak/VlogCraft/pull/1).

## Playback consistency — historical 3.4.8 development

Ten packaged 125-second trials all exceeded **59.5 FPS**: median **59.810**, worst **59.637**, 2–16 skipped sequence frames, exact audio counts and zero underruns. The unchanged 3.4.7 engine reached the target in seven of ten completed trials. The workload uses three original 4K streams, three audio tracks and 1,500 clips at **540p composition**, not full-size 4K presentation. Browser layout/meter work is reduced; a bounded UHD H.264 encoder-worker policy improved the measured short export case without changing codec/quality settings.

The ten-minute retry completed at **59.886 FPS**, 59 skips and zero underruns. Its earlier lost-WebView-target failure is retained alongside the unexplained baseline closure. WebView memory growth, presentation/clock tails, physical audio/display synchronization and longer full-resolution workloads remain gates before HDR integration. Five preview resolutions, real originals, large-file/offline workflow, precision, fallbacks and Windows lifecycle passed their stated checks. The original FFmpeg renderer/default and optional API behavior remain. See [verification](VERIFICATION.md), [feature matrix](FEATURES.md) and [the complete ten-run report](docs/PERFORMANCE_CONSISTENCY_3_4_8.md).

## Workstation refinement — 3.4.7 historical development

Current development continues PR #3 on feature/studio-3.4.7-workstation. Matched 125-second median presentation improved **57.71 → 59.67 FPS** at 540p from three original 4K inputs, with median skips **279 → 28**. The ten-minute case completed at 59.87 distinct FPS with 62 skips and exact audio counts. More decoder/cache memory is used; zero-skip60, acoustic sync and broad production acceptance remain open. [The workstation report](docs/WORKSTATION_OPTIMIZATION_3_4_7.md) records measured hardware/AC/display conditions, baseline variation, deadline scheduling, bounded GPU ring/source-frame caching, explicit preview quality and the permanent performance regression framework. The settings gear runs local hardware/storage diagnostics and proposes a reversible preview resolution. Native remains experimental; dynamic quality and full professional/HDR acceptance remain open.

## Experimental native playback — historical 3.4.6

The **Native GPU · experimental** preview choice integrates original-media libav/D3D11 decoding, bounded float16 composition and a stereo PCM audio clock into the existing Windows editor. The production FFmpeg renderer remains available and the default is unchanged. Supported cuts, transforms and keys use the native path; unsupported effects switch the whole SDR program to the reference compositor. PQ display requires active Windows HDR and never silently tone-maps to SDR.

A 125-second, 1,500-clip, three-original4K/three-audio test completed with exact audio sample count and no underruns, but presented about **57.2 FPS at 540p**, still below 60 FPS. Three private camera recordings supplied additional PTS, precision, orientation and audio checks. Actual HDR display, full effect parity, hour-long/acoustic sync and real device-reset acceptance remain open. See the [3.4.6 integration report](docs/NATIVE_PLAYBACK_3_4_6.md), [verification](VERIFICATION.md) and [feature matrix](FEATURES.md). PRs #1 and #2 stay unmerged drafts; this milestone is [stacked draft PR #3](https://github.com/JakubSoltysiak/VlogCraft/pull/3), not a stable release.

## Architecture investigation — historical 3.4.5

The investigation preserves the editor and PR #1. The [architecture audit](docs/ARCHITECTURE_AUDIT.md), [measured comparisons](docs/ENGINE_BENCHMARKS.md), [decision](docs/ARCHITECTURE_DECISION.md) and [next implementation gates](docs/PERFORMANCE_ROADMAP.md) document the working FFmpeg, MLT and native D3D11 experiments. At that checkpoint native GPU composition was the preferred next slice; 3.4.6 now exposes a limited opt-in preview. Full effect/VFR/audio/HDR parity remains open.

3.4.5 adds a conservative opaque-picture render fastpath, range-dependent persistent preview caching with bounded pending work, and deterministic source-index child shutdown. The matched three-second 4K60 single-stream export improved from 7.326 to 6.101 seconds in the tested fixture; unrelated caption edits reuse unaffected preview ranges. See VERIFICATION.md for exact scope, failures and current package checks. [Reproduction scripts](benchmarks/README.md) use generated media; no private camera files or dependency binaries are published.

Final scoped qualification includes a complete ten-minute generated sequence (1,500 clips/32 distinct sources), decoded long low-resolution export with exact frame/sample counts, two independent >5 GiB native originals and Windows installer retention. Sustained playback averaged 51.76 callbacks/s and still misses 60 FPS. Current source and installed bytes match; detailed evidence and limits are in VERIFICATION.md. The earlier two development PRs remain unmerged drafts.

## Editing

- Drag files from Explorer into the editor to link their original paths. **Link files** opens the native picker. Multiple files are processed with progress and cancellation. The library **+** and browser-only drops create local copies through bounded chunks. There is no application file-size ceiling.
- Open a library item's **Source** monitor to mark a range. **Inspect frame**, **Previous frame**, **Next frame**, **I** and **O** use original presentation timestamps. The out-point excludes the following frame. Place a range using append, insert or overwrite.
- Choose exact sequence rates in project settings, including **24000/1001**, **30000/1001**, **60000/1001** and **120000/1001**, plus integer rates through 120 fps. Timecode uses a non-drop frame counter.
- Ctrl-click clips to select across tracks. **Edit…** provides rolling, slip, slide, selection movement, camera-audio separation and linking, and nesting. Linked timing edits move both partners. Expand a nested sequence to edit its child tracks. Track **⋯** controls naming, color, gain, solo, height and order.
- The inspector contains transforms, fades, directional entrance wipes, chroma key, an ellipse mask, curves, color wheels, SDR cube LUT import and audio controls. Keyframe animation supports position, scale, rotation, opacity, gain, mask radius and primary effect parameters. Motion analysis creates editable source-time keys for point tracking or translation/rotation stabilization.
- **Composited preview** buffers eight-second program ranges through the export compositor and plays one combined audio/video stream. It renders ahead, reuses matching source decoders, cancels obsolete work and limits complete cache files. The default is 540p. Preparation and cache misses can pause playback. Live layers remains the initial interactive mode.
- **Reference** renders an original-backed paused program frame with the export compositor. Paused scopes display that same frame. **Live layers (approx.)** uses browser compositing, automatic 720p proxies, an audio master clock and bounded decoder reuse. Effects and audio processors can differ during interactive playback.
- In a legacy SDR project, select a video or photo and choose **Clip → Color grade…**. Edit curve points or wheel axes numerically, choose an embedded SDR 3D LUT and adjust its strength. Use **Preview draft** and **Compare with saved** to inspect the same paused program frame before applying. **Copy color grade** and **Paste color grade** in the Clip menu reuse the creative preset, curves, wheels, LUT and LUT strength within the project.
- Audio channel strips provide gain, pan, low/high shelves, compression and a master peak meter. Peak normalization and dialogue-track-driven music ducking measure original audio and write editable gain changes. A 48 kHz, 16-bit stereo FLAC preview cache avoids reading an entire video container for each independent audio track.
- **Export film** renders original media to 8-bit SDR MP4 and stereo AAC. The dialog explicitly states PQ/HLG-to-SDR delivery; managed HDR and multichannel export remain unavailable. Select dimensions, exact frame rate, CPU encoder or an accelerator that passes a real local encode probe. Hardware failure automatically retries the corresponding software encoder. The compositor remains CPU-based.

Space toggles playback. Arrow keys step sequence frames. **S** splits. Ctrl+Z and Ctrl+Y undo and redo. Ctrl+D duplicates. Delete removes the selection and Shift+Delete closes its track gap. Ctrl+S saves.

## Projects and privacy

Projects default to %LOCALAPPDATA%\VlogCraft Studio\Projects. Project → New, Open and Save as open independent project windows. Original media stays linked. Keep the project, its .data folder and the referenced media together. Offline media can be relinked.

Schema 2 and 3 projects open in 3.4. Saving uses schema 4 with rational frame/tick coordinates. The first schema-4 save preserves the prior document in a permanent **.v3.bak** file. The ordinary **.bak** keeps the last valid revision for recovery. Older editor versions require the prior-format copy. A failed save reports an error and retains the published revision.

AI Director supports offline review MP4 and multitrack frame packs. Choose the current program frame or let the pack sample the sequence. Its manifest includes every track, nested child, lock, source bound, link and keyframe. Paste the proposal from the review into the editor, preview its exact changes and explicitly approve it. Undo and redo work for approved edits.

The existing optional API connection continues to use its legacy main-track analysis. Core editing and all release tests work offline without a credential. The API action requires the user's explicit invocation and may incur charges. Media sharing through a conversation remains manual.

## Release status and maintenance

Read **FEATURES.md** for implementation and qualification status, **VERIFICATION.md** for measured tests and release blockers, and **ENGINEERING.md** for architecture and continuation work. This remains a development release. Sustained full-quality multitrack playback, managed HDR and professional interchange need further engineering.

Git preserves studio-3.0-original, studio-3.1-verified, studio-3.2-source and studio-3.3-verified. See CONTRIBUTING.md for build/test commands, PUBLICATION_AUDIT.md for the publication review and THIRD_PARTY.md for dependency provenance. No new project redistribution license has been granted. The extracted README_EN.md, README_PL.md and QA_SUMMARY.txt describe the original archive.

Build with Python 3.11 x64, packaging/requirements.txt, FFmpeg/FFprobe 9 and WiX 3.14.1. Run python packaging/build_windows.py --wix <WiX-directory>. The MSI is in release and the self-contained application directory is dist/VlogCraftStudio. Keep its files together.

Automated qualification entry points are unittest discovery in tests, node --test tests/timeline_commands.test.js, tests/windows_workflow.py, tests/windows_release.py, tests/playback_benchmark.py, tests/encoding_benchmark.py and tests/encoder_smoke.py. Their generated media, logs and measurement JSON remain under build/qa.
