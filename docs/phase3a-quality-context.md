# Phase 3A matched camera encoding

The original camera checkpoints at `[57694, 57814)` and `[57814, 57821)` both fail the existing 50 dB per-picture floor with x265 Slow CRF 20. The matched managed control independently decoded the original camera at the retained seek and cadence, reconstructed the planar Main10 raster, and matched every attested indexed encoder-input SHA-256. It encoded that raster with the saved settings and the same closed context as each rejected checkpoint. Each re-encode matched every coded packet, decoded picture, and integer Y/U/V squared error, along with the complete HEVC codec configuration.

| Original pictures | Rejected at 50 dB | Minimum PSNR | Overall PSNR | Matched output bytes |
|---|---:|---:|---:|---:|
| `[57694, 57814)` | 65 / 120 | 48.545729 dB | 49.889912 dB | 4,063,909 |
| `[57814, 57821)` | 6 / 7 | 49.096910 dB | 49.640795 dB | 229,886 |

This comparison measures loss between the exact post-conversion Main10 encoder input and the decoded HEVC reconstruction. It establishes a compression-quality conflict for both saved encoder contexts. Original packet timing and source selections are compatible with the exact matched raster. The results describe these closed contexts within the scene.

The 120-picture baseline used one I, 31 P and 88 B pictures. Its below-floor set contains 17 P and 48 B pictures, including 33 repeated source selections. Sampled local luma gradients had medians of 2.691 Main10 codes below the floor and 2.323 at or above the floor. Median slice-header QP was 30 and 31, respectively. That comparison measures local texture association. The slice-header QP represents the slice baseline before block-level offsets. At every picture in both trials, the repair preserved slice type, packet decode timestamp, and slice-header QP. Changing the block-level quantization input resolved the failures within the measured GOP structures.

The 120-picture control took 115.179 s to capture and attest the managed raster, 158.254 s to encode, and 10.712 s for the independent raw decode audit. The serial observer recorded 306.015 s elapsed, 3.224 GB peak sampled process-tree memory, and 2.990 GB peak sampled scratch. The seven-picture encoder took 7.660 s from the authenticated raster and the audit took 1.133 s. The observed retry took 18.102 s. Both observations ran on AC and ended with zero owned survivors.

A separate seven-picture run sent the full managed composition directly to x265 at the retained source seek and closed context. It reproduced the retained file SHA-256, full codec configuration, and all seven packet hashes, decoded hashes, and squared errors. The direct encode took 22.825 s, plus 1.123 s for independent picture verification.

[Sanitized measurements, hashes and source-clock evidence](benchmarks/convergence/quality-context.json).

## Bounded quality adjustment

