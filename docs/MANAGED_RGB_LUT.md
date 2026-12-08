# Managed component curves and creative LUTs

## Version 2 numerical contract

This operation runs in the software compositor on straight, display-linear Rec.2020/D65 video. One working unit is 100 cd/m². Existing PQ interpretation, Rec.709 interpretation and the project's SDR reference white feed the same technical stage as version 1. BT.2100 specifies the HDR reference primaries, white and transfer functions. VlogCraft defines the creative curves, LUT encoding, interpolation, edge extension and blend described here. [ITU-R BT.2100](https://www.itu.int/rec/R-REC-BT.2100/en) · [Version 1 luminance and output transforms](MANAGED_CREATIVE_COLOR.md)

1. Perform the existing spatial reconstruction and technical adjustments, then apply the existing version 1 luminance curve. Its single gain follows weighted luminance and scales all three components together.
2. Apply Master RGB to each component separately. Then apply the matching Red, Green or Blue curve. Each curve linearly interpolates from (0,0) through the authored outputs at component inputs 18, 100 and 400 to (1000,1000), expressed on the component scale in cd/m². Outputs must be nondecreasing and within [4.5,72], [25,400] and [100,1000] respectively. For negative components reflect the positive mapping through zero. Magnitudes at or above 1000 pass through unchanged. Black stays black and around zero each curve has the slope of its first segment. These independent functions can change hue and RGB ratios.
3. Apply an optional creative LUT tagged `linear-rec2020-1000-v1`. Its input and output are linear Rec.2020/D65 RGB. A table coordinate or output of 1 represents 1000 cd/m² on the component scale. Working RGB `C` enters the table at `q = clamp(C/10, 0, 1)`. Trilinearly interpolate the eight adjacent grid samples to obtain `L(q)`. Deliver `C + 10 × strength × (L(q) − q)` in straight working RGB. The edge correction continues outside the cube while preserving the original component excursion. This is a linear-light strength blend. A creative LUT may lift black or produce out-of-gamut colors. Downstream output conversion retains its existing handling of signed values and highlights. No per-clip gamut clamp is added.
4. Preserve coverage, then use the existing layer, transition, text and output operations. The source viewer continues to show the original media.

