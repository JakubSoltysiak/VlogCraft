# Phase 3 playback, export and worker qualification

The starting point is `a18f73631f8e4e5f50521de78e11895ad1815ce3` on draft #27. The 78,427-picture project has 24 linked assets used by its tracks. The experiments use a copy of the saved project, original-timeline picture coordinates and a separately rendered, hashed full-timeline stereo PCM archive. Times below are wall seconds on the physical Windows workstation. Private media, packet positions, project data and raw ETW traces stay local.

## What the reverse playback trial establishes

| Recorder-off order | Arm | Distinct FPS | Skips | Longest active Present interval | Window condition |
|---|---|---:|---:|---:|---|
| Forward, first | Frozen control | 59.108 | 42 | 502.762 ms | Held |
| Forward, second | Packet-correct timer worker | 59.650 | 1 | 34.108 ms | Held |
| Reverse, first | Same timer worker | 58.663 | 53 | 541.073 ms | Held |
| Reverse, second | Frozen control | 59.042 | 3 | 33.599 ms | Lost focus at 42.24 s |

These are retained physical results from the preceding campaign. All four reached picture 3599 and 2,880,000 PCM frames with zero underruns. The failing candidate remained visible and focused. Its preview matched the intended rectangle on all four edges at 168 DPI. The control that lost focus remains in the comparison.

The last worker sample before the main loss was picture 1645 at 29.3536 s. At picture 1732, 1.4503 s later, the counters had advanced by 87 pictures, 37 Presents and 39 GPU completions. There were 50 skips, 328 additional source retries and zero GPU-slot retries. Of these skips, 41 followed a source wait and nine had no preceding queue wait. Four submissions were outstanding at the first sample. One presentation interval exceeded 100 ms. The recorder-off samples cannot place a particular missing successor, device lock, DMA interval or physical refresh within that 541.073 ms gap.

The new diagnostic builds a separate worker from the same packet-correct native source. It records packet PTS, DTS, file position and size, selection, decoder epoch, texture/slice, renderer lock acquisition, GPU queries and DXGI presentation IDs. The 60-second observer consumes a private, bounded event buffer. Reduction rejects dropped records, lost ETW events and mismatched clocks. It considers adjacent active submissions in one transport generation, separately reporting the first skipped advance, the longest return interval and the longest interval overlapping the historical frame range. Queue residence, matched DMA intervals, compositor GPU timestamp duration, CPU wall time and sampled DXGI frame statistics have separate fields. An absent DMA or display observation is unknown.

The archive also bounds several hypotheses. Its longest individual Present call was 82.337 ms, renderer context acquisition 27.523 ms, compositor GPU interval 13.884 ms and timer wake overshoot 2.037 ms. At least 458.736 ms of the measured 541.073 ms interval lay outside the ending Present call. These maxima cover the whole session and cannot be summed as a timeline of this incident.

| Separate physical diagnostic | Distinct FPS | Skips | Worker maximum active gap | Historical late window |
|---|---:|---:|---:|---|
| Production timer worker with stall recorder and graphics ETW | 59.497 | 13 | 67.296 ms | No new skips after picture 44 |
| Packet/surface observer with D3D11, DXGI and graphics scheduler ETW | 59.347 | 12 | 95.474 ms | No new skips after picture 52 |

Both completed picture 3599 and 2,880,000 PCM frames with zero underruns and zero surviving owned processes. Both stayed visible and focused. These diagnostics used the original three-layer UHD60 composition and 958 × 539 physical preview. The detailed trace recorded 156,719 events with zero dropped application records or ETW buffers/events.

In the detailed trace the first skipped advance was 3 → 6. The longest interval was 10 → 17, measuring 95.462 ms between traced DXGI returns. Relative to the first return, the renderer requested picture 12 at +0.182 ms. At +0.205 ms it had a free render slot but two layers lacked a strictly later decoder picture to confirm the floor at tick 3072. The successors became visible at +33.901 and +33.656 ms. One decoder spent 32.913 ms in `GetDecoderBuffer` while holding the shared device. The other producer waited on that lock. The matched video packets spent 54.652 and 51.565 ms in the scheduler queue through retirement. Their execution durations remain unknown. The final draw began at +83.197 ms, acquired the device at +94.341 ms, returned from Present at +95.462 ms and observed consumer completion at +168.735 ms. Measured compositor GPU time was 3.682 ms. All six layer selections across the two endpoints bound to unique packets. DXGI returned a same-refresh sample for picture 10. It supplied no unambiguous display sample for picture 17.

