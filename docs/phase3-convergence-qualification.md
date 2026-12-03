# Phase 3 integrated Windows qualification

The comparison starts at draft #27 commit `e1e0a0c5aee841aac1b78af4c8252ff85d178c92`. The daily installation remains on the protected #26 stream. The workload is the original 78,427-picture UHD60 edit. All 24 assets used by its tracks resolve on the workstation. Nine missing library entries have zero clips on these tracks. The verification profile uses a byte-identical copy of the archived project. Only bounded ranges are submitted.

## Engineering decisions

| Failure or cost | Reproduction and evidence | Change | Acceptance check |
|---|---|---|---|
| An export owner dies after publishing | A real child exits inside the destination rename. The old application reported 99% interrupted for the completed new master. | Flush a job-bound intent with the staged file identity, length, modification time and SHA-256. Serialize cancellation and the destination rename. Reconcile only the new file from this job, with a matching frozen snapshot and digest. | Death before and after overwrite, identical prior bytes, altered bytes with restored timestamp, modified snapshot, corrupt intent, cancellation and sharing denial. |
| Managed rendering can outlive an abruptly terminated editor | Ordinary subprocess creation registers a Python process object after launch. A Python finalizer cannot run after an abrupt exit. | Create the managed FFmpeg process in a non-inherited kill-on-close Windows Job Object. Limit inheritance to the three redirected standard handles. | Kill the supervisor with a live child and grandchild. Run again nested under the convergence supervisor. |
| One cleanup exception can skip later owners | The host used to propagate the first failure and log completion after a timed join without checking thread liveness. | Close export admission, signal current jobs, wait for their workers and record each independent release. A still-draining export retains its project lock. | A failed owner followed by a healthy owner, cancellation during launch, late job submission, and a still-live owner after the grace period. |
| Daily and development MSIs share installer identities | A shared UpgradeCode, component GUIDs, links and registry key make a development install unsafe on the editing account. | Add a development channel with independent Windows Installer and shell identities, installation directory and per-user settings. | Inspect both MSI databases before installation and verify registration, links, contents and the daily installation across the lifecycle. |
| Packet-correct playback misses startup deadlines | The prior diagnostic had three valid floors, three missing successors and a free compositor slot at frame 11. | Check contiguous coverage before starting the audio clock and measure submission and display independently. Investigate actual producer wake latency using the unchanged refill deadline. | Exact source pictures and packet identities first, then matched recorder-off trials on the same host and resources. |
| Slow CRF20 rejects real original pictures | Two camera slots failed the mandatory 50 dB per-picture floor. The prior repair was an isolated study. | Expose a restartable normal export job that qualifies a base attempt and at most one scoped ROI repair, then assembles original-timeline audio. | Qualify all repaired pictures, AAC timing, per-picture HDR10+ and fresh-process resume through normal controls. |

## Windows ownership and publication

The destination rename is the master commit. The job folder contains the frozen snapshot, progress and an intent written before the rename. Recovery makes a conservative decision if any binding is missing. This is a local process-death contract. Sudden power loss, remote SMB durability and controller write caching require separate tests. Hashing the final file adds a sequential read to ordinary publication.

VlogCraft's legacy managed FFmpeg executor uses `PROC_THREAD_ATTRIBUTE_JOB_LIST` and `PROC_THREAD_ATTRIBUTE_HANDLE_LIST` in the same `CreateProcessW` operation. The editor holds the job handle. Windows can therefore release the entire render-command tree when the editor exits, including the interval before the Python caller records the returned PID. The standard library bundled with Studio only exposes the handle-list attribute. The implementation uses the documented Win32 API directly. Independent Python helpers and native pipelines have their own ownership contracts. [Microsoft job-list API, commit 656e9656](https://github.com/MicrosoftDocs/sdk-api/blob/656e9656bfaef34dd29cd7ee9e1146aec17e924c/sdk-api-src/content/processthreadsapi/nf-processthreadsapi-updateprocthreadattribute.md) · [Microsoft job lifetime](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects) · [CPython 3.11.9 attribute-list implementation](https://github.com/python/cpython/blob/de54cf5be371a6f5e2e9f208c38def5f81d3ef02/Modules/_winapi.c).

