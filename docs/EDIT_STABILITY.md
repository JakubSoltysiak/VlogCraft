# Integrated editing and stabilization qualification

The control is draft PR #34, published at `72eaaa465bf3bbc4584bb91c8e28cc951d7ae8be`, installed application `1ec01bbcd2e116995415f59e376c859eec062772`. The branch is `codex/studio-edit-stability`. Builds and physical measurements share one exclusive host. The private resumable receipts are under `build/qa/edit-stability`.

## Measurement plan declared before candidate results

Use the historical six-picture UHD60 PQ sequence with caption and mastered audio. Compare its smooth 2³ combined grade and steep 65³ blue split separately. They differ in sample count, content and changed channels. Measure two matched pairs for each mode, in parent/candidate/candidate/parent order, alternating the order of the two modes across the halves. Use fresh private projects for each trial, identical saved settings, AC power and the same Windows power scheme. Record external CPU load, readiness, uncached and cached Composited request time, paused Reference time, full export wall time, subprocess observations and decoded hashes. A cold range may take longer than the old 35-second startup wait. Retain every error and report any failure to reach readiness within 150 seconds. An improvement requires both candidate trials to beat their matched parent for the named operation, with independent quality checks passing. Two pairs cannot establish sustained throughput. Measure graph preparation and staged filter or encoder costs separately on small fixtures. A video subprocess includes conversion, grading, composition and encoding.

PR #34's two smooth exports took 69.0077 and 59.2638 s, median 64.1357 s. Its sole steep export took 106.7246 s. Earlier neutral slowdown did not repeat in reverse order. The 35-second timeout preceded export submission. The graph-preparation measurement came from a separate diagnostic invocation.

| Area | Current gate |
|---|---|
| Managed grading | Retain component limit 2e−6 + 3e−6 × absolute expected value, inherited compositor and two-code pre-encode limits, exact alpha, bypass and frozen dependencies. |
| Inputs | Separate mathematical qualification, actual camera sample coverage and calibrated display qualification. Unknown or ambiguous inputs need explicit interpretation. |
| Audio | Independent original PCM, overlap and endpoint checks, physical transport evidence and retained subjective listening gate. |
| Program Monitor | Installed PR #34 reproduction before accepting the candidate. Verify pending, gap, ready, invalidated, failed and unsupported states with delayed results. |
| Integration | Use one edited mixed-input programme, frozen exports and live edits, cancellation and ownership checks. Restore the actual original Development shortcut state and verify eight protected hashes. |

## Source and first package results

On the Ryzen AI 9 HX 370 Windows host, the small source diagnostic used six 640×360 frames, equal-size smooth and steep 65³ tables, and an FFmpeg process per cumulative stage. In stage order (source decode/generation, conversion, luminance, component curves, LUT, blend, software HEVC), the steep-table times in seconds were as follows.

| Implementation | Decode | Convert | Luminance | Components | LUT | Blend | Encode |
|---|---:|---:|---:|---:|---:|---:|---:|
| Parent, 4 filter threads | .051 | .128 | .405 | .666 | 2.098 | 1.949 | 2.403 |
| Candidate, 4 filter threads | .050 | .140 | .446 | .615 | .750 | .759 | .929 |
| Candidate, 8 filter threads | .054 | .121 | .285 | .502 | .555 | .580 | .764 |

These are separate whole-process observations and are not additive. The last row tests independent filter slices. Source conversion still uses one zimg thread. The eight-slice budget applies only to actual RGB component or nonidentity LUT work. On the smooth 65³ table the cumulative encode stage took 1.086, .951 and .798 s respectively. The ordinary residual evaluator and general binary64 interpolation remain available. A sparse exact expression is permitted only after every original table sample proves compatible with the separable piecewise function. A unit RGBA matte pass is skipped only on qualifying video with known coverage semantics.

The initial source run failed two assertions. A selected identity LUT had changed the thread budget on otherwise legacy-equivalent graphs. The Samsung reference bracket also excluded the exact root for code zero under the paper’s rounded coefficients. Restricting the thread change to effective RGB work and correcting the independent forward-equation bracket restored all 42 focused tests. The published camera definitions, reference white, explicit opt-in and range policy are in [Camera inputs](CAMERA_INPUTS.md).

