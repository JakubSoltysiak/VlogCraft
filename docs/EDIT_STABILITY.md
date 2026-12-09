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