On Windows, CPython's `internal_rename` selects `MoveFileExW` with replacement enabled only for the explicit overwrite case. VlogCraft retains that operation and adds an independently verifiable write-ahead intent. No third-party implementation code was copied. The Microsoft API documentation is CC BY 4.0 and CPython is distributed under the Python Software Foundation license. [Pinned rename implementation](https://github.com/python/cpython/blob/de54cf5be371a6f5e2e9f208c38def5f81d3ef02/Modules/posixmodule.c) · [Microsoft documentation license](https://github.com/MicrosoftDocs/sdk-api/blob/656e9656bfaef34dd29cd7ee9e1146aec17e924c/LICENSE) · [CPython license](https://github.com/python/cpython/blob/de54cf5be371a6f5e2e9f208c38def5f81d3ef02/LICENSE).

The export and playback implementation notes document their upstream mechanisms, pinned versions, licensing and local differences. [Checkpoint export](phase3a-checkpoint-export.md) · [Ordinary playback](phase3b-ordinary-dependency.md) · [Playback references](phase3b-upstream.md).

The standalone loopback server now closes export admission and drains background work before releasing preview resources and the listener on Ctrl+C. A bounded cleanup failure remains visible, and the listener still closes. Real loopback rebind and an active test worker cover both exits. The desktop has its own lifecycle controller. A second long-path regression reproduced a lost project lookup after a successful save: the reader returned an empty project because the ordinary Windows pathname exceeded MAX_PATH. The fixed loader and writer use the same extended-path spelling for the primary and backup. A corrupt long-path primary recovered the previous valid revision.

## Recorder-off playback on the Radeon 890M

The shared frozen Windows host, refreshed browser resources, visible 958 × 539 native surface, original three UHD60 picture/audio sources, half-second cuts and offset pattern were identical within each pair. The workstation used AC, 120 Hz, 2880 × 1800 and 168 DPI. Project opening and paused preparation were available to both arms. Every row finished on frame 3599 with 2,880,000 PCM sample frames, zero underruns and zero surviving owned processes.

| Candidate under comparison | Order and worker | Distinct FPS | Skips | Longest active gap (ms) | Outcome |
|---|---|---:|---:|---:|---|
| Exact readiness | 1, frozen control | 59.096 | 7 | 90.528 | Valid control, below 59.5 FPS |
| Exact readiness | 2, candidate | 59.237 | 25 | 309.907 | Failed FPS and gap |
| Deadline timer | 1, frozen control | 59.108 | 42 | 502.762 | Valid control, missed all three timing thresholds |
| Deadline timer | 2, candidate | 59.650 | 1 | 34.108 | Passed first order |
| Deadline timer | 1, reverse candidate | 58.663 | 53 | 541.073 | Valid individual failure |
| Deadline timer | 2, reverse frozen control | 59.042 | 3 | 33.599 | Lost foreground at 43.6 s, invalid matched comparison |

The readiness candidate spent 0 ms waiting at transport start. The timer candidate's first order showed its first advancing refresh 94.648 ms after transport and reached the first backward cut without a skip. Its reverse run accumulated 50 of its 53 skips between sampled frames 1645 and 1732. The individual failure stands even though the reverse control lost focus. An exact-source handoff and a single passing order are the highest gates on this binary. Protected MSI playback, 600-second playback, larger surfaces and the 30-minute editing/memory gate remain open.

