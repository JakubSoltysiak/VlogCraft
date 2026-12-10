# Practical rendering and editing

The immediate control is draft #35 at `0a467281955e517225f702dc4c47b979032316c6`. The control Development EXE is from `8b8f73a6780c294d465363dc3369914c41a3c406`, MSI SHA-256 `c4d9418dd9ffed19702cffa27669a02b2e922d1b03cf9b03852517b086cbdcc6`.

## Measurement plan

Before collecting candidate results, reserve a single Windows workstation slot. Require AC at the start and end of timed trials and the same Balanced plan. Record starting CPU load, available memory, peak process-tree private bytes and elapsed time. The ordinary FFmpeg software renderer and original sources are used in each arm. Keep failed attempts. A complete-export or fresh-preview improvement requires both candidate trials to improve on their paired controls, with the established picture and audio checks intact. Report individual observations; two pairs cannot qualify a production throughput or memory ceiling.

Run the control, candidate, candidate and reverse control on the same fixtures, alternating order across the halves. Measure the historical six-picture UHD60 smooth 2³ and separable 65³ grades, a six-picture nonseparable steep 65³ with the same project and a longer real-camera excerpt of 360 pictures at 960×540 / 60. The long trial follows the short trials after a resource preflight (at least 5 GiB available memory and 12 GiB free disk). The lower-resolution long workload is reported separately. Use fresh private projects; measure readiness, paused Reference, fresh 640-wide Composited, cached response and final export individually. Dry graph construction, diagnostic filter timings and staging I/O are separate from installed timings. Keep startup and preview timeout at 150 seconds for the short controls, 8 minutes for the longer preview, and at most 20 minutes for each export.

Compare decoded pictures and PCM, reference and preview, frame counts, rational clock and color signalling against the same fixture in the control. Retain the component tolerance of 2e−6 + 3e−6 times absolute expected, signed/extended values, exact unchanged planes and alpha, two-code pre-encode tests and existing independent delivery/metadata gates. Exercise the general path on crossed channel axes and off-grid samples. Compare mixed software deliveries, cancel, storage, deep paths, worker failure and WebView recovery. No new delivery route, daily editor promotion, physical GPU reset or full master.

Use the 65-cut mastering fixture, original PCM and matched WASAPI direct controls for audio. Apply the existing transport thresholds. For workspace and resources compare three matched 45-second action cycles and a settled minute, followed on the candidate by 14 cycles (nominal 10.5 minutes active). Separate working set, private bytes, WebView renderer and GPU process, owned media workers and caches. No forced garbage collection. Keep the prior monitor/draft and accessibility contracts. The primary Windows volume is NTFS; the other mounted drive letter is a Google Drive provider and is excluded from private-media tests.

## Render investigation

The staged probe runs one FFmpeg process per observation. Each later observation repeats earlier work and pays its own startup cost. The numbers cannot be subtracted as if they were a trace of a single process. Six generated 640×360 pictures with luminance, component curves and a genuinely cross-channel 65³ LUT took 2.362 s on the control and 1.424 s on the first implementation. In the actual smooth fixture, the foreground entered as 3840×1920 even when the sequence was measured at 640×360. Adding that layer brought elapsed time to 4.714 s on the control and 4.528 s on the first candidate. The complete quantized prefixes took 4.706 and 4.800 s respectively. These diagnostics motivated separate work on the spatial path. [Individual stage measurements](benchmarks/practical-render-stages.json).

The general LUT implementation keeps the original float samples and tiles adjacent R/G slabs in a float atlas. Two bilinear lookups and one interpolation along B recover the original trilinear transform. FFmpeg's [geq implementation](https://ffmpeg.org/doxygen/trunk/vf__geq_8c_source.html) supplies the bilinear interpolation. The old eight-neighbour evaluator covers narrow frames. Unchanged components and alpha bypass interpolation, including their sign bits. Existing smooth residual and separable paths retain their admission rules. Generated text keeps its original font raster and layout before its nontransparent rectangle is measured. Unchanged borders around eligible text and contained shots bypass the grade. Transforms and masks still take the full compositor.