Within the original 1645–1732 window, the longest observed interval was 1713 → 1714 at 25.387 ms. All sources were ready on the first request. No measured dependency in this new interval accounts for the historical late failure. The evidence supports keeping packet identity, floor/successor checks, queue capacities, device locking and presentation policy intact. For the alternatives evaluated against FFmpeg, mpv, GStreamer, Moonlight and libplacebo, see the [source review](phase3b-upstream.md).

### Measuring the worst interval without a live trace

The separate `--present-summary` build retains the endpoints of the original active-interval maximum and the ending Present duration using the existing clock reads. At final status it joins that interval to the worker's bounded missed-picture records. It adds no live ETW session, trace file or polling thread. Its binary SHA-256 is `0953701bdda62afbeac48c8aa5561f452b21a57c1a39e15f7a3430bb89787c4b`. This is a diagnostic worker. Both physical orders held visibility, focus, AC, geometry and exact audio/endpoint controls. All four arms completed with zero surviving owned processes.

| Post-session diagnostic order | Arm | Distinct FPS | Skips | Longest active interval |
|---|---|---:|---:|---:|
| Forward, first | Frozen control | 59.107 | 38 | 428.056 ms |
| Forward, second | Timer plus summary | 59.540 | 1 | 42.212 ms |
| Reverse, first | Same timer plus summary | 59.089 | 41 | 540.797 ms |
| Reverse, second | Frozen control | 59.637 | 0 | 49.772 ms |

The forward candidate's largest interval was 1353 → 1354 and its ending Present took 26.583 ms. Its sole skip occurred elsewhere. The reverse candidate's largest interval was **7 → 43**, with 35 lost pictures, a recorded source wait, zero GPU-only wait flags for that miss, and an ending Present of **0.310 ms**. At least 540.487 ms lay outside that call. The final successful selection took 0.008 ms and the last loop interval was 2.390 ms. The audio correction was 171 µs and the latest audio clock was 11.252 ms old. The sampled counters recorded all 41 skips by picture 83, before the first backward cut at picture 90. No later skips appeared.

This measurement distinguishes a second half-second incident from the archived late one. The timing alone would have made them look alike. The compact record identifies the wait category but cannot distinguish a producer's decoder lock, submission backlog or publication delay during the reverse startup interval. The historical late incident still lacks a same-incident packet and device timeline. Both candidate results are retained. The highest ordinary qualification remains one passing forward order on the packaged timer worker. A production scheduling change and the dependent endurance tests still require a reproducible causal result.

## Matched original-camera exports

Both cold jobs used empty profiles, one active x265 encoder, the same native worker, frozen project and source files, and the same two independent checkpoints at original frames 57694–57820 inclusive. The request-to-publication measurement includes source checks, canonical rasterization, compression, per-picture verification, original audio, mux, HDR10+ and final decode. External verification is timed separately. The eight-worker cold job ran first and the two-worker cold job second. This is one serial observation per setting on this excerpt.

| Measurement | 2 workers | 8 workers |
|---|---:|---:|
| Cold request to publication | 548.088 s | 424.391 s |
| Independent archive/audio/HDR verification | 29.468 s | 31.359 s |
| Base encodes, both slots | 168.523 s | 143.329 s |
| Conditional repair encodes, both slots | 178.961 s | 73.552 s |
| Independent canonical raster, both slots | 131.284 s | 133.385 s |
| Per-attempt verification, four attempts | 29.725 s | 30.021 s |
| Rejected pictures, 120- and 7-picture base encodes | 65 + 6 | 68 + 6 |
| Lowest delivered picture PSNR | 51.288 dB | 51.298 dB |
| Peak summed private commit | 4.279 GiB | 4.408 GiB |

Eight workers saved 123.697 s (22.6%) before publication. Most of the saving occurred during repair. Encoding and native frame production overlap. The 120-picture native pipe write medians were 885 ms and 907 ms for two and eight workers respectively. These include producer backpressure and do not measure disk write latency. In the eight-worker base pass for the 120-picture slot, selecting 61 original pictures required decoding 96 pictures. The worker measured 0.179 s in source decoding, a 4.656 ms median readback and a 907.039 ms median output write. The two-worker final master reproduced the preceding campaign’s complete MP4 digest. Both settings generated identical canonical picture hashes, original source clocks, original PCM and final AAC packets. The encoded reconstructions differ. All 127 decoded pictures met the 50 dB floor and all 127 carried independently verified dynamic records. Each AAC track presented 101,600 samples per channel with 1,024 samples of priming.

