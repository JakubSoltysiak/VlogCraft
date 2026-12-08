# Managed luminance v1 qualification

## Installed comparisons

The ordinary parent is PR #31 application c9ec0a5, development MSI SHA-256 36302e09be143ad3274c8befa8ab17d02b624f06fd68056d38e8a94531ce9d21. Use the existing generated 48-picture UHD60 original and historical decoded picture/PCM hashes. Keep installed FFmpeg, storage class, AC, 25 ms completion polling, fresh sessions, four original-backed Reference requests, one cold Composited seek and 100 ms private-memory sampling matched. Device and OS caches are unmanaged. Each arm uses the ordinary package without a diagnostic overlay. First pair runs parent then candidate, immediate then settled within each build. Second pair runs candidate then parent, settled then immediate. Keep every attempt. Summarize startup, seek, receipt, client time and memory per observation. Treat repeated >5% throughput or >10% startup/seek degradation as an investigation trigger, allowing for run-to-run variation. Two pairs cannot estimate a population p95. Measure new managed work separately on the same candidate with neutral, active, active, neutral sessions.

## Picture and delivery gates

For the UHD60 synthetic source use varying neutral PQ patches, a neutral caption on frames 0–11 and an ungraded region. In static and authored 24-picture deliveries, require exact picture count and 60/1 timing, Main10 limited Rec.2020/PQ and 19,200 presented stereo samples per channel. Match all decoded pictures, video timestamps, AAC packets and presented PCM between the static and authored equivalents. Require no dynamic records in static deliveries and one independently parsed HDR10+ record per authored picture. Recompute the average, MaxSCL and percentile codes from decoded final pictures using the existing neutral-chroma oracle and its tolerance of two integer metadata units. Require graded picture/statistic changes and unchanged audio versus the neutral control.

Compare selected flat interiors in decoded HDR against independent ST 2084 decode → version 1 luminance mapping → ST 2084 encode in limited-range ten-bit Y codes. Allow ±4 codes for source quantization, dither and lossy encoding. Test every picture, report the maximum and mean absolute errors. Unaffected background and opaque caption interiors must agree with the neutral delivery to four codes. Compare an SDR BT.709 neutral ramp to independent FFmpeg Hable equations and display encoding in limited eight-bit codes, tolerance ±4 away from patch edges. Compare Composited vs the original-backed monitor transform with the existing preview compression allowance (mean absolute RGB error <7). For the fractional-rate control independently verify PTS and the rounded audio sample endpoint. Private camera excerpts remain local and have no independent calibrated colour reference. Retain all failed checks, identify fixture mistakes and distinguish numerical verification from display qualification.


## Installed neutral observations

The eight sessions ran on AC with Windows 11 build 26300, Ryzen AI 9 HX 370 and Radeon 890M driver 32.0.32029.2010. The installed executables shared FFmpeg 9.0.2 and the same original-backed generated control. Each encoded output contained all 48 expected pictures and 38,400 presented stereo samples per channel. All eight decoded-picture, AAC packet and presented PCM digests were identical. The peak sums sampled private commit across the host and its children every 100 ms. [Per-request Reference times, job identities, digests and raw measurements](managed-luminance-neutral.json).

| Session in execution order | Ready (s) | Cold seek (s) | Receipt (s) | Client (s) | Peak (MiB) |
| --- | ---: | ---: | ---: | ---: | ---: |
| p1-immediate | 4.151 | 0.957 | 1.173 | 1.203 | 2247.7 |
| p1-settled | 2.946 | 1.113 | 1.386 | 1.421 | 2322.2 |
| c1-immediate | 4.710 | 1.161 | 1.270 | 1.295 | 2279.0 |
| c1-settled | 3.053 | 1.112 | 1.254 | 1.290 | 2293.7 |
| c2-settled | 3.697 | 0.917 | 1.411 | 1.435 | 2292.9 |
| c2-immediate | 3.142 | 1.211 | 1.269 | 1.297 | 2259.2 |
| p2-settled | 6.103 | 1.026 | 1.353 | 1.385 | 2277.3 |
| p2-immediate | 3.351 | 1.188 | 1.309 | 1.347 | 2248.1 |

Immediate mean client time rose 1.7% and settled mean time fell 2.9%. Receipt means moved +2.3% and −2.7%. The first immediate cold seek took 21.4% longer on candidate and the second took 2.0% longer. Their mean rose 10.6%. Both settled seeks were faster on candidate. The first pair's immediate receipt took 8.3% longer and the second took 3.1% less time. These observations did not repeat either material threshold across both pairs. The 6.103 s parent project-ready observation and all other timings remain in the record. This short feature control leaves sustained throughput and the previously recorded parent qualification unchanged.