The separate recorder-on diagnostic ran at 59.120 FPS with 41 skips, a 464.170 ms gap and zero underruns. All three source intervals and a free compositor slot existed when frame 7 entered a 97.040 ms DXGI Present. Subsequent requests missed their successors. All earlier GPU submissions had retired by frame 19, and full source coverage returned at frame 39. There were two triggers, zero torn samples and zero recorder write failures. Local DXGI usage fell from 1,562,419,200 bytes after GPU drain to 1,004,994,560 bytes after the producers joined, against a 16,256,137,216-byte budget. Nonlocal usage and budget were both zero on this UMA adapter. These samples cover two shutdown points. The longest reverse-order gap still needs an independent scheduler and GPU timeline. [Full timer, ownership and display analysis](phase3b-ordinary-dependency.md) · [Six recorder-off receipts](benchmarks/convergence/integrated-startup.json).

### First play and replay after end

The separate four-second test let each frozen host open the three-source project, present its paused picture, play to its exact 192,000-sample endpoint, then replay through the editor's normal rewind and audio preparation. The 958 × 539 preview stayed visible. All four transports in each pair delivered 192,000 samples with zero underruns and both process trees drained. Times below are milliseconds from the transport request, including the replay seek. The status column is the browser's first poll observing an advancing, completed frame in the correct generation.

| Corrected observer | First advancing status | Estimated first audio output | First advancing DXGI refresh | Readiness wait |
|---|---:|---:|---:|---:|
| Frozen control, first play | 203.6 | 49.249 | Unavailable | 0 |
| Frozen control, replay | 380.8 | 326.888 | Unavailable | 0 |
| Timer candidate, first play | 155.4 | 47.892 | 85.386 | 0 |
| Timer candidate, replay | 391.8 | 335.178 | 335.724 | 0 |

Both candidate starts displayed sequence frame 1 as the first advancing picture and reached the first backward cut without a skip. The source interval was ready 143.024 ms before first Play and 24.528 ms after replay was requested. The longer replay latency includes the normal seek and priming of original audio. These are individual observations on the same display. They cannot establish a latency distribution or qualify the 60-second workload.

The first observer recorded first-play/replay status at 198.2/469.0 ms for control and 141.4/387.6 ms for the candidate. It accepted the paused EOS anchor from the same transport generation and lost the candidate's replay display stamp. One matched repeat retained the start frame and generation together. Both sets of observations are preserved. [Four-second transport results](benchmarks/convergence/ledger-005.json).

## Original-timeline export and restart

The normal editor export job now owns its frozen project, bounded picture selection, verified video checkpoints, continuous original PCM and final HDR10+ master. File ranges below are half-open. All 127 original camera picture selections retained their source PTS/DTS independently from the authored 60/1 output clock.

| Original pictures | Base minimum (dB) | Below 50 dB | Repaired minimum (dB) | Below 50 dB after repair | Video bytes, base → accepted |
|---|---:|---:|---:|---:|---:|
| [57694, 57814) | 48.546 | 65 | 51.288 | 0 | 4,063,909 → 10,914,244 |
| [57814, 57821) | 49.097 | 6 | 52.167 | 0 | 229,886 → 715,973 |

The first normal indexed attempt reached the verified repair and failed posting the first content-addressed file to a 262-character path. The destination remained absent at 580.437 s. Explicit Windows I/O paths repaired publication with the OS long-path setting disabled. The subsequent cold prepared-input job published 127 pictures in 620.308 s from submission to observed completion. The standalone verifier freshly decoded the master, regenerated all 127 HDR10+ records from the final pictures and independently encoded the archived original PCM range [46,155,200, 46,256,800). Both AAC packet and presented sample hashes matched with 1,024 samples of priming and a 101,600-sample stereo endpoint. The published MP4 was 11,687,833 bytes, SHA-256 `94d7dad91e2381f96f07887c9e101213c42f3730ad7c1e658ea4fafecc25aec3`.

The [57694, 57828) extension crossed into the next photograph. Cancelling during preparation of segment three left exactly two committed receipts. A fresh server reused those two, generated the incomplete photograph segment and was cancelled again during active HDR10+ authoring. Its store had three committed receipts and its destination remained absent. A third server published the 134-picture result in 25.817 s with all three reused. All three server scopes drained. The two processes present just before closure were the server interpreter launched through the venv and its console host. No media worker remained. Regenerating the original 127-picture delivery at a fresh destination from two verified checkpoints took 25.301 s. Reopening its existing verified output took 7.428 s and preserved its NTFS file identity, modification time and digest.