The `roi-10` study attaches one full-picture quantization offset of `-1/10` to each picture in the rejected slot. FFmpeg passes the unchanged picture data through `addroi` and supplies the quantization offsets to x265. The saved Slow preset, CRF 20, and encoder parameters stay in force. [FFmpeg addroi](https://ffmpeg.org/ffmpeg-filters.html#addroi) · [FFmpeg libx265 wrapper](https://github.com/FFmpeg/FFmpeg/blob/master/libavcodec/libx265.c).

On the seven-picture test, the scoped adjustment raised the minimum to 52.167393 dB and overall score to 52.656754 dB. All seven passed. The entire HEVC decoder configuration matched the baseline byte-for-byte. The video-only candidate grew from 229,886 to 715,973 bytes. The repair took 9.665 s to encode and 20.669 s in the serial observer, with zero owned survivors.

On the 120-picture test, the same adjustment raised the minimum to 51.287842 dB and overall score to 53.015526 dB. All 120 passed and the entire HEVC decoder configuration again matched. The video-only candidate grew from 4,063,909 to 10,914,244 bytes. The already-authenticated raw raster took 214.843 s to encode and 11.943 s to audit. The serial observer recorded 249.437 s on AC with zero owned survivors.

A separate seven-picture `qpmax=24` probe raised the minimum to 51.194956 dB and overall score to 51.879227 dB at 553,532 bytes. The full configuration differs solely in x265’s unregistered encoder-information SEI. The configuration header, VPS, SPS, PPS, and static HDR SEI bytes matched the baseline. The existing complete-configuration join guard rejects that pairing. The cap run took 8.762 s to encode and 20.687 s in the serial observer, with zero owned survivors.

## Bounded repaired delivery

The two ROI encodes passed a fresh join of the original `[57694, 57821)` interval with an exact full HEVC configuration match. All 127 Main10 pictures matched their corrected isolated decodes and integer squared errors after authoring. The final minimum was 51.287842 dB. The join preserved 127 exact carried packets and delivered 127 verified HDR10+ records. The boundary at picture 57814 advanced from PTS 238000 to 240000 in the 1/120000 time base. All 127 original input selections were accounted for, with 64 distinct PTS/DTS pairs independently matched against the source camera.

The assembled range matched 101,600 original stereo PCM sample positions per channel from `[46155200, 46256800)` against the independently archived full original timeline. AAC had 1024 priming samples and an exact 101,600-sample decoded endpoint. The AAC packets and decoded samples matched their independently encoded original-PCM reference through mux and HDR authoring. The separately verified output was 11,687,833 bytes, with SHA-256 `94d7dad91e2381f96f07887c9e101213c42f3730ad7c1e658ea4fafecc25aec3`. The joint verification ran in 69.585 s on AC with zero owned survivors. The repaired delivery remains in the standalone study.

The checked-in benchmark also produced a standalone `[57814, 57821)` delivery. It independently replayed all seven source selections, including three repetitions, and verified seven final HDR10+ records and 5,600 original PCM sample positions per channel. Final authoring preserved the complete repaired HEVC configuration. The AAC edit list retained 1024 priming samples and the exact 5,600-sample decoded endpoint. The full comparison and verification ran in 99.182 s on AC with zero owned survivors.

## Original mixed-boundary extension

The original still-to-camera delivery advanced from `[6901, 7217)` to `[6901, 7233)`. The preserved `[6901, 7217)` delivery and all three existing checkpoint identities remained intact. The original qualification runtime encoded only `[7217, 7233)` under media and tool pins from the existing store, using the same closed context grid and saved quality settings. That slot verified all 16 source positions and scored a minimum of 54.916186 dB.

The extended delivery preserved all first 316 decoded hashes. It verified 332 Main10 pictures, 332 HDR10+ records, a 52.457171 dB minimum, and 265,600 original PCM positions per channel against the archived timeline. The AAC priming and endpoint were 1024 and 265,600 samples. The original picture and audio boundary at frame 7201 advanced from PTS 598000 to 600000. The new checkpoint seam advanced from PTS 630000 to 632000, both on the same 1/120000 clock. The final SHA-256 was `7a7b0b8b2eae8c20bc76ced916581fc8972149eec5c49b97fabd556bbbe08a8a`.

The new slot took 58.719 s with the exact archived `63340d3` preparation and Python 3.11.9, with original store contents copied into fresh local scratch. The fresh `1f70613` coordinator joined in 63.920 s. The current checkout coordinator, with matching join implementation bytes, reopened the existing output and receipt in 16.961 s. Independent final checks took 32.416 s. All four observations ran on AC with zero owned survivors.

## Reproduce the comparison

Use the retained original v4 project, the original checkpoint store session, the rejection receipt, and the retained accelerated candidate from that session. The candidate’s sibling `raster-0.sha256` is required. Use the same Python environment that created the session. On this Windows host, the store was created under Python 3.11.9, and Python Store 3.13.14 reported a different volume ID for the same files. The trial stopped at the identity check before rendering. The output folder must be a new local directory. Add `--compare-direct` to independently compare a full managed graph and x265 invocation at the same original seek and closed context.

```powershell
python benchmarks/phase3a_quality_context.py $project $session $rejection $retained $out --compare-direct
```

Add `--repair roi-10` for the scoped repair. Supply the pinned HDR10+ author DLL and the full independently qualified original PCM wave with the PCM SHA-256 from its audio receipt. A repair creates `standalone-verified.mp4` after exact original picture selection, full Main10 picture checks, unchanged per-picture floor, static HDR, per-picture HDR10+, exact presentation clock, and original PCM/AAC checks. The receipt records the explicit quality input. The output and receipt belong to the standalone study. Ordinary original-grid checkpoint authoring and admission keep their saved encoder parameters and complete verification requirements.

```powershell
python benchmarks/phase3a_quality_context.py $project $session $rejection $retained $outRepair --compare-direct --repair roi-10 --author-dll $author --original-pcm $originalWave --original-pcm-sha256 $originalPcmSha
```

Add `--retain-repair-inputs` during repair preparation to preserve the checked full-size Main10 raster and pre-author video in the trial's `re-audit-inputs` directory. A 120-picture UHD Main10 raster uses 2,985,984,000 bytes. Keep the two retained baseline candidates and their sibling `raster-0.sha256` files.

The join audit accepts the existing prepared rasters and repaired videos. It verifies both original stores, rechecks every raw picture's encoder-input hash and every repaired picture's squared error, checks the complete codec configurations, replays source timing, and independently verifies the joined delivery and archived original PCM. It uses video stream copy with independent HDR10+ authoring. Supply the two slots in original presentation order and a new output directory.

```powershell
python benchmarks/phase3a_quality_join.py $project $joinedOut --frames 57694 57821 `
    --slot $session120 $rejection120 $retained120 $managedOracle120 $repairedVideo120 `
    --slot $session7 $rejection7 $retained7 $managedOracle7 $repairedVideo7 `
    --author-dll $author --original-pcm $originalWave --original-pcm-sha256 $originalPcmSha
```

The join produces a separate `standalone-verified.mp4` and `quality-join.json` receipt after the final audit.

The current checkout ran the join against the two retained repaired videos and full-size raw rasters with zero x265 encoder invocations. It independently replayed all 127 original selections, checked every input picture hash and final decoded picture, and reproduced the earlier delivery bytes, complete HEVC configuration, original PCM and AAC receipt. It took 94.254 s on AC, with 1.282 GB sampled process-tree memory, 47.924 MB sampled scratch and zero owned survivors.
