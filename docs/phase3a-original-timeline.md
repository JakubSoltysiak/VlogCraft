# Original-timeline HDR10+ delivery qualification

The original saved edit has 78,427 pictures at UHD60 and 62,741,600 stereo PCM sample positions at 48 kHz. Its longest uninterrupted camera interval occupies `[7201, 37883)`. It uses a rotated SDR HEVC original with camera audio and variable presentation cadence. The existing measured 336-, 600-, 936- and 3,600-picture results cover other ranges or the start of this interval. [Prior mixed and camera qualifications](phase3a-mixed-project.md)

## Original audio and the two rejected excerpts

Both historical rebase attempts began inside 44.1 kHz WAV music. Originally the music is already playing when the authored scene starts at frame 6901 and seeks to 55 seconds of the source. At the rebased starts, the native 44.1 kHz PCM matched the exact corresponding original source samples. A separate comparison before mixing isolated the differences to the restarted 48 kHz resampler. The 59.8-second source start changed 14 sample positions within positions 1–15, with a maximum signed-PCM magnitude difference of 291 codes. The 59.6-second source start changed 11 sample positions within 1–11, with a maximum difference of 41 codes. The complete mixed PCM had the same differences in both cases. The previous rebased excerpts remain rejected.

The new audio path executes the original managed graph at each authored edit boundary and slices only after decoder, resampler, effects, gain, fades and mix. Video subdivisions never enter the audio plan. It writes one stereo PCM stream and encodes AAC once. A full audio-only run rendered all 30 authored intervals to exactly 62,741,600 samples per channel in 5.649 s. AAC encoding took 23.691 s. Full verification took 76.407 s including source hashes before and after, independent range rechecks, AAC packet clocks and independent decoding. The AAC edit list skipped exactly 1,024 encoder-priming samples, and decoded PCM reached sample 62,741,600. Fresh original-context renders of `[7189, 7501)` and `[7177, 7501)` matched their respective 249,600 and 259,200 sample positions per channel byte for byte against the full timeline. All 24 linked originals and the pinned project matched their initial hashes.

## Segment plan and first export

Segment boundaries are half-open absolute output-frame coordinates. Each authored picture interval anchors its own fixed subdivision grid. Changing the worker count or resuming the same plan leaves the frame and sample coordinates intact. A 600-picture plan for `[7201, 37883)` contains 51 full subdivisions and one 82-picture final subdivision. Smaller qualification windows may begin or end inside that grid.

An independent source decoder checks every indexed selection, retaining the source PTS, DTS, time base and orientation. A deep seek can advance directly when rounding the new seek to FFmpeg's input clock translates the original cadence by an integer number of source ticks. Other cases retain the original cadence and decode the prefix. A bounded stream compares the actual camera encoder raster hash against an independently generated managed Main10 input. It independently decodes all pictures and rejects any picture below 50 dB PSNR over the complete Y, U and V planes. The candidate must retain the HEVC profile, color, static HDR declarations, codec configuration, keyframe and packet clocks. Final metadata is authored on the joined decode and checked for conformance and picture association. The independently encoded original AAC stream and final delivery must match in packet timing, payload and decoded PCM.

The first real camera delivery used `[7201, 7249)` with three 16-picture spans and no pre-rendered master. All 48 source selections passed, including four repeated selections. The isolated segment decodes and assembled master matched exactly. The lowest decoded-to-canonical PSNR was 54.256 dB at frame 7216. The final output carried all 48 conforming HDR10+ records and exactly 38,400 PCM sample positions per channel. It published after 201.094 s, with 3.22 GiB sampled process-tree working set during the segment stage. This verifies compression quality against the raw input. Exact-master mode remains available where a matched master exists.

The next cold serial delivery used original frames `[22201, 22321)` in three 40-picture segments, beginning 250 seconds into the same source. All 120 indexed encoder inputs matched the independently rendered Main10 rasters. The lowest PSNR was 53.923 dB at absolute frame 22267. The final delivery retained all 120 isolated picture decodes and coded-picture positions and all 120 HDR10+ records. Its `[17760800, 17856800)` PCM range matched the corresponding full audio-only mix and independently checked AAC through all 96,000 samples per channel. Each source seek retained its original 1/90,000 clock. The indexed worker decoded 43, 83 and 63 source pictures for the 40-picture segments. It spent 0.045 s seeking and 0.172 s decoding. The serial segment stage took 300.386 s, including indexed clock checks, concurrent raster and encoder execution, and 157.457 s of independent segment verification. Complete qualification took 352.396 s observed externally on AC, with 3.40 GiB peak working set, 120.70 MiB sampled shared GPU memory and 66.76 MiB sampled scratch. [Deep-camera serial receipt](benchmarks/studio-3.6.0-long-camera-serial.json)

