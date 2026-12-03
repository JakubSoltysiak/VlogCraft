# Phase 3 convergence on Windows

The daily editing baseline is the local MSI from draft #26. This campaign starts from `e6f4197f7146f990c7ce30ff7e51a3232dc85433`. The first integrated editor was `33641af` with observer corrections at `f425d5d`. The continuation starts at published checkpoint `63340d3` on `codex/studio-3.6.0-convergence`. [Continuation measurements](#continuation-from-63340d3) · [Baseline and installer](DEVELOPMENT_3_6_BASELINE.md) · [Roadmap](../TODO.md#milestone-roadmap).

## Controls and admission

The 3 December follow-up includes the normal editor repair coordinator, original audio verification, paired startup measurements, Windows resource ownership and side-by-side installation. [Integrated qualification from e1e0a0c](phase3-convergence-qualification.md).

The workstation ran Windows build 26300 with the Radeon 890M, driver 32.0.32029.2010, a 2880 × 1800 display at 120 Hz and 168 DPI. Local tests used Python 3.11.9, FFmpeg 9.0.2 and Node 26.13. Source and candidate comparison windows ran serially. The native short gate used the original generated media hashes, sequence rate 60/1, three half-second-cut video tracks and three audio tracks, the repeating 0, 0.5 and 1.0-second offsets, hardware decode, AC and the visible unobscured 958 × 539 physical preview. The audio master runs at 48 kHz. The stall recorder, miss recorder and experimental separate-device transport were off. The retained system and process counters include external workload without identifying other applications. Thermal throttling was not measured.

| Protected artifact | SHA-256 |
| --- | --- |
| Canonical MSI | `94e4410e642e59b351686fa9e190a4157bb64aeac49532a49827f60c1dcc185d` |
| Deployed editor | `bd896b0b8831ec3d5f4e15be70619f514f9208b514198e442fd5b5f47aa82bd6` |
| Admitted playback worker | `152866b9a0ba6d9b4722e7e567ad1299d8a10a2cba6cd7b3160117c1178452f3` |
| Admitted project worker | `22536eb51e5b62abb34c03f89a90c0cd8d9f8b74e3cdd32a82c8dc24911094b4` |

The ordinary pairs used the historical protected playback host `fd0fcbca279f3ce20e1bcd5d33e212e1cba88b2025c806003b39b9e9922ce4ed` for both workers to preserve the protocol. Its control worker is byte-identical to the unified package worker. Other Windows tests specify the current source host separately.

## Interleaved decisions

| Slice | Hypothesis and observation | Disposition |
| --- | --- | --- |
| Common fixtures | One fail-closed runner exercises actual rational HDR10+ and VFR output, original audio at 48 kHz and AAC priming, checkpoint reuse, source seeks, proxy clocks, browser audio and controls, persisted snapshots and job recovery. The workstation run additionally renders 16 Main10 pictures with a WARP device fault and fallback, then runs the actual three-layer rewind and timebase fixtures. | The pinned implementation passed every stage. CI runs the generated host-independent portion. The local matrix records exact worker and harness hashes, source identity, stage durations and exit codes. [Matrix receipts](benchmarks/convergence/matrices.json). |
| A1, independent audit transport | A 1 MiB pipe could reduce overhead reading two UHD Main10 images per picture. The default/large/large/default independent audits took 50.615 / 51.430 / 51.618 / 53.439 seconds. Each verified all 120 pictures in [37201, 37321), every decoded hash and exact all-plane squared error, with a 54.491 dB minimum. All 37 input, tool and checkpoint fingerprints survived. | Rejected. The difference between the two means was smaller than the variation between controls. These were audit-only runs. [Per-run memory, CPU and integrity results](benchmarks/convergence/pipe-audit.json). |
| B1, shared-device rewind | The producer may decline early rewind preparation while finishing a decode. The isolated candidate rechecks only declined eligible layers at existing same-frame wakeups, within the original source queue and generation limits. Exact VFR floor, successor, outgoing tail, seek and pending-rewind teardown passed. | Rejected after reversal. The rollback worker passed the whole cross-phase matrix again. [Candidate diff for reproduction](benchmarks/convergence/rewind-retry.patch.txt) · [Controlled observations](benchmarks/convergence/playback.json). |

### Native playback measurements

| Trial order | Distinct FPS | Skips | Longest active gap | Peak summed working set |
| --- | ---: | ---: | ---: | ---: |
| Shared control first | 59.492 | 1 | 42.739 ms | 3,851 MiB |
| Retry candidate second | 59.558 | 1 | 43.305 ms | 3,700 MiB |
| Retry candidate first | 59.333 | 20 | 117.923 ms | 3,895 MiB |
| Shared control second | 59.908 | 0 | 28.513 ms | 3,634 MiB |

All four trials reached frame 3,599 and exactly 2,880,000 PCM frames with zero underruns and zero surviving owned processes. The gate requires at least 59.5 distinct FPS, fewer than 30 skips and at most 100 ms maximum active gap. The valid reversed candidate missed two limits. Per-layer adoptions in the original worker were already 39/39/39 in each control. The candidate recorded 39/39/38 and 39/39/39. Retrying did not consistently make more incoming pictures available. An individual stall cannot be attributed from recorder-off metrics.