Local examination found three original recordings. None carried a verified HLG transfer or an explicit Samsung Log profile. Qualification of those interpretations on actual camera originals remains open. The tagged real PQ and generated HLG/Log fixtures serve different verification purposes. Source identities and recording paths stay outside the repository.

## Retained startup failure and follow-up protocol

The first PR #35 long-camera control failed to reach one second without an active media worker within the declared 150-second startup gate. The owned Windows process group closed with zero survivors. This trial supplies no fresh-preview or export timing. To acquire those independent measurements on the same footage, allow an additional, separately recorded observation of up to 450 seconds, after recording any original deadline failure. Every later long arm uses the same procedure. The 150-second gate stays in force. A downstream operation can qualify only with its own matching output and matched timings. Preserve the failed P1 and identify its supplementary acquisition separately.

A foreground-layer diagnostic on the chart found 0.56–0.58 s for six decoded UHD pictures, 0.68–0.70 s through cadence, and 4.07–4.14 s through input-to-linear conversion. The initial parent diagnostic then stopped at a duplicated output label in a test-only graph. Its completed measurements are retained. The candidate reached its pre-grade resize and both curve stages. This motivates a bounded conversion-only probe at 1, 4 and 8 input filter threads, in forward and reverse order, on original camera and chart pictures. Require matching per-picture float RGB and timestamps on both, plus faster paired timings before considering a narrowly admitted setting. Software output dithering, resizing and decode budgets are unchanged by this experiment.