All three layouts qualified the same middle window on AC with the same source, Main10 input, mastering and x265 Slow CRF 20 settings. Summed process-tree working set and Windows shared GPU memory were sampled separately.

| Middle layout | Observed wall through publication | Peak working set | Peak shared GPU | Lowest raw-input PSNR |
|---|---:|---:|---:|---:|
| One uninterrupted x265 context | 275.710 s | 3.49 GiB | 99.95 MiB | 53.864 dB |
| Serial 40-picture segments | 352.396 s | 3.40 GiB | 120.70 MiB | 53.923 dB |
| Two workers, same 40-picture segments | 244.482 s | 6.71 GiB | 222.15 MiB | 53.923 dB |

Two workers reduced observed wall time by 30.6% versus serial and 11.3% versus the uninterrupted control. The two segment executions published the same bytes. The uninterrupted encoder passed its own raw-input check and retained the same PCM, presentation clock and static HDR. It reconstructed 19 pictures identically to the segmented encode. Nineteen HDR10+ blocks matched, and every delivered block passed its own picture association check. The lowest relative PSNR between the two encoded layouts was 55.69 dB. Each layout has one workstation observation. The raw input and decoder checks take longer than seeking and source decode in this window.

An isolated control reproduced all 40 encoder-input picture hashes for `[22201, 22241)`. Indexed source capture took 0.984 s. The original and prepared Main10 rasters took 27.046 s and 20.213 s and yielded identical bytes. Slow CRF 20 with the same two x265 pool workers took 21.016 s from that prepared file. The delivery route overlaps raster and x265 execution and measures their combined feed and wait directly. The resident worker's median pipe-write time was 501–573 ms per picture for the serial segments and 474 ms for the continuous encode. Median readback ranged from 12.6 to 15.6 ms. In the two-worker run the per-segment pipe-write medians ranged from 445 to 535 ms. [Matched layouts, stage controls and recovery measurements](benchmarks/studio-3.6.0-long-camera-layouts.json)

In an experimental Windows editor with the optional native export runtime, choose **Edited HDR10+ Master**, enable **Experimental GPU project export**, then choose **Mixed cameras and stills · verify first export**. The policy applies the full-picture gate to eligible UHD60 Slow CRF 20 material. Other output settings, unsupported effects and failed native verification use the established managed export with the admission reason in the job receipt. The first-export editor route uses original edit boundaries. The restartable subdivision routes use the local qualification command below.

## Reproduce with a pinned v4 copy

The editor rejects publication if an original or the comparison master changes during candidate verification. A stable unsupported configuration can use the managed renderer. Its receipt identifies the actual managed verification policy, the requested policy and the reason the GPU candidate was rejected. The first-export publication check also requires the exact number of HDR10+ picture associations, the original audio endpoint and the 50 dB picture floor. Targeted regressions cover a changed original, a changed comparison master and incomplete frame or sample associations.

```powershell
python benchmarks/phase3a_original_audio.py $originalManagedV4 $audioTrial --check 7189 7501 --check 7177 7501
python benchmarks/phase3a_segment_resume.py $originalManagedV4 --frames 7201 37883 --segment-frames 600 --plan-only
$trialArgs = @($originalManagedV4, $newTrial, '--frames', 22201, 22321, '--segment-frames', 40, '--mixed-worker', $worker, '--runtime', $runtime, '--author-dll', $author)
python benchmarks/phase3a_segment_resume.py @trialArgs --continuous-control
python benchmarks/phase3a_segment_resume.py @trialArgs
python benchmarks/phase3a_segment_resume.py @trialArgs --workers 2
python benchmarks/phase3a_segment_resume.py @trialArgs --recovery --interrupt-before-receipt 3
python benchmarks/phase3a_segment_resume.py @trialArgs --recovery
```

The local qualification requires sequential trial execution on AC. The continuous control uses one encoder context for the same original camera window. The two-worker run requires passed serial and continuous controls and admits workers against measured memory availability. Preflight accounts for scratch and a separate final authoring check uses actual file size. The abrupt-exit test leaves a private artifact without a receipt. A fresh process validates the session and verified artifact hashes, reuses only passed checkpoints and rebuilds the unreceipted section. A clean serial master provides the publication SHA-256 for recovery and parallel trials. Previous receipts and interrupted directories are retained.

