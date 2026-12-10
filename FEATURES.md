# Professional editing capability matrix

## Responsive studio candidate

| Workflow | Installed evidence and boundary |
| --- | --- |
| First picture and resolution | PR #36 adopted the 960 × 540 PQ camera picture in 141.905 s, build 2 in 4.888 s and build 4 in 4.557 s. The separate grading study adopted a 1280 × 720 picture. Work is deferred to Play. [Picture evidence](docs/RESPONSIVE_STUDIO.md) |
| Progressive playback and exact programme audio | Four-second mastered continuations and lossless original PCM on build 3 removed observed long-play starvation. Build 4 passed standard Original, Proxy and Native and rapid Proxy and Native. Rapid Original failed its strict gate on a valid retry. Its intentional 57 ms pause was followed by 1.54 s of matched audio. See the [transport evidence](docs/RESPONSIVE_STUDIO.md) for subsequent corrections. |
| Foreground demand, cache and ownership | Requests carry project revision, dependency identity and per-view ownership. Source checks cover independent cancellation and exact regeneration after eviction. Build 3 reproduced a redraw/save race. Build 4 passed the installed revision replacement, unsupported-route and empty-project cases. |
| Offline Camera Profiles | Build 3 used the bundled S25 Ultra profile offline, created a user profile and exercised favourites, profile exchange, explicit assignments and reopen. [Installed camera study](docs/CAMERA_MEDIA_LIBRARY.md) |
| Recognition and metadata | Generated high-confidence, conflicting and unknown evidence were exercised. An absent model on each of three real original recordings remained unknown. No identification is inferred from filenames or advertised modes. |
| Media organisation | Build 3 exercised bins, compound smart filters, sorting, clearing and persistence with stable clip identities. |
| Folder, phone and large-file ingest | Linked files, recursive folders, explicit local copies, sparse-copy cancellation and relink exercised. Phone workflow stages a local copy with Explorer. A native OLE drop of a 4,832,149,891-byte file linked the original and decoded a late picture beyond 4 GiB. Build 5 repeated the OLE import beneath a 341-character ordinary Windows path (345 with the extended prefix). A physically connected MTP device remains untested. |
| Capture-tag privacy | Build 3 produced Strip, Retain and Copy MP4s, inspected their tags and matched compressed media packets and clocks. Policies govern container metadata. |
| Stills, colour wheels and animation | Profiled translucent P3 stills and source-clock animation checked independently. Installed authoring included numeric grading, a wheel key at frame 6 and reopen. Existing legacy and managed grades retain their distinct pipelines. |
| Qualifiers and masks | Linear luminance and red-minus-blue ranges combine with an optional feathered/inverted programme-frame ellipse. Installed selection and correction auditions differ as expected. Source tests verify partial coverage and exact alpha. Object tracking is outside this mask. |
| Shot matching and creative presets | Accepted editable proposal reduced chart median distance from 0.1034084 to zero. Build 2 exercised preset save, load, removal, Cancel, Undo/Redo and reopen. Build 5 applied the retained still preset to a video shot. Removing that preset during export preserved all decoded picture and audio bytes. Real scenes can have different subject matter. |
| SDR, HDR10 and HDR10+ | Installed ordinary software delivery passed independent checks on 12 SDR pictures and 24 UHD60 Main10 PQ pictures. All 24 HDR10+ records matched the independent final-picture statistics. Unsupported renderers remain gated. |
| Signed in-app update | Real installed Development builds discovered, verified, restarted and reopened through a controlled signed feed. Multiple windows, corrupt payload, cancellation and pending drafts were exercised. No public release feed was promoted. [Maintenance evidence](docs/WINDOWS_MAINTENANCE.md) |
| Custom Setup, repair and removal | Offline Setup and the registered MSI share exact per-user/channel identity. See [installed lifecycle results and screenshots](docs/WINDOWS_MAINTENANCE.md) for the tested transactions, retained files, display settings and restoration. |
| Physical and owner acceptance | One Windows workstation. Calibrated HDR, additional devices, actual HLG/Log camera footage, owner listening and final visual approval remain open. PR #26 remains Daily. |

## Practical rendering and transport on draft #36

| Capability | Scope and evidence |
| --- | --- |
| General cross-channel steep 3D LUT | Implemented and numerically verified within the original limits on the managed software route. The narrow-canvas fallback remains available. Both matched UHD cross-channel exports and fresh previews improved. Independent installed checks cover HDR10, edited HDR10+ and SDR. |
| Contained-shot and caption composition | Four-plane camera resampling and bounded caption composition preserve the qualified picture. Full-canvas fallback covers transforms and masks. Steep previews and a six-second camera sequence are independently compared with PR #35. |
| Audio preparation and transport | PCM partition reuse, exact retained preview windows and superseded preparation cancellation are implemented. The installed 65-contributor edit and delivery passed. Strict Proxy and rapid-command Windows output gates and owner listening remain open. |
| Editing and resource ownership | Installed testing covers stale Reference requests, final-range reuse, cache eviction and regeneration, terminal cleanup and edited-project recovery. The 14-cycle workload returned resources on close. Audio and Color missed the first control's workspace timing limit on the final MSI. |

[Paired Windows measurements, rejected experiments and remaining gates](docs/PRACTICAL_RENDERING.md).


