# Grading a shot with curves and an embedded LUT

## Managed SDR and HDR10 projects

Select an unlocked Rec.709 or PQ video on the timeline and choose **Color → Color grade** in the Color workspace, or **Clip → Color grade…**. Enable the managed grade. Choose **Luminance** to adjust one gain shared by all components. Choose **Master RGB** to map each component independently, or choose **Red**, **Green** or **Blue**. Type the desired output at the three labelled anchors, or use the arrow keys to step through values. **Reset selected curve** affects only the displayed curve.

For a creative LUT, open the project LUT library, choose a local 3D .cube, import it, then select the embedded table under **Project LUT**. Use a table authored for linear Rec.2020/D65 input and output with 1.0 at 1000 cd/m². **Enable LUT**, the strength control and **Remove LUT** affect only that stage. The project keeps the imported samples when the original file moves.

Pause on the shot, then use **Preview draft** and **Compare with saved** to compare the same program frame through the SDR monitor transform. **Return to workspace** keeps a valid draft for the selected clip. Reopen Color grade to resume. Changing the clip, project or committed revision invalidates that draft. **Apply grade** creates one undoable edit. **Cancel** or Escape discards the open draft. **Reset managed grade** clears the creative controls while retaining the clip’s technical interpretation, exposure and other edits. Use the Clip menu to copy or paste a grade between compatible clips in the same project. [Exact domains, operation order and delivery boundaries](MANAGED_RGB_LUT.md)

![Blue curve and a 40% embedded LUT auditioned on a generated, captioned program frame in the installed Windows editor](grading/managed-rgb-draft.png)

## Legacy SDR projects

Select a video or photo on an unlocked video track, then choose **Clip → Color grade…**. The Color workspace and the clip Inspector open the same dialog. This creative stage is available in projects using the legacy SDR rendering pipeline.

1. Choose a creative preset, then select **Master**, **Red**, **Green** or **Blue**. **Point input** selects one of the five fixed inputs, 0, 0.25, 0.5, 0.75 or 1. Tab to **Point input** and use the arrow keys to select its coordinate. Tab to **Point output** and type a value from 0 to 1, use the number field’s 0.01 step, or drag the point on the graph. The curve joins adjacent points with straight lines and allows descending segments.
2. Open **Color balance wheels** to edit shadows, midtones or highlights with the disc or its **Red / Cyan** and **Green / Blue** numeric fields (−1 to 1). **Reset channel** restores just the selected curve. **Reset creative grade** returns the preset to neutral and clears all curves, wheels and the selected LUT. Exposure, contrast, saturation, masks, transforms and audio keep their own settings.
3. Under **Import a 3D .cube to the project library**, choose a file and click **Import LUT**. Then choose the imported item in **Project LUT** and set its strength. Import saves a reusable embedded asset. Canceling the dialog discards pending clip adjustments. An imported library asset remains available even if its original file is moved.
4. Choose **Preview draft**. The dialog displays an original-backed, paused Reference frame for the actual playhead, including other visible layers and captions. **Compare with saved** displays the same frame with the selected clip’s committed creative settings. Toggle again to return to the draft. Outside the clip, **Go to clip frame** seeks to an interior frame. Show a hidden track or relink missing media before auditioning it.
5. Choose **Apply grade** to commit one Undo step, or **Cancel** or Escape to discard the draft. Typing and dragging edit the draft. For an approximate live view, Interactive uses the existing 8-bit browser lookup. Use Reference or Composited for accurate grading decisions.
6. Use **Clip → Copy color grade** with one selected video or photo. Select compatible target shots in the same project and choose **Clip → Paste color grade**. Paste copies the preset, four curves, three color balances, project LUT reference and strength. One Undo restores the entire selection. The linked clip clipboard is independent. Locked, audio, caption, title or nested targets prevent the whole paste.

Both installed captures show picture 29 of the generated test scene. The caption and source frame stay fixed when the grade changes. [Saved grade at physical display scaling](grading/saved-comparison.png) · [Draft grade at a 1366 × 768 client](grading/draft-1366.png).

## Processing and interchange

