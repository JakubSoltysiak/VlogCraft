# Neutral SDR export timing on PR #31

## Finding

**No material regression demonstrated for the settled 48-picture UHD60 control.** The historical two-pair result was 1.216 s on PR #31 and 1.100 s on PR #30. In six fresh matched pairs, the candidate took 1.158 s and the parent took 1.159 s by median client time. The predeclared one-sided 95% upper bounds for candidate/parent elapsed time were 1.046456 for the job receipt and 1.051428 for the client. Both are below 1.052632, the elapsed-time equivalent of losing 5% throughput on fixed work. The client bound leaves only 0.12 percentage points of elapsed-time margin. This closes the short settled control. Sustained throughput, long projects and other hardware have separate gates.

The earlier observation remains valid for those sessions. Its four file timestamps locate about 89 ms of the 93 ms receipt difference before final MP4 creation. That interval includes receipt and scratch preparation, video, PCM, segment mux and part of final mux. Those files cannot retrospectively identify the responsible stage. The previous immediate-start neutral comparison was approximately equal and an earlier settled comparison favored the candidate. The original source benchmarks had matching commands, filter graphs and FFmpeg binaries, a 0.112 ms difference in neutral validation plus command construction, and a byte-identical active LUT writer improvement from 72.7 to 38.0 ms. [Earlier measurements, all 46 observations](benchmarks/grading-curves-workload.json).

## Installed acceptance measurements

Fresh isolated offline Windows sessions used the frozen parent and candidate MSIs. Each session requested original-backed Reference pictures 0, 33, 7 and 47, requested a cold Composited seek at 33 and exported the same generated original at 3840 × 2160, 60/1. Immediate and settled arms polled completion every 25 ms plus request time. Project-ready and the separately imposed quiet interval were timed individually. OS and device caches were uncontrolled. The package, CPU, display driver, power and source identities accompany every cohort. [Protocol declared before testing](benchmarks/grading-closeout-protocol.md) · [All 36 observations, paired ratios, ranges, job IDs, hashes, child PIDs and resources](benchmarks/grading-closeout-ordinary.json).

| Pair and order | Parent receipt, ms | PR #31 receipt, ms | Difference, ms | Ratio | Parent client, ms | PR #31 client, ms | Difference, ms | Ratio |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 · parent first | 1204.0 | 1110.2 | −93.9 | 0.9221 | 1222.4 | 1129.9 | −92.5 | 0.9243 |
| 2 · candidate first | 1135.8 | 1144.9 | +9.1 | 1.0080 | 1174.2 | 1205.6 | +31.3 | 1.0267 |
| 3 · candidate first | 1181.5 | 1142.5 | −39.0 | 0.9670 | 1205.8 | 1158.8 | −47.0 | 0.9610 |
| 4 · parent first | 1120.1 | 1175.9 | +55.8 | 1.0498 | 1142.8 | 1193.1 | +50.2 | 1.0439 |
| 5 · parent first | 1120.9 | 1111.7 | −9.2 | 0.9918 | 1143.4 | 1157.0 | +13.5 | 1.0118 |
| 6 · candidate first | 1044.9 | 1119.4 | +74.5 | 1.0713 | 1062.3 | 1137.3 | +75.1 | 1.0707 |

The median paired receipt difference was −0.02 ms and the median paired client difference was +22.44 ms. Geometric mean ratios were 1.000423 and 1.005168 respectively. The three parent-first pairs gave 0.9865 and 0.9921, and the three candidate-first pairs gave 1.0145 and 1.0184. The directions change, but neither order's estimate reaches the materiality margin. Pair 6 individually exceeded 5% on both metrics. Leaving one pair out moved the client geometric mean between 0.9926 and 1.0222, with upper bounds of 1.0415–1.0698. Receipt leave-one-out upper bounds were 1.0333–1.0648. The inference uses all six predeclared pairs and assumes roughly exchangeable paired log times. Individual sessions vary appreciably. There is no population p95 claim.