| Integrated development capability | Current verification |
|---|---|
| Integrated editing stabilization, draft #35 | Explicit HLG reference-display and Samsung Log scene normalization, managed grade evaluation, bounded sequential original-audio mixing, keyboard workspace navigation, truthful Program Monitor states, rotated SDR edge coverage and deep export publication. [Measured scope, installed verification and limitations](docs/EDIT_STABILITY.md). |
| OLED-black editor workspace | Edit, Color, Audio and Export share contextual actions, compact Inspector groups with draft restoration, a four-track default layout, versioned waveforms and visible focus and motion targets. Owner visual review, other physical display configurations and long-session resource attribution remain open. [Installed before and after and resource comparison](docs/UI_REFINEMENT.md) · [Earlier workflow matrix](docs/UI_QUALIFICATION.md). |
| Practical creative SDR grading | Installed Windows checks passed numeric/pointer RGB and Master curves, keyboard color wheels, per-channel and creative reset, embedded LUT import/strength, saved/draft Reference comparison and project-local grade paste. Accurate routes use original-backed Reference, eligible Composited rendering and regular legacy SDR export. Managed workflows use separately versioned luminance and RGB/LUT stages. Calibrated presentation remains open. [Grading guide and evidence](docs/GRADING_CURVES_AND_LUTS.md) |
| Titles and manual captions | Installed Windows development editor passed authoring, SRT/plain WebVTT round trips, cache invalidation, SDR and bounded UHD60 HDR10+ burn-in. One flat caption lane, English and Polish, explicit tone-mapped HDR monitoring. Rich subtitles and embedded tracks remain open. [Workflow and measurements](docs/TITLES_AND_CAPTIONS.md) |
| Audio mastering | Implemented on draft #29 for flat mono/stereo sequences. Clip and track LUFS, clip compressor, frozen activity ducking and final true-peak protection use original-timeline audio. A 124.124-second edit passed exact PCM and bounded SDR/HDR10+ delivery checks. The #29 baseline used a cumulative 64-contributor limit. Draft #35 partitions sequential contributions and retains a simultaneous resource boundary. Installed output tests retain open proxy seam and buffered transport-tail findings. [Audio workspace guide](docs/AUDIO_MASTERING.md) and [verification record](VERIFICATION.md). |
| Managed luminance curve v1 | Installed authoring, Reference and Composited monitoring, ordinary managed SDR, HDR10 and short ordinary HDR10+ Edited Master verification. CPU per-pixel cost limits UHD throughput. [Transform and measured scope](docs/MANAGED_CREATIVE_COLOR.md). |
| Project timeline markers | Implemented and tested in the editing-tools development package. Absolute integer ticks, a zoom-aware ruler, editable list, marker navigation, undo/redo, save/reopen and recovery coverage. |
| Same-project clip clipboard | Implemented and tested for supported video, photo, audio, title and linked selections. Placement validates locks, routes, source handles, collisions and transition associations. Nested selections and partial transition or caption associations are rejected. |
| Configurable keyboard shortcuts | Implemented and tested. Searchable Help settings cover workspace commands, conflict detection, clear/reset, per-user persistence and effective menu/guide labels. Input controls, menus and Source Monitor retain their local keyboard behavior. [Commands and defaults](docs/EDITING_TOOLS.md). |
| Overlap camera encoding and the independent reference raster | Opt-in for eligible restartable HDR10+ exports with adequate memory. Verified identical 127- and 240-picture masters, independent HDR10+ and original audio. Unsupported slots retain the sequential route. [Measurements](docs/phase3-upstream-convergence.md) |
| Resume an interrupted checkpoint export | The first durable status contains the job ID. A fresh installed editor recovered an older interrupted receipt, resumed a cancelled managed-effect export and reused an accepted original-camera checkpoint. One earlier Cancel visibility failure remains in the qualification record. [Installed regression and recovery](docs/phase3-upstream-convergence.md#installed-checkpoint-regression) |
| WebView recovery and response listeners | Obsolete ready/navigation callbacks are generation-checked. A recovered Export dialog can reconnect to the active job. Studio scopes response subscriptions to consumers and retains request interception. Sustained memory and physical device-loss qualification remain open. [Implementation and resource comparisons](docs/phase3-upstream-convergence.md) |
| Restartable edited UHD60 HDR10+ master | The normal export job repaired and joined both original camera intervals, then reused their checkpoints across two cancellations and fresh server processes. Every final picture and its metadata passed. The full vlog remains unrendered. |
| Checkpoint x265 pool | Implemented and physically tested at two and eight workers. Eight reduced cold 127-picture repair-heavy publication from 548.088 s to 424.391 s. For the 240-picture camera excerpt with zero repairs, two workers took 356.432 s and eight took 409.033 s. The default is two. |
| Windows worker ownership | Partially qualified. Editor-owned preview, export, metadata, analysis and proxy processes use creation-time Job Objects. Finite release, abrupt parent exit and installed WebView recovery passed. Long-session stability and device-loss qualification remain open. |
| Original audio verification | A fresh AAC encode from the independent stereo PCM archive matched the original 127-picture delivery, including priming, packet hashes, presented samples and endpoint. |
| Stationary photographs in original-timeline HDR checkpoints | The six-picture photo tail and seven-picture camera join exported in 36.494 s versus 176.073 s with identical MP4 bytes. Animated opacity kept the full managed graph in a separate raster regression. |
| Ordinary native preview | Exact source pictures and a first-order short timing pass on the high-resolution timer candidate. The reverse order fell to 58.663 FPS with 53 skips and a 541.073 ms gap. |
| Windows publication recovery | Local NTFS tests cover abrupt process death on both sides of replacement, denial, corruption and long paths. Remote shares, sudden power loss and physical GPU removal remain open. |

[Current measurements and open gates](docs/phase3-late-convergence.md) · [Previous integrated receipts and development-package scope](docs/phase3-convergence-qualification.md).

| Convergence candidate | Status | Verified scope |
| --- | --- | --- |
| Original-camera HDR10+ audit | Tested subset | A 332-picture camera/photograph join, an independently verified 127-picture installed repair and a restartable 134-picture extension passed. The 127-picture delivery carried 127 HDR10+ records and 101,600 original stereo sample positions per channel. Full-length delivery remains open. |
| Native playback | Partial | A warm-surface candidate passed timing and failed duplicate-PTS picture identity. The packet-bound correction restored exact NV12/P010 readbacks. The current timer worker passed its forward order and failed its reverse with a 541.073 ms active gap. Package repeatability and endurance remain open. |
| Cache, PCM and WebView release | Tested subset | Real Windows tests cover long-path cache publication, superseded native starts, PCM release, export child cancellation and retry, scratch rollback and confirmed WebView close. Physical device recovery and long-session qualification remain open. |

[Measurements and rollback package](docs/PHASE_3_CONVERGENCE.md).


The [3.6 baseline inclusion matrix](docs/DEVELOPMENT_3_6_BASELINE.md#feature-inclusion-matrix) maps the integrated capabilities to implementation, tests and use restrictions.

Tested means the specific check in VERIFICATION.md passed. Implemented means code is available with further acceptance coverage needed. Partial identifies implemented behavior with material gaps. Missing identifies an unavailable capability. A test result qualifies its fixture and environment.

| 3.6.0 timeline quality-of-life | Status | Verified scope and remaining limits |
|---|---|---|
| Professional workspace | Tested on Windows 11 | Seven menus, four persisted layouts, contextual Inspector, panel resizing and native Program Monitor alignment. WebView tests covered three resolutions and four emulated scale factors. Physical DPI qualification covers 175%. [Workspace evidence](docs/UNIFIED_WINDOWS.md). |
| Desktop project switching | Tested on Windows | Recent/pinned projects, native file pickers, missing-file location, unsaved decisions and protecting an active export passed in the offline MSI image. [Physical qualification](docs/VC_EDIT_001.md#packaged-windows-qualification). |
| Media Library selection and responsive browsing | Tested subset | Focus-scoped Delete and Escape, in-use safeguards, undoable archive/restore, adaptive square tiles, compact List and keyboard/pointer resizing. Edge browser and source Windows WebView2 checks. |
| Auto-Append Media and linked ripple insertion | Tested subset | Explicit Source Monitor placement, snapped library drops with matching preview, atomic linked video/audio movement or splits, fixed unrelated tracks, one-step Undo/Redo and user preference persistence. A source Windows session passed the saved-project workflow. [Editing and qualification](docs/VC_EDIT_001.md). |

| 3.6.0 Phase 3B editing transport | Status | Verified scope and remaining limits |
|---|---|---|
| Independent GPU picture queues | Experimental | Exact NV12/P010, bounded retirement, seek fencing and independent preparation passed. The earlier three-layer measurement in the linked handoff study reached 43.860 FPS with 947 skips and a 660.611 ms maximum gap after protecting outgoing frames. Production playback still uses the shared device. [Physical trials](docs/STUDIO_3_6_0_PHASE3B_PLAYBACK.md#exact-incoming-picture-after-a-backward-cut). |
| Native timeline ruler | Tested subset | Coalesced transient seeks, exact released frame, a single committed recovery checkpoint and PCM preparation, and no stale playhead movement on the tested ruler drag. The final matched ruler repeat improved release-to-picture latency. Cold seek latency and broader workloads remain under qualification. |
| Native source handoff | Tested subset | Reuses compatible decoders across cuts. An independent four-source Windows fixture verified source identity on the visible surface, held VFR timestamps, bounded queues, exact PCM and cancellation. The packaged timestamp check verified 117 layer/frame selections across backward cuts, including seek and shutdown while preparation was pending. Two of three 60-second three-layer runs met all timing gates. |
| Interactive priority during proxy generation | Implemented | Windows proxy FFmpeg starts below normal priority. Installed Live Layers controls measure active proxy contention and still use original media. Longer proxy concurrency, completed-proxy playback and HDR source coverage remain open. |
| Native UHD60 playback and editing memory | Qualification open | Short packaged playback with exact PCM passed on the generated tracks. Visible multitrack presentation can still stall under load. Paired 150-second editing showed natural reclaim and zero observed underruns. Longer editing memory, physical recovery and production acceptance remain open. |

| 3.6.0 Phase 3A GPU export | Status | Verified scope and remaining limits |
|---|---|---|
| Full-master GPU plus bounded GOP repair | Tested subset | Isolated 300-picture dissolve repaired with the unchanged reference settings. Final candidate passed all pictures, timestamps, audio samples, and HDR10+ associations. Whole-project fallback remains available. |
| First export with independent verification | Experimental | Short Radeon 890M UHD60 straight cuts using the qualified SDR/PQ sources and Ultrafast CRF 15. All clock and audio checks and selected visual checks. Full offline comparisons cover the tested fixtures. Other supported editing operations require full-master verification or FFmpeg. |
| Actual HEVC camera-range first export | Tested experimental subset | Upright BT.709 HEVC SDR and a cut between rotated Main10 PQ trims at the saved Slow CRF 20 profile passed full independent comparisons on the Radeon 890M. An injected device removal delivered the managed fallback. Admission is through the local qualification CLI, with at most two opaque straight-cut clips and 120 frames. [Real range results](docs/phase3a-camera-range.md). |
| Indexed camera decode with reference quantization | Tested experimental subset | Neutral opaque UHD60 camera qualification. The 600-picture cut and the six-span 3,600-picture camera minute matched every coded and decoded picture, HDR10+ record and PCM sample on Radeon 890M. The minute covers rotated PQ, upright SDR and six EOF holds. Development CLI with exact source and independent all-picture checks. See the separate mixed-picture qualification below. General creative-layer acceleration remains open. [Measurements](docs/phase3a-camera-raster.md). |
| Mixed UHD60 camera, photograph and standalone audio | Tested experimental subset | The 48-picture fixture and three original-timeline ranges of 336, 600 and 936 pictures matched every coded/decoded picture, HDR10+ record and stereo sample. These cover EXIF-rotated Display P3 JPEGs, an sRGB PNG, three cameras across the fixtures and standalone audio. All 18 photographs in the full edit pass input-color admission. The optional Windows runtime exposes the matched-master export in the offline editor. [Mixed export results](docs/phase3a-mixed-project.md). |
| Original audio and all-picture first delivery | Tested camera subset | Original-context ranges recovered exact mid-music PCM. Audio-only verification passed at the full 62,741,600 samples per channel. The first 48-picture camera range passed every canonical Main10, original AAC and HDR10+ check with no existing master. The optional mixed editor policy applies the same raw-input quality floor. [Original-timeline qualification](docs/phase3a-original-timeline.md). |
| Independent HDR segments and recovery | Experimental | Exact frame and sample ranges, verified closed IDR, complete decoder configuration, hash-bound checkpoints and atomic publication. Serial and two-worker qualifications at 48 and 936 pictures preserved all individual segment decodes and assembled coded pictures. The larger five-segment master matched the edit-boundary oracle and passed the independent uninterrupted comparison. [Segment qualification](docs/phase3a-mixed-project.md). |
| Broad first-export admission | Partial | Wider effects, profiles, drivers, and unexamined visual behavior require further acceptance. |

| 3.6.0 Phase 2D saved-project export | Status | Verified scope and remaining limits |
|---|---|---|
| D3D11 project timeline through HDR10+ delivery | Tested subset | Exact Phase 2C 24-picture project and changing 120-picture extension passed independent picture, audio, clock and HDR checks on Radeon. Optional developer installer and a matching reference master are required. |
| GPU source and effects | Tested subset | Resident tagged SDR VFR and rotated PQ, two video tracks, scale keys, translucent rotated PNG, feathered ellipse, title fade, centered dissolves, linear exposure and managed audio crossfade. Broader codec, crop, keyframe, transition, profile and nested-project coverage remains partial. |
| Whole-project fallback | Tested subset | Unsupported creative adjustment triggers the managed path. Fractional WARP control exercises simulated removal, reference fallback and cleanup. Physical driver loss remains open. |
| 60-second UHD60 HDR10+ production export and calibrated preview parity | Missing qualification | Requires an independently matched long project, hardware recovery and sustained editing benchmarks. |

| 3.6.0 Phase 2C HDR delivery | Status | Verified scope / remaining limits |
|---|---|---|
| Exact fast HDR10+ authoring | Tested subset | Opt-in bulk pipe and bounded native statistics. Byte-identical masters through 600 UHD60 pictures. The default author is the reference and fallback. |
| Resident D3D11 source decoding | Experimental | H.264 SDR and HEVC Main10 PQ with original PTS, including a rotated camera clip. Independent UHD comparisons and WARP software fallback. Wider color, codec, project and physical device coverage remain open. |

| 3.6.0 Phase 2B HDR delivery | Status | Verified scope / remaining limits |
|---|---|---|
| Bounded CPU-parallel PQ conversion | Tested subset | Exact decoded picture and PCM at 24 and 120 UHD frames. Explicit saved-project tool uses the managed timeline, audio and metadata authoring. Verified segment fallback for a converter failure. |
| D3D11 packed 10-bit HDR conversion | Experimental | Raw Main10 swatches and edges passed. The 600-picture prepared-source UHD fixture delivered at 3.816 FPS. A low-resolution WARP encode failed the independent decoded quality gate. |
| Streaming decode into D3D11 | Experimental | Actual H.264 SDR and HEVC Main10 PQ, original VFR timestamps and matched tagged camera output. Bounded two-source reads delivered 0.906 FPS on the short camera fixture. Arbitrary timeline admission, native preview and physical device-loss recovery remain open. |

| 3.6.0 Phase 2 rendering lab | Status | Verified scope / remaining limits |
|---|---|---|
| Native CPU and D3D11 HDR compositing | Experimental | Standalone source-linear geometry, compositing, masks, opacity and dissolve, with hardware and WARP comparisons. Production keeps the qualified Phase 1 engine. |
| Native output through HDR10+ authoring | Experimental | Bounded FP32 readback pipe feeds the CPU Main10 writer. Short disk-vs-pipe pairs match decoded pictures and PCM. A 600-picture UHD60 loop delivered at 1.264 FPS with all HDR10+ records and exact audio endpoint. Timeline integration, device-loss coverage, GPU-resident encode and the representative 60-second delivery gate remain open. |

| 3.6.0 rendering capability | Status | Verified scope / remaining limits |
|---|---|---|
| Faster managed CPU HDR compositing | Tested subset | Frozen 360p and 720p spatial and UHD opacity outputs match picture, PCM, time and metadata. Short UHD spatial output passed independent checks. The longer 48-frame UHD control rendered at 0.281 FPS. The 60-second project remains open. |
| AMD HDR10+ encoding | Experimental | Main10 encoding and post-encode dynamic metadata are diagnostic only. Production uses the verified CPU path. |

| 3.5.7 editing capability | Status | Verified scope / remaining limits |
|---|---|---|
| Managed photographs, titles and spatial layers | Tested subset | sRGB PNG alpha/JPEG orientation, title typography and motion, fit/fill, scale, position, rotation and exposure. Decoded PQ and SDR composite checks. Other photo profiles and unrestricted crop are open. |
| Managed color controls and masks | Partial | Linear contrast, saturation and feathered rectangle/ellipse. Existing artistic SDR grades, curves/LUTs, HLG, Log, arbitrary paths and chroma key remain outside managed HDR. |
| Picture boundaries | Tested subset | Centered dissolve, dip to black and dip to reference white with source handles and stable sequence duration. Timeline markers, batch scopes and defaults. Slide, push and zoom boundary effects remain open. |
| Audio crossfades | Tested subset | Linear/equal-power independent boundaries and explicitly aligned camera-audio routing. Exact 29.97 fps PCM comparison and Composited playback. |
| Export scratch | Tested subset | Registered owned scratch, live lease protection and confirmed abandoned cleanup. Legacy debris, unused proxies and general preview-cache clearing remain open. |

| 3.5.6 HDR delivery | Status | Verified scope / remaining limits |
|---|---|---|
| HDR10+ Edited Master | Tested subset | CPU HEVC Main10 and authored Profile A statistics from final decoded PQ. Exact compressed picture/audio and rational timestamps across insertion. Generated mixed video layers, trims, VFR holds and 2× speed. Requires known mastering metadata. |
| Managed HDR effects | Partial | Exposure, opacity, fades and matching-aspect video layers support authored output. Titles, stills, creative grades, arbitrary spatial transforms, masks and native HDR+ monitoring remain outside the qualified set. |
| Samsung and YouTube presets | Local file tested | Six-frame 4K60 HEVC/PQ MP4 for each. ST 2094-40 per picture for Samsung. Static HDR10 for YouTube. Television playback and YouTube transcodes remain open. |
| Standards coverage | Partial | Version-1 single-window descriptive metadata. No creative target curve, scene grouping or certification. Preserve Original still rejects the 7,619 nonconforming camera blocks. |

| 3.5.5 development capability | Status | Verified scope / remaining limits |
|---|---|---|
| HDR10+ source validation and export | Independently tested subset | Encoded/decoded comparison on 7,619 camera blocks, all rejected for the reserved 5% field. Installed identity remux verified on every frame and decoded audio sample of a generated 12-frame fixture. Only a matching complete source is accepted. |
| HDR10+ authoring and delivery profiles | Missing | Changed pictures, edited timing, Samsung TV and YouTube profiles need separate validation and delivery work. |
| Batch motion and keyframes | Tested subset | Selected/track/project/default presets and editable generated keys. Installed SDR fade reference/export endpoints and undo/save/reopen passed. Adjacent-clip transitions, nested batch application and broader HDR motion parity remain open. |
| Library and linked camera audio | Tested subset | 33 assets, grid/list, resizing, safe restore and undo, linked waveform controls and byte-identical decoded PCM after separation. |
| Storage and Windows icon | Tested subset | Storage classification and targeted removed-item thumbnail cleanup; general cleanup remains open. Approved artwork verified in MSI, EXE, shortcuts and live Windows icon handles. |
| Live Layers performance | Experimental evidence | Short paired UHD-source test with a 666 × 374 physical preview. No sustained native UHD60 or long-session memory qualification. [Evidence](docs/STUDIO_3_5_5.md). |

3.4.9 is a focused reliability development candidate. Bounded renderer/browser view recovery and acknowledged draft/undo restoration have installed fault tests; repeated-seek AudioWorklet retention has a measured ownership fix. Historical target-loss causes and broader production reliability remain open. [Scope and measurements](docs/RELIABILITY_MEMORY_3_4_9.md).

3.4.8 is a scoped consistency checkpoint. [The report](docs/PERFORMANCE_CONSISTENCY_3_4_8.md) and VERIFICATION.md distinguish passing tests from remaining acceptance gates.

| Current 3.4.9 capability | Status | Verified scope / remaining limits |
|---|---|---|
| Compressed durable recovery history | Tested subset | Installed renderer/browser fault tests compare canonical content of all 80 undo snapshots and project tracks/output; unpublished draft, undo/redo and paused point survive. Matched 1,500-clip checkpoint 40.47 → 4.27 MiB; edit/save median 1.321 s versus unchanged 3.4.8 at 1.202 s. All final180editing batches retain80entries; full long-session memory acceptance remains open. |
| Natural Windows presentation tests | Implemented, tested subset | Real 175% DPI and independently checked child geometry; focus emulation disabled, physical visibility and actual browser/Windows focus recorded separately. Ten alternating visible pairs completed; covered and unfocused controls remain separate. No physical scanout/acoustic-sync claim. |
| Playback consistency preservation | Partial; acceptance incomplete | Final measured348/349 medians59.821/59.798FPS, worst59.701/59.734; all20exact audio/0underruns, but window gate9/10 and7/10. Skips maxima18/22 exceed archived16. Final349600s57.980FPS/1203skips/4.629s gap with lost focus/coverage. All failures retained. |
| Long-session memory and export preservation | Partial; memory/audio blocked | Final600s diagnostic has657underruns despite held sampled visibility and~81.2MiB/min WebView growth. Final30min180batches/80undo/0underruns but one coverage failure, late10.976MiB/min growth; no plateau. Matched exports preserve output, median5.971→4.990s. |
| Persistent offline QA progress | Tested subset | Atomic local status, stable retry IDs, dynamic/unknown totals, retained failures, heartbeat/activity/controller state; 15 focused tests and the no-console GUI refresh/close smoke pass. [Open the viewer](docs/QA_PROGRESS.md). No editor/frame-thread work. |
| QA process ownership | Tested subset | Eight ownership and three production launch tests; hidden suspended-child Jobs, bounded normal shutdown, retained logs and exception/timeout cleanup. Final steps0owned survivors/new terminals. No unowned process-name kills. Historical dozens lack full attribution. |

The following 3.4.8 table retains the earlier qualification and the first scoped 3.4.9 recovery findings; current acceptance is defined by the report above.

| 3.4.8 capability | Status | Verified scope / remaining limits |
|---|---|---|
| WebView failure recovery | Partial | Renderer reload/browser-control recreation preserve acknowledged draft, undo/redo and paused position in installed fault tests; epoch fencing, bounded automatic retry/manual path, observer-only disconnect discrimination and authorized export continuity. Historical lost-target causes, GPU loss, abrupt host death and broad runtime deployment remain unqualified. |
| Memory ownership | Partial | Replaced AudioWorklet processor/PCM/port release verified with paired20-seek object/graph diagnostics; Full clock replies retained after a compact-response experiment failed stress qualification; effective caches remain unchanged. Separate RSS/private commit/heap/role diagnostics and extended-session slope analysis; no general leak-free or physical RAM claim. |
| Repeated native playback | Tested subset | Packaged 10/10 at least59.5 FPS, worst59.637, skips2–16, zero underruns; three original4K + three audio at540p. No sustained full-size4K/zero-skip claim. |
| Browser layout and meter efficiency | Implemented, tested | Compositor playhead, cached monitor geometry, duplicate-paint suppression,30Hz accumulated-peak display. Audio sampling and picture requirements retained. |
| Multicore UHD CPU export | Tested subset | Bounded8 libx264 workers on16+ logical CPUs with4GiB free; other cases retain4. Alternating short export median6.409→4.748s, all180frames decoded; longer/mixed-codec scaling open. |
| Endurance and memory | Partial | Completed600s/7,200clips,59.886FPS,59skips,exact28.8M samples,zero underruns. Prior attempt lost WebView target; WebView memory growth and191.8ms tail remain investigated gates. |
| Failure diagnostics / regression gates | Implemented, tested subset | Partial-trial retention, browser/window events, anonymous thread/core/commit traces, median+worst contracts, source-bound evidence. Automatic browser recovery and true GPU reset remain missing qualification. |
| Original-camera / precision | Tested subset | Three full originals,zero skips/underruns;9PTS seeks,FP16/PQ and decode-sideHDR10+ retention. Explicit SDR exports decoded; calibrated HDR/dynamic metadata mastering unavailable. |
| Windows/offline/icon | Tested subset | Installed two independent>5GiB originals,84decoded4K60frames,undo/recovery/offline approval; MSI lifecycle and seven-size approved icon. Clean-machine/signing/physical Explorer gesture remain open. |

3.4.7 refines the opt-in native preview. [Workstation and performance framework scope](docs/WORKSTATION_OPTIMIZATION_3_4_7.md) documents the candidate and its qualification limits. The 3.4.6 matrix below is a historical checkpoint. The existing full FFmpeg renderer/exporter remains. [Current native scope and fallback matrix](docs/NATIVE_PLAYBACK_3_4_6.md), [verification](VERIFICATION.md) and historical [3.4.5 benchmarks](docs/ENGINE_BENCHMARKS.md) distinguish working behavior from remaining acceptance gates.

| 3.4.7 capability | Status | Verified scope / remaining limits |
|---|---|---|
| Deadline scheduler and original-frame cache | Tested subset | 61 Python +11 JS, exact cached PTS, 600 s /7,200 clips; 59.87 distinct FPS and62 skips at 540p. Native remains experimental. |
| Hardware diagnostics | Tested subset | Actual whitelisted CPU/GPU/memory/storage/DPI/power, bounded128MiB storage, owned process cancellation and reversible preview suggestion. Thermals/NPU inference and other machines unqualified. |
| Native monitor quality / DPI | Partial | Manual540p–2160p and175% measured-client layout; dimensions/source mode explicit. Seamless adaptive resolution/upscaling not adopted. |
| Performance regression framework | Implemented, tested locally | QUICK/STANDARD/FULL, compatible repeated comparisons and CI source-evidence fingerprint. Hosted CI cannot qualify GPU execution. |
| Real source/end timing | Tested subset | Two complete Galaxy-owner-identified HDR recordings and full Google Earth animation; exact sample budgets, zero underruns, bounded VFR/cached PTS checks. Acoustic/calibrated HDR/mixed working spaces remain open. |
| Frame interpolation | Missing in product | Isolated CPU360p MCI ~22FPS; rejected. No generated frames in preview/inspection/export. |

| Native 3.4.6 checkpoint capability | Status | Verification / gap |
|---|---|---|
| Continuous D3D11 preview | Partial, tested subset | Async original H.264/HEVC decode; queues 4/source, GPU ring 3, max 3 active decoders. 125 s / 1,500 clips completed, ~57.2 presented FPS at 540p, 345 skipped frames; no 60 FPS qualification. |
| PCM/audio clock | Tested subset | Exact 6,000,000 samples in 125 s, zero underruns; mono/stereo only, source offsets retained. Acoustic/hour-long/device-change drift pending. |
| PTS/VFR/rational seek | Tested subset | Real-camera bounded PTS seeks and 60000/1001 transport; pause/resume/cancel. Full corpus/long VFR pending. |
| Transforms/keys/nests | Partial | Position/scale/opacity/rotation and supported source-time keys; flatten existing nests. Reference fallback for unsupported visual operations. |
| FP16/PQ/HDR10+ | Partial | Native877-level precision and PQ/scRGB are retained. P0 adds a managed float32 reference/HDR10 slice below. Mixed color is reference-only; HLG/Log, calibrated monitoring and HDR10+ mastering remain unqualified. |
| Native GPU export | Missing | Existing original-media FFmpeg CPU/hardware fallback remains the delivery engine. |
| Actual device reset / calibrated HDR | Missing qualification | Owned-child kill/fallback/retry differs from GPU removal; no physical HDR scanout claim. |

| Capability | Status | Available behavior and remaining gaps |
|---|---|---|
| Approved application icon | Tested on owner workstation | Seven exact icon sizes; EXE/MSI/shortcuts/live window/taskbar/favicon/web checks and lifecycle passed. Original artwork retained; [asset report](docs/ICON_UPDATE.md). |
| Windows desktop and MSI | Tested | Per-user installation, native WebView2, bundled codecs, Start menu and optional desktop shortcut. Release lifecycle evidence is in VERIFICATION.md. Code signing, clean Windows images, WebView2 deployment and DPI/accessibility qualification remain. |
| Large native imports | Tested | Two independent 5,972,550,422-byte (>5 GiB), six-second 4K60 raw MOVs passed the installed 3.4.6 regression as well as the earlier 3.4.5 workflow and 84-frame original export. Earlier allocated 4,977,125,566-byte MOV checks retain their 24-frame scope. Native drop bridge, linked paths, frame beyond 4 GiB, proxy, split, trim, undo, original export. Multi-file tests use two independently allocated MOVs with different picture and audio content, exposed through separate NTFS paths. Structural HTTP/chunk offsets exceed 4 GiB. Physical Explorer gestures and a complete multi-GB browser upload remain unqualified. |
| Media formats | Partial | H.264 MP4, HEVC MOV, raw MOV, FFV1 MOV/MKV, images and audio fixtures. Unknown extensions can be classified from detected media metadata. MTS/M2TS, rotated phone media, long-GOP camera collections, 6K, broad 8K camera-media coverage and corrupt-media fuzzing remain. |
| Rational sequence and source timing | Tested | 3.4 adds 100, 120 and 120000/1001 with 10–400% constant-speed editing. Decoded short 4K120/119.88 and trimmed 8K59.94 H.264 tests pass.  Exact integer and NTSC rational rates, schema-4 sequence frames and source ticks, original VFR PTS index, exclusive out-points, reordered single-frame edits and decoded identifiers. Integer audio sample budgeting avoids join drift. SMPTE drop-frame timecode and frame-exact interactive playback remain. |
| Track and clip editing | Partial | Track controls, snapping, trim, split, move, duplicate/delete, track-local ripple, Ctrl-click multiselection, roll, slip, slide, insert/overwrite and linked camera audio. Commands validate before publishing. Cross-track ripple policy, markers, persistent general edit history, configurable shortcuts and timeline clipboard remain. |
| Nested sequences | Partial | Nested track trees, move/duplicate/delete as a unit, expand for editing, inherited visibility/gain and rendered equivalence checks. Independent nested tabs, reusable sequence references and parent-sequence effects are missing. |
| Playback | Partial | Optional single-stream composited preview uses eight-second continuous FFmpeg ranges, matched-source decoder reuse, render-ahead, cancellation, 540p default and a bounded disk cache. Installed 3.4.4 measurements and initial buffering are recorded in VERIFICATION.md.  Audio-context clock, drift correction, viewport culling and active interval index, bounded video pool and upcoming-cut preloading, lossless audio cache, automatic proxies. Installed decoded-media benchmarks cover 1080p60, 4K30/60, layered effects/audio and 70 seconds of a 1,500-clip sequence. Heavy original-media layers remain slow. No continuous native playback compositor or hour-long sync qualification. |
| Reference monitor | Tested | Paused original-media frame from the export compositor, capped for display. Decoded export/reference comparisons cover animated transforms, mask and chroma. Live CSS/WebAudio processing remains approximate. |
| Keyframes | Partial | Source-time position, gain, rotation, scale, opacity, ellipse radius, brightness, contrast and saturation curves. Linear/hold/Bézier editing and curve clipboard. Anchor point, arbitrary crop, mask-path, wheel/LUT and every-effect automation remain. |
| Transitions and compositing | Partial | Layered alpha, titles, fades, overlap dissolves, directional entrance wipes, chroma key and feathered ellipse. Decoded checks cover visible geometry and wipe direction. Transition handles, arbitrary masks, blend modes, spill suppression and motion-blurred transitions remain. |
| Motion and stabilization | Partial | Feature consensus with forward/backward optical flow checks, translation stabilization, robust affine camera-roll estimation, smoothing, zoom compensation and editable keys. Synthetic encoded translation and roll checks pass. Wildlife occlusion, corrective anchors, planar tracking, rolling shutter and perspective stabilization remain. |
| SDR grading and scopes | Partial | Numeric five-point curves, three tonal wheels, adjustable embedded 3D LUTs, original-backed saved/draft comparison and grade-only clipboard passed installed legacy SDR checks. Paused reference scopes include luma histogram, waveform and vectorscope. Managed luminance, Master/RGB curves and explicitly interpreted linear Rec.2020 LUTs have installed software SDR, HDR10 and ordinary CPU HDR10+ coverage. Calibrated scopes, skin targets, secondary qualifiers and external monitoring remain. [Managed workflow and limits](docs/MANAGED_RGB_LUT.md) |
| HDR | Partial | Explicit managed PQ/Rec.709 working/output choices and tested HDR10 subset below. Legacy SDR tone mapping remains. Complete metadata indexing, HDR effects, gamut management and mastering acceptance remain open. |
| Audio | Partial | Multitrack mixing, gain, pan, shelves, compressor, peak meter, peak normalization, dialogue-energy ducking and editable gain curves. Original-audio decoded tests cover pan, normalization and ducking. Interactive processors differ from FFmpeg. Loudness/LUFS, noise reduction, sample-locked transport, buses and WAV delivery remain. |
| Offline AI Director | Tested | All-track/nested review manifest, actual composited selected or sampled frames, track-addressed properties, curves, locks and parent checks, approval token bound to exact state, undo and redo. Original media stays local. Creative quality depends on the review assistant and material supplied. |
| Optional online AI | Partial | Existing opt-in legacy main-track request preserved, with no required credential for the editor. Live requests and full multitrack online analysis are unqualified. Speech recognition and autonomous motion-job proposals remain missing. |
| Rendering and GPU | Partial | Original-media 4K60 MP4/AAC, exact NTSC rates, H.264/HEVC/AV1, encoder runtime probes, AMD AMF output validation and software retry after hardware failure. Independent video/audio draining passed 100 decoded repetitions of the previously stalled scene and the complete regression. All six CPU/AMD H.264/HEVC/AV1 smoke paths decode after the repair; the 4K60 export benchmark records its throughput cost. The guarded single opaque base avoids redundant background/alpha work; composition/effects otherwise remain CPU-based. GPU occupancy counters are recorded with driver limitations. NVENC/QSV require other hardware. |
| Background jobs and recovery | Partial | Bounded transfer buffers, asynchronous thumbnails/audio caches/waveforms, proxy progress, queue cancellation/retry, atomic save/export, permanent migration copy, validated fallback revision and actual process-death test. Source-index shutdown now cancels/reaps children; complete program previews have dependency manifests and a restart-aware budget. Current-file import probe interruption, restartable analyses, quotas for other caches, full host/power-loss operation replay and restartable job journals remain. |
| Interface | Partial | Media/source/program monitors, responsive inspector, resizable timeline, culling, curve graph, track settings, grouped audio/color controls, scopes, status and errors. Window scaling and control-image checks are automated. Docking, screen-reader and full high-DPI qualification remain. |
| GitHub and CI | Tested | Public main and preserved tags, account-verified push, secret/history audit, feature branch and draft PR. Hosted Windows regression, build and installer lifecycle pass. Public bundled binary distribution needs corresponding-source review. |
| Experimental engine alternatives | Partial | Real FFmpeg raw-frame canvas, MLT 7.41 image/audio pull and libav/D3D11 GPU-resident float16 composition were benchmarked. Native child surface coexists with WebView2. High-bit ramps and isolated six-channel PCM passed. These are opt-in lab programs; no full effect/VFR/audio/HDR/native-export parity or production integration. |
| High-resolution qualification | Partial | Native 4K120/119.88 source import, slow motion and HFR export, and short 8K59.94 import/trim/export have decoded checks. Long 4K120/8K60, 10-bit combinations, all codec/rate combinations and real-time native-resolution HFR playback remain unqualified. |
| Professional finishing | Missing | Multicam, AAF/OTIO/XML, ProRes/DNxHR intermediates, batch/range delivery, collaborative editing and managed external monitoring. |

## Next development priorities

The owner authorized the independent P0 color slice while the stabilization gates stay open. The next color work follows the measured scope below; it does not close those gates.

1. Incrementally develop the measured native GPU candidate behind parity/fallback gates (docs/ARCHITECTURE_DECISION.md). Replace browser cut scheduling with a continuous decoder/compositor transport behind the current project and command model. Qualify one-hour A/V drift, VFR/B-frame boundaries, proxies and managed color.
2. Add a repeatable camera-media corpus and clean Windows/driver tests. Qualify independent large originals, MTS/HEVC/AV1, DPI, long renders, cancellation and storage failures.
3. Add cache budgets, cancellable probes, resumable background analysis, persistent timeline history and operational diagnostic bundles.
4. Extend the optional API path to the same selected-frame multitrack contract when requested, preserving explicit consent. Add native structural proposal commands with linked timing invariants.
5. Develop HDR/color management, arbitrary animated masks, planar tracking, sample-accurate audio and interchange on the measured continuous engine.

3.4.10 status ([measurements](docs/ROOT_CAUSE_3_4_10.md)):

| Capability | Status | Verification boundary |
|---|---|---|
| PCM graph preparation independent of clock delivery | Implemented, tested | Compiler-barrier clock/Stop/seek and concurrent two-stream budget tests pass; installed PCM/fallback/seek checks pass. Process registration/startup still takes the guard. |
| Reduced meter allocation churn | Implemented, tested | Same peak arithmetic and cadence; two meter tests pass. Matched 90s sampled profiles attribute 62,655,300 bytes before and no samples after to updateMeter. This is not a zero-allocation or retained-memory claim. |
| Recovery and exact checkpoint/history preservation | Implemented, tested subset | Installed renderer/browser fault injection preserves all 80 undo states, draft, tracks/output and paused position. |
| Consistent long-session playback and bounded active memory | Partial, acceptance blocked | Two short matched pairs and one old-host 420s diagnostic do not qualify full-size 4K60 or explain historical 4.629s stalls/657 underruns. Active memory plateau remains unproven. |

## P0 HDR color foundation — 16 November 2026

| Capability | Status | Actual boundary |
|---|---|---|
| Versioned technical color/project contract | Implemented, tested subset | Legacy projects retain SDR behavior. Explicit input profile/range/pixel-aspect overrides, float32 working space and output/metadata decisions survive save/reopen, undo/redo and80-state renderer/browser recovery. |
| High-precision managed composition | Implemented, tested subset | PQ + display-referred Rec.709/BT.1886 to linear Rec.2020; gamma approximation disabled. Full-frame resize, exact right-angle source orientation, trims, rational timing, VFR holds/2× speed, nested tracks, opacity keys/fades and exposure. No8-bit image intermediate in this graph. |
| HDR10 delivery | Implemented, tested subset | Software HEVC Main10,10-bit4:2:0/PQ/Rec.2020, static reference metadata and actual decoded image checks. Full-resolution portrait2160×3840/60 tested for12frames; not a sustained throughput or broad mastering qualification. CPU path is slow. |
| HDR monitoring | Partial | Actual short native PQ/FP16/scRGB display/PCM check on the local active HDR output; uncalibrated and limited native effect subset. Explicit SDR tone-mapped reference/composited monitoring uses the same linear composition. |
| HDR10+ input metadata | Partial | Actual first-frame ST2094-40 detection/sample preservation and original-bitstream association, including private PQ originals. Native decode retention remains. Full frame-indexed extraction/retiming is missing. |
| HDR10+ authoring | Missing | Explicit requests fail; no automatic HDR10 downgrade. Regeneration after picture changes and standards-level decoded validation remain required. |
| HDR masks/LUTs/titles/arbitrary spatial effects | Missing in managed reference/export | Existing SDR tools and the experimental native transform subset remain functional. Unsupported HDR operations fail explicitly rather than silently using SDR maths. |
| HLG / Samsung Log /12-bit corpus | Representation only / unqualified | Future input identifiers persist; HLG/Log rendering fails clearly. Verified input corpus is8/10-bit; native P010 upload does not establish preservation above10-bit. |
| Full production adoption | Blocked | Historical playback/audio/memory gates, HDR parity, gamut/clipping/nits scopes, calibrated external monitoring, long-form sync, hardware/device breadth and release obligations remain open. |

[Detailed results, retained failures and references](docs/HDR_COLOR_FOUNDATION.md).

## P0 real-world editing

| Capability | Status | Verified scope or limit |
|---|---|---|
| Native export path and mixed stills | Tested subset | Installed Save As, Unicode path, cancellation and AMD AMF UHD60. PNG eXIf, transparency, JPEG orientation and camera audio pass generated checks. |
| Export progress and settings | Implemented, tested subset | In-segment FFmpeg frames with audio/mux stage changes. CPU controls match selected encoder. General mixed-scene ETA remains open. |
| HDR10+ per-frame source index | Tested subset | Both complete PQ originals, 7,619 frames in total, plus late-metadata/VFR mapping tests pass. Nonconforming distribution values are preserved and fenced from reuse. Broader source coverage remains open. |
| HDR10+ export | Missing | No output mode. Valid preservation and regeneration require independent decoded acceptance. |
| Timeline precision and Project aspect ratio | Implemented, tested subset | Real trim at 600 frames, visible snap guide, undo/redo, zoom anchor, portrait preview and saved canvas settings on a 32-asset fixture. Follow and cursor zoom have narrower coverage. |
| Batch animation, library/audio and storage UX | Open | Existing individual controls remain. Requested batch presets, accessible separation, safe asset removal, icon occupancy and storage management are tracked. |
| Long-form performance and memory | Open | Short export and edit runs do not close the historical playback, audio and active-memory issues. |

[Report and retained attempts](docs/HDR10PLUS_EDITING.md).

### Professional workspace (VC-EDIT-002)

Implemented and physically exercised in the Windows source editor: application menus, adaptive panels, context-sensitive Inspector, persisted layout and four workspaces. Device-specific Windows display scaling and final distribution remain partial. [Screenshots and checks](docs/VC_EDIT_002.md)