On the repair-heavy eight-worker export, the first slot entered encoding at 8.489 s. After both slots passed, audio and mux occupied approximately 0.813 s, HDR10+ authoring 4.259 s and final verification through publication 12.149 s. The two-worker control spent approximately 0.545, 4.528 and 11.783 s at the same boundaries. These wall intervals use the job observer's sampled stage transitions. They include initialization inside each stage. The canonical raster and conditional repair account for most of this excerpt’s cold wall time.

The export dialog offers the pool choice for restartable HDR10+ jobs. Two workers remains the default. The job snapshot and checkpoint identity bind the eight-worker option across cancellation and restart. In-band x265 settings confirm eight pool workers, two frame threads and base CRF 20. The editor records each rejected base and its explicit ROI retry. A cold 13-picture photograph/camera crossing passed at eight workers in 35.383 s with zero repairs, a minimum 54.234 dB, all 13 metadata records and 10,400 original samples per channel.

Extending the repair-heavy range by seven pictures reused both committed camera slots. Cancellation interrupted creation of the third slot at 7.833 s. A fresh process resumed and was cancelled during final authoring at 12.191 s with all three slots committed. The next fresh process published in 23.751 s using three verified slots. Independent checks covered all 134 final pictures, their HDR10+ metadata and the 107,200-sample audio endpoint. The original 127-picture delivery remained separate.

On the original 127-picture range, building a fresh destination from two verified eight-worker slots took 25.308 s and reproduced the complete cold MP4 byte for byte. Reopening the existing verified destination in another fresh process took 6.985 s and preserved its file identity, modification time and SHA-256. The eight-worker cold job took 424.391 s to create the same master. [Checkpoint protocol and upstream implementation references](phase3a-checkpoint-export.md).

## Windows process ownership

Editor-owned FFmpeg, FFprobe, native preview, native project render, analysis, metadata, proxy, audio and dialog workers enter a private kill-on-close Windows Job Object inside process creation. The child inherits only the required standard handles. The host monitors the leader independently of reading its pipes and releases the job on exit, including when a descendant holds a pipe open. Python retains its normal stream, Unicode, timeout and wait implementations. The project switcher still launches independent editor windows, and WebView2 uses its established browser/renderer recovery lifecycle. [Windows process creation attributes](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-updateprocthreadattribute) · [Windows Job Object lifetime](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects).

Focused tests include abrupt supervisor exit with a live grandchild, a descendant retaining a pipe after leader exit, Unicode text and stderr, timeout, FFmpeg progress and denied job allocation before child creation. The supported CPython 3.11 run passed. Two initial launches using a Windows Store Python 3.13 alias returned Windows error 1920 before child execution. That interpreter configuration remains unqualified.

The development MSI passed side-by-side installation, the 61 existing package checks and a separate compiled-module comparison of the installed worker launcher. The approved executable icon matched. From the installed export dialog, the eight-worker job was cancelled during its second repair. A fresh editor process resumed the frozen job, reused one accepted checkpoint, completed both repaired slots, and produced the identical SHA-256 as the cold API run. Independent decoded HDR10+ and original-audio verification passed again. The default two-worker synthetic dialog also passed cancel/resume. The isolated development uninstall preserved the protected installation state and shortcuts. The installed editor passed its editing workflow on two disposable copies of saved projects, workspace and command tests, startup recovery, project switching and the original-camera recovery checks. Renderer and browser failures restored every undo entry in an 80-entry unsaved edit in 6.832 s and 7.648 s respectively. Renderer recovery during an authorized background export retained all 720 decoded UHD60 pictures.

The installed six-second, three-source fixture ran 12 consecutive prepare/seek/play/stop cycles with at least 24,000 acknowledged PCM samples on every cycle, zero reported audio underruns and zero media children after each stop. Time from stop to verified release ranged from 281 to 500 ms. Aggregate private commit was 1,285.8 MiB before the first prepare, 3,867.3–4,261.9 MiB while active, and 1,408.1–1,507.6 MiB after stop and two seconds idle. The first and last settled readings were 1,507.6 and 1,500.5 MiB. Settled handles increased from 5,783 to 5,909 and threads from 268 to 274. The test closed with zero surviving owned processes. It did not force garbage collection or change frame cache capacity. This establishes finite media teardown and leaves attribution of the handle trend and long-session stability open.

