# Ordinary shared-device playback at a backward cut

## The retained ordinary trace

The shared-device compositor samples the decoder’s NV12 array slice and holds the original `AVFrame` through its render-completion query. It does the same for P010. The independent-device experiment copies each selected picture and gates ownership on a producer fence. The shared-device implementation can still depend on video work through FFmpeg’s device lock, D3D11 surface ordering and the graphics queue.

A retained 60-second eager-polling diagnostic recorded an actual backward cut at sequence frame 900. The worker from `2e6b218` last submitted frame 813 during the wider stall. At frame 900, all three layer requests switched to decode epoch 11 with original target PTS 0 at time base 1/15360. No layer had a floor or successor. At the first inspection of the three layers, PTS 0 was still absent at frame 901. The first observations of PTS 0 in the new epoch came 39.9–47.6 ms after the frame 900 request. All three still lacked the successor when inspecting frame 903. The capture proves a source-selection prerequisite was missing in that worker. Its older eager polling policy and wider catch-up stall limit comparison with the current source-first worker. The retained per-lane GPU records cover packet residence and lack an exact picture-to-packet join for this cut. [Historical campaign and observer scope](STUDIO_3_6_0_PHASE3B_PLAYBACK.md#polling-order-and-continuous-cut-rollback)

A bounded, zero-loss reduction of that archived ETL found 22, 20 and 20 complete decoder-issued packets in the 150 ms around the cut. The longest residence by issuing lane was 150.363, 143.831 and 143.070 ms. The interval had zero renderer-issued packets, zero correlated video API calls and zero matched DMA pairs. Its original evidence cannot establish which decode command produced the exact PTS 0 pictures.

## Current source-first worker

Two AC-powered shared-device captures kept the usual 958 × 539 preview, 120 Hz desktop, and all three UHD60 picture and audio layers. Both had zero ETL event and buffer loss. The source selector found all three exact pictures before the end of each cut interval, and the worker submitted all seven and eleven backward-cut frames respectively. Matching DXGI present IDs verified that every cut frame reached a display refresh. Several reached that refresh after their audio-clock presentation window.

At frame 90 in the 18-second replay, the three newly decoded PTS 0 pictures were in their source queues at −42.754, −13.088 and −7.275 ms relative to the cut start. The `0 ≤ target < 256` intervals were selected at +0.202 to +0.204 ms. The compositor acquired those exact surfaces by +0.243 ms. `Present` returned at +0.683 ms. The three selected codec-node packets retired at +19.727, +54.194 and +92.759 ms. Their individually matched packet lifetimes were 64.368, 71.441 and 102.254 ms. The graphics packet enqueued at +0.431 ms and retired at +103.001 ms. Its D3D11 composition timestamp span measured 2.562 ms. The render query was first observed complete at +107.973 ms.

DXGI present statistics identified the frame 90 display refresh. In this sample the present and synchronization refresh counts agreed. The synchronization QPC sample was +105.828 ms relative to the estimated audio-clock cut start. It gives the approximate time of the recorded refresh. At 120 Hz, physical scanout occupies a refresh period of about 8.333 ms. The exact kernel dependency edge and video DMA start/stop interval remain unobserved. The selected codec work was outstanding well past the 16.667 ms picture interval, while CPU selection, compositor acquisition and `Present` calls had finished. The 3D retirement followed the last selected video retirement on all measured backward cuts. This supports a dependency on the freshly selected decoder surfaces and leaves other graphics queue delay unallocated.

The successor of the last selected frame 90 picture retired at +110.526 ms, after the display refresh. The successor was necessary to prove the source interval on the CPU. The renderer sampled only the required floor surfaces. The separate-device experiment instead waits for its explicit broadcast fence to retire before acquiring a transferred picture.

The warm-cache fallback already provided an alternate original surface in six layer selections across the two captures. At frame 270 in the 18-second replay, source 2 used PTS 0 from decode epoch 0 in place of its new epoch 3 surface. The cut's matched display refresh sampled +6.644 ms. At frame 900 in the fresh replay, all three new-epoch sources selected PTS 0 on time. The last selected codec packet retired at +43.349 ms, graphics retired at +50.696 ms and the display refresh sampled +60.067 ms. These are separate workloads and playback conditions from the archived eager-polling frame 900 miss.

## Reproduction

Build the isolated diagnostic worker with the pinned Windows lab SDK. `refill-build --ordinary-trace` extracts the native source from `1f70613e11cbb41be4343bad4578618332c76931` and applies the [diagnostic patch](../benchmarks/windows/ordinary-picture-trace.patch) in a temporary directory. The receipt pins the base commit, patch bytes, native build inputs, toolchain archives and worker hash. Prepare a fresh `refill-image.private.json` from the existing frozen `cand4` host and the protected three media fixtures. `refill-prepare --comparison ordinary` retains the established package and media checks. Run the recorder with the original 958 × 539 display surface and review the private conditions before interpreting timing.

```powershell
python benchmarks/phase3b_stall_campaign.py --results $build refill-build --ordinary-trace
python benchmarks/phase3b_stall_campaign.py --results $image refill-prepare --comparison ordinary --latest-msi $cand4 --prior-msi $cand3 --media $media --diagnostic-worker "$build/VlogCraftNative.exe"
python benchmarks/phase3b_broadcast_capture.py "$image/refill-image.private.json" $run --ordinary
python benchmarks/phase3b_ordinary_evidence.py "$run/ordinary.private.csv" "$run/gpu.private.etl" "$run/ordinary-evidence.json"
```

The renderer projects the end of each cut picture's 60 Hz interval from an identified audio-clock sample. A missed renderer request uses the nearest sampled frame and has lower deadline precision. The trace preserves decoder epochs, original packet and frame PTS, selected source intervals and exact surface identity. The reducer joins an identified FFmpeg packet only when a single hardware surface allocation and one Direct3D11 decoder Begin/EndFrame pair occur in its call. A selected frame held in the existing warm cache can bind to its earlier decode epoch. The compositor submit serial joins acquisition to composition, query completion and DXGI `Present`; a matching present ID in flip-model statistics witnesses presentation at the recorded refresh. The QPC sample for that statistic may be taken on a different refresh, which the receipt reports explicitly. [FFmpeg packet and receive behavior](https://github.com/FFmpeg/FFmpeg/blob/n9.0.2/libavcodec/decode.c) · [Microsoft DXGI flip statistics](https://learn.microsoft.com/windows/win32/direct3ddxgi/dxgi-flip-model#frame-synchronization-of-dxgi-flip-model-apps)

DxgKrnl packet enqueues and retirements use an exact context, submission sequence and packet identity. DMA start/stop pairs are reported independently when present, as are the compositor's D3D11 GPU timestamps. Queue residency includes scheduling time. The 12-second capture is diagnostic. Recorder-off acceptance still uses both 60-second comparison orders and the original playback, PCM and cleanup thresholds.

| Instrumented trial | Distinct FPS | Skips | Maximum active gap | Final frame / PCM frames | Underruns / surviving processes |
|---|---:|---:|---:|---:|---:|
| 12-second replay | 59.188 | 4 | 59.627 ms | 719 / 576,000 | 0 / 0 |
| 18-second replay | 58.245 | 23 | 120.304 ms | 1079 / 864,000 | 0 / 0 |

The first launch initialized and cleaned up its ETW session. The default Python interpreter exited before playback because Playwright was absent. The two successful replays used the qualification environment and the same pinned worker. Complete sanitized picture, packet, display and failed-launch records are retained. [Ordinary dependency measurements](benchmarks/convergence/ordinary-dependency.json)

## Warm-surface candidate

The [isolated candidate](../benchmarks/windows/warm-rewind-picture.patch) starts with the existing decoded warm cache. At a successfully adopted backward cut in live shared-device playback, it may prefer the cached key picture if the cached and live intervals have identical floor and successor PTS, the source clip and transport generation match, and both floors use the same D3D11 texture array. It retains the existing four-picture queue, and both alternatives use the renderer's existing `AVFrame` lifetime and completion query. The candidate counter reports selection calls, including any repeated requests for the same sequence frame.

Build the candidate with `refill-build --warm-rewind`. The focused direct check compares actual NV12 and P010 FP16 readbacks after exercising both live and cached selection, a different successor, another clip and another transport generation. The original source rewind, source time-base and picture-handoff parity fixtures use the separately built candidate executable. The recorder-off `refill-prepare --comparison ordinary` workflow uses the verified frozen worker and the candidate in the declared R→F order. It admits the reverse order after a valid first pair and passing candidate timing screens. [Warm rewind fixture](../benchmarks/windows/warm_rewind_check.py) · [Parity fixture](../tests/native_picture_handoff.py)

Both direct hardware checks selected separate warm and live slices of the same pool and matched all 460,800 FP16 output bytes. A different successor timestamp, clip or transport generation preserved live selection. The established parity fixture matched all six NV12 and all six P010 draws with zero handoff fallbacks. The cross-phase matrix ran eight stages with zero survivors in 38.722 seconds on worker SHA-256 `859252e3a671a72106d3fca1c5eb06c80a09cd6ff37f5174d3df72ace6324329`. It included 120 checked VFR source-frame pairs, exact seek through a prepared rewind, cancellation during a subsequent rewind and source-clock color readback. [Build, tests and integration receipts](benchmarks/convergence/ordinary-dependency.json)

| Recorder-off order | Worker | Distinct FPS | Skips | Maximum active gap | Timing screens |
|---|---|---:|---:|---:|---|
| R→F | Frozen R | 59.304 | 35 | 412.825 ms | Fail |
| R→F | Warm rewind F | 59.752 | 0 | 34.423 ms | Pass |
| F→R | Warm rewind F | 59.554 | 0 | 47.217 ms | Pass |
| F→R | Frozen R | 59.679 | 0 | 31.387 ms | Pass |

Both pairs passed all workload controls at 958 × 539. All four trials had the exact final frame 3599 and 2,880,000 PCM frames, zero underruns and zero surviving processes. The candidate recorded 39/39/39 warm hits by decoder in the forward order and 37/39/39 in the reverse order. Both candidate observations qualify for the next Windows package stage. The reverse-order frozen run also passed and recorded the shortest gap of the four arms. The first frozen worker had already skipped 33 pictures by frame 47 and all 35 by frame 79, before its first backward cut at frame 90. Its 412.825 ms aggregate maximum gap lacks cut-level attribution. [Matched-pair reviews](benchmarks/convergence/ordinary-dependency.json)

## Instrumented warm-surface verification

The matching 18-second replay acquired the already-retired epoch 1 key surface at all 33 cut selections. It submitted and displayed all 11 exact cut pictures. At frame 90, the selected surfaces' codec packets had retired about 3.28 seconds earlier. The graphics packet retired at +5.267 ms and the matching DXGI refresh sampled +9.697 ms. The newly decoded PTS 0 packet for the last source still retired at +22.222 ms. The warm surface allowed the compositor to present before that freshly decoded surface's packet retirement. The same ordering occurred on every measured cut in the warm replay.

| Eleven cut frames in each 18-second trace | Default source-first | Warm rewind |
|---|---:|---:|
| Recorded display refresh after cut, min / median / max | 6.644 / 39.130 / 105.828 ms | 6.088 / 9.530 / 13.262 ms |
| Graphics packet residence, min / median / max | 3.324 / 34.812 / 102.570 ms | 3.549 / 4.371 / 5.393 ms |
| Composition GPU timestamp span, min / median / max | 2.225 / 3.964 / 5.820 ms | 2.794 / 2.984 / 3.468 ms |
| Latest newly decoded floor retirement after cut, min / median / max | 25.531 / 40.628 / 92.759 ms | 22.222 / 39.824 / 45.441 ms |
| Selected previously decoded surfaces | 4 / 33 | 33 / 33 |
| Display refresh samples within the picture interval | 2 / 11 | 11 / 11 |

Each trace matches all 66 incoming floor/successor pictures to a unique codec-node packet, with zero lost ETL events or buffers. The compositor uses the selected floor to render and the CPU uses the successor to prove the interval. The intervention bypassed the newly decoded floor's dependency while the median retirement relative to the cut stayed near +40 ms. Exact codec DMA execution and the driver's wait object remain unresolved.

The instrumented warm replay recorded 58.348 distinct FPS, 13 skips and a 92.469 ms maximum active gap. It reached frame 1079 and 864,000 PCM frames with zero underruns and zero surviving processes. The 18-second default and warm runs measured peak summed working set of 4,013.5 and 3,580.9 MiB. All four recorder-off arms measured 3,699.9–3,859.5 MiB. Every trial retained a four-slot compositor and a maximum source queue of four, with the same estimated 1,245.85 MiB retained texture footprint. Those are bounded short-run observations. [Per-cut identities, timings and operating conditions](benchmarks/convergence/ordinary-dependency.json)

## Picture identity after an ambiguous rewind

The worker used in the two passing ordinary pairs had a correctness defect outside those fixtures. A generated AVC file contains two different key pictures at PTS 0 with the same following distinct timestamp. GPU readback of its live floor produced SHA-256 `c22aa2f9…53cb28`. Reusing the retained floor produced `905e7176…473116`. Both surfaces came from the same texture pool.

The revised worker carries the original MOV/MP4 sample position, byte size, PTS and DTS across FFmpeg reordering into each eligible progressive AVC or HEVC key frame. Reuse requires matching sample identities. An unknown identity leaves the live decode in use. A repeated timestamp in the cached window also disables that window's fallback across a seek. Decoder and texture budgets are unchanged.

On the Radeon, the revised worker returned all 460,800 correct FP16 bytes for the ambiguous floor, retained exact NV12 and P010 reuse on the two ordinary files, and rejected a different packet at the same timestamps. All twelve separate parity draws passed. Run `benchmarks/windows/warm_rewind_check.py --current` with the fixture directory and a fresh output directory to reproduce the three cases. [Matched readbacks and worker identities](benchmarks/convergence/key-sample-identity.json)

### Packaged host before the identity correction

The 286,417,495-byte development MSI built from `5616257` passed all 59 administrative-image checks, including the executable icon and native runtime. Its actual-layout preview measured 1562 × 878 at Windows scaling of 175%. All three runs reached frame 3599 and exactly 2,880,000 PCM frames with zero underruns, zero alignment error and zero surviving processes.

| Worker on the same host | Distinct FPS | Skips | Maximum active gap | Passed timing |
|---|---:|---:|---:|---|
| Initial warm candidate | 58.997 | 35 | 430.212 ms | No |
| Frozen control | 59.235 | 27 | 273.170 ms | No |
| Warm candidate repeat | 59.570 | 1 | 39.489 ms | Yes |

The first candidate accumulated all 35 skips by frame 65 and the frozen control all 27 by frame 58, before the first backward cut at frame 90. Both recorded source waits during startup. The status samples cannot identify the precise cause of those waits or assign the longest gap to a particular picture. The passing repeat retained its single skip, observed by frame 871. This development MSI predates the duplicate-timestamp correction and is unsuitable for daily use. [Per-attempt conditions and package checks](benchmarks/convergence/package-root-cause.json)

### Packet-bound worker qualification

| First recorder-off pair, 958 × 539 | Distinct FPS | Skips | Maximum active gap | Peak summed working set |
|---|---:|---:|---:|---:|
| Frozen control | 59.768 | 2 | 49.941 ms | 3,677.9 MiB |
| Packet-bound candidate | 59.686 | 10 | 120.952 ms | 3,849.6 MiB |

Both arms met the original workload controls, reached frame 3599, delivered 2,880,000 PCM frames and exited with zero underruns and zero surviving processes. The corrected worker had already accumulated nine skips by frame 19 and all ten by frame 62. It subsequently reused the tested key picture 39 times on each decoder. The 100 ms maximum gap gate withheld the reverse order, a new package and the long playback and editing trials. [Complete valid forward pair](benchmarks/convergence/key-ordinary.json)

Two separate 12-second recorded replays each submitted all pictures with zero skips. Their maximum active gaps were 26.282 and 31.394 ms. A recorded replay with the full 60-second workload had 12 skips, a 109.317 ms maximum active gap and zero audio underruns. All skips had accumulated by frame 42. The first missing selection was frame 11. All three live decoders had the requested floor at stream tick 2816 and an empty successor queue. An available GPU slot could accept a composite. All three source intervals next verified at frame 13, 39.541 ms after the frame-11 request.

The watchdog sample 6.324 ms after that miss showed one producer holding the shared device inside packet submission and the other two waiting to submit. Its 100 ms continuous non-submission trigger did not fire. The recorded maximum Present interval and the watchdog measure different events. The trace identifies a missing prerequisite for exact source selection during startup. It does not time the individual decoder packets responsible for the recorder-off maximum. The next controlled comparison should bind those successor packets to their decoder transactions and retirement while preserving the original four-picture queue and exact VFR rules. [Recorded first request, decoder states and timing](benchmarks/convergence/key-ordinary.json)

### Startup in three retained scheduler traces

The first missing startup requests in the earlier instrumented captures occurred at frames 9, 12 and 6. Their ETW and application observations were matched within each recording by source, decoder epoch, frame, stream tick and performance-counter time. All 18 floor and successor pictures matched one video-codec packet each. The ordinary 18-second replay missed frame 12 and next drew frame 18. Its three floor packets had already retired 36.548–71.482 ms before frame 12 began. FFmpeg returned those floors 21.064–21.843 ms after the boundary. All three successor packet calls began after the frame's 16.667 ms interval. Their decoded pictures reached the CPU queues at +31.236 to +41.341 ms, with GPU retirement later at +145.068 to +153.848 ms.

The other two first requests recovered in the same picture interval. Their successors reached the queues at +8.597 to +8.925 ms for frame 9 and +4.678 to +5.083 ms for frame 6. This distinguishes startup decoder output and successor submission from the late GPU retirement of a selected floor at a backward cut. The work still needed on the corrected binary is to establish why the next compressed packets enter the decoder late under the full workload. [Matched historical scheduler records and exact input identities](benchmarks/convergence/startup-scheduler.json)

### Paused coverage and the first active refill loss

In the recorded 60-second run of the packet-bound worker, the transport-start status already showed four queued successors and five decoded pictures per source, with zero deferred refills. Each request through frame 7 had three queued successors per layer. Frame 7's `Present` took 49.580 ms. All three refill holds expired independently between 14.227 and 14.234 ms into that call. Coherent samples at +29.739 and +45.877 ms showed one producer holding the shared device in `send_packet` and both peers waiting to submit. Those three states overlap. The next request was frame 10 with one queued successor on each source. Frame 11 then had no queued successors and one more packet read than submitted on each lane. This places the first missing source selection after a Present delay and a loss of refill headroom. It leaves the driver's dependency, exact packet retirement and the recorder-off maximum gap unmeasured. [Recorded first request and packet-bound worker](benchmarks/convergence/key-ordinary.json)

The startup readiness path keeps the exact paused picture acknowledgment and observes existing per-source queues through the next two contiguous sequence frames, shortened at any layer boundary. Every applicable layer must prove a live floor and strictly later successor or verified decoder EOF. The check consumes no pictures, changes no source target and acquires no D3D11 device lock. Full queues without a usable successor, expiry, cancellation and superseded anchors have distinct outcomes. On normal play and seek resume, the editor waits up to 100 ms for a pending matching-generation proof while showing preparation status. If it expires or cannot be proved under the four-picture limit, the editor uses the existing exact playback selection path. Audio starts through the same PCM worklet call after that transition. The existing active refill and renderer policies still determine headroom after the transport begins.

Use the shared-device `refill-build`, then `refill-prepare --comparison ordinary --startup-readiness` with the existing frozen package and protected media arguments. It deploys the identical production `native_preview.js` to two isolated copies of the verified frozen host, selecting the original worker in R and the new worker in F. The comparison pins and verifies the resource digest and leaves the extracted original package untouched. Run the existing sequential first pair and review before any reversal. The readiness result is reported separately from the original playback gates. The observer retains the original benchmark denominator and separately times the full interval from transport request to the terminal sample. Browser request/audio milestones are aligned to native QPC through a bounded calibration. Audio output is estimated from the worklet context time and Web Audio output timestamp. The candidate reports a display-refresh sample only when DXGI statistics identify the exact Present ID and its synchronization refresh. The unchanged worker has no matching-ID startup event in recorder-off runs. Startup comparison on a different host resource or on warm resumes requires separate matched evidence.

### Refill expiry reconstruction

Frame 7 in the same recorded 60-second run had a frame due time of 116,667 µs and a sampled playback clock of 117,140 µs. Its three source queues each had 50,000 µs of headroom. The existing policy could hold each refill through half the 16,667 µs sequence period after the deadline. The resulting 7,860 µs allowance is relative to the request clock sample taken before the render loop stamp, so the recorded stamp of 2,377,981 µs sets an upper bound of 2,385,841 µs on expiry. Actual recorded expiries were 2,392,926–2,392,933 µs, at least 7.085–7.092 ms late on that recorder clock. This is a lower bound from historical sampling. The trace lacks the raw request-clock sample used to calculate the deadline. The packet-bound recorder-off pair never recorded those expiry times.

To reproduce the calculation, set `$capture` to the retained full-run recorder JSON path. Verify SHA-256 `563607bb90e1c812ee41dc257f2acb17e08fcc2c353d470fd10f3fb5ade0a645` first. The protected fixture uses 60 fps and unit clip speed. These inputs matter for the sequence-period and source-headroom conversions.

```powershell
@'
from fractions import Fraction
import json, math, sys
from pathlib import Path
sys.path.insert(0, 'benchmarks')
from phase3b_stall_evidence import pacing_window, source_request

capture = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8-sig'))
first = capture['first_source_miss']
requests = [source_request(row) for row in first['requests']]
request = next(row for row in requests if row and row['frame'] == 7 and row['playing'])
samples = first['samples']
loop_stamp = next(row[4][4] for row in samples if row[4][:2] == [7, request['generation']])
period = math.ceil(Fraction(8_000_000, 60)) - request['due_us']
present = next(row for row in pacing_window(samples, loop_stamp, request['observed_us'] + 100_000,
              request['generation'])['reported_present_intervals'] if row['frame'] == 7)
for layer in request['layers']:
    headroom = layer['queue_headroom_pts'] * Fraction(layer['stream_timebase_num'], layer['stream_timebase_den'])
    allowance = min(period // 2, math.floor(headroom * 1_000_000) - period)
    deadline_upper = loop_stamp + request['due_us'] - request['clock_us'] + allowance
    hold = next(row for row in present['refill_holds'] if row['lane'] == f"source_{layer['layer']}")
    assert hold['release_reason'] == 'expired'
    print(layer['layer'], deadline_upper, hold['end_us'], hold['end_us'] - deadline_upper)
'@ | python - $capture
```

The focused refill candidate retains that deadline and substitutes the worker's high-resolution waitable timer for finite refill holds. The existing guarded expiry path measures the elapsed time between deadline and observed release. Renderer release, source reset and close wake the existing owner through an event. Unsupported or failed timer operations retain the condition-variable wait. The native status includes separate timer/CV wait counts and an expiry-delay histogram. Those counts include early renderer release and cancellation. The histogram counts only actual producer-owned expiries. An earlier timer wake can restore part of the observed headroom. The overlapping 49.580 ms Present, device ownership sequence and missing successor can still occur if the driver holds the dependency independently of timer precision.

### Instrumented timer worker at startup

The separate 60-second run on worker `488d2c6d4b2b8c310429487c294fc10dbc1a88cf5db6aaae0eb29e8063fd42a5` measured 59.120 distinct FPS, 41 skips and a 464.170 ms maximum active presentation gap at 958 × 539. It reached frame 3599 and delivered 2,880,000 PCM frames with zero underruns. Startup was ready before the play request and added zero readiness wait. The private watchdog capture, SHA-256 `cfe43932abe8d98ac51b89895d28527073ffeadc310de3fb7f4644b7faff6541`, retained two active gaps over 100 ms. It completed 4,146 polls, measured a 17.060 ms maximum polling interval, had zero torn samples, and consumed all 3,597 published source requests without loss. Neither incident exceeded its retained sample or request limit. This recorder measures native requests and CPU call intervals, alongside sampled ownership. GPU packet retirement and physical display are outside its incident observations.

| Observed point | Evidence on the recorder clock |
| --- | --- |
| Frame 6 → 7 | The two distinct draws returned 111.137 ms apart. Frame 7 already had a free slot plus exact floors at PTS 1792, successors at 2048 and three queued future pictures on every layer. Its DXGI `Present` began at 3,002,638 µs and returned 97.040 ms later. |
| While `Present` was open | The refill holds expired at 3,010,157–3,010,174 µs. This is roughly 0.18–0.20 ms after the reconstructed upper bound on the requested expiry. Lane 2 acquired the shared device inside `send_packet` at 3,010,409 µs, after `Present` began. The peers waited while lane 2 owned it for at least 86.836 ms in coherent sample pairs. That ownership overlapped the long call. It cannot explain the initial wait through the recorded acquisition. |
| First exact-source miss | The next observed request was frame 12. Its initial completion poll took about 21.9 ms before source inspection, including at least 15.467 ms sampled waiting for the shared device. All three source queues then had floors at 2816 below target 3072 and no successors, despite an available compositor slot. The next requested frames continued in the same transport generation and source epochs. |
| Frame 7 → 39 | All nine earlier GPU submissions were complete by frame 19. Source selection remained blocked on missing successors. Each decoder read another 30–31 packets during the watchdog interval. All three intervals first verified together at frame 39, 428.966 ms after the first missing request. That draw returned 464.167 ms after frame 7, with 13.034 ms from the verified request to return and 0.250 ms inside its own `Present`. |

The optional drain diagnostic reported node-zero local usage of 1,562,419,200 bytes after GPU drain and 1,004,994,560 bytes after producer and texture-view release, against a 16,256,137,216-byte budget. Nonlocal usage and budget were both zero. Both segment queries succeeded. Those terminal samples give no budget or usage reading during the startup gap. The recorder also left at least 23 of each pool's 35 slices outside measured application references during the incident and had no visibility into codec-internal or driver references.

The separate recorder-off reverse candidate recorded a 541.073 ms maximum gap. Fifty of its 53 skips and all 328 active source retries accumulated between sampled frames 1645 and 1732. The startup diagnostic cannot assign a cause to that later incident. Its two gaps establish consecutive missing prerequisites in the observed startup only. The first long DXGI call preceded the confirmed decoder owner. Later, an available compositor slot still lacked exact source coverage. The remaining measurement would correlate the frame-7 floor packets and graphics packet with GPU retirement and exact DXGI present events, then join the subsequent decoder transactions and waiter scheduling to that same clock. That would distinguish a pending GPU or display dependency at the initial call from later CPU or driver service delays. [Integrated playback comparisons](phase3-convergence-qualification.md)

## Locating a startup submission stall

The December 4 bounded observer follows each selection past the first missing successor, including its matching decode epoch, packet and guarded publication. It records unique D3D11 array slices, AVFrame holders, cached views, slot retirement and measured append cost. A 60-second run on the frozen three-layer workload captured a 53.060 ms shared-device hold inside decoder packet submission. The output buffer had already been acquired. The same run observed a 243.873 ms startup gap and no comparable recurrence in the archived late window. [Integrated measurements and scope](phase3-upstream-convergence.md#physical-measurements-on-december-4)

Build once into a fresh directory with the pinned local Zig and FFmpeg SDK. Prepare an ordinary refill image for that worker with the established frozen hosts, verified package/media hashes and startup browser resource. Use separate result directories for the history-enabled arm and its diagnostic control.

```powershell
python benchmarks/phase3b_stall_campaign.py --results $WorkerDir refill-build --incident-trace
python benchmarks/phase3b_broadcast_capture.py $Image $Recorded --ordinary --seconds 60 --incident record
python benchmarks/phase3b_broadcast_capture.py $Image $Control --ordinary --seconds 60 --incident control
python benchmarks/phase3b_late_gap.py "$Recorded/ordinary.private.csv" - $Summary --control $Control
```

The two drivers acquire the workstation serial lock themselves. The reducer checks the original supervisor and editor ownership receipts for each arm. The diagnostic uses the fixed 958 × 539 physical preview, three UHD60 sources, 120 Hz desktop, 60 seconds and both the first and late windows. To discriminate driver video calls inside a captured long submission, use the same record command in a fresh directory with `--with-etw`, then supply its `gpu.private.etl` as the reducer's second argument. Preserve collection losses and missing scheduler observations. The ordinary production forward/reverse gate uses the existing recorder-off handoff.

The retained ETW run now identifies a 65.089 ms `GetDecoderBuffer(BITSTREAM)` call. Read `gaps.longest_active.longest_decoder_hold_attribution` in the reducer output. It includes QPC-relative driver calls, scheduler work in the containing send, work inside its unique DecoderEndFrame, and elapsed hold time outside observed API spans. Inspect earlier outstanding submissions when evaluating the driver dependency. The packet enqueued at the end of the measured send cannot explain the earlier acquisition in that send. The output-surface inventory covers application-observable slices. Driver-private allocations and DMA execution require separate evidence.