| Separate condition | Pairs | Parent / candidate median receipt | Parent / candidate median client |
|---|---:|---:|---:|
| Settled neutral | 6 | 1128.4 / 1131.0 ms | 1158.8 / 1157.9 ms |
| Immediate neutral | 6 | 1077.0 / 1076.7 ms | 1121.1 / 1124.5 ms |
| Settled full-strength legacy grade | 2 | 8431.5 / 8215.2 ms | 8454.0 / 8247.1 ms |
| External observer, settled neutral | 4 | 1244.3 / 1103.7 ms | 1286.4 / 1140.4 ms |

In the primary cohort, median parent / candidate project-ready times were 2414 / 2200 ms, additional quiet waits 1061 / 1069 ms, within-session median Reference times 346 / 332 ms, cold seek 794 / 748 ms, and sampled peak process-tree private memory 2289 / 2274 MiB. All 36 submission scans were clear of owned media workers. The eight kernel-observed controls also found none alive at the actual POST instant. The common Windows 11 Pro build 26300 workstation used a Ryzen AI 9 HX 370 and Radeon 890M driver 32.0.32029.2010 on Balanced AC. Available memory across ordinary observations ranged from 8206 to 9268 MiB and sampled system busy time from 20.13% to 56.86%. AC remained connected. Temperature measurements were unavailable. Absolute UTC file timestamps are coarse evidence. Client intervals use a monotonic clock. The ordinary receipt uses the application's UTC start and terminal update fields. Its update precedes completion of the final durable status write.

## Where the time went

Across the six ordinary settled pairs the median paired difference **before** final MP4 creation was −0.6 ms, ranging from −99.4 to +69.9 ms. The earlier +89 ms did not repeat systematically. The external observer recovered all four serial children on all eight exports with usable clock alignment and job correlation.

| Kernel child lifetime or residual | Parent median | Candidate median | Median paired difference |
|---|---:|---:|---:|
| Video | 684.4 ms | 697.2 ms | −12.5 ms |
| PCM | 79.4 ms | 79.6 ms | +2.2 ms |
| Segment mux | 92.9 ms | 100.1 ms | +7.4 ms |
| Final mux | 115.6 ms | 126.0 ms | +10.4 ms |
| First three children combined | 865.4 ms | 876.5 ms | −16.4 ms |
| Receipt start to MP4 creation, less those first three lifetimes | 127.8 ms | 128.0 ms | −5.2 ms |
| Receipt start to final-mux child creation, less those first three lifetimes | 50.4 ms | 49.1 ms | −4.3 ms |

The 128 ms residual includes host preparation, inter-child gaps and final-mux work before the file appears. The last row stops at child creation instead, isolating the host and inter-child part. The rows contain medians of separate quantities. Exact per-export differences are in the evidence. Observer-on/off median receipt ratios were 1.1025 parent and 0.9895 candidate. The parent exceeds the observer-sensitivity threshold. Those rows locate stages and cannot substitute for ordinary acceptance.

Three observations illustrate why a single coarse boundary is insufficient.

- The first immediate parent took 20.309 s to reach project-ready and 2.707 s on the export receipt. Fully 1.722 s elapsed between the final MP4's last write and the receipt timestamp.
- The first external parent had a 435 ms last-write-to-receipt tail. External parent observation 24 instead spent 1.717 s between receipt order and video-child creation, with a 4.429 s prior cold seek. Both remained valid. There is no process-resolved evidence of what occupied those historical host intervals.
- External candidate observation 5 spent 249 ms in PCM, versus roughly 80 ms ordinarily under the observer. It had a 1.337 s receipt. This was an isolated stage excursion.

### Installed internal stage measurements

Two additional matched diagnostic pairs used identical source hooks. Each traced export had its own trace-disabled session on the same diagnostic MSI. The receipt on/off ratios in pairs 1 and 2 were 1.0861 and 1.0257 for the parent, and 1.0856 and 1.0176 for the candidate. Their median increases of 5.59% and 5.16% warrant caution. These independent sessions include ordinary run-to-run variation as well as observer cost. The four traced sessions had 0.68–1.18 ms of unassigned host time apiece. All four timelines reconciled exactly to the durable terminal write. [All eight sessions, application and overlay identities, owned PIDs, aligned events and unassigned intervals](benchmarks/grading-closeout-internal.json).