The native worker's DXGI budget query succeeded on the Radeon. Node-zero local usage fell from 1,477.07 MiB after draining GPU work to 946.72 MiB after joining producers and releasing retained views, 100.533 ms later. Nonlocal usage and explicit reservations were zero at both points. The compositor and device still existed at the second reading. The 530.35 MiB decrease measures resource release at those two boundaries. Final process exit was verified separately.

An independent 24-cycle run used the identical packaged editor executable in a fresh profile. Every cycle played at least 24,320 PCM frames. All stopped within 265–484 ms, reported zero underruns and left zero media children. The host exited with zero owned survivors. Summed private commit ranged from 3,723.3 to 3,949.5 MiB during playback and from 1,311.6 to 1,405.3 MiB after stop. The following readings use natural idle time after stopping. No forced collection was performed.

| Process tree | After cycle 1 | After cycle 24 | After another 30 s idle |
|---|---:|---:|---:|
| Total handles / threads | 5,000 / 228 | 5,116 / 240 | 5,107 / 237 |
| Total private commit | 1,391.5 MiB | 1,395.0 MiB | 1,401.8 MiB |
| Editor host handles / threads | 707 / 44 | 695 / 39 | 693 / 38 |
| WebView renderer handles / threads | 365 / 22 | 449 / 41 | 449 / 41 |
| WebView renderer private commit | 154.0 MiB | 239.2 MiB | 229.2 MiB |

The renderer process count stayed at one. Its largest step was between cycles 7 and 8, when threads rose from 22 to 38, handles from 366 to 434 and private commit fell from 238 to 153 MiB. From cycles 16 through 24 it held 41 threads and 449–450 handles. Renderer private commit continued to grow over those cycles. The data locate the step in WebView and leave the underlying allocation and thread-pool lifetime unresolved.

Two independent plain-Python controls each launched and waited for 24 normal exits and 24 explicit cancellations, after one warm-up pair. The standard and job-aware launchers both returned to 174 handles, four threads and zero children. The job-aware launcher briefly reached 184 handles in the per-cycle samples. This isolates its finite cleanup from WebView and the GPU process. Reproduce in separate processes with `python benchmarks/windows_worker_handles.py standard` and `python benchmarks/windows_worker_handles.py owned`. Sustained editing, allocation-specific WebView attribution and multi-workstation acceptance remain open.

## Automated qualification

The full offline suite passed 394 Python tests and all 42 frontend tests with zero skips. Two serial eight-stage integrated matrices passed. The final matrix included 53 export, 40 playback, 64 recovery and 29 transport/UI tests, a limited-commit recovery case, WARP injected device removal, native rewind and native source-timebase checks. Every stage drained to zero owned processes. The native tests used the same playback and export worker bytes as the development MSI. The pinned cold-export snapshot matched all 54 top-level application Python modules in the final working tree after line-ending normalization.

