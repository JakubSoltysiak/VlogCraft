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

The first integrated MSI was built from `9c214c20ee25a6c648c8f78bae6947365985720f`, SHA-256 `81d97eb10abce0601557c442bdcd77cc0c148dd3d465732131a92bdcca40db1e`. Its first ordinary-installed AC pair gave 34.6324 s smooth and 38.1215 s steep. These exploratory observations remain separate from the final package comparison. [Its first CI run](https://github.com/JakubSoltysiak/VlogCraft/actions/runs/48395969698) exposed a missing track type in a compact checkpoint picture recipe. The audio-only edit invariance test now passes after retaining the recipe’s existing type-free schema. No checkpoint camera or grading route was opened.