The preset precedes the compiled grading stage. That stage samples the imported 3D LUT, blends its contribution with its input RGB at the selected strength, then applies shadows/midtones/highlights, the individual RGB curves and finally Master. **0%** removes the LUT contribution. **100%** reproduces an older clip whose LUT strength was implicit. The other creative adjustments remain active at either endpoint.

The supported LUT is a UTF-8 text `.cube` with a 2–65-point 3D grid and input domain 0–1. Finite float32 samples outside the unit range retain their embedded values. The evaluator clips them as in the previous SDR implementation. Import rejects 1D/shaper and incomplete tables, unsupported input domains and non-finite samples. Runtime validation checks decompressed size, sample count and content hash, including when an assigned LUT is set to 0%. A filename conveys no camera-profile or HDR interpretation. FFmpeg applies the compiled table with trilinear interpolation. [FFmpeg LUT filter](https://ffmpeg.org/ffmpeg-filters.html#lut3d-1)

| Route | Supported behavior |
|---|---|
| Legacy SDR Reference, Composited and regular video export | Use the same FFmpeg creative stage. Reference fetches the original source picture. Composited retains its source/proxy policy. Active exports freeze settings and embedded LUT bytes. |
| Interactive | Approximate browser monitor. The cache is bounded to eight table entries. An error can be retried, and obsolete responses cannot reinsert an invalidated entry. |
| Managed SDR and managed HDR | The technical color contract and accepted controls remain in effect. The dialog explains the limitation and allows explicit removal of an existing incompatible creative grade. |
| Native playback, special project/HDR exports and Preserve Original | Existing eligibility rules apply. Selecting a LUT at zero strength keeps its dependency and does not provide a route around admission. Use Composited or legacy SDR rendering where supported. |

Draft comparisons do not write to the project, history, committed preview cache or export job. One frame can be rendering for the grading dialog with one latest request waiting. An obsolete in-flight response is discarded. Committed previews bind effective grading settings and embedded bytes to the affected range.

## Numerical verification

All eight comparisons against the parent evaluator matched float-for-float at implicit full strength. These covered 2, 17, 33 and 65 grid points per axis, both alone and combined with an existing nonlinear look. Finite out-of-range stored samples kept their previous behavior.

An independent scalar calculation applied an affine test LUT, a midtone color balance, nonlinear per-channel curves and Master to asymmetric off-grid RGB patches. The normalized tolerance was 0.008 to allow for interpolation of the compiled grid. The Reference PNG tolerance was eight 8-bit RGB codes to include conversion and quantization.

| LUT strength | Largest off-grid error | Largest Reference patch error (8-bit codes) |
|---|---:|---:|
| 0% | 0.001461 | 3.07 |
| 50% | 0.000038 | 3.75 |
| 100% | 0.000329 | 2.81 |

The matched Reference and Composited pre-encode samples were identical on the sampled frames, with and without the caption. The largest measured decoded YUV patch error was zero for both preview and delivery. Whole-raster mean errors reached 0.2892 codes for Composited and 0.0253 for delivery, within tolerances of 0.9 and 0.3 respectively. The chart also included a gray ramp. A separate alpha-edge case checked transparent and semitransparent regions. The four short exports (bypass, 0%, 50%, 100%) retained identical canonical PCM, AAC packet hashes, priming and all 16,000 presented audio samples per channel.

## Installed Windows checks

The first development build used application commit `e249ea5dd55dc5c9c342e79924324cc48615ab9e`, based on PR #30 at `1a40a06ca29a008dc0944dd8cb510f0d77407ba5`. The MSI is `VlogCraft-Studio-3.6.0-Grading-e249ea5-x64.msi` (286,615,814 bytes), SHA-256 `d4c6802f937a5fc7295d4a81d2f65aafc8e73630e58efc224288ccc4b77aea43`, ProductCode `{70D1ADD9-444A-4A4A-B370-86463341A493}`. All 69 installed bundle checks passed.

On Windows 11 Pro build 26300 the physical client measured 1467 × 864 CSS pixels at 175% scaling. The dialog also fit emulated 1366 × 768 and 1920 × 1080 clients. The installed test exercised all four curves, keyboard and pointer input, numeric wheel adjustment, current-channel reset, preset, LUT import/selection/strength/removal, Cancel, Apply/Undo/Redo, copy/paste and a fresh-process reopen after moving the original LUT. A separate managed SDR project exposed its compatibility message and clear remedy.

On picture 29 of the 285-picture edit, including the caption, an interior sample changed from RGB (126, 125, 0) to (77, 118, 59). Saved and draft auditions matched their respective original-backed Reference images exactly after Apply, Undo and Redo. For lossy output the installed test required at least 31 dB over the frame and at most six RGB code values at the interior patch. The graded Composited result measured 54.702 dB and zero patch error. The reset preview measured 49.220 dB and one code value.

The installed test launched a regular SDR export, committed a reset while it was running and switched projects. The frozen delivery matched the earlier grade at 49.744 dB with one code value of patch error. The next export used the reset settings and measured 47.708 dB against the reset reference, again with one code value of error. Both exports presented exactly 456,456 samples per channel, with identical canonical PCM and decoded AAC. Four protected generated inputs retained their original hashes. A separate export was cancelled before destination publication.

During harness development, an old menu label failed after the command was renamed. Another attempt tried to copy a grade immediately after Redo, which clears timeline selection. Using the current menu and explicitly reselecting the source clip corrected the workflow tests. The original failed runs were retained locally.

The creative-grade-inactive managed control exported all 24 UHD60 Main10 PQ pictures and 24 independently verified HDR10+ records. Minimum per-picture PSNR was 65.36 dB against the managed reference. The caption covered pictures 0–11 and disappeared on picture 12. Matched SDR and HDR10+ delivery had the same decoded PCM, with 19,200 presented samples per channel. Cancel, project switch and resume preserved the frozen job and reused one accepted picture checkpoint.

The full offline suite passed 463/463 Python tests in 178.775 s on the initial candidate and 163.177 s on the corrected build, including the installed native project worker on WARP. All 83 JavaScript tests passed. Additional focused tests recovered the complete portable grade after a damaged primary save and verified independent curve arrays and the stored LUT strength through ordinary clip duplication and linked clipboard paste.

## UHD60 timing and compatibility

The test starts a new installed editor for each row and uses the same generated 48-picture 3840 × 2160, 60/1 original with stereo delivery. It requests original-backed 960-wide Reference pictures 0, 33, 7 and 47, builds a cold 960-wide Composited range from a seek to picture 33, then exports all 48 original-resolution pictures. Each result includes a post-decode video and audio hash. Memory is total process-tree private memory sampled every 100 ms. It includes the editor, WebView and encoders. It is a sampled peak, not a measure of retained memory.

Each time column below is elapsed seconds. Reference p50/p95 pool the four individual frame requests from each run. P95 uses inclusive linear interpolation. Other columns show the median of the per-run measurements. Each parent/candidate pair uses the same startup and completion-polling procedure. The 50% trials use the same nonlinear curves and wheel as the full-strength grade.

| Cohort | Build | Grade | Runs | Reference p50 | Reference p95 | Cold seek | UHD export | Peak private MiB |
|---|---|---|---:|---:|---:|---:|---:|---:|
| Initial | Parent | Neutral | 3 | 0.277 | 0.439 | 0.628 | 0.865 | 2228 |
| Initial | Candidate | Neutral | 3 | 0.378 | 0.525 | 0.712 | 1.076 | 2230 |
| Initial | Parent | Legacy full | 2 | 0.388 | 0.529 | 1.297 | 7.244 | 2268 |
| Initial | Candidate | Legacy full | 2 | 0.461 | 0.667 | 1.428 | 8.074 | 2276 |
| Initial | Candidate | 50% | 2 | 0.452 | 0.587 | 1.407 | 8.071 | 2278 |
| Settled | Parent | Neutral | 2 | 0.451 | 0.615 | 0.855 | 1.133 | 2285 |
| Settled | Candidate | Neutral | 2 | 0.445 | 0.552 | 0.805 | 1.035 | 2314 |
| Settled | Parent | Legacy full | 2 | 0.439 | 0.640 | 1.618 | 8.644 | 2183 |
| Settled | Candidate | Legacy full | 2 | 0.454 | 0.642 | 1.553 | 8.790 | 2263 |
| Immediate repeat | Parent | Neutral | 2 | 0.505 | 0.744 | 0.821 | 1.107 | 2255 |
| Immediate repeat | Candidate | Neutral | 2 | 0.500 | 0.825 | 0.863 | 1.215 | 2291 |
| Immediate repeat | Parent | Legacy full | 2 | 0.513 | 0.713 | 1.512 | 8.610 | 2289 |
| Immediate repeat | Candidate | Legacy full | 2 | 0.526 | 0.729 | 1.546 | 9.125 | 2289 |

The initial cohort ran the parent first. The candidate exceeded the investigation triggers on neutral and legacy-grade export and Reference p95. The settled repeat alternated installations in candidate/parent/parent/candidate order, waited for fonts and one second of idle source workers, and used a 25 ms export completion poll. Legacy export duration differed by 1.7% in that comparison and neutral export duration was 8.7% shorter on the candidate. A separate repeat retained the initial immediate-start behavior and 200 ms poll to distinguish the effect of this protocol change.

The immediate-start repeat retained an investigation trigger. Neutral and graded export durations were respectively 9.7% and 6.0% longer than the parent. Neutral Reference p95 was 10.9% higher. The outlying candidate graded export took 9.569 s, including 9.4 s reported by the editor. Its result remains in the raw measurements. This finding prompted a correction and a new MSI.

The new half-strength setting cost approximately the same as the legacy full-strength grade on this workload (8.071 versus 8.074 s median export). Both remained substantially more expensive than neutral export (1.076 s on the same initial candidate). This 0.8-second test measures the cost of the existing FFmpeg creative route. It does not measure continuous playback or long-form throughput.

The two source revisions generated identical FFmpeg argument lists, filter graphs and compiled cube bytes for matched Reference, Composited, delivery-video and PCM commands on both controls. For the recipe comparison, temporary paths were normalized and compiled table filenames were replaced by the hash of the actual bytes. Both committed preview range keys also matched. The mixed LUT/curves/wheel table SHA-256 was `dff188296e14e8ac2013173d7ab8246dbedda4daf6a6952cacbbc90d50ff8cc4`.

### Corrected candidate

The corrected development MSI is `VlogCraft-Studio-3.6.0-Grading-c9ec0a5-x64.msi`, 286,624,006 bytes, SHA-256 `36302e09be143ad3274c8befa8ab17d02b624f06fd68056d38e8a94531ce9d21`, ProductCode `{7B22F0CA-4DA1-495B-9DD9-EC4CB4911BEB}`.

Application `c9ec0a5a4030a207005fd9f56b6e0c73047f603e` batches up to 4,096 RGB rows per write to the job-local compiled LUT, preserving the existing seven-decimal text and atomic replacement. A crossover comparison of eight cold table preparations per revision on the same nonlinear legacy grade measured 65.9 ms on the parent and 72.7 ms on the first candidate. The same test after the fix measured 65.3 ms and 38.0 ms respectively. The file hash remained identical. A permanent test also compares the new writer byte-for-byte with the previous NumPy format.

The Interactive monitor now checks for an empty look before copying curve arrays or constructing the grade cache key. It clears an earlier player's lookup when returning to neutral. Five 100,000-call samples after warm-up had a median of 159.44 ms on the initial candidate and 19.18 ms after correction. The parent measured 16.19 and 17.95 ms in those two comparisons. This isolates JavaScript lookup cost. It does not measure video decoding or prove the cause of the earlier wall-clock outlier.

The corrected installed workflow reproduced every saved/draft, Composited, frozen export, audio and source-integrity measurement above. Both builds used the same FFmpeg executable (SHA-256 `589e50b766d251afdf181dd664d40bd94407e200b019989fd7468c7d118a28d0`). The corrected build also reproduced the parent’s normalized commands, filter graphs and compiled cube bytes. A 100-iteration source check measured median validated neutral snapshot plus video/audio command construction at 1.352 ms for the parent and 1.464 ms for the corrected build.

| Startup | Build | Grade | Runs | Reference p50 | Reference p95 | Cold seek | UHD export | Peak private MiB |
|---|---|---|---:|---:|---:|---:|---:|---:|
| Immediate | Parent | Neutral | 2 | 0.489 | 0.683 | 0.781 | 1.111 | 2293 |
| Immediate | Corrected | Neutral | 2 | 0.399 | 0.575 | 0.787 | 1.112 | 2269 |
| Immediate | Parent | Legacy full | 2 | 0.531 | 0.686 | 1.608 | 9.894 | 2261 |
| Immediate | Corrected | Legacy full | 2 | 0.512 | 0.732 | 1.602 | 10.147 | 2236 |
| Settled | Parent | Neutral | 2 | 0.318 | 0.543 | 0.770 | 1.100 | 2249 |
| Settled | Corrected | Neutral | 2 | 0.441 | 0.589 | 0.780 | 1.216 | 2266 |
| Settled | Parent | Legacy full | 2 | 0.535 | 0.672 | 1.617 | 10.275 | 2205 |
| Settled | Corrected | Legacy full | 2 | 0.452 | 0.643 | 1.521 | 9.758 | 2311 |
| Immediate | Corrected | 50% | 2 | 0.487 | 0.686 | 1.555 | 10.694 | 2265 |

Final immediate-start neutral and full-grade export durations were within 0.1% and 2.6% of the matched parent. Settled full-grade export was 5.0% shorter. **The December 7 run opened the settled neutral export timing gate** at 1.216 versus 1.100 s (+10.5% wall time, about 9.5% lower throughput). The durable job receipts independently showed 1.181 versus 1.088 s (+8.6%). Settled neutral Reference p50 increased 38.5% and p95 increased 8.5%. The earlier settled cohort had favored the candidate on neutral export, and the final immediate-start trial showed no corresponding slowdown. The available measurements do not identify a causal change in the neutral encoder or establish performance parity. NTFS creation and last-write timestamps on the four final settled neutral deliveries place about 89 ms of the 93 ms median receipt difference before the final MP4 was created. Median file-write and last-write-to-receipt differences were each under 3 ms. This interval also includes receipt and scratch preparation, PCM rendering, segment muxing and part of the final mux. Those timestamps alone cannot locate a specific delay. The 50% results are two additional active-grade runs in separate editor sessions.

Across all 46 workload rows, decoded video was identical for each matched grade, delivered audio was identical across every grade and the input file hash stayed fixed. All 58 installed session receipts reported zero owned survivors. The isolated development product was removed after testing. Each lifecycle check verified the daily product registration, executable and two shortcut targets. Final daily MSI SHA-256 was `94e4410e642e59b351686fa9e190a4157bb64aeac49532a49827f60c1dcc185d`. [Every timing, resource sample peak, output hash and matched graph identity](benchmarks/grading-curves-workload.json).

## Settled neutral timing closeout, December 8

Six matched pairs on the ordinary installed packages met both predeclared upper bounds. The median client times were 1.158 s candidate and 1.159 s parent. The historical two-pair failure remains in the workload above. This closes the short control with the finding **no material regression demonstrated**. The production renderer and qualified MSI retain their original identities. [Stage measurements, variability, outliers and color handoff](GRADING_EXPORT_CLOSEOUT.md).

## Reproducing the checks

Use `tests/test_grade_draft.py`, `tests/test_grading.py` and `tests/grade_controls.test.js` for the controller, evaluator, route and request tests. The installed workflows take the isolated development executable and a fresh results directory. `tests/windows_grade_editor.py` generates two shots with persistent audio, a caption and a marker. `tests/windows_grade_workload.py` takes the executable, a shared generated fixture folder, a fresh results folder and the desired sequence of neutral, legacy and half-strength trials. Use the same generated source folder for each build and a fresh results folder for each pair. The initial and immediate-start repeat use the default settings. Add `--settled` for the startup-idle comparison. Run the existing `tests/windows_checkpoint_editor.py --audio-mastering --captions` fixture with creative grading inactive for the managed HDR10+ control.

The separate [managed luminance curve](MANAGED_CREATIVE_COLOR.md) defines a first display-linear creative operation with explicit reference luminance, processing order, highlight behavior and output limits. Legacy SDR curves, wheels and LUTs retain their original numerical meaning. Calibrated Log and HLG profiles require controlled camera sources and an appropriate physical HDR display. [Complete roadmap](../TODO.md)