The first hosted matrix stopped in export. A second run exposed the failing fixture in the CI log. Windows supplied an 8.3 temporary-directory alias while the resume job correctly returned the canonical destination. Both pool assertions failed solely on the path spelling. A local junction reproduced both failures. The fixture now checks the resolved destination while retaining exact assertions on the frozen pool, frame range, grid, overwrite policy and provider. All five hosted-style stages then passed locally under the junction, including the 53 export fixtures, with zero processes at cleanup. [Initial hosted failure](https://github.com/JakubSoltysiak/VlogCraft/actions/runs/47221697953) · [Hosted assertion details](https://github.com/JakubSoltysiak/VlogCraft/actions/runs/47222324768).

| Candidate identity | SHA-256 or Git commit |
|---|---|
| Packaged source | `7d6a0bfbfc3b27187455dfa37991a7de3b602697` |
| Development x64 MSI, 286,495,514 bytes | `7999be526f3d83ad1243f92a36b5fe13e5b01b8e53bc3693817e9b216487f262` |
| Installed editor executable | `bb9b935aaba358fe67480453a4bbfae846e45afd3ff9bc10eeb1d00051efd12a` |
| Packaged preview worker | `488d2c6d4b2b8c310429487c294fc10dbc1a88cf5db6aaae0eb29e8063fd42a5` |
| Packaged project renderer | `8631bf82f5ac0611ddcab5224df79770514cef04cbe9e88a6b3076c0296c4b04` |
| Protected daily MSI on #26 | `94e4410e642e59b351686fa9e190a4157bb64aeac49532a49827f60c1dcc185d` |

Subsequent commits extend the test harness and evidence. The separate diagnostic workers have their own build-input and binary hashes. The linked ledger retains the earlier failures, stage timings, restart receipts, original-audio cross-checks and process measurements. [Chronological evidence, volume 6](benchmarks/convergence/ledger-006.json).

## Practical export and release gates

The 240-picture original interval [22201, 22441) contains two full 120-picture checkpoints deep in the 30,682-picture shot. Both cold jobs delivered all 240 pictures and 192,000 original audio sample positions with zero reused or repaired slots. Independent checks decoded each output, recomputed all 240 dynamic records, extracted the interval from the archived mix and compared a fresh AAC encode.

| Long camera shot | Default 2 workers | Opt-in 8 workers |
|---|---:|---:|
| Cold request to publication | 356.432 s | 409.033 s |
| Independent verification after publication | 56.203 s | 63.719 s |
| Base encodes, both slots | 152.739 s | 165.689 s |
| Independent canonical raster, both slots | 121.411 s | 140.168 s |
| Per-attempt verification | 24.610 s | 34.705 s |
| Lowest delivered picture PSNR | 53.864 dB | 54.012 dB |
| Peak summed private commit | 4.405 GiB | 4.592 GiB |

Eight workers took 52.601 s longer (14.8%) on this interval. Both configurations passed the same per-picture, metadata and original-audio requirements. The larger pool shortened the first encode by 10.167 s, but the second encode took 23.117 s longer. Raster and verification also took longer in this observation. Each setting ran once, serially, on AC power. The results support an optional larger pool on repair-heavy material, with the established two-worker default for general use. Temperature, frequency and workload variability were not isolated.

Between starting the first slot and starting audio, the two-worker job spent 318.370 s on 240 pictures and the eight-worker job spent 363.965 s. At these rates the long shot alone would require about 11.3 or 12.9 hours of slot work respectively. Repeating each entire measured 240-picture cold workload across all 78,427 pictures would give 32.4 or 37.1 hours. Repeating the eight-worker repair-heavy workload would give 72.8 hours. These are workload scenarios. Mix of effects, variance in repair rates, grid choice, repeated small-job finalization and full-length assembly can move the actual time outside that range. The earlier scene-weighted 37.2–42.5 hour model used other samples. The last two planning grids have 667 slots at 120 pictures and 145 at 600. Their largest raw scratch files are 2.986 GB and 14.930 GB respectively, before verified segments, originals' PCM mix, the old output, final assembly copies and free-space reserve. [Original time and storage model](phase3a-original-timeline.md).

| Workstream | Next qualification |
|---|---|
| Phase 3A, HDR10+ master | Sample additional real effects, camera types, joins and repair rates. Verify larger-grid recovery, full-assembly space, original audio and final per-picture metadata before requesting the separate full-master authorization. |
| Phase 3B, playback | Isolate the late upstream dependency with exact packet and timing evidence. A playback correction needs both visible physical orders at ≥59.5 FPS, <30 skips, ≤100 ms maximum gap, picture 3599, 2,880,000 PCM frames, zero underruns and zero survivors. Then run the protected MSI, 600-second playback, 30-minute editing and larger-preview gates. |
| Phase 3C, reliability | Finish sustained resource accounting, independent recovery under storage pressure, remote filesystem durability and multi-device qualification. Physical device loss requires separate authorization. |
| Windows release | Keep #26 as the daily installer. Qualify integrated hardware, installer lifecycle, licensing, signing, recovery and distribution before promotion. |
| Workspace and editing | Preserve Malta original/proxy timing, linked insertion and switcher behavior. Extend cross-track editing, markers, keyboard customization, persistent history, nesting, accessibility, DPI and multi-display coverage. |
| Picture, color and audio | Extend mask and animation curves, keying, tracking and stabilization, graphics, captions, multicam and interchange. Qualify Log/HLG transforms, grading, LUTs, scopes and calibrated HDR viewing. Complete loudness/true-peak, compression, ducking and outdoor dialogue workflows with preview/export parity. |
| Offline assistance and future devices | Extend consent-based multitrack proposals and offline model coverage. Qualify other GPUs and 4K120 after UHD60. Keep 8K60, enhancement, interpolation and upscaling in research. |

The canonical roadmap includes the full prioritized backlog, release history, original-media protections, performance policy, deferred features and owner acceptance scenarios. [Complete VlogCraft roadmap](../TODO.md).