For the seven-picture test alone, the indexed and prepared routes produced identical canonical pictures, packet and decoded hashes, all integer picture errors, codec configuration, original audio and final MP4 bytes. Cold submission-to-terminal times were 62.590 s indexed and 73.434 s prepared. The editor keeps the indexed default for eligible cameras. The prepared route remains explicitly selectable for matched tests.

The complete 127-picture indexed comparison subsequently took 574.118 s with zero reused slots. It reproduced the prepared route's entire delivered file, including the repair outcomes, every codec configuration and every per-picture integer error. The process tree peaked at 4.28 GiB of private commit for indexed and 3.89 GiB for prepared. These are aggregate process commitments. Two subsecond, low-resolution correctness fixtures ran during the indexed repair. No second hardware benchmark ran beside it. This is one observation per route, and the difference is insufficient to promote prepared camera input.

### A measured first-export improvement for photographs

The original range [7195, 7208) contains the final six pictures of a 300-picture photograph, then seven camera pictures. Previously the managed renderer evaluated and discarded 294 earlier photo pictures. The checkpoint coordinator now checks the entire scene for a single constant image, verifies its PNG/JPEG has one picture, runs the normal color and geometry graph at the authored scene origin, and holds the quantized Main10 result. Keyframes, fades, transitions, other visible layers, animations and unrecognized formats retain the existing graph. The original slot boundaries, encode profile and all-picture verification still apply.

| Cold original range [7195, 7208) | Previous | Candidate |
|---|---:|---:|
| Static photo raster, seconds | 142.688 | 3.034 |
| Entire submission through publication, seconds | 176.073 | 36.494 |
| Peak summed process private commit, MiB | 3,407 | 3,503 |

Both slots had identical canonical pictures, packet and decoded hashes, integer reconstruction errors, HEVC configuration and original audio. The MP4 bytes were identical, SHA-256 `39bdd12d9a9961ee10305706e1c36c636185a062b5e19587372bf8d1bccb89a0`. Independent verification regenerated all 13 HDR10+ records and the reference AAC for 10,400 stereo sample positions. This 79.3% wall-time reduction applies to the measured stationary-photo tail; it does not estimate the camera part of the project. A generated masked, rotated still and a separate opacity-keyframed control also matched the full original-scene raster byte for byte. Historical deliveries and proofs are retained. The changed implementation keys new jobs separately.

## Installed Windows editing, recovery and resources

The local development MSI was built from `4f6ea0b2182af7187ee30e91fdc8e1d423a4c778` and is 286,495,514 bytes. Its SHA-256 is `3b9c7326b0fa6e6e99526a23dffd8e6b5771557547bc492a1c321eb616cb07cb`. Its ProductCode is `{6CA53CB5-9D61-421B-B85C-3CABE09A3634}` and its UpgradeCode is `{FE8621DD-B297-4852-8AA1-4DB04A690106}`. The bundled native playback worker is `488d2c6d4b2b8c310429487c294fc10dbc1a88cf5db6aaae0eb29e8063fd42a5`; the project export worker is `8631bf82f5ac0611ddcab5224df79770514cef04cbe9e88a6b3076c0296c4b04`. The MSI database and all components, registry keys, destinations and shell links were checked against the protected product before registration. All 61 installed bundle checks passed, including the EXE, approved icon, web assets and matching native runtime.