The separate recovery owner exited with code 47 after writing two validated 40-picture receipts and renaming the third artifact, before its receipt. There was no published master. The unreceipted artifact was archived, and its trial copy was truncated to 4,096 bytes. A fresh process used the first two accepted checkpoints and rebuilt the third. It published the exact cold serial MP4 in 165.661 s, 186.734 s below the cold serial run. The reused sections' prior encode and verification work totaled 195.148 s. The interrupted owner had already run for 312.750 s before the injected exit. [Matched layouts and recovery measurements](benchmarks/studio-3.6.0-long-camera-layouts.json)

For incremental camera-only qualification, use one new checkpoint directory for all aligned windows of that authored scene. Checkpoint-only mode pins the entire plan once and admits new segments according to free RAM and scratch. The window may expand in either direction. Earlier verified grid slots retain their absolute identity and are reused by hash. `--publish-window` assembles a bounded window entirely from its verified checkpoints. Each requested absolute delivery interval has its own output directory. Assembly of the complete original interval requires all of its checkpoints to have passed in the same cohort.

```powershell
$cameraArgs = @($originalManagedV4, $newCheckpointFolder, '--segment-frames', 600, '--mixed-worker', $worker, '--runtime', $runtime, '--author-dll', $author, '--accumulate-camera')
python benchmarks/phase3a_segment_resume.py @cameraArgs --frames 22201 22801 --checkpoints-only
python benchmarks/phase3a_segment_resume.py @cameraArgs --frames 22201 24001 --checkpoints-only
python benchmarks/phase3a_segment_resume.py @cameraArgs --frames 22201 24001 --publish-window
```

The full master remains pending. Comparison deliveries and the editor have bounded admission. The local incremental camera cohort can qualify the full authored shot without a picture limit on the overall plan. Further gates cover camera-dominant throughput, all remaining edit ranges, resource headroom and full-range restart before any new full master launch. The historical interrupted job stays untouched. [Sanitized measurements](benchmarks/studio-3.6.0-original-timeline.json)

An immutable-edit preflight assigned all 30 authored intervals to a supported route by input metadata. The 10 camera intervals cover 72,427 pictures. Twenty static intervals cover 6,000 pictures across the saved photographs. The latest complete content hashes match the 24 original linked assets and the archived managed project copy. The local volume had 142.45 GB free against a conservative nominal 60.90 GB scratch allowance. The allowance includes multiple transient encoded copies, PCM and a fixed reserve. Each authored interval still needs independent picture qualification and the complete restart and resource gates before a new full delivery.

## Whole-project offline qualification

The whole-project coordinator pins the saved v4 edit, original media and runtime. It qualifies an explicitly selected authored scene with the existing camera or static-still route. Its readiness check covers absolute frame and audio tiling, exact original interval receipts, artifact hashes, software and input identities, cross-scene codec compatibility and scratch budget. A missing, stale, active, corrupt or incompatible scene prevents readiness. The coordinator reports readiness for a separate assembly qualification step.

The full edit plans 147 independent segments with 600-picture camera subdivisions. The retained late camera cohort uses a 120-picture subdivision grid. Matching that grid plans 629 independent segments across the full project, including 256 in scene 13. Map the existing cohort in place. Its explicit scene mapping is read-only and the coordinator checks its original lease and pinned configuration before accepting any receipt. [Whole-project planning evidence](benchmarks/studio-3.6.0-original-project-plan.json)

```powershell
python benchmarks/phase3a_original_project.py $originalManagedV4 --segment-frames 600 --pinned-session "$verifiedTrial/session.json"
$projectArgs = @($originalManagedV4, $newProjectQualification, '--segment-frames', 120, '--worker', $worker, '--runtime', $runtime, '--author-dll', $author, '--scene-store', 13, $retainedLateCohort)
python benchmarks/phase3a_original_project.py @projectArgs
```

The first command checks the original metadata and current file identities against an earlier content pin. The second rehashes project, media and tooling, initializes the project plan in a fresh folder, and scans current receipts. Scenes outside the mapped cohort can be qualified explicitly with `--scene`. A camera scene also accepts an aligned `--frames` window. A static scene uses its complete original interval. Use a scene store's own qualification command to extend a mapped camera cohort.