At 203 cd/m² scene white the camera test compared 84 generated 10-bit Y′CbCr samples per profile/range against independently inverted forward transfer functions. HLG maximum absolute error was 3.82e−6 working units (limited) and 2.06e−6 (full). Samsung Log was 1.04e−5 and 5.84e−6 respectively. All channels met the preselected camera allowance of 2e−6 + 4e−6 × absolute expected. The LUT allowance was unchanged. These are software conversion results. No calibrated physical HLG/Log picture or verified local HLG/Log source was available.

The first integrated MSI was built from `9c214c20ee25a6c648c8f78bae6947365985720f`, SHA-256 `81d97eb10abce0601557c442bdcd77cc0c148dd3d465732131a92bdcca40db1e`. Its first ordinary-installed AC pair gave 34.6324 s smooth and 38.1215 s steep. These exploratory observations remain separate from the final package comparison. [Its first CI run](https://github.com/JakubSoltysiak/VlogCraft/actions/runs/48395969698) exposed a missing track type in a compact checkpoint picture recipe. The audio-only edit invariance test now passes after retaining the recipe’s existing type-free schema. No checkpoint camera or grading route was opened.

The first package also generated correct PCM but failed to present it in mastered Composited mode. Its HTTP allowlist omitted the packaged scheduler script. An installed session reproduced the JavaScript error, and its incomplete proxy acquisition is retained. The corrected server route and HTTP regression cover the page and its external editor scripts. File presence and source-only DSP tests did not catch this failure.

## Installed mastering, workspace and retained deep-path failures

Ordinary Development build `fe65af7d739ab15ac04cdc515e1c4e30b8ddd777` (MSI SHA-256 `b961f0f10502ed71ea3ce491979ea2961ab2d640d267672fa6204bc6f3a39bc5`) corrected the scheduler route and checkpoint recipe. Its 65-cut boundary test, Undo/Redo, mute, reopen, Composited/Native PCM and full AAC delivery passed. The 3,720-picture programme delivered exactly 5,957,952 sample positions per channel at −19.3 LUFS and −7.1 dBTP. Both Composited routes crossed six measured joins without measurable drift, dropout, omission or repetition. Twenty retained cached WAV windows matched the original PCM byte for byte. The eleventh observed proxy entry had already been evicted and was not checked.

Original and Native passed the full WASAPI acquisition. Proxy passed playback continuity and failed strict Pause, with two audible 10 ms bins after the 100 ms allowance. The last audible 1 ms bin was 104 ms after return for Original, 113 ms for Proxy and 103 ms for Native. Three direct Web Audio stop controls returned 109, 110 and 109 ms. The command brackets overlap, so this measurement cannot assign the extra delay to the editor, WebView, driver or recorder. The proxy gate stays open. [All physical and PCM evidence](benchmarks/audio-practical/edit-stability-installed.json) and [listening comparison guide](AUDIO_MASTERING.md).

The same installer verified grade authoring, reopen/recovery and a read-only 12-picture UHD60 PQ camera excerpt with detected HDR10+ metadata. The test explicitly used square pixels because source SAR was unknown. Reference/export mean RGB8 errors were 0.6584 (neutral) and 0.6451 (active). Both presented exactly 9,600 stereo sample positions and had identical AAC and decoded PCM. The source hash matched after testing. No physical HLG or Samsung Log recording is claimed.

The integrated deep project exposed Windows error 206 while opening the native preview cache before WebView startup. Source testing then exposed the WebView2 profile directory limit, followed by a failure creating sibling FFmpeg scratch for the deep destination. The corrected desktop keeps an ordinary project's existing profile and uses a stable project-specific short profile for a formerly unusable deep location. Reference and Native PCM can also use short worker staging. Deep export retains separate leased worker and publication directories. Same-volume publication keeps atomic rename semantics. A cross-volume copy is cancellable, re-read and verified before publishing. The cross-volume transfer fault tests use simulation. The installed workstation tests use its actual local volume.

The first focused publication run retained five instrumentation failures because ordinary short-path renames had gained an extended prefix, and one invalid fixture with trailing Windows spaces. The short-path call shape was restored and fixture names corrected. All 31 ownership, no-clobber, cancellation, crash-recovery and publication checks then passed. On the source mixed workflow, earlier attempts also exposed harness comparisons between equivalent extended and ordinary paths and nonnumeric ffprobe side-data attributes. The verifier still checks the declared numeric fields, all 72 frame clocks and every HDR10+ frame statistic.

Installed build `79ac8778fd32a83bcc303c350c42b1bc14be71fe` (MSI SHA-256 `e3abf0b7e0916adf91ddfe533f38a6d82098ebd9a9dce552d2b9db7136676e61`) passed the full deep mixed programme, including live profile/grade edits, project switching, WebView recovery with a pending edit, frozen HDR10+ export, cancellation and scoped media-worker death. Its four integrated and monitor sessions closed with zero surviving owned processes. The recovered document retained Undo/Redo and reused its own WebView profile. SDR Reference comparisons across five content positions were 51.987–57.199 dB with patch error zero.

The first complete regression after long-path changes found a diagnostic instrumentation anchor still expecting the old source statement. Two additional anchors were corrected against the actual source, retaining support for older checkouts. All three diagnostics tests then passed. No timing threshold or exported frame changed in that repair.

A later disk inspection found a real retention defect in the earlier installed dense export. Even after successful publication, its catalog protected 119,399,009 bytes because it did not recognize generated segment graphs and the dense track’s temporary graph and FP64 premix. The premix alone occupied 95,327,232 bytes. A new failure test reproduced retention. The fix admits only the compiler’s named files inside a verified, leased job. A foreign PCM file still prevents reclamation. All 32 focused scratch/publication/receipt tests passed after the repair.

## Installed integrated deliveries, reclamation and rotation

Ordinary build `8892f2341c83a1ce7d4aea9d2f1a6858e276a7ef` (MSI SHA-256 `93c4a42513bc149a25b228a60cd5e9c658858fde4dee2ec5a2fd4e6f07aa96ae`) published the dense audio edit with no scratch. Its Storage command also reclaimed the 119,399,009 bytes retained by the earlier build. All six fixture project, output and source hashes remained intact. The first reclamation test stopped at its session ownership guard before launch. The rerun opened the document from its actual owned directory. Both receipts are retained.

This build's full 48 kHz stereo WASAPI acquisition passed the existing gates for Original, Proxy and Native, including pause/resume, six window joins, late seek, end and replay. Each showed one audible 10 ms bin beyond the 100 ms pause grace and none beyond Stop. The earlier failed Proxy captures remain evidence that strict pause timing is not consistently qualified. Source-side latency for a cold late original-timeline PCM range fell from 4.731 to 3.920 s on the edited audio fixture. These are separate observations from the physical output measurements.

The 72-picture mixed project at 30000/1001 produced SDR, HDR10 and HDR10+ with 115,315 presented stereo samples each, measured at −18.1 LUFS and −9.8 dBTP. HDR10 and edited HDR10+ decoded to identical pictures. All 72 HDR10+ frame statistics matched the independent verifier exactly. Explicit HLG/Log controls, live grade changes, project switches, recovery and Undo/Redo were exercised on the deep paths. The 24-picture UHD HDR grade chart's maximum decoded error was 1.5492 codes. Static, before-author and authored pictures were identical, with 19,200 original-timeline stereo samples and zero maximum metadata error. The SDR grade chart's maximum was 1.3412 codes with 19,219 samples. The SDR verification initially lacked the archived neutral job receipt. Verification used the genuine frozen project and status for the reused control, without rerendering it. On the 12-picture HDR transition the maximum channel error was 1 code.

[Hosted run 48405159791](https://github.com/JakubSoltysiak/VlogCraft/actions/runs/48405159791) failed the historical frame-17 segmented/continuous comparison at 7.943 RGB MAE (limit 7). The retained frames had matching source time and differing uncovered edges. [FFmpeg's rotation manual](https://ffmpeg.org/ffmpeg-filters.html#rotate) specifies that `fillcolor=none` skips writing uncovered pixels. Across one animated 24-frame RGBA rectangle the actual filter left nonzero alpha at 34,513 uncovered sample positions outside a conservative two-pixel margin. Explicit transparent black produced zero, with zero nonopaque interior samples in both cases. The fix changes only rotated legacy SDR layers and versions the affected Composited cache key. The unchanged historical test and the new raw-coverage test both passed locally. This identifies a real defect in the failing path. It does not retroactively diagnose every previous hosted failure.

## Final ordinary Windows application

The installed application source is [`8b8f73a6780c294d465363dc3369914c41a3c406`](https://github.com/JakubSoltysiak/VlogCraft/commit/8b8f73a6780c294d465363dc3369914c41a3c406). The Development x64 MSI SHA-256 is `c4d9418dd9ffed19702cffa27669a02b2e922d1b03cf9b03852517b086cbdcc6`, and the installed EXE SHA-256 is `7df6445343769c8d20667a7e8e6d2ef6a334c507aa1a7dfc87385fd1754d6333`. The ordinary bundle matched the installation. On its 30-picture legacy rotation sequence, the worst per-frame uncovered-background RGB MAE was 0.6623 in Composited preview and 1.0895 in export (limit 2). The first installed rotation fixture requested CRF 14, outside the project schema, and failed before opening its WebView. The corrected test validates its project and uses supported CRF 16. The same package passed the 72-picture mixed project, deep save/reopen, frozen master, cancellation, WebView recovery and worker-failure checks. The unchanged mastered-audio paths were previously measured on `8892f234`; that build's transport evidence is identified separately from the mixed-project audio on the final MSI.

## Paired performance and output identity

| Six UHD60 pictures | PR #34 trials, s | Final Development MSI trials, s | Median change |
|---|---:|---:|---:|
| Smooth 2³ complete export | 49.191 / 42.428 | 45.388 / 33.185 | -14.2% |
| Smooth 2³ fresh Composited | 6.298 / 5.279 | 6.667 / 4.984 | +0.6% |
| Smooth 2³ cached response | 0.0155 / 0.0124 | 0.0145 / 0.0108 | -9.2% |
| Smooth 2³ paused Reference | 2.412 / 2.169 | 2.967 / 1.992 | +8.3% |
| Smooth 2³ startup media ready | 9.359 / 8.422 | 8.875 / 6.937 | -11.1% |
| Steep 65³ complete export | 70.501 / 67.007 | 36.389 / 36.026 | -47.3% |
| Steep 65³ fresh Composited | 8.167 / 6.392 | 5.217 / 5.284 | -27.9% |
| Steep 65³ cached response | 0.0129 / 0.0138 | 0.0145 / 0.0149 | +10.2% |
| Steep 65³ paused Reference | 2.995 / 2.757 | 2.069 / 2.130 | -27.0% |
| Steep 65³ startup media ready | 10.375 / 11.250 | 7.203 / 7.688 | -31.1% |

Each column follows the original and reverse comparison order. Both complete-export pairs improved in each case. Steep fresh preview also improved in both pairs, while smooth fresh preview and paused Reference did not. The steep cache-hit requests took about 1–2 ms longer. The four final trials began at 15.3–27.0% sampled background CPU, compared with 19.0–31.8% for the controls. Both endpoints of every trial reported AC. Candidate peak process-tree private memory was 6,794–6,796 MiB smooth and 6,415–6,418 MiB steep. The eight trials matched on decoded video, decoded audio, fresh Composited pictures and paused Reference by grade; the verifier also required exactly six rational UHD60 Main10 PQ pictures. Timings for the three earlier candidate packages remain separately identified in the [qualification receipts](benchmarks/edit-stability-qualification.json). No full-film throughput or real-time UHD playback claim follows from six pictures.

### Encoder-input diagnostic and retained failure

A separate diagnostic split the software graph at the 10-bit encoder input, adding a 149,299,200-byte intermediate file. The first smooth split matched the installed delivery. The steep split initially differed on all six decoded pictures, up to 45 codes. Both runs wrote the same steep raster SHA-256 `30012bf1d5d659ba88da716cf238f787cde9cdcda0c75f6c728f373ff6b96dc4`. Replaying the ordinary graph without the raw-file split matched the installed delivery at **every decoded sample**. Holding the raster constant and restoring the ordinary signal properties (limited range, Rec.2020 primaries/matrix, PQ transfer, left chroma location, square pixels) made the diagnostic encode match the installed steep delivery. The diagnostic now restores those properties before encoding and requires exact equality. No production encode or acceptance tolerance changed.

Both corrected split runs matched the ordinary installed decoded pictures exactly. The stage times below include process startup and intermediate disk I/O. They describe the diagnostic, not instrumented production stage boundaries. Most elapsed time preceded HEVC encoding.

| Six UHD60 frames, seconds | Graph | Source through 10-bit raster on disk | Encode raster | Original PCM | AAC | Mux | Publish rename | Clean scratch |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Smooth 2³ | 0.0852 | 32.7925 | 0.7579 | 0.1250 | 0.0543 | 0.0507 | 0.0009 | 0.0178 |
| Steep 65³ | 0.1134 | 33.2470 | 0.7808 | 0.0992 | 0.0514 | 0.0470 | 0.0006 | 0.0163 |

## Workspace and preservation

Across 144 installed workspace switches in two order-balanced comparisons, each workspace saved one median layout pass. In the shorter reverse comparison the second-frame medians changed from 16.75 to 17.10 ms for Color, 17.45 to 17.60 ms for Audio and 19.50 to 18.95 ms for Edit. Worst cases increased in all three (up to 28.3 ms Edit). The GPU process private bytes fell from 696.7 to 139.9 MiB between settled and 60 s idle in the control, and from 698.3 to 146.6 MiB in the candidate. Neither run establishes a memory ceiling. Eight installed Monitor states passed, with zero-pixel native placement error at physical 175% and separate emulated scale checks. Keyboard navigation, focus and Chromium accessibility-tree semantics were checked; screen-reader operation remains unqualified. [Raw timings, allocation, Monitor states and accessibility evidence](benchmarks/edit-stability-workspace.json).

The original Development EXE and MSI were restored to SHA-256 `370dedd71fc0b75cc127722e2dc30f38a8766640e51f45e0ff7c153fdbdd1785` and `72ec043f0702d3f48ce2670d0015da7296c28c4a39916a4d27e87f5e63becb66`. The daily installation, shortcut targets and eight protected file hashes matched preflight. The Start menu entries remained present and the originally absent desktop shortcuts remained absent. The generic installer checks initially required a previous test receipt and two shortcuts. Physical restoration uses the captured actual state.

## Regression and cleanup

Local Windows regression passed 521/521 normally and 521/521 with the offline network guard. All 117 JavaScript tests passed. The native tools rebuilt, and the six cross-phase fixture groups passed including WARP-injected device removal and the limited-commit recovery case. This was software fault injection with no physical GPU reset. [All three hosted Windows jobs on the tested application revision](https://github.com/JakubSoltysiak/VlogCraft/actions/runs/48408915068) passed. The [machine-readable record](benchmarks/edit-stability-qualification.json) includes the retained earlier failures. Two failed startup fixtures required their owned process scopes to close an editor member. All 73 recorded installed sessions ended with zero surviving owned processes. The final storage audit found zero residual job scratch directories and zero live owned media workers. Reusable test outputs and evidence are retained locally.

The supported delivery paths remain ordinary managed CPU SDR, HEVC Main10 Rec.2020/PQ HDR10 and independently verified edited HDR10+. Native grading, packet-preserving delivery and checkpointed camera overrides remain restricted. Subjective listening, owner visual acceptance, actual HLG/Log camera footage, calibrated HDR, assistive-technology operation, sustained memory/throughput and 4K120/8K60 remain separate gates. The owner-deferred full Phase 3 campaigns, PR #26 and its daily release artifact were preserved. [Complete VlogCraft roadmap](../TODO.md).