| Offline installed exercise | Observed outcome |
|---|---|
| Editor startup and role faults | Startup/close passed; four injected WebView failures exercised recovery budget and manual Retry. The host exited normally, with zero forced members. |
| Large draft, renderer and browser exit | The renderer recovered in 7.167 s and the browser in 8.105 s. Both restored the unsaved draft, every one of 80 history entries, exact undo/redo and paused position. Physical alignment errors were zero on all four coordinates. |
| Background export | An actual renderer failure preserved the unsaved draft and the authorized export. All 720 UHD60 pictures decoded. |
| Project Switcher and workspace | Opening another recent project during export preserved all 240 pictures. New, Open, Locate, Save As, pin, remove, discard/cancel and focus restore passed. Menus, workspaces, resizable panels, timeline commands and Inspector checks passed on generated projects. |
| Real editing work | Disposable copies of the Malta and 78,427-picture edits passed library, selection, Auto-Append, linked ripple, fixed soundtrack, undo/redo and save/reopen checks. |
| Private camera recovery | Three physical camera inputs, including two using the linear HDR preview path, passed owned renderer fault, unsaved draft, position, color contract, reopen and native stop checks. Each restored six-second playback delivered 288,000 samples with zero underruns. File hashes matched before/after. |
| Bounded export UI | Start, cancel, close, reopen and Resume produced a verified 12-picture UHD60 HDR10+ master with 9,600 original samples per channel. The fixture used managed contrast; its minimum was 66.566 dB. |
| Original camera repair through the installed UI | On [57694, 57821), Cancel interrupted the second slot's repair. After closing and reopening the editor, Resume reused the first verified slot and produced the same 11,687,833-byte master as both cold command-line routes. The separate verifier matched all 127 decoded pictures to their HDR10+ records and checked the independent AAC against 101,600 original stereo sample positions. The UI exercise, including both launches, took 631.743 s. |

The first installed original-range observer ended during preparation. Its job was cancelled and its output was retained separately. The corrected observer waited for the backend's reported second-slot repair before clicking Cancel. Development-channel removal subsequently passed the registration and shortcut checks for both products. The protected daily editor remained installed.

Three finite prepare/seek/stop cycles on the same installed host used the same six-second, three-source UHD60 fixture. Starting private commit was 1,332.5 MiB. The active readings were 4,141.2, 3,991.3 and 3,967.8 MiB, with 6.61–7.34 GiB of available system commit. After stop and two seconds idle the readings were 1,475.1, 1,394.6 and 1,396.4 MiB. Settled handle counts were 5,772, 5,792 and 5,777, and thread counts were 270, 271 and 270. All three native/media process counts reached zero in 641, 265 and 266 ms, and the host scope closed with zero survivors. This finite workload supports bounded release. It leaves sustained WebView growth and playback endurance open. No forced garbage collection, frame-cache reduction or system GPU reset was used.

## Combined regressions on the packaged runtime sources

The final offline Windows discovery passed all 382 Python tests in 140.350 s. The frontend passed all 42 tests. Both reported zero failures and zero skips. Earlier in this run, 381 Python tests passed before the additional long-project regression entered discovery. The installed binary and both native workers came from commit `4f6ea0b`; the subsequent changes update observers, evidence and documentation.

All eight stages passed in each of three integrated cycles (48.165, 59.525 and 50.606 s, measured by their supervisors). The last cycle used both workers embedded in the final MSI. It passed 50 export, 36 playback and 59 recovery fixtures, 29 transport/UI tests, real process-limited allocation denial and recovery, WARP export device removal, native backward-seek picture comparisons and native VFR source-timebase readback. Every stage drained to zero owned survivors. The bounded 134-picture extension and the accelerated mixed 13-picture delivery also passed fresh independent audio and HDR10+ verification. All 33 protected original project/media hashes and the daily installer hash matched the pre-run inventory. [Sanitized campaign ledger](benchmarks/convergence/ledger-005.json).

## Full-vlog preflight

The normal coordinator's current plan covers 78,427 pictures, 62,741,600 original stereo sample positions per channel and 24 referenced sources. Its 120-picture grid produces 667 slots with a largest canonical raster of 2,985,984,000 bytes. Its 600-picture grid produces 145 slots and a 14,929,920,000-byte raster. The older investigative grids and their receipt counts retain their original identities. Grid, source, effect, tool and implementation changes have their own cache keys. Prior delivered files and proofs remain independently verifiable.