The supported .cube subset has one 2–65 point 3D grid, unit input domain, red-fastest RGB triplets and finite FP32 outputs within [−1,2]. The managed output bound permits signed and super-white results and keeps the residual finite. The project embeds the imported FP32 triplets and validates their SHA-256. A filename supplies no color interpretation. Import or select a table explicitly authored for this input and output contract. [Adobe Cube LUT Specification](https://kono.phpage.fr/images/a/a1/Adobe-cube-lut-specification-1.0.pdf)

### Persistence and admission

Version 1 documents retain their existing fields and evaluation. Version 2 adds `rgbCurves` with optional `master`, `red`, `green` and `blue` output triplets, and `lut`, either null or an object containing `id`, `interpretation`, `enabled` and `strength`. Global `enabled` and `luminanceCurveNits` retain their existing meaning. Identity curves can be omitted. An assigned LUT must resolve to valid embedded samples with the supported interpretation on load, preview and export, even when bypassed or at 0%. Global bypass disables all creative operations. LUT bypass or zero strength disables only the LUT. Neutral new stages skip pixel processing. An enabled positive-strength LUT conservatively requires the managed route even when its samples form an identity grid. Legacy SDR assignments keep their original interpretation. Unsupported versions, fields and invalid data produce errors.

| Route with an active creative grade | Behavior |
|---|---|
| Reference, Composited program monitor | Both apply the software transform through the labelled SDR monitor conversion. Interactive redirects to Composited where required. The source viewer retains the source picture. |
| Ordinary software Managed SDR | Project-authored Rec.709 output through the supported x264 or x265 route. |
| Ordinary software HDR10 and CPU HDR10+ Edited Master | HEVC Main10 Rec.2020/PQ. Edited Master authors dynamic metadata from the graded output pictures. |
| Native or resident playback, native project delivery, indexed camera, checkpointed HDR10+, Preserve Original, Samsung and YouTube special deliveries | Admission rejects an active grade before starting the unsupported operation. Choose a supported software route or bypass the creative grade. Embedded LUT integrity is still required at zero strength or on bypass. |

This qualification covers managed Rec.709 and PQ video. Camera Log and HLG interpretation, calibrated HDR monitor presentation, managed wheels, photo grading and animated grades remain outside its scope.

### Interpolation precision

The project retains one original table. During software rendering the engine checks the table’s adjacent-node differences and a conservative bound on FP32 grid-coordinate and interpolation error at the requested strength. Smooth tables that satisfy this bound can use FFmpeg’s native trilinear lookup on a residual table. Otherwise a private FP32 raster holds the original grid, and the compositor reads eight nearest grid nodes and interpolates in binary64 before the final FP32 store. Identity output channels and coverage bypass the lookup. Both branches use the same domain and blend.

| Independent binary64 check | First native lookup | Corrected lookup |
|---|---:|---:|
| 58³ alternating legal extremes, full strength | 64.85 × the allowed error | 0.0181 × |
| 65³ alternating legal extremes, full strength | 34.09 × the allowed error | 0.0171 × |
| Smooth 58³ and 65³, full strength | Within tolerance | Both below 0.073 × |

The corrected maximum absolute full-strength error was 0.000000954 working units on both steep grids. Partial-strength and off-grid samples passed as well. A preliminary atlas test exposed a disagreement in FFmpeg’s range negotiation. Both stack inputs now carry explicit full-range RGB tags. Four fallback frames preserved their 24000/1001 presentation times and half-coverage colors. Full-channel identity and alpha, including signed zero, passed byte comparisons. The integrated direct Rec.709/PQ errors were 0.000000067 and 0.00000779 working units. The worst nested dissolve error was 0.000102 under its separate magnitude-dependent compositor limit. The largest pre-encode error across the SDR and HDR patches was 0.920 codes against a two-code limit. [Independent tests](../tests/test_managed_rgb_render.py)

### Short performance comparison

Use the same six-picture UHD60 PQ chart with foreground fit, caption, background and stereo mastering for both installations. Give each trial a private project and cache, wait for the startup media workers, request frame 2 through Reference and Composited, then export through ordinary software HDR10. Record client wall time, Reference and preview latency, whole-process-tree peak private bytes, power state and decoded picture hashes. The editor can prepare the preview while Reference renders. A fast Composited response can therefore be a cache hit. Compare two runs each in neutral/luminance/luminance/neutral order on AC. Time combined grading separately. Keep the initial battery/power-transition cohort separate. If comparable AC export medians differ by more than 10%, recheck the affected path in reversed installation order and inspect graph and picture equivalence before attributing the difference. These small cohorts do not establish throughput or a memory ceiling.

Windows 11 Pro build 26300, Ryzen AI 9 HX 370, 12 cores / 24 logical processors and 31.1 GiB usable RAM. The first AC comparison used the installed PR #33 parent and the first managed RGB application, `243c63f0`. The two neutral and two v1 controls produced identical parent/candidate decoded-video and paused-picture hashes. The corresponding source trees generated identical FFmpeg commands, filter graphs and caption raster bytes for the same project. Two subsecond grid probes overlapped the parent comparison. The earlier parent power-transition cohort measured 25.49 and 27.29 s neutral, 37.73 and 38.24 s v1. Those four observations are excluded from the AC medians and retained in the evidence.

| Installed six-picture route | Client export seconds, each trial | Paused Reference seconds | Composited request seconds | Peak process-tree private MiB |
|---|---|---|---|---|
| Parent neutral | 15.91, 18.17 | 1.63–3.04 | 4.79–6.25 | 6,119–6,141 |
| Candidate neutral | 25.13, 23.94 | 1.74–2.09 | 7.52–8.19 | 6,014–6,111 |
| Parent v1 luminance | 35.42, 38.10 | 2.11–2.48 | 0.022–0.024 | 6,177–6,272 |
| Candidate v1 luminance | 38.89, 35.42 | 2.85–3.03 | 0.026–0.028 | 6,175–6,369 |
| Combined component curves and smooth LUT | 69.01, 59.26 | 3.28–3.63 | 0.024 | 6,923–7,016 |
| Combined grade with steep 65³ LUT | 106.72 | 5.06 | 0.035 | 6,772 |

The smooth combined grade took a median 64.14 s on this chart. The steep 65³ table required precision-atlas interpolation. Its synthetic project setup, including table import, took 1.42 s and its source graph preparation took 0.146 s. The first neutral comparison exceeded the 10% repeat threshold. The v1 median changed from 36.76 to 37.15 s (+1.1%). Timing the Composited request after Reference can include a completed cache hit.

The 44.0% neutral difference did not reproduce in the predeclared reverse-order comparison. The final installed candidate took 25.644 and 27.543 s (median 26.594). The physically reinstalled parent took 26.985 and 26.596 s (median 26.790). The final median was 0.74% lower. A 100 ms sampler placed 24.66–26.57 s inside the candidate’s video encoder and 25.39–25.54 s inside the parent’s. Sampled video CPU time was 48.70–56.98 and 49.98–51.47 s respectively. The packaged FFmpeg executables were byte-identical (SHA-256 `589e50b766d251afdf181dd664d40bd94407e200b019989fd7468c7d118a28d0`). Available system memory during these repeats varied from 1.52 to 5.29 GiB and sampled machine CPU utilization ranged from 28.2% to 51.4%. These observations resolve the prescribed repeat without identifying a cause for the exceptionally fast first parent cohort or establishing sustained performance equivalence. The short measurements do not justify changing the neutral render pipeline.

### Acceptance criteria declared before candidate measurements

Compare the float implementation with independent binary64 arithmetic. The component/LUT limit is absolute error ≤ 0.000002 + 0.000003 × |expected| working units. Alpha and neutral graph results must match bitwise. For the integrated compositor retain the version 1 tolerance of 0.000025 + 0.00030 × |expected| and separate two-code pre-encode conversion limit. For lossy delivery retain the existing chart's patch tolerances, preview limits, sample clocks, metadata statistics and audio checks. Report media-dependent codec differences separately. Performance timings compare equivalent fixtures and routes. They establish the cost for those fixtures only.