The direct 4/8-thread input conversion was rejected. Across two original PQ pictures the result differed in 15,873,697 components and every row, with maximum absolute error 0.329973 working units. A narrow repair at a few slice boundaries would be insufficient. The packaged FFmpeg 9.0.2 [zscale implementation](https://raw.githubusercontent.com/FFmpeg/FFmpeg/n9.0.2/libavfilter/vf_zscale.c) builds distinct zimg graphs for vertical subregions. The production implementation retains one thread for conversion and output quantization.

A separate bounded experiment sends alternating *complete* frames through two instances of the original serial converter, then rejoins the frame clocks using FFmpeg's [connected complex filtergraphs](https://ffmpeg.org/ffmpeg.html#Complex-filtergraphs). It uses 12 rationally selected frames each from the UHD chart and the real PQ source. Compare one/two/two/one lanes, accounting for FFmpeg private memory. Admission would require identical float frame hashes and PTS in every arm, both pairs faster on both sources, bounded memory and integrated source, seek and delivery checks. This is a separate hypothesis from slicing inside a picture.

The first connected-graph implementation lost the twelfth picture. The corrected probe observed identical 12-picture float outputs and timestamps. On the chart, serial conversion took 6.50/6.20 s and two full-frame workers took 4.03/3.96 s. On camera they took 7.33/6.89 s and 4.99/4.88 s respectively. Peak private memory rose from about 242 to 419 MiB for the chart, and 486 to 827 MiB for camera. The two-worker path is limited to one contained opaque PQ/10-bit shot per graph, UHD-size input, no transition, at most 960×540 worth of covered output and at least six pictures. FFmpeg 9.0.2 must pass a local rational-rate check. Missing capability, unsupported cases and `VLOGCRAFT_SERIAL_INPUT_COLOR=1` use the serial converter. The output dither and grade still use the same operations.

Integrated tests exposed two further failures before packaging. The joined graph advertised variable frame rate, which moved a clip one frame early after padding at a rational rate. Restoring explicit CFR metadata fixed the offset. A deliberately overlong clip then stalled at source EOF. The opaque compositor already holds its last image inside that interval. Explicitly fill only that existing held interval and give the connected graphs two extra frames for draining; both are clipped before presentation. The corrected test compares every timestamp and encoded picture against the original across odd and even ranges, nonzero seeks, clip boundaries and early source EOF. The initial malformed synthetic profile, invalid test override and stopped EOF diagnostic remain in the private logs.


## Retained first installed candidate

Application `4163964b03ba91b51f9ba4fb5a1e643b14392a81` was packaged and installed with Development MSI SHA-256 `ee703332766708cd3b2ef768fb62932d12acc50aa7b316af91f3fac999831167`. The forward trial reproduced the control's decoded UHD delivery, stereo PCM and paused Reference on all three six-picture fixtures. Its fresh smooth preview matched. Its fresh separable-steep and cross-channel-steep previews differed.

A separate replay reproduced both the installed control and the installed candidate. Immediately before preview compression, the separable and cross-channel cases differed in 210,871 and 270,667 YUV samples, respectively, by up to one code. Disabling parallel input alone left the same differences. Keeping the original four-plane colour and coverage processing throughout the contained camera rectangle restored every quantized sample and the decoded preview on both fixtures. The reduced three-plane optimization assumed that unit source coverage survives conversion and resampling exactly. This assumption was unsafe.

The real six-second sequence also produced different pictures on the first candidate. In forward order it took 201.936 s to export, compared with 271.405 s for the supplementary control acquisition. The exact PCM, 360 pictures, 60 fps clock and Main10 signalling did not establish equivalent pictures. This candidate is disqualified from an end-to-end speed claim on that sequence. Cold readiness missed 150 s on the control and both first-candidate trials.


## Reproducing the comparisons locally

Use distinct, empty result directories. In each installed trial, supply the isolated Development EXE, the generated chart directory and a read-only project for the tagged PQ camera fixture to `tests/windows_practical_render.py`. The forward order is `combined sharp cross long`. The reverse order is `long cross sharp combined`. Before each arm verify the installed executable hash and the Windows power scheme. Never run another benchmark, capture or build concurrently. The reporter `tests/verify_practical_render.py ROOT OUTPUT --candidate-arms f1 f2` keeps incomplete acquisitions, timeouts, downstream timings and per-output agreements. Omit the option for the superseded c1/c2 comparison. A nonzero status is expected if any gate remains open, even when a supplementary acquisition supplies downstream results.

The six-second 960×540 diagnostic uses 360 pictures from a UHD source, each at its original 60 fps timeline position. The short deliveries are 3840×2160. The real-camera diagnostic does not measure a six-second rendered UHD delivery. Do not copy fixture directories or decoded frame digests into a public report.

## Owner review

The locally retained Development installer is `release/VlogCraft-Studio-3.6.0-Practical-Rendering-Quiet-1323ffdd-x64.msi`. Verify its SHA-256 against the final package identity below. The Development MSI replaces the Development channel when installed. Keep the saved previous Development MSI if you choose to try the candidate. PR #26 uses the separate daily channel. For optional visual and listening review, use a copy of a project, compare a paused Reference against Composited preview, then try Pause, backward seek and a workspace switch. Automated qualification does not depend on these owner judgments.

## Four-plane correction

Source `9dfb94d7416f36b406b46f8b7e7903bbb6b28007` keeps the original RGBA conversion, premultiplication and resize in each whole-picture worker. It retains unpremultiplication and the original alpha-based composition and changes the render implementation identity so cached pixels from the rejected build cannot be reused. Thirty-five focused integration tests passed. The subsampled camera fixture caught 1,899 changed working-image bytes on the rejected path even though its final quantized pixels happened to match. Both working-image bytes and quantized samples matched after the correction. The first untagged synthetic fixture was refused by the existing colour checks; the replacement declares its generated PQ interpretation explicitly.

Against the independently loaded PR #35 renderer, the correction matched the quantized picture and filter timebase for all five real-camera checks. These cover 6, 7 and 13 delivery pictures starting at frames 0, 49 and 341, six fresh preview pictures and one paused picture. The steep chart previews also matched the original installed decoded pictures and all pre-encode samples. The camera checks can be repeated locally using `tests/practical_picture_witness.py compare CONTROL_TREE CANDIDATE_TREE PRIVATE_PROJECT PRIVATE_OUTPUT`. Keep the capture directories private.

A separate three-picture, UHD pre-encode diagnostic measured 23.698 and 21.989 s for PR #35; 18.151 and 17.927 s for the initial candidate; and 18.404 s for the corrected renderer. Restoring the full video canvas alone took 20.759 s and restoring the full title canvas alone took 18.194 s. All seven outputs had identical quantized frame records. The shorter raster experiment supports retaining the four-plane rectangular path. The six-picture installed trials below govern end-to-end timing claims.

The first corrected installed smooth UHD export was slower than its forward control even though the three-picture raster was faster. To distinguish an encoder interaction from the cost of processing six pictures, the next bounded stage check uses the frozen six-picture project and compares parent encode, corrected encode, corrected raster and parent raster. It samples FFmpeg CPU time and private bytes and requires matching quantized rasters and matching independently decoded installed video. This source diagnostic cannot replace the complete installed reverse-order trial.

Installed session receipts revealed a separate GUI resource problem despite zero owned processes at shutdown. The first and corrected candidate each added one to three visible terminal window handles in several ordinary render sessions. A read-only count identified 32 handles titled with the isolated Development FFmpeg path in one already running Windows Terminal process. Process ownership alone could not detect them. The connected-graph capability test was the new call site and omitted Windows’ no-console creation flag on its version check and both witness checks. The corrective change keeps the same commands, exact frame comparison, execution privilege, pipe capture, timeout and Windows Job containment. The next installed qualification checks terminal handles as well as child processes.


The six-picture comparison first refused the normalized frozen recipe because the diagnostic attempted to decode document-format timing a second time. No encode occurred in that attempt. On the corrected observer the parent/candidate video encodes took 30.62/26.10 s, and candidate/parent pre-encode rasters took 24.80/29.00 s. Sampled FFmpeg CPU times were 159.95/139.62 s for encoding and 130.92/150.59 s for the rasters. The rasters matched one another and the encoded pictures matched the installed PR #35 delivery. This run found no encoder-stage penalty that could account for the difference between the first installed smooth trials. Installed timing claims still require both complete pairs.

The final ordinary package was built from `1323ffddc5c20da1ee9900fdf00ccc59a119ec00`, SHA-256 `e07488108c5f96c3ed40df8a6dc144b41aa2f6be52b450bcfae7478870a48a79`. The installed executable SHA-256 is `591d9b62f3e6118aef9e3e25689db4ca57074eb1d33e9091231c00876f008ed0`. Terminal cleanup preserved the pre-existing unrelated window and Windows Terminal process. See the [editing and ownership evidence](PRACTICAL_EDITING_RESOURCES.md).

## Decisions on the final package

The nonseparable steep UHD fixture passed the predeclared improvement rule for complete export and fresh preview. Export changed from 82.146/105.728 s to 62.969/64.587 s in forward/reverse order. Fresh preview changed from 6.853/12.26 s to 5.694/6.124 s. Smooth and separable export and preview changed direction between pairs, and none of the paused Reference comparisons improved in both orders. Both installed smooth filter graphs and the observed software encoder settings matched the independently timed frozen graph from the corresponding checkout. The direct stages improved, but that result does not remove the variability in the ordinary installed measurements.

Both final six-second camera exports and previews matched the completed control, including every decoded picture, reference image and 288,000 samples per channel. Final export times were 226.72 and 204.03 s. The supplementary forward control exported in 271.41 s. The reverse control took 551.77 s to reach readiness and exceeded its 480 s fresh-preview deadline. It produced no comparable export. All long arms exceeded the original 150 s readiness limit. No relevant sleep or resume event was observed during the slow control, and the machine remained on AC with a Balanced power plan. The cause of the outlier remains undetermined. Long-sequence end-to-end throughput has no passing balanced claim.

## Installed comparison

Each row is a separately opened project and cache. Times are seconds. Readiness is the time to a one-second interval without an owned FFmpeg/FFprobe process. Cache time follows a verified fresh miss and covers a subsequent hit on the same request. Memory is the sampled process-tree peak during the export. The long P1 row uses the separately acquired downstream results after the first timed-out attempt.

| Fixture | Arm | Window | Readiness | Paused Reference | Fresh preview | Cache hit | Export (client) | Export (app) | Peak private MiB | Background CPU % |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Smooth UHD | P1 | 2.236 | 7.453 | 2.105 | 5.067 | 0.011 | 32.528 | 32.486 | 6789 | 13.1 |
| Smooth UHD | C1 | 2.780 | 6.203 | 3.321 | 4.946 | 0.022 | 37.514 | 37.474 | 3975 | 24.2 |
| Smooth UHD | C2 | 4.060 | 6.046 | 3.071 | 5.373 | 0.016 | 36.553 | 36.493 | 3973 | 21.2 |
| Smooth UHD | F1 | 6.078 | 7.953 | 2.624 | 4.752 | 0.017 | 35.752 | 35.719 | 4854 | 10.7 |
| Smooth UHD | F2 | 4.435 | 6.109 | 3.023 | 5.038 | 0.019 | 36.468 | 36.446 | 4851 | 11.5 |
| Smooth UHD | H1 | 4.073 | 7.765 | 3.385 | 5.384 | 0.020 | 40.191 | 40.169 | 4847 | 16.4 |
| Smooth UHD | H2 | 2.166 | 5.609 | 3.159 | 4.823 | 0.015 | 38.278 | 38.226 | 4847 | 18.6 |
| Smooth UHD | P2 | 2.153 | 8.641 | 3.525 | 7.873 | 0.016 | 44.223 | 44.169 | 6794 | 15.6 |
| Separable steep UHD | P1 | 2.943 | 7.046 | 2.056 | 4.999 | 0.014 | 35.037 | 34.993 | 6509 | 18.4 |
| Separable steep UHD | C1 | 3.078 | 6.407 | 3.159 | 4.756 | 0.017 | 38.335 | 38.280 | 3727 | 10.8 |
| Separable steep UHD | C2 | 2.819 | 6.515 | 3.243 | 5.093 | 0.025 | 41.512 | 41.429 | 3728 | 16.7 |
| Separable steep UHD | F1 | 2.464 | 6.797 | 2.940 | 4.885 | 0.014 | 36.983 | 36.966 | 4517 | 28.8 |
| Separable steep UHD | F2 | 4.012 | 6.250 | 3.472 | 6.089 | 0.028 | 43.687 | 43.632 | 4520 | 13.5 |
| Separable steep UHD | H1 | 2.417 | 5.734 | 3.393 | 5.183 | 0.017 | 40.054 | 40.005 | 4522 | 14.7 |
| Separable steep UHD | H2 | 2.638 | 5.718 | 3.545 | 5.462 | 0.016 | 40.009 | 39.968 | 4521 | 12.9 |
| Separable steep UHD | P2 | 2.594 | 9.250 | 3.956 | 8.846 | 0.019 | 48.590 | 48.554 | 6513 | 16.1 |
| Cross-channel steep UHD | P1 | 2.375 | 11.656 | 3.114 | 6.853 | 0.014 | 82.146 | 82.088 | 6596 | 16.4 |
| Cross-channel steep UHD | C1 | 4.943 | 7.235 | 3.753 | 5.729 | 0.025 | 66.482 | 66.400 | 3933 | 16.9 |
| Cross-channel steep UHD | C2 | 2.808 | 7.610 | 3.655 | 5.513 | 0.022 | 63.534 | 63.500 | 3938 | 14.5 |
| Cross-channel steep UHD | F1 | 2.758 | 7.422 | 4.238 | 6.315 | 0.036 | 65.752 | 65.685 | 5014 | 18.6 |
| Cross-channel steep UHD | F2 | 5.470 | 6.641 | 4.144 | 5.419 | 0.030 | 62.246 | 62.204 | 5010 | 11.0 |
| Cross-channel steep UHD | H1 | 2.544 | 6.593 | 3.905 | 5.694 | 0.020 | 62.969 | 62.941 | 5010 | 12.9 |
| Cross-channel steep UHD | H2 | 2.538 | 6.812 | 4.257 | 6.124 | 0.019 | 64.587 | 64.544 | 5012 | 15.0 |
| Cross-channel steep UHD | P2 | 4.900 | 18.062 | 5.249 | 12.257 | 0.019 | 105.728 | 105.708 | 6792 | 73.7 |
| Real PQ · 360 pictures | P1 | 2.274 | 274.136 **failed 150 s** | 2.439 | 238.780 | 0.007 | 271.405 | 271.377 | 2220 | 26.4 |
| Real PQ · 360 pictures | C1 | 2.853 | 213.831 **failed 150 s** | 3.824 | 205.112 | 0.012 | 201.936 | 201.898 | 2194 | 22.4 |
| Real PQ · 360 pictures | C2 | 3.939 | 184.389 **failed 150 s** | 4.063 | 186.466 | 0.010 | 197.621 | 197.593 | 2185 | 12.4 |
| Real PQ · 360 pictures | F1 | 2.508 | 235.870 **failed 150 s** | 5.355 | 234.427 | 0.017 | 220.468 | 220.395 | 2593 | 17.7 |
| Real PQ · 360 pictures | F2 | 2.259 | 218.473 **failed 150 s** | 4.585 | 219.331 | 0.018 | 222.872 | 222.825 | 2595 | 24.6 |
| Real PQ · 360 pictures | H1 | 4.336 | 235.636 **failed 150 s** | 4.631 | 233.732 | 0.011 | 226.722 | 226.687 | 2597 | 73.4 |
| Real PQ · 360 pictures | H2 | 2.711 | 203.317 **failed 150 s** | 3.684 | 197.976 | 0.010 | 204.026 | 203.978 | 2587 | 26.7 |
| Real PQ · 360 pictures | P2 | 4.087 | 551.774 **failed 150 s** | 4.604 | >480 (timeout) | — | — | — | — | 26.7 |

P1/P2 are PR #35. C1/C2 are the superseded build. F1/F2 are the four-plane correction. H1/H2 are the final version with hidden capability checks. Forward and reverse fixture order was fixed before measurement. Starting available memory, operator-independent workload definitions, individual timings and pairing details are in the [sanitized trial receipt](benchmarks/practical-installed-rendering.json). All samples and both earlier package arms are retained.

| Corrected relative to paired control | Fresh H1/P1 · H2/P2 | Export H1/P1 · H2/P2 | Paused H1/P1 · H2/P2 | Final picture/PCM/preview/Reference |
|---|---:|---:|---:|---|
| Smooth UHD | +6.3% · -38.7% | +23.6% · -13.4% | +60.8% · -10.4% | All exact |
| Separable steep UHD | +3.7% · -38.3% | +14.3% · -17.7% | +65.1% · -10.4% | All exact |
| Cross-channel steep UHD | -16.9% · -50.0% | -23.3% · -38.9% | +25.4% · -18.9% | All exact |
| Real PQ · 360 pictures | — | — | — | 3 available arms exact (reverse control incomplete) |

An improvement requires both corrected observations to beat their matched controls with unchanged outputs. A difference smaller than ordinary run-to-run variation or a change in only one arm supports no general speed claim. The readiness cutoff stands independently of downstream pixel agreement. These trials do not establish throughput for a full vacation vlog.