| Milliseconds, in execution order | Pair 1 parent | Pair 1 candidate | Pair 2 candidate | Pair 2 parent |
|---|---:|---:|---:|---:|
| Request through admission | 1.27 | 1.44 | 1.19 | 1.47 |
| Frozen snapshot copy within admission | 0.089 | 0.099 | 0.084 | 0.098 |
| Initial receipt, including project and status writes | 6.87 | 7.48 | 5.42 | 6.74 |
| Worker dispatch | 0.44 | 0.47 | 0.29 | 0.33 |
| Scratch registration | 8.97 | 12.15 | 8.82 | 8.42 |
| Video stage to host wait return | 796.45 | 753.60 | 682.44 | 764.04 |
| PCM stage to host wait return | 99.62 | 89.61 | 85.75 | 92.26 |
| Segment mux stage to host wait return | 119.72 | 96.22 | 110.82 | 115.49 |
| Final mux stage to host wait return | 130.23 | 137.69 | 133.77 | 118.21 |
| Publication proof | 30.25 | 32.12 | 33.11 | 28.98 |
| Publication intent write | 3.70 | 4.09 | 5.48 | 3.63 |
| Atomic publication | 0.45 | 0.50 | 1.43 | 0.42 |
| Scratch cleanup | 7.30 | 5.62 | 8.20 | 6.12 |
| Final durable status write | 2.94 | 2.74 | 3.69 | 2.43 |
| **POST to durable write completion** | **1219.75** | **1156.88** | **1092.88** | **1161.20** |
| Additional time to client observation | 33.63 | 22.85 | 51.61 | 31.28 |

The measured video command preparation took 1.25–1.50 ms and Windows video-child creation took 8.19–10.26 ms. The first observed positive FFmpeg progress record arrived 563–596 ms after process creation returned and already reported frame 27–37. Its buffering prevents identifying an exact first-picture timestamp. The staged file's coarse creation instant fell 64–74 ms into final mux after the child creation call returned. Aligning that NTFS time with the client’s two UTC/QPC anchors gave 0.44–0.76 ms of disagreement. The trace records intermediate writes, publication and scratch cleanup in execution order. Worker and request-thread overlap appears separately.

Video occupied the largest share in every traced export. In both of these diagnostic pairs the candidate's video stage was shorter, while final mux and publication proof were longer. The four-child ordinary observations also showed modest final-mux differences with matching binaries and outputs. Neither arm reproduced a consistent material candidate penalty on the ordinary path. The historical difference cannot be assigned uniquely to startup, polling, video, PCM, muxing or proof. Matched timing and stage attribution resolve the measurement weakness. The evidence supports keeping the existing application implementation.

## Correctness and continuity

The expected neutral decoded video SHA-256 is `a7733835103ab8d3fa70731983489e5dad4bb3aaa31c73579ac4b0fa393367f2`. Full-strength legacy grade is `db2a7d41c0b60b5b8ade3a7a23ed466fffd4ed4968c9a0c9b735123d267d8603`. Both grades deliver identical decoded audio `2dabaca3d9b3b7605d22b0af246abe695e72de700cb5f2d62ea012678d5b2ac4`. Checks decode all 48 original-resolution pictures, verify packet timing, AAC priming of 1024 and 38,400 presented stereo samples per channel, and rehash the generated original. All 36 ordinary and eight diagnostic exports passed on the first attempt. All 44 editor processes exited normally, with zero forced cleanups and zero surviving owned processes. Nine ordinary and three diagnostic installation/removal cycles preserved the daily editor. All seven protected preflight file hashes matched afterward.

This follow-up changes the qualification harness and documentation. The production renderer, receipt lifecycle, grading controls, protected media and installed application executable retain their previous identities. The prior 463 Python, 83 JavaScript and 69 installed-bundle checks belong to the earlier qualification. They cover the documented workflows and their original limits. [Practical SDR grading and Windows installer](GRADING_CURVES_AND_LUTS.md).

| Ordinary package | Application commit | MSI SHA-256 |
|---|---|---|
| PR #30 | `d27950e86d35280e402af39ee73c6df4b605169a` | `867dfd54fe682afdb66f11db400f2a0123fe380ce290f0f1a92c531ec63244c6` |
| PR #31 | `c9ec0a5a4030a207005fd9f56b6e0c73047f603e` | `36302e09be143ad3274c8befa8ab17d02b624f06fd68056d38e8a94531ce9d21` |