The weekly export workflow currently uses one encoder. Earlier measurements on a different 120-picture camera interval gave 352.396 s and 3.40 GiB working set with serial 40-picture slots, versus 244.482 s and 6.71 GiB with two workers. On this campaign's repair-heavy interval, one indexed export alone reached 4.28 GiB of private commit. Two simultaneous repairs plus the editor and final authoring still require a measured commit reserve and a matched failure/restart test. The prior 30.6% parallel gain applies only to its measured interval. [Original matched worker layouts](phase3a-original-timeline.md).

Keep room for 250,966,400 bytes of original stereo PCM, decoded PCM, encoded video checkpoints, staged checkpoints, authored and provisional masters, and the previous output during replacement. Applying the measured 127-picture repair-heavy rate to every picture would give 98.5 hours indexed or 106.4 hours prepared. The earlier scene-weighted estimate of 37.2–42.5 hours assumes fewer repairs. Neither model measures a full delivery. Repair incidence, the photo share, scratch space at launch and assembly costs across all scenes still determine whether the editor can sustain a weekly delivery. [Original-timeline export history and storage model](phase3a-original-timeline.md).

To reproduce the plan, run `python benchmarks/phase3a_checkpoint_job.py plan $ProjectCopy --grid 120` and repeat with `--grid 600`. The current tool's normal start, cancellation, status, watch, resume and independent verification commands are documented with their arguments. Omitting `--frames` requests the entire timeline. Keep that invocation for the separately authorized master after reserving scratch and a new destination. [Local editor and CLI procedure](phase3a-checkpoint-export.md#isolated-local-qualification).

Use the development EXE from the installed **VlogCraft Studio Development** Start entry or launch `& $DevelopmentExe --project $DisposableProjectCopy` in PowerShell. For a reproducible server-driven excerpt, use a fresh local profile and a new output file. In one terminal run the first line below. Run the other commands from another terminal. Keep the job ID returned by `start`. Stop the local server with Ctrl+C between a terminal cancellation and fresh-process resume, then run the same `serve` command again.

```powershell
python benchmarks/phase3a_checkpoint_job.py serve $ProjectCopy $Profile --runtime $Runtime
python benchmarks/phase3a_checkpoint_job.py start $NewOutput --frames 57694 57828 --prepared-camera
python benchmarks/phase3a_checkpoint_job.py status
python benchmarks/phase3a_checkpoint_job.py cancel
python benchmarks/phase3a_checkpoint_job.py resume $JobId
python benchmarks/phase3a_checkpoint_job.py watch
python benchmarks/phase3a_checkpoint_job.py verify $Profile $NewOutput --original-pcm $ArchivedWave --original-pcm-sha256 $PcmDigest
```

The archived reference PCM digest for this revision is `41c6e490b7149242efec3957af4c12fc6129c6f77a1736aed7fc28119cac1cac`. Keep the original media, local paths and raw qualification artifacts on the workstation. The delivery MP4 is the sole published media artifact in the chosen output directory. Detailed slot proofs, accepted checkpoint media, original AAC/PCM proofs and job snapshots live in the private profile's `export-checkpoints` and `export-jobs` directories.

## Roadmap after this campaign

The campaign retained the initial readiness failure, both timer orders including the invalid reverse control, the long-path publication failure, the first source-path recovery CI failures and the failed installer UI observers. One timer build invocation failed before compilation because its child Git configuration was incomplete. A clean environment produced the frozen worker. Two save fault injectors needed to address the new long-path spelling; the expected hard exit and disk-full exception then reproduced. A small raster fixture initially omitted a required interpolation mode and passed after it supplied real linear keyframes. The first installed observers matched only the daily window title. Their replacements still require process ownership and now recognize either exact product title. The first original-camera UI observer read a pending asynchronous result before the second repair. It cancelled safely in preparation without publishing any output. These attempts contribute no passing performance samples.