The historical control (59.278 FPS, 36 skips, 372.032 ms) and rejected fenced worker (43.788, 945, 648.758 ms) are separate published trials. The retained diagnostic used 10 MHz QPC with zero recorded ETL event or buffer loss. Across the 21 correlated incoming copies, the GPU timestamps spanned 0.923–1.337 ms, submission to CPU observation took 32.712–122.491 ms, and the CPU observed readiness 19.049–123.862 ms after exact selection. All 21 copies across seven backward boundaries lacked an exact associated scheduler start/stop pair. The next trace needs a unique context, fence value, submission and packet identity for the same late picture. [Published timing evidence](https://github.com/JakubSoltysiak/VlogCraft/blob/0bce25d716ca6fc7710a0bc72e6f3d2ac648cd42/docs/STUDIO_3_6_0_PHASE3B_PLAYBACK.md#fenced-copy-command-reduction-and-timing).

Reference implementations informed the experiment design. FFplay adjusts display timing against its master clock. mpv distinguishes decoder progress from waiting and clears buffered frames on reset. Moonlight signals queued frames and bounds how long its pacer waits. GStreamer applies backpressure to a bounded producer queue, and libplacebo gives timestamp-driven queue updates an explicit wait budget. VlogCraft retained exact edit-boundary selection and its existing frame budget. No external implementation code was imported. [FFplay](https://github.com/FFmpeg/FFmpeg/blob/n7.1/fftools/ffplay.c) · [mpv](https://github.com/mpv-player/mpv/blob/v0.40.0/player/video.c) · [Moonlight](https://github.com/moonlight-stream/moonlight-qt/blob/master/app/streaming/video/ffmpeg-renderers/pacer/pacer.cpp) · [GStreamer](https://gstreamer.freedesktop.org/documentation/coreelements/queue.html) · [libplacebo](https://github.com/haasn/libplacebo/blob/master/src/include/libplacebo/utils/frame_queue.h).

## Integrated export and ownership changes

| Slice and code | Test and regression | Decision |
| --- | --- | --- |
| B2 `4c5344f`, native PCM | A client reset during HTTP header delivery left an encoder registered. Failure before the first generator read bypassed cleanup. The corrected stream arms its cleanup before the first write. Real FFmpeg exit, directory removal, exact sample budget on retry and header/body disconnects passed. | Kept. The full clock response, source snapshot checks and two-stream admission remain in force. |
| A2 `e42293b`, original camera | The validator splits a qualified rotated-camera audit across two windows. Both use the same seek and cadence origin and compare all planes to the verified encoder input and independent decode. It runs only with a single segment worker, a qualified prefix and midpoint, and adequate memory. A failed attestation cancels the peer. | Kept after fresh matched delivery and the integrated A/B/C matrix. Serialized validation applies outside admission. |
| C1 `e0a11a7`, preview publication | Frozen Windows source reproduced error 3 at 226 → 268 characters. The normal candidate staged at 228 → 268 and a same-length replay passed at 226 → 268. Disk reopen was a cache hit. HTTP 200 and 206, independent 12-picture timestamps, 24,000 AAC timeline samples and a 1,024-sample skip were verified. A denied manifest originally left an orphan movie. | Kept. The cache uses ordinary short staging for the external renderer, extended Win32 paths for cache I/O, and same-volume publication. Rename and sidecar denials, interrupted writes, protected linked files and retry have regressions. |
| C2 `fe064d5`, export storage | A denied initial catalog rename left unregistered scratch and its marker. Storage could not safely claim it. The fix leases first, cleans its own unpublished catalog file and checks the directory and marker identities before removing an empty workspace. | Kept. Denial, prior-master and foreign-file preservation, successful retry, active leases, stale jobs and registered owner exit passed. Process death before registration remains open. |
| C3 `df94d9f`, desktop shutdown | All six real Malta monitor observations succeeded, then two WebView2 members required forced cleanup at the existing three-second cutoff. The host exited normally, reported no component cleanup failure and made zero native PCM requests. Same-protocol frozen and B2 repeats each released naturally. | The original failure remains recorded. The accepted close path explicitly disposes the owned WebView on the UI thread after save and active-job approval. The close worker can receive the normal browser exit with the UI pump still active. Malta, recovery and geometry receipts show acknowledgement and zero forced members. Rare-event incidence and multi-machine reliability remain unmeasured. [Runtime release event](https://learn.microsoft.com/en-us/dotnet/api/microsoft.web.webview2.core.corewebview2environment.browserprocessexited). |
| Harness `d547d03`, process accounting | The first supervised export fixture returned success but the job still had one member at immediate cleanup. A timed repeat observed a Windows console host at child exit. It exited naturally in 31 ms. | Record ownership both at command exit and at the existing three-second desktop deadline. Any process still present at that deadline fails the stage. Preserve the first failure and its limited attribution. |

On the matched 120-picture slot, total throughput increased from 0.523 to 0.565 pictures/s. Independent audit throughput increased from 1.973 to 3.091 pictures/s. Verification took 61.898 / 39.867 s, the encoder stage took 89.620 / 91.330 s, and the final publication subprocess took 46.005 / 48.108 s. The complete checkpoint-plus-publication wall times were 229.277 / 212.345 s, a 7.38% reduction on this one matched pair. Peak checkpoint process-tree working set rose from 3.427 to 3.448 GiB. Resource samples and both final hashes are in the [camera receipt](benchmarks/convergence/camera-delivery.json).

The baseline and candidate produced the identical HEVC Main10 UHD60 BT.2020/PQ master at x265 Slow CRF20. Each verified static HDR, 120 final-picture dynamic records, per-picture integer error against canonical Main10, and 96,000 original PCM positions per channel at [29760800,29856800), with a 1,024-sample AAC skip. The minimum picture PSNR was 54.491 dB against the 50 dB floor. Final file SHA-256 was `f6b3260b0d58f9db6381b34ac81fe438a7521b77530f60250061afd9fa394a6d`. Historical estimates of 37.2–42.5 hours still describe a conditional whole-vlog scenario. Applying the measured audit delta to all 30,682 pictures of that shot would save roughly 1.56 hours, conditional on equivalent content, eligibility and resource availability.

### Fault matrix

| Fault or stress | Evidence and result | Open qualification |
| --- | --- | --- |
| Device removal and allocation | WARP injected removal forced a complete managed fallback. Sixteen pictures passed original PTS, Main10 static/dynamic metadata and decoded-PCM checks. Allocation, encoder and author errors have separate deterministic routing tests. | Physical device loss, shared-memory exhaustion and hardware recovery on multiple adapters. |
| Queues, memory and cancellation | Native cut/seek shutdown, maximum four queued-plus-tail pictures, two PCM slots, cancellation before first byte and direct retry checked. | Sustained memory pressure, multi-hour stability and the protected 600 s / 30 min B gates. |
| Interrupted or stale export | The fixture suite exercises abrupt owner death, active owner/PID reuse, terminal receipts, launch failure and partial publication. Phase 3A uses fresh-process validation of existing checkpoints. | Abrupt death before scratch registration and full-length crash/restart reconstruction. |
| Files, permission and disk | Real NTFS failure and repair, same-length control, linked-file safety, read-after-reopen, injected permission failures and stale marker cleanup. Disk-full project-save injection is covered by the offline suite. | Physical full disk, SMB/UNC rendering, relinking and active editing of long-path originals. The cache fix is scoped to cache operations. |
| WebView, device and workspace | Fault injection into owned renderer/browser processes restored the paused edit, draft and undo/redo; retry-budget and navigation cases passed. Physical native geometry at 175% and menu hide/preset restore passed. Original shutdown outlier retained. | Physical monitor/HDR calibration, screen/device changes and population-level long-session memory. Historical intermittent RGB divergence stays open. |
| Windows distribution | Protected #26 MSI identity was checked; current qualification uses source hosts and separately identified historical trial binaries. | Candidate ordinary playback failed reversal. A replacement MSI has no local workstation playback admission. Hosted CI lifecycle and local source ZIP have their own results. |

The full project contains 78,427 pictures, 62,741,600 original samples per channel, 10 camera intervals (72,427 pictures), 18 photos (6,000 pictures), and 30 authored intervals. The original 120-picture grid has 629 slots, and the separate 600-picture grid has 147. Existing 120- and 600-picture receipts retain their own source/config bindings. Full contiguous coverage, validation across every scene, resource preflight, restart and final mux acceptance are prerequisites for any full master.

### Reproduction

Run `python benchmarks/convergence.py <new-results-dir>` for the offline generated suite. On the Windows workstation add `--worker <verified-playback-worker>` and set `VLOGCRAFT_PROJECT_TEST_WORKER` and `VLOGCRAFT_PROJECT_TEST_RUNTIME` for the WARP export/recovery case. Use the shared FFmpeg DLLs matching the playback worker. The protected native protocol, build arguments, fixture hashes and admission order are in the [executable handoff](STUDIO_3_6_0_PHASE3B_HANDOFF.md). The rejected retry diff belongs only in an isolated experiment. Preserve the recorder-off pair before considering reversal, package, protected short trials, 600-second playback, editing smoke and 30-minute editing in that order. The [original timeline procedure](phase3a-original-timeline.md) describes the camera and checkpoint controls. [Machine-readable ownership results](benchmarks/convergence/faults.json).

## Combined source-host qualification

The fresh 120-picture delivery at [37081,37201) used the integrated export application at `d547d03501057531519b4c834f66dc7f8c0870d7`. Checkpointing took 158.473 s, and a fresh process verified and published the range in 47.565 s. Minimum all-plane PSNR was 55.077 dB on picture 37,199. All 120 dynamic HDR records matched their pictures. Original 48 kHz PCM at [29664800,29760800) matched the full original mix, and muxing preserved 1,024 samples of AAC priming. A third process took 17.018 s to recognize that exact checkpoint. The 37 archived inputs and earlier output identities survived. The checkpoint stage peaked at 3.432 GiB of process-tree working set and 71.95 MiB of sampled shared GPU memory. [Physical delivery](benchmarks/convergence/integrated-camera.json).

A second, adjacent slot extended the same scene-13 cohort to [36961,37201). Extension encoded slot 248 and reused slot 249. Publication in a fresh process reused both. All 240 independently decoded pictures and all 240 final-picture HDR10+ records passed. The previously published side retained every one of its 120 metadata blocks. The minimum PSNR was 53.008 dB at picture 37,031. The cut advanced from source tick 44,818,051 to 44,819,551 at 1/90,000 and output tick 238,000 to 240,000 at 1/120,000. The original PCM interval [29568800,29760800) contained exactly 192,000 samples per channel. AAC priming remained 1,024 samples.

The extension plus joined publication took 270.285 s. Adding independent seam verification and read-only mapping brought the frozen total to 302.322 s. A further 22.828 s read-only mapping from the live worktree verified the same 34 export implementation files, pinned assets and tools, and all nine retained artifacts and receipts. Checkpoint peak process-tree working set was 3.443 GiB and sampled shared GPU use peaked at 83.95 MiB. The machine had 141.910 GB free against a 60.898 GB planning allowance. This exact cohort maps 2 of 629 slots. The historic six-slot qualification and the independent 600-picture grid retain their own bindings. The measured matched 600-picture comparison remains five-by-120 at 824.138 s and one-by-600 at 762.713 s. Those timings cover the same original pictures. [Joined delivery, resource usage and readiness](benchmarks/convergence/joined-camera.json) · [Earlier grid comparison](phase3a-original-timeline.md).

The mixed source-host export and fallback checks originally stopped because this disposable source tree lacked the package runtime. The first attempted native submission was unavailable and the second test timed out waiting for the hidden checkbox. After staging the pinned worker and DLLs privately, the real editor produced 48/48 independently verified mixed UHD pictures, 48/48 HDR10+ records, 38,400 original samples per channel, and a 51.830 dB minimum. A new job was cancelled while its native worker was running. The cancellation published no output and the application exited without surviving children. Both managed fallback routes independently matched all 12 reference pictures, their HDR10+ associations and decoded audio. The full mixed UI protocol including startup, hashing, export, cancellation and comparison took 218.649 s. The fallback UI protocol took 11.931 s. Neither duration represents encoding speed. [Integrated results](benchmarks/convergence/integration.json).

The physical format comparison matched all six pictures across a backward cut for each of an NV12 and a P010 source. For each draw, the selected source timestamp and all 460,800 FP16 output bytes matched the frozen shared worker. The isolated candidate's optional handoff matched its own default for all 12 draws with zero fallbacks. Both fixtures carried SDR transfer; this test measures sample packing, selection and FP16 transport. PQ output was independently tested in the export cases.

The offline Windows Python suite passed 319 tests in 123.500 s with zero skips. The clean source ZIP installed its own runtime interpreter and psutil 7.2.2, then served project state with external network access blocked. A second clean ZIP from final source f425d5d passed the same offline launch in 41.263 s. The two real editing projects and 31 linked files passed a before/after SHA-256 comparison. The retained GPU timing reduction was byte-identical on replay, SHA-256 `8cba880e625ad1d5db1dedfe317073996615a596d8639ec0b75d34942cad8340`. The WARP fallback, natural Windows child exit, short real-camera deliveries and offline source ZIP each have distinct identities and acceptance conditions. [Cross-phase ledger](benchmarks/convergence/ledger.json) · [Source and observer bindings](benchmarks/convergence/matrices.json).

### Editing transport and foreground attribution

The first independent three-minute editing probe recorded 18 edit attempts and zero observed underruns. Inspection of the actual transport showed that all later active snapshots had no native picture. Clock traffic stopped increasing at 700 requests. The editor selected its managed fallback after the first edit took 33.4 s. The test process exited with status 1 because all 156 preview-center samples were unobscured but none recorded foreground ownership. This run cannot establish native editing endurance or its memory cost. Its WebView private commit and heap observations remain in the ledger.

A separate physical visible / covered-unfocused / visible test reproduced a Windows observer defect. The owned WinForms window belonged to a child of the source Python launcher. The editor had foreground focus in both visible observations, while the old observer attributed neither to the editor. The covered observation was correctly reported as unfocused and obscured. The corrected observer compares the foreground process with the WinForms window's verified owner and records exact HWND equality separately. Historical package trials retain their original thresholds and verdicts.

The frozen editing control reproduced the native fallback during the first seek-and-edit. In 115 of 116 physical observations the old seek serial prevented the new worker from reporting a picture. The corrected host reached frame 458 with 33,792 PCM samples in generation 5, with zero blocked observations and zero underruns. One regression delays the obsolete reply and rejects both an old-generation picture and a wrong-frame picture. Another issues a new scrub and committed seek during startup and verifies that the latest destination gets the picture and PCM. Stop and a late startup response are covered. The physical focus regression then passed all three states on both the source launcher and the protected package. Rerun with `python tests/windows_native_edit_resume.py <editor> <generated-media> <fresh-results>` and `python tests/windows_visibility_owner.py <editor> <fresh-results>`.

### Edit-session measurements

The repeated 180 s probe recorded 18 edit batches. 18 reported resumed native playback, and 18 began with consumed PCM and a completed picture in the same generation. It observed 0 underruns, 0 browser errors, 0 processes at the original cleanup deadline and 0 survivors. 132/132 samples recognized foreground ownership and 132/132 found the preview center unobscured. The diagnostic exit was 0. This is a three-minute editing measurement. Both protected endurance gates remain pending.

| Stage | JS live heap, MiB | WebView private commit, MiB | WebView working set, MiB |
| --- | ---: | ---: | ---: |
| prepared | 4.8 | 838.8 | 935.0 |
| end | 30.1 | 1451.0 | 1611.7 |
| stopped | 30.7 | 1448.2 | 1608.9 |
| natural idle | 15.3 | 1266.9 | 1428.5 |
| native released | 15.4 | 1267.1 | 1431.7 |

Peak summed process working set was 3,604 MiB. Peak summed private commit was 4,951 MiB. Across the final three active samples the WebView private-commit slope was -10.3 MiB/min. Natural idle lasted 45 s. The probe did not force GC. The two-second process-tree PDH observer sampled 117 times and saw 122.23 MiB dedicated and 1728.54 MiB shared GPU memory at peak. These counters have different accounting rules. The short slope, idle, worker release and shutdown each describe different lifetimes; multi-machine and 30-minute leak qualification remain open.

### Ordinary playback after the editing repair

This separate comparison exercises both complete source hosts with the same frozen shared playback worker, matching generated media, AC, three UHD picture and three audio layers, no stall recorder and the ordinary 60-second observer. The historical native-worker experiment and all four of its package-host trials remain in the earlier table. The maximized unified workspace produced a 1562 × 878 surface in both arms. The corrected host missed the 59.5 FPS screen, so reversal was not admitted. Its lower skip count and shorter gap in this pair do not establish repeatability. The protected 958 × 539 protocol remains separate.

| Order and arm | Surface | Distinct FPS | Skips | Max active gap | Frame / PCM | Underruns | Survivors | Timing screen |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| ordinary-1-reference | 1562 × 878 | 58.995 | 41 | 516.999 ms | 3599 / 2,880,000 | 0 | 0 | Fail |
| ordinary-1-edit-fix | 1562 × 878 | 59.291 | 10 | 79.245 ms | 3599 / 2,880,000 | 0 | 0 | Fail |

### Requalification order recorded at 63340d3

1. The original replay left 21 incoming pictures without a packet identity. The continuation below resolves their signal packets and records whether the compositor acquired the pictures at the cut.
2. For a new native playback candidate, pass source-time and pixel parity, then the original recorder-off ordinary matched pair and reversal at 958 × 539. A locally packaged candidate, protected short trials, 600-second playback, editing smoke and 30-minute editing follow in that order. The editor correctness probe and hosted installer exercise separate gates.
3. In the exact export cohort, run read-only original-project readiness first. For an adjacent camera interval use the original segment grid, independently revalidate the existing side, and verify exact original PCM, picture associations, seam hashes and final mux. Include terminal/cross-scene/managed-effects joins before seeking approval for a whole-project run.
4. Retain the protected #26 package for editing. Exercise an interrupted pre-registration export in a disposable process and verify reopening before a real resource-pressure qualification. Physical adapter removal, measured multi-device recovery and physical HDR display calibration remain open.

See the [complete roadmap](../TODO.md#milestone-roadmap), the [cycle ledger](benchmarks/convergence/ledger.json), the [integration receipt](benchmarks/convergence/integration.json) and the [convergence pull request](https://github.com/JakubSoltysiak/VlogCraft/pulls?q=is%3Apr+head%3Acodex%2Fstudio-3.6.0-convergence).

## Continuation from 63340d3

### Playback dependency and startup

| Twelve-second instrumented run | Exact incoming pictures / signal packets | Longest fence packet per picture, min / median / max | GPU copy span, min / median / max | FPS / skips / max active gap | Peak summed working set |
|---|---:|---|---|---|---:|
| Archived frozen diagnostic | 21 / 72 | 31.908 / 69.718 / 121.413 ms | 0.923 / 1.055 / 1.337 ms | 44.098 / 185 / 729.900 ms | 3,204.3 MiB |
| Fresh frozen diagnostic with node rundown | 21 / 66 | 37.593 / 97.939 / 127.872 ms | 0.788 / 0.933 / 1.297 ms | 41.674 / 205 / 564.380 ms | 3,374.2 MiB |

Both runs reached frame 719 and delivered exactly 576,000 stereo PCM frames with zero underruns and zero surviving owned processes. The exact copy, source selection, API signal, observed kernel packets and CPU readiness can now be followed by picture. The archive had no usable node rundown. The new trace shows why a one-context join missed the event. The API broadcast to five contexts and the scheduler emitted two or five signal packets per selected picture. All 21 selected pictures missed acquisition at the cut. In the new run the 3D queue's median packet residence was 18.410 ms. The video-codec node's median was 97.939 ms. CPU observation followed its retirement by a median 0.855 ms. Nine archived and twelve new pictures also have a retained matching decoder floor/successor request. [Complete picture records](benchmarks/convergence/broadcast-fences.json) · [Executable replay and interpretation](STUDIO_3_6_0_PHASE3B_HANDOFF.md).

The collector's first launch failed on invalid provider flags. The second started and stopped normally, but the frozen editor timed out waiting for its initial recovery checkpoint. It exited cleanly before playback. The successful retry used the pinned host and worker, a fresh results directory and the original visibility and audio checks. The Node fixture reproduced a startup ordering that could acknowledge the view before the checkpoint API became available. At `4df51a1` the source editor waits for the WebView bridge. Its Windows fixture verified agreement between the browser acknowledgement, backend epoch and the sequence on disk. It reached sequence 1, served the corrected JavaScript, released WebView and left zero owned processes. The exact cause of the one frozen-host timeout was not independently established. [Windows fixture](../tests/windows_recovery_startup.py)

### Storage ownership under interruption

A disposable worker exited with code 73 after flushing the catalog staging file and immediately before publishing it. The original cleaner reclaimed zero directories. The corrected cleaner reclaimed one on restart and removed its catalog files. The existing master retained its SHA-256 and a normal retry succeeded. Cleanup requires the recorded directory identity, a matching single-link owner marker, the lease, and absence of protected references or foreign content. Legacy completed records remain readable. Crashes before a verifiable ownership record exists still leave scratch for manual review. [NTFS interruption, replacement, disk-full and retry fixtures](benchmarks/convergence/scratch-pre-registration.json)

The Windows allocation fixture imposed an 80 MiB private-commit limit on one disposable worker. A request to commit 128 MiB returned Win32 error 1455. At that point the fixture terminated its worker with code 73. The first observer asserted before Windows had drained the exited member from its job. A repeat observed one member at exit and zero after 31 ms of natural drain. In both the repeat and the integrated matrix, cleanup protected a referenced path, reclaimed one abandoned scratch directory after the reference was released, preserved the existing master and allowed another export. System-wide memory exhaustion, codec OOM and physical adapter loss remain separate open tests.

### Graphics completion probe

The frozen diagnostic was rebuilt with one change. It issued a graphics-context completion event after the producer copy and polled the event alongside the existing fence. The original fence still determined when a picture could change owners. For each of the 21 incoming pictures, the probe and fence became visible to the polling thread in the same pass. The measured lead was 0.0002–0.0006 ms. These observations bound the advantage available to this polling implementation. They do not establish the hardware signal instant between polls or the safety of transferring an NV12/P010 surface earlier. [Source patch, build identity and exact picture records](benchmarks/convergence/graphics-completion-probe.json) · [Microsoft Flush1 semantics](https://learn.microsoft.com/en-us/windows/win32/api/d3d11_3/nf-d3d11_3-id3d11devicecontext3-flush1).

The instrumented probe ran at 46.221 distinct FPS with 141 skips, a 505.782 ms maximum gap and 3,244.7 MiB peak summed working set. It reached frame 719 with 576,000 PCM frames, zero underruns and zero surviving owned processes. All 21 selected pictures matched their scheduler packets. All 21 last-retiring packets belonged to the video-codec node. Qualification still requires a measurable correction on the ordinary shared-device workload and both 60-second comparison orders. The thresholds remain 59.5 distinct FPS or higher, fewer than 30 skips, maximum active gap of 100 ms, end frame 3,599, 2,880,000 PCM frames, zero underruns and zero survivors.

### Original camera, photograph and audio checkpoints

The first candidate for a cross-scene join encountered a native end-of-stream failure before a checkpoint could be published. On a subsequent audit of the first 120-picture slot, every source clock and encoder-input hash matched, but 65 compressed pictures fell below 50 dB. The minimum was 48.546 dB at original frame 57,712. Six of seven pictures in the separately measured tail also failed, with a minimum of 49.097 dB at 57,820. Both failures block these original-project ranges at x265 Slow CRF 20.

The audit for a full-opacity upright camera clip now copies the source planes directly through the qualified blend graph. The original black-frame behavior on source exhaustion and the separate rotated-source terminal hold have regression fixtures. On the same rejected 120-picture file, the independent audit fell from 206.321 to 123.394 seconds (40.2%). All 120 encoder-input and decoded picture hashes, integer squared errors and quality verdicts agreed. Whole-delivery acceleration remains unmeasured for this change.

The bounded coordinator joined a different interval, original frames [6901, 7217), across a photograph-to-camera cut and a change in original audio. It validates the complete session manifest and source/tool identities, checkpoint bytes, encoder options, raw-input quality, picture timing and matching codec configuration before staging. A real cancellation during HDR10+ analysis preserved all three checkpoints. Restart revalidated the stored pictures and reused 221.429 s of measured checkpoint encode and verification work. The bounded publication took 64.682 s externally, including pinning. This timing starts with available verified checkpoints.

| Published range | UHD60 Main10 pictures | HDR10+ records | Original 48 kHz samples per channel | Minimum individual PSNR |
|---|---:|---:|---:|---:|
| [6901, 7217) | 316 | 316 | 252,800 | 52.457 dB |

The 16 moving camera pictures passed a second audit on the integrated upright path at a minimum 54.256 dB. The final master for this interval has SHA-256 `57abde87553cad491a9660b55be7da4aa69fecf781ec5ee90d40cc17f59cba36`. The two failed camera ranges, managed effects, whole-project checkpoint coverage, recovery at project length and the final full mux remain open. [Measurement and provenance](benchmarks/convergence/mixed-join.json) · [Coordinator usage](phase3a-original-timeline.md).

### Combined qualification

The completed master reopened in 17.534 s with the same bytes and file identity. A separate 18.590 s verification reconstructed all 316 decoded hashes and metadata associations, the original source selections and the canonical PCM, including 800 silent boundary samples. Restart publication peaked at 1.206 GiB sampled process-tree working set and 62.69 MiB scratch.

| Windows cycle | Export / playback / recovery Python fixtures | UI and transport JS tests | Additional checks | External wall |
|---|---|---:|---|---:|
| Scheduler observer and recovery startup | 22 / 31 / 38 | 28 | WARP loss/fallback, native rewind and source timebase | 39.717 s |
| Integrated scratch, camera audit and join | 23 / 31 / 44 | 28 | Same checks plus the process-limited allocation fault | 39.140 s |
| Committed implementation at `c21b220` | 23 / 31 / 44 | 28 | Same eight stages, zero survivors | 39.739 s |

The final offline workstation suite passed 335 Python tests in 117.363 s with zero skips, and the complete frontend suite passed 41 tests. On the same source, terminating the disposable WebView renderer and then browser recovered all 80 undo entries, the unsaved draft, exact tracks and output settings, the paused native picture and working undo/redo. Both recovered with zero pixels of window alignment error. The measured fault-through-verification intervals were 10.133 s and 11.016 s respectively. The host exited naturally with zero remaining processes. The protected MSI, two projects and 31 linked originals retained their SHA-256 values.

The hardware measurements were serial. The two late camera slots, frozen-host launch timeout, unsuccessful collector start, early Windows job assertion and the graphics completion experiment are retained. The complete reference consists of the [immutable first ledger](benchmarks/convergence/ledger.json), the [continuation ledger](benchmarks/convergence/ledger-002.json) and the [per-stage receipts](benchmarks/convergence/continuation-matrices.json). [Full product roadmap](../TODO.md#milestone-roadmap) · [Draft #27](https://github.com/JakubSoltysiak/VlogCraft/pull/27).

### Replay from a fresh Windows checkout

The first successful restart used the original working copy. A second test extracted the committed source through Git for Windows with automatic CRLF conversion. That changed the exact source digest embedded in the mixed join's receipt. The coordinator rejected the existing master in 17.421 s. Pinning the coordinator's checkout line endings to LF restored the original source bytes. A new Windows extraction reopened the same master in 18.000 s. All 12 protected project, master, receipt and checkpoint files retained their bytes, file identities and modification times in both trials. The restart checked the stored master hash against the receipt for the independently verified picture and audio data. The eight cross-phase stages passed again in 39.755 s with zero surviving owned processes. [Before/after identities and integrated matrix](benchmarks/convergence/ledger-003.json).

## Root-cause investigation from 1f70613

### Windows worker lifetime

At the published checkpoint, a Stop during native plan compilation returned successfully, then the obsolete start launched a worker. If a replacement start completed first, the obsolete preparation overwrote its plan and process handle. A controlled overlap produced two live child processes where the editor should own one. The corrected controller checks the generation again before creating the window surface or launching the child. Concurrent stops wait for the displaced worker to drain. The normal clock and source-plan compiler run outside the teardown lock. Both failing fixtures passed on the correction. [Controller regression](../tests/test_native_lifecycle.py).

The export watchdog had a separate ownership gap. Cancellation could arrive during creation of an audio or mux child, after the initial cancellation check and before the watchdog could see its handle. The watchdog exited, the child kept running and its operation returned success in the fixture. The corrected runner rechecks cancellation after acquiring the child and after waiting for its exit. It discards unused diagnostic output at the subprocess boundary. [Export cancellation regression](../tests/test_export_child_lifetime.py).

| Windows observation | Published control | Corrected controller or runner |
|---|---:|---:|
| Live preview workers after the two overlapping starts | 2 | 1 |
| Live preview workers immediately after Stop | 1 | 0 |
| Frontend / backend picture generation | 3 / 4 | 3 / 3 |
| Export child writes after cancellation during launch | Yes | No |
| Time from controlled launch through return | 1.060 s | 0.113 s |
| Peak traced allocations in the Python parent for 32 MiB discarded child stderr | 34,625,324 bytes | 5,730 bytes |

The Windows source hosts used the same packaged playback binary. The fixed host presented sequence frame 34 and consumed 29,824 PCM samples on generation 3 with zero observed underruns. Both complete host sessions exited with zero survivors. An initial test used an unsupported preview width and both versions rejected the request for that reason. The matched test used two supported widths and checked the exact supersession response. The export control and correction both preserved the existing synthetic master and completed the next job. The heap observation covers the managed child call alone. [Matched physical results, including the invalid controls](benchmarks/convergence/windows-worker-lifetime.json) · [Windows fixture](../tests/windows_native_start_ownership.py) · [Reproduce the allocation measurement](../benchmarks/export_child_memory.py).

### Interpreting the encoder and GPU evidence

The original late-camera slots each reproduced the same compressed packets and errors from the independently reconstructed Main10 input. The verified standalone repair spans 127 pictures and 101,600 stereo sample positions per channel. A separate original camera/photograph delivery grew from 316 to 332 pictures by adding one 16-picture slot. The full original-grid repair and master remain open. [Camera controls, repaired output and mixed-range restart](phase3a-quality-context.md).

For ordinary playback, the worker submitted the composite of all three selected surfaces and returned from `Present` at 0.683 ms in the 18-second replay's frame-90 cut. DXGI identified the matching refresh 105.828 ms after that frame's audio-clock boundary. The last selected floor's video-codec packet retired at 92.759 ms, graphics at 103.001 ms, and the compositor measured 2.562 ms of GPU execution. The later unselected successor retired after display. The correlated identities establish which material was late while leaving the exact internal kernel wait edge unresolved. [Ordinary source, scheduler and presentation evidence](phase3b-ordinary-dependency.md).

At native export completion, the old Python receipt reader also loaded all unrelated native stderr into memory. For a 32 MiB diagnostic preceding one real receipt, the old reader peaked at 100,673,658 traced bytes. Reading unrelated lines in bounded chunks reduced that to 1,203,184 bytes. Both readers recovered the same frame count, wall time and percentiles. The structured receipt can span multiple reads. Duplicate receipts still fail and a JSON prefix embedded in a diagnostic cannot start a receipt. [Native receipt reader and regression fixtures](../tests/test_native_project_render.py).

x265 chooses picture quantizers within CRF rate control. Its maximum-quantizer option is a separate setting, and its encoder-information SEI records encoding parameters. A successful capped trial therefore has a distinct configuration identity even when the preset and CRF labels agree. The project keeps its complete codec-configuration comparison. [x265 rate control](https://x265.readthedocs.io/en/stable/cli.html#cmdoption-qpmax).

The scoped repair gives x265 a negative quantization offset over the full picture only for the rejected interval. FFmpeg passes the region's offset through its libx265 wrapper as block quantizer offsets. The independently hashed Main10 samples entering the encoder stay the same. The resulting bitstream can spend more bits on those pictures while retaining the saved encoder profile. [FFmpeg libx265 implementation](https://ffmpeg.org/doxygen/trunk/libx265_8c_source.html).

The D3D11 investigation follows both the retained decoder texture and its array slice. FFmpeg represents the pair separately. libplacebo gives the shader view a specific first slice and size, and mpv requests shader-readable decoder surfaces. These are concrete mechanisms for sampling a decoder-owned frame directly. None supplies the timestamp of an individual VlogCraft GPU command. [FFmpeg D3D11 frames](https://ffmpeg.org/doxygen/trunk/hwcontext__d3d11va_8c_source.html) · [libplacebo texture views](https://github.com/haasn/libplacebo/blob/master/src/d3d11/gpu_tex.c) · [mpv D3D11 device setup](https://github.com/mpv-player/mpv/blob/master/video/d3d.c).

Moonlight serializes access when its decoder and renderer share the immediate context. GStreamer likewise protects immediate-context calls and exposes GPU completion as a separate operation. For the ordinary VlogCraft investigation, decoder readiness, context acquisition, GPU submission, completion and the swap-chain presentation must each be established for the same requested picture. [Moonlight renderer](https://github.com/moonlight-stream/moonlight-qt/blob/master/app/streaming/video/ffmpeg-renderers/d3d11va.cpp) · [GStreamer D3D11 device and fence](https://github.com/GStreamer/gstreamer/blob/main/subprojects/gst-plugins-bad/gst-libs/gst/d3d11/gstd3d11device.cpp).

### Combined qualification on 1 December

| Eight-stage Windows matrix | Wall time | Surviving owned processes |
|---|---:|---:|
| Overlapping preview starts | 39.471 s | 0 |
| Export child cancellation and logging | 37.157 s | 0 |
| Instrumentation and camera quality controls | 37.024 s | 0 |
| Initial retained key-picture worker | 38.722 s | 0 |
| Integrated editor with initial warm worker | 39.140 s | 0 |
| Integrated editor with frozen worker | 38.356 s | 0 |
| Packet-bound playback worker | 37.076 s | 0 |
| Packet-bound worker and rebuilt export worker | 37.311 s | 0 |

The final matrix passed 39 export, 36 playback and 44 recovery fixtures, 28 JavaScript tests, the process-limited allocation fault, WARP export device loss, native rewind and source-timebase checks. Full offline discovery passed 356 Python tests on the initial integrated build and again on both revised workers. The final discovery took 110.619 s. All 41 frontend tests passed. The protected MSI, two projects and 31 linked originals retained their hashes. [Matrix stages, executable hashes and fault receipts](benchmarks/convergence/ledger-004.json)

The revised source host recovered the exact unsaved edit and 80 history entries after separate renderer and browser failures in 6.737 and 6.721 s. Both restored undo/redo and the paused picture with zero alignment error. The process exited with zero survivors. This qualifies the two faults on one workstation. Sustained memory behavior, system-wide pressure, physical adapter recovery and additional workstations remain open.

The original camera quality repair passed its standalone picture, HDR10+, audio and timing checks. Integrating its provenance and restart into the normal checkpoint store remains a release gate. The first playback fix passed both timing orders and later failed a duplicate-timestamp picture test. Its packet-bound revision restored exact pixels and failed the forward 100 ms gap gate. An independently instrumented 60-second replay found that all three decoders lacked the required successor at frame 11. In a retained earlier replay, the three successor calls at frame 12 began after that picture's deadline. Phase 3A, 3B and 3C remain partial. [Original export](phase3a-quality-context.md) · [Playback, earlier MSI and revision](phase3b-ordinary-dependency.md) · [Complete product roadmap](../TODO.md#milestone-roadmap)