The reviewed PR #30 parent is `1a40a06ca29a008dc0944dd8cb510f0d77407ba5`. PR #31 began this closeout at `568b931c8030591a0f206f3791cd11c7660e1f82`. The diff from each physical build to its corresponding branch tip contains documentation, QA and CI changes only. The tested editor MSI remains `release/VlogCraft-Studio-3.6.0-Grading-c9ec0a5-x64.msi`. Both installed packages verified the same FFmpeg executable. Full executable and input hashes are in the ordinary measurement file.

### Focused verification

The first integrated focused run passed 12 of 13 tests. An observer fixture expected exactly two Python PIDs when the Windows virtual environment also started an interpreter through its launcher. The observer correctly reported the additional owned PID. Starting the base interpreter directly isolates the two intended processes and preserves the exact PID assertion. The corrected run passed **13/13 in 2.608 s**, including the original continuous-preview comparison with its limit of 7. The failure-only evidence writer also round-tripped both generated PNGs, revision, frame and exact error in a separate check. This fixture correction leaves the timings and the actual editor process tree intact.

Historical hosted run 47925667585 failed the inherited frame-17 comparison at 7.891 in attempt 1 and passed on the same commit in attempt 2. The threshold is intact. Hosted failures now retain the two generated frames, metric, revision and FFmpeg version. [Historical attempt 1](https://github.com/JakubSoltysiak/VlogCraft/actions/runs/47925667585/attempts/1) · [Historical attempt 2](https://github.com/JakubSoltysiak/VlogCraft/actions/runs/47925667585/attempts/2).

The first December 8 hosted run at `e67faff4ff8cee3ebfbd68a22c73289933d772dd` found seven discovery errors. Two QA test modules prepended the benchmarks directory to the process-wide Python import path. Later tests consequently imported the optional benchmarking program named `native_playback`. Local reproduction selected that same file. Package-qualified test imports restored resolution to the application module and retained the ordinary-summary CLI output byte for byte. All 475 cases then loaded locally without discovery errors, and all 42 affected checks passed in 9.597 s. The original hosted regression, skipped dependent jobs and final validation are visible on the PR. [Initial closeout CI failure](https://github.com/JakubSoltysiak/VlogCraft/actions/runs/47949931106/job/147085039010).

## Reproducing the comparison

Use the verified parent and candidate MSIs from the evidence manifest, the protected daily MSI, the shared fixture folder used by the earlier grading workload, and an unused results directory on the same local volume. The ordinary coordinator checks the MSI, installed executable, packaged FFmpeg and daily product identities and installs one build at a time. Running the following commands starts the full physical comparison.

```powershell
python benchmarks/grade_closeout_campaign.py $parentMsi $candidateMsi $dailyMsi $fixture $results
python benchmarks/grade_closeout_statistics.py $results --output $summaryFile
```

For the additional diagnostic only, make a clean disposable checkout of each physical application commit. Apply the same overlay using `python benchmarks/grade_export_trace.py --apply CHECKOUT` and package each checkout serially with `packaging/build_windows.py --experimental-native --experimental-project-export --development-channel` and the established WiX path. Use the existing isolated product lifecycle. For each trace-on session, set `VLOGCRAFT_GRADE_EXPORT_TRACE_DIR` to an empty local directory. Leave it unset for controls. Run `tests/windows_grade_closeout.py EXE FIXTURE NEW_RESULTS settled neutral`. The app writes a bounded in-memory trace at normal exit. Pair the host-PID trace with that session’s measurement using `benchmarks/grade_export_trace_analysis.py TRACE_JSON MEASUREMENT_JSON`. It validates job identity, process identity, clock and event order and reconciles every nanosecond to the final durable status write. The ordinary acceptance MSIs contain none of these markers.

## Managed-color handoff

The next color milestone should specify and version the creative transform's working space, transfer function, luminance scale, order of grading operations, highlight and out-of-gamut handling, and admission for each rendering route. Qualify numeric reference vectors, preview/export agreement and older project appearance before qualifying individual Log/HLG camera profiles or calibrated physical display behavior. The owner-deferred export, playback and recovery campaigns and the audio limitations retain their existing gates. [Complete roadmap](../TODO.md).
