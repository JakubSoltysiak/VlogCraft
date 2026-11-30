# VlogCraft 3.6 development baseline

Start subsequent development from `codex/studio-3.6.0-unified` on [draft PR #26](https://github.com/JakubSoltysiak/VlogCraft/pull/26). This is the integration branch for Windows editing, playback and delivery. The PR targets `main` for review. Production approval remains a separate decision. [Git ancestry, patch comparisons, conflict disposition and eventual merge order](DEVELOPMENT_3_6_AUDIT.md) · [Full roadmap](../TODO.md#milestone-roadmap).

## Feature inclusion matrix

“Verified” covers the listed use in the tested Windows environment. “Opt-in” identifies an experimental route. The source and tests below belong to the same integration tree. Historical qualifications are identified separately from the replacement MSI results.

| Capability | Status and scope | Implementation | Evidence |
|---|---|---|---|
| Malta variable-rate portrait playback, original and proxy selection | Verified for the saved edit | `proxy_clock.py`, `web/app.js`, `web/native_preview.js` | `tests/test_proxy_clock.py`, `tests/windows_monitor_paths.py`. Original and Automatic selections checked on disposable project copies. |
| Responsive Media Library, context-aware Delete and Escape | Verified | `web/app.js`, `web/workspace.css` | `tests/windows_library.py`, `tests/windows_editor_workflow.py`. 252-asset Grid/List, in-use rejection, archive/restore, scoped selection. |
| Auto-Append, linked ripple insertion, Undo/Redo and reopen | Verified | `web/app.js`, `web/edit_ops.js`, `editor_preferences.py` | `tests/timeline_commands.test.js`, `tests/windows_editor_workflow.py`. Linked picture/audio move together, independent music holds position. |
| Desktop Project Switcher | Verified | `desktop_projects.py`, `project_history.py`, `web/project_switcher.js` | `tests/test_project_switcher.py`, `tests/windows_project_switcher.py`. Recent/pinned projects, native file dialogs, unsaved decisions and active-export ownership. |
| Seven menus, contextual Inspector and four persisted layouts | Verified on Windows 11 | `web/workspace.js`, `web/workspace.css`, `web/app.js`, `editor_preferences.py` | `tests/windows_workspace.py`, `tests/windows_workspace_commands.py`, `tests/native_geometry.py`. Edit, Color, Audio, Export and fresh-host persistence. [Command mapping and generated screenshots](VC_EDIT_002.md). |
| Windows source ZIP setup and offline launch | Verified on Windows 11 | `INSTALL_WINDOWS_DEPS.cmd`, `START_WINDOWS.cmd`, `packaging/windows-source-setup.ps1`, `packaging/requirements-runtime.txt` | `tests/windows_source_zip.py`. A fresh extraction of the consolidated source installed psutil 7.2.2 in its own interpreter, with no PyInstaller, then served project state offline. The setup entry points match #24. |
| Linked import and missing-source relink | Verified in the scopes below | `server.py`, `web/app.js`, `web/studio.js`, `desktop.py` | `tests/test_studio.py`, `tests/windows_relink.py`. Native dialogs, referenced asset identity, unchanged edit and fresh-process reopen. |
| Existing native preview options and shared-device playback | Opt-in. Functional preview qualified, three-layer performance gate open | `web/native_preview.js`, `native_playback.py`, `native/picture_handoff.h` | `tests/native_geometry.py`, Phase 3B physical comparisons. The offline copy-timing reader is included. The failing fence candidate remains on #21. |
| Optional first-export HDR10+, original-timeline audio, managed fallback | Opt-in accelerators. Default reference renderer retained. Bounded camera/mixed output qualified | `native_project_render.py`, `mixed_project_delivery.py`, `original_timeline_audio.py`, `render_engine.py` | `tests/windows_native_project_export.py`, `tests/test_native_project_render.py`, `tests/windows_export_workflow.py`. [Original-timeline ranges, PCM and matched camera grids](phase3a-original-timeline.md). |
| Restartable export checkpoints and atomic publication | Qualified on measured bounded ranges. Whole-project recovery open | `mixed_project_delivery.py`, `export_jobs.py`, `benchmarks/phase3a_segment_resume.py` | `tests/test_segment_resume.py`, `tests/test_segment_assembly.py`, `tests/test_export_jobs.py`. Completed slots revalidated in fresh processes. The 120- and 600-picture grids keep separate identities. |
| Existing project compatibility, saved history and recovery | Real-project opening, editing and reopen verified. Device-loss and extended-session reliability remain partial | `project_store.py`, `desktop_recovery.py`, `web/recovery.js` | `tests/test_desktop_recovery.py`, `tests/recovery.test.js`, `tests/windows_editor_workflow.py` and [scoped WebView recovery results](RELIABILITY_MEMORY_3_4_9.md). |

## Package identity

The local replacement installer was built from a clean Git archive of `d8ccded729a69de7cea6b11b8f4b6dccc70b7dec` with Python 3.11.9, PyInstaller 6.22.3, FFmpeg 9.0.2 and WiX 3.14.1. Both optional native runtime bundling flags were enabled. The native source is identical to the earlier qualified image. The build checked the hashes of all five compiled native components against the earlier deployed manifest before packaging. Hosted CI separately compiles its own native runtime and installer.

| Local artifact | Identity |
|---|---|
| `VlogCraft-Studio-3.6.0-canonical-d8ccded-x64.msi` | 286,413,399 bytes. SHA-256 `94E4410E642E59B351686FA9E190A4157BB64AEAC49532A49827F60C1DCC185D` |
| Deployed `VlogCraftStudio.exe` | SHA-256 `BD896B0B8831EC3D5F4E15BE70619F514F9208B514198E442FD5B5F47AA82BD6` |
| Native playback worker | SHA-256 `152866B9A0BA6D9B4722E7E567AD1299D8A10A2CBA6CD7B3160117C1178452F3` |
| Native project export worker | SHA-256 `22536EB51E5B62ABB34C03F89A90C0CD8D9F8B74E3CDD32A82C8DC24911094B4` |

The earlier installed image and MSI from `36b4f48` are retained independently. Local acceptance uses a separate Windows Installer administrative deployment to protect the workstation’s registered editor. Desktop application tests launch the executable deployed from the new MSI. Registered install and upgrade evidence belongs to the hosted installer, whose digest is recorded independently. Public binary redistribution still requires the project's dependency-source review.

## Replacement MSI acceptance

The local Windows 11 Pro build 26300 offline regression passed **305 Python tests in 116.257 s**, with zero skips. All **38 JavaScript tests** and **59 bundle assertions** passed. A fresh source ZIP in a folder with a space gave the setup diagnostic, installed runtime dependencies in its own environment and launched successfully offline. [Sanitized local evidence including failed attempts](benchmarks/studio-3.6.0-consolidation.json).

| Physical desktop operation | Observed on the replacement |
|---|---|
| Open, switch, import, relink and reopen | The desktop switcher exercised New/Open/Save As, unsaved decisions, pins, Locate and switching during a 240-picture export. Native media dialogs linked and later relinked a moved generated file. Its asset ID, full persisted timeline including integer source ticks, editable tracks and original bytes all passed independent comparisons across reopening. |
| Edit, persist and play | Two disposable real-project copies passed linked image/camera-audio insertion, a fixed independent soundtrack, undo/redo, reopen, Auto-Append and in-use Delete. The 252-asset library and 3 original/automatic monitor positions passed. |
| Workspaces, menus and native geometry | All four layouts and keyboard commands passed. At physical 175% DPI all four native monitor bounds had zero pixels of error at initial size, after resize and after library collapse. Changing presets preserved the paused picture and native generation. |
| Offline SDR export | HEVC AMF delivered 324 decoded 3840×2160 60/1 pictures in an 8-bit 4:2:0 stream. Both streams ended at 5.4 s and the final audio section decoded. A cancelled Save dialog created no job. |
| Offline HDR10+ and reference fallback | The opt-in first export verified 48 UHD60 Main10 pictures, 48 HDR10+ associations and 38,400 original audio sample positions per channel. Minimum per-picture PSNR was 51.830 dB. Cancelling a separate active native job published no file. Both fallback routes reproduced all 12 control pictures, metadata associations and decoded PCM. |
| Recovery, source safety and shutdown | Fault injection in test-owned WebView hosts recovered draft edits, undo/redo and paused state. Stale saves were rejected, observer detachment preserved the session, and the bounded retry/manual recovery path passed. The before/after hashes matched for all 33 protected project and media files. All 23 observed desktop sessions, including the failed observer attempts, ended with zero surviving owned processes or new visible terminals. |

Two early relink assertions failed in the test observer. The first compared a new in-memory clip with its normalized form. The second compared a v4 serialized clip to its editable form after reopening. The v4 serializer adds authoritative integer frame and source-tick coordinates. The corrected check compares disk to disk and editable state to editable state, for every track and clip, before and after the native relink and on the next launch. Both failed attempts remain in the receipt.

### Registered installation and version upgrade

The Windows Server 2022 package job builds Studio 3.5.7 from its original installed-qualification source at `9eb1160bf8569a277febafc27b01d411eb21c971`. It tests the clean 3.6.0 lifecycle and separately installs 3.5.7 and upgrades it directly to 3.6.0. It checks MSI registration replacement, executable version, both installed shortcut targets, installed bundle contents, and preservation of protected project, backup and settings bytes. The job attaches a sanitized `windows-package-verification` artifact containing the actual versions, ProductCodes, both MSI digests and upgrade assertions. The canonical draft links the head-specific run and artifact. [Windows checks](https://github.com/JakubSoltysiak/VlogCraft/pull/26/checks).

## Qualification boundaries

Phase 3A still requires complete 78,427-picture HDR10+ delivery, whole-project throughput, final cross-scene assembly, resource headroom and recovery. The 37.2–42.5 hour planning scenario extrapolates from measured camera sections. Phase 3B still requires an ordinary three-layer pair meeting all picture and audio gates in both orders before endurance. Phase 3C remains **partially implemented, with full device-loss, resource-pressure and long-session qualification pending**. VC-EDIT-001 and VC-EDIT-002 are qualified within their tested Windows environments.

Planned work includes VC-AUD-011 integrated loudness and speech-aware mixing, calibrated camera Log/HLG and HDR display acceptance, broader professional color/effect workflows and higher-rate playback/delivery. See the [capability matrix](../FEATURES.md) and the [milestone roadmap](../TODO.md#milestone-roadmap).