| Milestone | Implemented and verified scope | Next qualification or development |
|---|---|---|
| 3.3 desktop foundation | Offline Windows NLE, original-file linking and native large-file drop, multitrack editing, project recovery, installer and source protection | Preserve migration, undo/redo, large-file import, offline operation, desktop identity and MSI lifecycle on each release. |
| 3.4 playback and stability | Rational/VFR clocks, native preview development, audio-worklet cleanup, WebView recovery and workstation measurements | Resolve the long shared-device stall, larger previews, long sessions, device recovery and memory under real editing loads. |
| 3.5 HDR editing | Managed FP32 Rec.2020, Main10/PQ, HDR10+ authoring from final pictures, supported layers, creative controls, transitions and original audio crossfades | Qualify further effects, color-managed camera profiles, compatible physical HDR displays and long mastered delivery. |
| 3.6 Phase 1 | CPU rendering reductions for stills, mattes and affine operations with a managed reference | Preserve reference fidelity as more operations accelerate. |
| 3.6 Phases 2A–2D | Native rendering benchmarks, FP32/FP16 comparisons, exact zimg conversion, faster HDR10+ statistics, resident decode and bounded saved-project GPU spans | Retain exact source/color proofs. Expand supported adapters, effects and ranges. Some earlier packed GPU control runs failed their per-picture gate. |
| Phase 3A | Strict adaptive quality repair, joined mixed ranges, restartable jobs, original-timeline audio, verified publication and a measured stationary-photo improvement | Broaden real effect/scene coverage, qualify the cache and assembly at full project scale, budget disk and obtain separate master authorization. |
| Phase 3B | Correct packet identity, bounded lookahead, high-resolution refill expiry, exact pixel/clock checks and a first-order short pass | Identify the blocking Present/scheduler dependency, pass both recorder-off orders, then packaged short, 600 s playback, editing/memory endurance and larger surfaces. |
| Phase 3C | Windows process-tree containment in the managed executor, application teardown, recoverable publication, checkpoint cancellation and long path recovery | Extend crash-time containment to the other native/helper launch paths, qualify long-running resource behavior and independently test remote storage and device recovery. |
| 3.6 final release | The #26 daily MSI remains available; #27 carries reviewable integration | Full mixed master, repeatable 4K60, physical HDR viewing, release/license/signing review, recovery matrix and complete installer acceptance before promotion. |
| VC-EDIT-001 and VC-EDIT-002 | Library focus/Delete/Escape, responsive tiles/List, persistent Auto-Append, linked ripple editing, switcher, seven menus, four workspaces, resizable panels and contextual Inspector | Broader cross-track ripple, markers, keyboard customization, persistent history, nesting, accessibility and more physical DPI/display combinations. |
| Professional editing and interchange | Existing motion, keyframes, masks, compositing, transitions and grading have tested subsets | Curve editing, Bezier/matte work, stronger keying, planar tracking, stabilization, multicam, graphics, captions and qualified interchange. |
| VC-AUD-011 | Original stereo mix, sample clocks and bounded AAC controls verified | Nondestructive loudness and true-peak mastering, compression, speech-aware ducking, outdoor-noise treatment and preview/export parity. |
| Grading, Log and HLG | SDR/PQ, profiled stills and several scopes/transforms implemented | Calibrated Log/HLG transforms, curves/wheels, LUT and shot matching, scopes and real HDR displays. |
| Offline AI | Local proposals and explicit approval are available; core editing remains offline | Broader multitrack assistance and offline models with consent, licensing and non-destructive change review. |
| 4K120 and 8K60 | UHD60 is the measured baseline | Separate decode, timing, memory, color and delivery budgets. Qualify 4K120 first; 8K60 remains research. |

The canonical roadmap retains all individual priorities, acceptance cases, hardware targets and deferred items, including optional enhancement, upscaling and interpolation. [Complete VlogCraft roadmap](../TODO.md).
