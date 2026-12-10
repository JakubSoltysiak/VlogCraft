# VC-AUD-011 audio mastering

## Authoring

Open the **Audio** workspace. Choose a clip and open **Audio mix** in its Clip Inspector. The Project Inspector contains the track selector and final programme controls.

| Control | Scope and operation |
| --- | --- |
| Loudness normalization | Select a clip or a track. Set a target, maximum boost and scope peak limit. Choose **Analyze**, inspect the measured and projected LUFS/dBTP, then **Apply**. The default dialogue target is −18 LUFS. A measured static gain is stored separately from manual volume. A target limited by the allowed boost, peak limit or gate has a constraint message. |
| Gentle compression | Select a clip and set threshold, ratio, attack, release, knee and optional manual makeup. Enable the process. Bypass returns to the saved legacy compressor. |
| Music ducking | In the Project Inspector select the music track and an explicit foreground track. Set depth, RMS activity threshold, attack, hold and release. Analyze, review the result and apply. The frozen envelope uses sequence sample positions. Review its points or remove it in the Inspector. Muting the foreground afterward lets the editor audition the music alone. |
| Final true-peak protection | Enable protection on the master and choose the ceiling. **Measure final mix** measures the canonical programme. The completed export reports an independent reading of decoded AAC. |

A track with active track normalization must bypass that stage before a clip on it can also be normalized. This prevents accidental double normalization.

New projects start with all four processes off. Bypass retains settings. Remove discards only the selected process. Manual keys, fades and clip gain remain editable. Analysis never applies a change by itself. Each accepted change enters project history.

## Signal and time

The compiler uses the original primary audio stream and the sequence's rational frame rate. Mono sources use equal-power stereo placement. Supported stereo sources retain their channel order. The mastered path mixes in floating point. The clip path performs source conversion, trim and speed, static normalization gain, clip effects, then manual gain, fades and transition curves. The track stage sums clips, applies track gain, normalization and frozen ducking. Final summation precedes the oversampled stereo-linked limiter. Quantization to stereo 48 kHz signed 16-bit PCM occurs afterward.

Clip normalization measures the edited source before clip effects and manual gain. Track normalization measures the selected track's edited clip mix over its occupied interval, including gaps and overlaps. The foreground detector measures 20 ms RMS blocks of the edited foreground mix. Monitoring mute/solo does not regenerate the envelope. Stale source or edit provenance is visible in the Inspector. Normalization uses static gain followed by a second measurement. No adaptive loudness-mode fallback is involved.

The limiter reserves 1.5 dB below the requested ceiling for AAC overshoot. Its five-millisecond lookahead is latency compensated. An independent FFmpeg EBU R128 meter checks canonical PCM and decoded delivery before publication. Its displayed readings have 0.1 dB resolution, with a 0.05 dB rounding tolerance. The separate loudness acceptance tolerance is 0.5 LU for feasible targets. Cross-window canonical PCM must match byte for byte.

## Integration

| Area | Implementation |
| --- | --- |
| Project recipes, validation and analysis | `mastering_settings.py`, `mastering_analysis.py` and the local server validate scopes, original input identity, analysis ownership and receipts. `web/audio.js` authors changes through the project save and history path. |
| Continuous processing | `mastering_dsp.py` uses FFmpeg's resampler, `acompressor`, double-precision mixing, an authored gain envelope and oversampled `alimiter`. Larger mixes use bounded sample intervals. Each contributing clip starts at its original source trim, the track envelope uses absolute programme samples, and the final limiter sees one continuous prefix. A seek with that limiter active still needs the preceding audio. |
| Programme monitoring | Mastered Live layers uses the Composited monitor for SDR. With HDR footage the user chooses the monitoring route. Composited picture can use an eligible proxy. The original programme PCM is retained alongside each preview movie, which still embeds lossless FLAC. The viewer schedules the next PCM window on the current audio clock. Native playback's generation-scoped PCM stream calls the same compiler. |
| Export | The managed renderer produces independent picture spans and a continuous original-timeline audio programme for the final mux. Checkpoint exports retain their picture proofs and bind the mastered audio receipt to the authored recipe and original inputs. Active mastering requires the sequence's frame rate and an edited HDR10+ route. |
| Scope | Flat mono/stereo timelines with up to 64 simultaneously audible clips. Sequential clips can exceed that count. The compiler validates the ordinary RIFF workspace limit and available temporary space for larger mixes. Analysis is bounded to 45 minutes per request. Source files keep their normal import/drag-and-drop size support. Speech classification, restoration and multichannel mastering remain open. |

The implementation uses the distributed FFmpeg runtime. VlogCraft performs loudness analysis and applies an explicit fixed gain. Activity-based ducking stores a reviewable envelope to support music-only audition and reproducible seeks. Metering and limiter latency behavior were checked against the packaged version and the published references. [FFmpeg audio filters](https://ffmpeg.org/ffmpeg-filters.html) · [FFmpeg 9.0.2 limiter source](https://github.com/FFmpeg/FFmpeg/blob/n9.0.2/libavfilter/af_alimiter.c) · [FFmpeg 9.0.2 EBU meter source](https://github.com/FFmpeg/FFmpeg/blob/n9.0.2/libavfilter/f_ebur128.c) · [libebur128 reference](https://github.com/jiixyj/libebur128) · [EBU Tech 3341](https://tech.ebu.ch/publications/tech3341).

## Windows and numerical qualification

The first complete installed workflow used `a294cf1`. The final application was built from `acd87ad3fd37f2f770f1322094cc5f41cd27458d` on draft #29. The workstation ran Windows 11 Pro build 26300, Ryzen AI 9 HX 370, FFmpeg 9.0.2 and physical display scaling of 175%. WASAPI reported a stereo 48 kHz Realtek speaker endpoint with a 32-bit mix format. The installed WebView AudioContext ran at 48 kHz with a reported output latency of 40 ms. Automated observations sampled the editor output bus. They establish playback and routing; subjective listening quality and analog speaker output remain unqualified.

| Generated fixture | Before | After | Acceptance |
| --- | --- | --- | --- |
| 44.1 kHz mono clip, −20 LUFS target | −29.0 LUFS, −29.0 dBTP | −20.0 LUFS, −20.0 dBTP | Static +9 dB, independently remeasured at the clip tap. |
| Installed foreground track, −18 LUFS target | −25.5 LUFS, −23.0 dBTP | −18.0 LUFS, −15.5 dBTP | Static +7.5 dB. Bypass retained the recipe. |
| Installed music clip, −18 LUFS target | −15.7 LUFS, −11.2 dBTP | −18.0 LUFS, −13.5 dBTP | Static −2.3 dB. The clip's manual gain, fades and keys survived authoring and reopen. |
| Intersample overload, −1 dBTP ceiling | Float sum +4.6 dBFS sample peak, +8.2 dBTP | Canonical −2.5 dBTP, decoded 256 kb/s AAC −2.2 dBTP; both −1.9 LUFS | 96,096 samples per channel, stereo linking and last-sample impulse verified. |
| Installed SDR and UHD60 HDR10+ exports, −1 dBTP ceiling | Identical authored mix | Canonical −4.4 LUFS, −2.5 dBTP. Both decoded AAC tracks −4.4 LUFS, −2.7 dBTP | Identical presented decoded PCM. All 24 Main10 PQ pictures and HDR10+ records verified independently. Minimum raw picture PSNR was 65.44 dB. The AAC edit list accounted for 1,024 priming samples. |

An additional 10.68-second offline synthesized narration in mono at 22.05 kHz measured −21.0 LUFS and −5.5 dBTP. Applying +3.0 dB achieved −18.0 LUFS. The protected programme measured −18.0 LUFS and −2.5 dBTP. No private dialogue or listening assessment was used.

A stereo level step measured compressor behavior with a −18 dB threshold, 2:1 ratio, 30 ms attack, 240 ms release and 0 dB makeup. Output gain was 0.00 dB before the step, −2.29 dB during the first 3 ms, −7.52 dB after settling, −7.34 dB in the first 10 ms after the level fell, and 0.00 dB after release. The left-to-right amplitude ratio remained exactly 4:1.

A +6 dB boost limit constrained the quiet fixture below target. A transient-limited clip required attenuation to respect the scope peak limit. Silence and short intervals produced explicit limitations. The activity test reached −9 dB at sample 22,080, held through sample 37,440 and returned to unity at sample 47,040. A stereo test verified the frozen gain multiplied existing automation and left the unselected track intact.

The 29.97 fps delivery fixture had 261 pictures and 418,018 stereo sample positions. Native PCM and decoded Composited FLAC matched the continuous PCM bytes across the 384,384-sample window boundary and after a seek inside processing. Separate float and 16-bit tests covered a 1.25× retime, equal-power transition, 44.1 and 48 kHz inputs, nonzero trims and the final tail. The native installed transport crossed its eight-second window. The Composited monitor crossed its programme-cache boundary with original and proxy pictures. All three routing checks measured nonzero bus output and zero active Live-layer players.

| Bounded measurement | Cold first window | Mid-sequence seek | Whole mix |
| --- | ---: | ---: | ---: |
| PCM samples per channel | 384,384 | 230,631 | 418,018 |
| Prepare command, ms | 73.0 | 2.0 | 1.4 |
| Total render, ms | 226.9 | 143.2 | 153.4 |
| Times realtime | 35.29 | 33.55 | 56.77 |
| FFmpeg peak working set sampled every 5 ms, MiB | 26.38 | 26.05 | 26.35 |

Final installed paused-seek readiness was 375.1 ms in Composited with originals, 479.7 ms in Native, and 1,456.6 ms in Composited with an eligible proxy. These single observations include preparation and UI scheduling. Cache misses and media-element switches can introduce wall-clock pauses. The byte comparisons validate the authored samples at joins; a device-loopback gap measurement remains open.

Against frozen PR #28 at `b0925c64`, the candidate with bypassed mastering produced identical canonical PCM over 429,229 samples per channel, including legacy ratio-only compression, EQ, pan and manual automation. Both SHA-256 digests were `f03bc9e6ff4b80249b49f1e6f2bdf5d341ba209167efbcdb9a94a20a3e9f695f`. The installed replay test exercised end-to-start replay, pause/resume and a backward seek to frame four with both Composited and Native playback. There is no dedicated A/B loop-range control in this scope.

The installed editing study exercised the four controls, recorded a 16-point duck envelope, reopened legacy and processed projects, copied a processed linked pair with a fresh link identity, moved both clips by 30 frames, restored them with Undo, split the pair, flagged the stale measurement after the split, and verified Undo and Redo. Marker tick 100,100 and the Shift+M binding survived to disk. A numeric field retained local Copy behavior. On reopening a project with no saved Inspector selection, selecting a track or clip reveals the contextual controls. The test preserved all three original fixture files.

Cancellation at the second picture slot preserved one accepted checkpoint. A fresh editor resumed the frozen job while the saved limiter had changed to −10 dBTP and a different project was opened. The completed delivery retained the frozen −1 dBTP ceiling. The 24-picture SDR and HDR10+ deliveries each had exactly 19,200 presented samples per channel. Canonical PCM SHA-256 was `7842df15d513ac0935b1138ca5eed20f545876cbbf5cc7c3b15d2f6ede832643`. Presented decoded PCM SHA-256 for both AAC deliveries was `0386acb3c208f2d8e52a6254b1716b9eaf129d8cccf6eb316dd9f0abeeebc39e`. Original source hashes matched. The export sessions left zero owned survivors.

### Corrections retained in the record

- The first source-build workflow attempted to choose a proxy while Native monitoring had disabled that control. The corrected test selects Composited before choosing the proxy.
- The first installed clipboard exercise looked for Split in the Timeline menu. Rerunning with the actual Edit menu passed.
- The initial cancellation harness returned before a verified slot existed. Its 77 ms admission-to-cancel interval explains the zero-reuse result. Explicit polling of the real second-slot status produced the accepted reuse result above.
- The first hosted cross-phase test exposed equal Windows wall-clock timestamps during job admission. The editor now uses a monotonic counter to order ties. A test fixes wall time at one instant and checks that restart selects the newer interrupted job.
- The additional linked-move qualification initially attempted Split immediately after Undo had cleared the selection. Selecting the restored audio clip through the installed timeline enabled Split and the full edit sequence passed. An earlier invocation supplied the installation directory as the executable and exited before a window opened.
- A same-size in-place audio rewrite with restored mtime reproduced stale analysis on Windows. The final build reads the real NTFS change time from the open original. Providers without a change time fall back to a content digest. The test retains the original timestamps and requires the old receipt to report stale.
- During that regression a legal periodic PCM WAV was misdetected as MPEG transport stream by FFmpeg. Import, analysis and rendering now identify the RIFF/WAVE header before selecting the demuxer. The original waveform remains in the test.

### Reproduce

Run the offline Python and JavaScript suites from the repository root. The following Windows checks use disposable output directories. Each editor process owns its project copy and preferences.

```powershell
$exe = Join-Path $env:LOCALAPPDATA "Programs/VlogCraft Studio Development/VlogCraftStudio.exe"
python -m unittest discover -s tests -p "test_*.py" -v
node --test "tests/*.test.js"
python tests/measure_mastering_windows.py build/window-resources.json
python tests/windows_audio_mastering.py "$exe" build/audio-workspace-study
python tests/windows_audio_mastering.py "$exe" build/audio-replay-study --replay-study "build/audio-workspace-study/Audio study.vlogcraft"
python tests/windows_checkpoint_editor.py "$exe" build/audio-delivery-study --audio-mastering
```

The installed application source passed all 433 offline Python tests in 146.889 seconds. With the new stereo level-step regression the final test tree passed all 434 in 146.397 seconds, including WARP coverage. All 60 JavaScript tests passed. All 68 installed bundle checks passed. Isolated installation and uninstall passed, including identity checks on the daily editor and its shortcut targets. The development MSI uses the separate development product and shortcut identities. Its SHA-256 is `8d0de6c92a7a92ab449f458c0c89ea926eb7780f00e9fd8ed7b11783dfd10677` (286,574,747 bytes, product `{A53BF016-210A-48DE-A02A-A5881BCB8DBC}`). The protected daily MSI retained SHA-256 `94e4410e642e59b351686fa9e190a4157bb64aeac49532a49827f60c1dcc185d`. The complete product roadmap, including the deferred Phase 3 gates, remains in [TODO.md](../TODO.md).

## Practical follow-up on a two-minute edit

The control was PR #29 at `862258dfc65e20c2758ce0c3e663a670d0a7dd71` and its previously qualified `acd87ad` development MSI. The stress edit lasts 124.124 seconds at 30000/1001 fps. It contains 62 sequential foreground edits, a continuous music clip and a continuous ambience clip. The video contributes no audio. The music has manual keys, fades, +0.3 dB of measured normalization, and 489 frozen gain points from 140 foreground activity regions. The foreground has clip compression. The master ceiling is −1 dBTP. Both test mixes include authored silence. The Composited version has an equal-power crossfade at frame 3,360. Native picture admission requires a hard cut there, so Native has its own continuous reference.

| Edit | Audible clip inputs | Peak overlap | Result |
| --- | ---: | ---: | --- |
| Composited edit with crossfade | 64 | 4 | Admitted |
| Native-compatible hard cuts | 64 | 3 | Admitted |
| One additional split in the last clip | 65 | 4 | Editable and saveable. Full mastered delivery and the affected late range are refused. Earlier ranges within the limit remain available. |

The Inspector retains authored settings. The viewer and export dialog explain the count and how to reduce it by muting tracks or removing clips. Bypassing all mastering effects is an explicit alternative. The Native monitor retains its selection on a mastering refusal. The graph still opens an input for each contributing clip through its requested range and limiter context. Combining nonoverlapping clips in the filter graph reduces silence processing but does not expand the input limit. Windows command-line length and workspace limits also continue to apply.

Read-only inspection of four saved revisions of the 21m47s project found 14 audible contributors and peak overlap of one in each. The 3m21s project copy had five and peak overlap of one. Some saved media links were unavailable, so these checks establish counts only. The generated, fully linked qualification edit exercised the limit.

### Preparation and sample accuracy

Windows measurements below use the same frozen media and the same half-open sample ranges. Cold means a new FFmpeg process and a cleared source-layout cache. The adjacent range uses already-probed layouts and a new process. Preparation includes validation and command assembly. First PCM measures process launch through the first complete stereo sample. Total includes preparation and draining the eight-second range. Working set and handles refer to the FFmpeg worker. The sampler requested a 5 ms interval. Each trial used one render worker with zero observed descendants. Scratch shows the filter script size for streamed PCM.

| Start frame | Prepare ms, control → candidate | First PCM ms | Total ms | Peak MiB | Handles | Scratch bytes |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 207.2 → 215.9 | 150.1 → 143.8 | 641.5 → 578.5 | 33.65 → 33.35 | 273 → 274 | 6,300 → 7,796 |
| 1,800 | 223.9 → 249.1 | 4,003.5 → 1,743.7 | 4,545.5 → 2,211.6 | 77.44 → 64.68 | 564 → 560 | 34,980 → 45,081 |
| 3,240 | 224.0 → 218.8 | 9,240.7 → 3,202.1 | 9,964.2 → 3,686.0 | 111.93 → 90.64 | 792 → 793 | 57,968 → 74,854 |
| 3,480, adjacent | 40.6 → 14.4 | 13,180.3 → 3,570.7 | 13,712.3 → 3,835.7 | 116.13 → 93.80 | 823 → 819 | 61,019 → 79,095 |

The intermediate change that concatenated successive clips reduced late first PCM to 4,463.2 ms and adjacent first PCM to 7,033.6 ms. For long duck envelopes the final compiler also caches the active segment in FFmpeg expression registers. Gain on a ramp still uses the absolute sample index and the original interpolation. Both full mixes, each 5,957,952 sample positions per channel, and all four windows matched the frozen continuous references byte for byte. Composited's first build of frames 3,360–3,600 fell from 12,099.4 to 3,789.0 ms. Retrieving the exact existing MP4 took 8.5 and 11.7 ms respectively. Both decoded to identical PCM. These single-run measurements establish the cost for this specific edit. Cold late seeks still process earlier DSP history.

The installed control exposed a distinct transport defect at 30000/1001 fps. At frame 720 the element clock reported 24.023999999999997 seconds and the server's next range started at 24.024. The viewer repeatedly fetched and rejected that same range. Composited now tests half-open membership in sequence frames, shares a pending prefetch with the foreground request, and gives a new foreground seek priority over an obsolete render. For mastered Native audio, one future eight-second response can prepare before the current two-second worklet queue drains. Both requests belong to the same generation and abort signal.

### Installed Windows output

Windows build 26300, at 175% display scaling, used a Realtek stereo endpoint at 48 kHz float32, 4% system volume and unity session gain. The system effects property was unavailable. The recorder requested stereo s16 at 48 kHz and received 480-frame periods. Each capture targeted the disposable editor's owned WebView2 AudioService PID and its descendants. Auditing the render session established the service PID. The first attempt targeted the editor root and captured only near-zero dither during the calibration signal. Those three attempts are invalid. No microphone or endpoint-wide capture was used. [Microsoft process-loopback sample](https://learn.microsoft.com/en-us/samples/microsoft/windows-classic-samples/applicationloopbackaudio-sample/)

The comparison fixes the alignment once per uninterrupted interval. A 20 ms signal window advances by 10 ms, with correlation of at least 0.72, an RMS silence threshold of −55 dBFS, a 100 ms post-command grace period and a 5 ms packet-clock tolerance. The original 8 kHz stereo-average comparison left intervals unresolved in the tonal music. The 48 kHz stereo-difference comparison uses the fixture's independent ambience channels. The same thresholds and method were applied to the frozen control and the candidate. A stereo calibration detected all nine injected 20 ms and all nine 30 ms faults, including omission, repetition and silence. It recovered offsets of one and three samples. A separate 5 ms waveform check with a 1 ms step quantified the smaller join edges. The recorded clock, lower and upper restart bounds, all intervals, and each capture validity result are available in the [sanitized transport measurements](benchmarks/audio-practical/transport.json).

| Candidate route | Start / resume / backward / late / replay / rapid reseek (ms) | Drift, early / late (ms) | Output observations |
| --- | --- | --- | --- |
| Composited, original | 204 / 101 / 220 / 3,691 / 188 / 170 | −5.333 / −6.333 | Three early joins, three late joins and 12 ordinary cuts in each interval. Early join delays up to 2.67 ms, zero 1 ms silent probes. No measured sequence omission or repetition. |
| Composited, proxy | 1,012 / 100 / 201 / 3,670 / 183 / 181 | −24.000 / −6.333 | Early joins at frames 240, 480 and 720 added 10.67, 2.67 and 10.67 ms. The longest measured silence was 6 ms. Two joins triggered the coarse 20 ms unmatched-window gate. All three late joins crossed and playback ended naturally. |
| Native, buffered repeat | 164 / 91 / 480 / 3,251 / 332 / 520 | 0 / 0 | Three early windows and three late windows crossed. No measured steady dropout or repetition. The last verified audio was 0.44 ms from the end. On the late seek, old-position audio remained identifiable through 106 ms after return, followed by a low-level tail through 114 ms. |

Restart figures are conservative command-to-first-matching-audio upper bounds rounded up to milliseconds. The late seek in the physical test began at frame 2,990. The compiler benchmarks above use frame 3,240. Browser rendering and endpoint buffering are included only in the physical test. For both Composited routes, the candidate reached the end and restarted without the frozen control's recovery workaround. At frame 720 the frozen original and proxy had 20.82 s and 19.99 s of measured steady silence and subsequently stalled for 43.18 s on the backward run. Their late capture clocks failed integrity. Frozen Native had a valid 6.78 s late dropout. The first candidate Native recording also had invalid packet intervals. The buffered repeat preserved the API's actual 10 ms period and passed packet-clock checks. Candidate rapid reseek during pending work and Stop passed on all three routes. The strict pause check found two audible 10 ms bins beyond the 100 ms grace on all three. The 1 ms audit found the last audible pause bin at 113 ms for original, 112 ms for proxy and 114 ms for Native. In three independent direct Web Audio stop controls, the last audible bins were at 103, 106 and 105 ms. This establishes a substantial digital output tail even when the editor transport is bypassed. It leaves the additional editor delay and exact proxy joins open.

A counterbalanced proxy experiment connected the already-prefetched media element to the existing Web Audio bus earlier. Unmodified early drift was −8.000 and −5.333 ms. Experimental drift was −16.000 and −5.333 ms, including one 7 ms silence. All four usable recordings passed clock and calibration checks. The first attempt at the fourth recording failed in the study wrapper before acquiring the interval and was repeated. The timing change showed no consistent benefit and was excluded from the application. Sample-scheduled audio independent of per-window browser media elements would require separate synchronization, invalidation and ownership qualification.

### Editing, delivery and listening

The installed 64→65 hard-cut edit exercised Split, Undo, Redo, mute, unmute, saving and reopening. Both preview selectors retained their selection and displayed the relevant count on an unsupported late range. The export dialog showed the full-timeline refusal. Markers, the custom shortcut, linked copy/move/split, history and manual gain keys passed in the installed editor.

Frames 3,240–3,479 produced 240 pictures and 384,384 stereo sample positions per channel. Canonical PCM measured −18.5 LUFS / −8.7 dBTP and matched the frozen samples exactly. Decoded AAC measured −19.0 LUFS / −8.9 dBTP and passed the independent delivery clock and ceiling checks. The limiter retained its 1.5 dB codec reserve. The installed original and proxy caches each supplied ten FLAC windows whose decoded samples matched continuous PCM byte for byte. One older original-picture cache entry seen while switching to the proxy had already been evicted. The active proxy entry covering those frames was audited. The matched short SDR and HDR10+ exports each delivered 24 pictures, 19,200 audio sample positions per channel and −2.7 dBTP decoded. Independent inspection found 24 HDR10+ metadata records. Cancelling during the second picture checkpoint preserved the first. A second installed run cancelled during continuous audio preparation, published no partial output, and reused both picture checkpoints in a fresh process. Editing the limiter from −1 to −10 and switching projects preserved the job's frozen −1 dBTP recipe. [Delivery receipts and sample identities](benchmarks/audio-practical/delivery.json)

The 12.012-second local audition uses camera location sound, offline-generated narration and music with authored gain and fades. Mastering detected 16 foreground regions. Before processing the mix measured −18.3 LUFS / −1.7 dBTP, and after processing it measured −21.3 LUFS / −3.5 dBTP. Both files have 576,576 samples per channel. Seven fixture file hashes and the selected camera original were preserved. The first selected recording contained no audio. The listening study used an available mono/stereo source. Subjective listening and physical speaker acoustics remain open.

### Tested package

The application source was `0558d7b23aaee9b651f4ae951617124aebd01803`. The development MSI was `VlogCraft-Studio-3.6.0-Audio-Practical-0558d7b-x64.msi`, 286,587,035 bytes, SHA-256 `afa47e37303b14d1146da26f139b859e252e7219d5eb5ff2129db9aa7e1fc3ea`, product `{EAD99FEF-2111-46F7-B57C-3FEFD5D3C618}`. The installed executable had SHA-256 `eaac304781841cfcd012158588d35f5177dc38f4b6934c6cfd78aa231612ee85`. Review commits after the application commit contain the qualification drivers, measurements and documentation. The full offline suite passed 440 Python tests in 161.772 s with WARP enabled, all 64 JavaScript tests passed, and all 68 installed bundle checks passed.

### Reproduce the practical checks

Build each fixture once and use that same fixture with the frozen and candidate code. Use new, empty results directories for each acquisition. The generated examples, captures, projects, sessions and original media stay in local storage.

```powershell
$qa = "build/audio-practical"
$exe = Join-Path $env:LOCALAPPDATA "Programs/VlogCraft Studio Development/VlogCraftStudio.exe"
python tests/practical_audio_fixture.py "$qa/fixture"
# Materialize the control without switching or resetting the working branch.
git archive --format=zip -o "$qa/frozen.zip" 862258dfc65e20c2758ce0c3e663a670d0a7dd71
Expand-Archive "$qa/frozen.zip" "$qa/frozen"
$env:VLOGCRAFT_STUDY_SOURCE = (Resolve-Path "$qa/frozen").Path
python tests/measure_practical_audio.py "$qa/fixture" "$qa/control"
Remove-Item Env:VLOGCRAFT_STUDY_SOURCE
python tests/measure_practical_audio.py "$qa/fixture" "$qa/candidate" --compare "$qa/control"
python tests/windows_practical_audio_edits.py "$exe" "$qa/fixture" "$qa/edit-study"
python tests/windows_audio_loopback.py --exe "$exe" --project "$qa/fixture/Admitted.vlogcraft" --reference "$qa/control/reference.wav" --native-project "$qa/fixture/Native.vlogcraft" --native-reference "$qa/control/native-reference.wav" --results "$qa/capture" --driver-buffer-ms 2000 --stereo-calibration
python tests/windows_audio_loopback_edges.py "$qa/capture/proxy" "$qa/control/reference.wav" --join 240 480 720 --quiet paused stopped
python tests/verify_practical_audio_delivery.py "$qa/fixture" "$qa/control/reference.wav" "$qa/delivery" --captured-session "$qa/capture"
python tests/windows_checkpoint_editor.py "$exe" "$qa/audio-checkpoint" --audio-mastering --cancel-during-audio
```

For the camera listening pair, add `--location-audio` and an available local mono/stereo recording to the delivery command. The source must have at least twelve seconds of audio after the initial two-second skip. To repeat the independent stop control, use `--routes original --calibration-only --stop-control` with a separate capture directory. For a matched proxy handoff experiment use `--routes proxy --early-joins-only` and add `--preconnect-probe` only for the experimental arm. [Preparation timings, sizes and digests](benchmarks/audio-practical/preparation.json)

## Edit stabilization follow-up above PR #34

The monitor now mutes mastered preview picture elements and uses WAV samples from the original programme. Prefetched buffers start on the same Web Audio timeline at the previous buffer's exclusive sample endpoint. The playhead follows that audio clock. If a render misses its handoff, the playhead holds at the end of the last available sample range. Pause and an active seek cancel scheduled audio immediately in the graph, and dragging the playhead holds mastered playback until release. Native mutes and stops consuming from its existing ring on the render thread while the pause message settles. Audio already handed to the operating system remains subject to device buffering.

Larger edits are divided into half-open sample intervals based on clip edges. Partitioning applies beyond 24 cumulative inputs, with at most 64 active when clips overlap. When most cuts are on one track, the track is prepared separately so that continuous stems render once. Intermediate files carry stereo 64-bit floating-point PCM, retain project track and clip summation order, and feed one continuous oversampled limiter. The staging process runs one FFmpeg partition at a time. Native also reserves a slot during preparation, within its two-stream limit. A range without an active limiter skips earlier clips that cannot contribute, and still processes from the authored in point for clips overlapping the seek. Preview cache receipts check the sizes and digests of the movie and its PCM. The new preview identity applies to mastered ranges. Frozen programme and analysis identities remain compatible because the authored samples agree.

The 124.124 s edit reported above now admits the additional split, at 65 contributors and a peak overlap of four. The matched 64-contributor original and Native mixes both retained all 5,957,952 sample positions per channel byte for byte. A separate 66-contributor fractional-rate fixture with overlapping clips, retiming, fades, stereo compression and frozen ducking retained exact float PCM against a single full-prefix graph. The suite also exercised late ranges with and without the limiter, corruption or failed publication of a preview pair, and exact WAV and muxed FLAC equality. A 65-way simultaneous overlap still produces an actionable refusal.

The source exploration compared the checked-out PR #34 compiler with the staged-track candidate on the same fixture and independently verified ranges. The table records one trial per arm. These timings include the full stage preparation. The all-partition prototype was also retained for diagnosis. Its cold late total was 4,434.3 ms and its fresh Composited range took 4,930.3 ms. [Source trials and sample digests](benchmarks/audio-practical/edit-stability-preparation.json).

| Operation | PR #34 | Staged-track candidate |
| --- | ---: | ---: |
| First PCM, frame 3,240 | 4,392.4 ms | 3,669.1 ms |
| Complete PCM range, frame 3,240 | 4,730.8 ms | 3,919.9 ms |
| Complete adjacent range, frame 3,480 | 4,974.4 ms | 4,091.2 ms |
| Fresh Composited range | 5,420.4 ms | 4,164.0 ms |
| Cached Composited response | 13.9 ms | 12.3 ms |

The regenerated 12.012-second local listening pair uses the same previously extracted location recording, offline narration and music. Both WAVs carry 576,576 samples per channel. The unprocessed version measures −18.3 LUFS and −1.7 dBTP. The mastered version measures −21.3 LUFS and −3.5 dBTP. The foreground detector found 16 regions and the retained input digest matched. The pair is available under `build/audio-stability-audition` for subjective listening. The complete integration record distinguishes the source checks from the installed transport results. [Edit stabilization qualification](EDIT_STABILITY.md)

### Installed digital output and dense delivery

The first installed application, `9c214c20`, produced valid mastered preview assets but omitted the scheduler from its HTTP asset allowlist. The editor study timed out and the partial proxy acquisition was stopped after calibration. The server route and HTTP regression landed in `45dfd63`. The corrected physical run used application `fe65af7d739ab15ac04cdc515e1c4e30b8ddd777` and MSI SHA-256 `b961f0f10502ed71ea3ce491979ea2961ab2d640d267672fa6204bc6f3a39bc5`.

The 65-contributor edit passed Undo, Redo, mute, unmute, reopen and both preview routes. The WebView's offline audio renderer produced 3,106 samples per channel through a controlled seek and two joined buffers with zero sample differences. The full ordinary export delivered 3,720 pictures and 5,957,952 presented audio sample positions per channel. Independently decoded AAC measured −19.3 LUFS and −7.1 dBTP. A source comparison around the extra split verified 80 pictures and 128,128 audio samples per channel. Its canonical PCM matched a single unpartitioned graph byte for byte and its decoded AAC measured −19.2 LUFS and −8.3 dBTP. The seven original fixture digests matched.

Valid WASAPI process-loopback recordings used the actual WebView AudioService on the same 48 kHz stereo endpoint. All three routes reached the end, replayed, resumed and passed the rapid reseek and Stop checks. No waits or page errors occurred. The original and proxy runs each crossed frames 240, 480, 720, 3,120, 3,360 and 3,600 with zero measured lag step, silence or unresolved 1 ms probes at the joins. Twenty retained WAV windows matched the continuous reference byte for byte. One additional observed proxy window had been evicted before the audit. Native had zero drift, repetition, omission or dropout at the coarse probe resolution.

| Route | Start / resume / backward / late / replay / rapid reseek upper bounds (ms) | Unverified final audio (ms) | Last audible 1 ms pause bin | Complete gate |
| --- | ---: | ---: | ---: | --- |
| Composited with originals | 206 / 121 / 210 / 3,561 / 197 / 200 | 2.104 | 104 | Pass |
| Composited with proxy pictures | 1,041 / 131 / 230 / 3,861 / 195 / 211 | 6.979 | 113 | Pause failed. All programme intervals and Stop passed. |
| Native | 182 / 81 / 501 / 3,400 / 367 / 550 | 0.792 | 103 | Pass |

The 1 ms bins are relative to command return. Original, proxy and Native Pause commands took 4.324, 4.516 and 5.738 ms for the call and reply. Three direct `AudioBufferSourceNode.stop()` controls in a separate Web Audio context bypassed editor transport and had last audible bins at 109, 110 and 109 ms, with call brackets of 5.605, 3.333 and 4.424 ms. The proxy had two audible 10 ms bins beyond the existing 100 ms grace. The timing uncertainty intervals overlap, so the 3–4 ms difference from the direct controls does not establish an editor-specific delay. The capture leaves the division between browser, Windows audio and recorder buffering unresolved. Old-position programme audio after the active late seek remained identifiable through 93 ms on original, 97 ms on proxy, and 95 ms on Native. Subjective listening and speaker acoustics remain separate checks. [Installed transport, delivery, control and failure receipts](benchmarks/audio-practical/edit-stability-installed.json).

For listening across the three early joins, `build/audio-stability-audition/seams` contains the authored reference, the previous practical-audio proxy capture and the sample-scheduled proxy capture. Each excerpt runs from sequence seconds four through twenty-five. Both captures were aligned once using their first-window offset. Capture levels and later timing remain as recorded.

A subsequent complete 48 kHz WASAPI run on ordinary build `8892f234` passed Original, Proxy and Native at their unchanged limits. All three had one audible 10 ms bin beyond the 100 ms pause allowance and zero beyond Stop. Prior failed Proxy captures and timing uncertainty remain part of the evidence. The dense 65-cut delivery again produced 3,720 pictures and 5,957,952 sample positions per channel with identical PCM and no retained export scratch. [Combined qualification and delivery receipts](EDIT_STABILITY.md).

## Practical render follow-up above PR #35

Play owns a cancellable intent from the first activation. Pause stops the active graph and cancels an unbuffered Native PCM reservation without replacing the paused picture generation. A Composited seek or route change cancels only its own preview job. The original programme still supplies the stereo PCM clock for Original, Proxy and Native monitoring. Composited stops and replays on the authoritative exclusive frame, including projects whose fractional authored duration falls on either side of that frame boundary.

A shared monitoring cache keeps up to 96 MiB and twelve exact double-precision premix partitions. A partition's identity records the source identities, absolute sample interval, decoder arguments and complete pre-limiter filter graph. It verifies source identity around reads. The operating system releases the cached files on process exit. The abrupt-exit regression kills a process with 4,096 cached bytes and verifies the neighboring external file survives. Compression and retiming still start at the authored source trim. The limiter still processes the complete required prefix, including lookahead.

Ducking now evaluates the frozen envelope once per sample and multiplies both channels by the resulting double-precision coefficient. A sixteen-sample stereo probe checks the FFmpeg path with coefficients and signals carrying information below float32 precision. FFmpeg builds that fail that probe use the established stereo expression. The focused suite compares float and signed-16-bit PCM against the established evaluator across retiming, fades, compressor state, absolute ducking and the continuous limiter. Both integrated 124.124-second Original and Native programme references matched the frozen samples byte for byte.

### Source preparation

The focused cache-only comparison used baseline, candidate, candidate and baseline order on the same generated 124.124-second fixture. The requested late ranges contain 384,384 samples per channel. When the cache was populated, adjacent first PCM fell from 3,321–3,363 ms to 2,780–2,913 ms. Late revisit fell from 3,115–3,461 ms to 2,463–2,511 ms. Both reused two exact partitions. Cold late first PCM ranged from 3,331–3,463 ms at baseline and 3,358–3,802 ms with the cache alone. Fresh Composited ranged from 3,591–3,717 ms to 3,655–4,081 ms. The slower candidate's picture, all three premix workers and final audio worker took longer. One earlier cache-only Composited comparison also slowed from 3,666 to 4,686 ms. Those trials remain in the record.

The isolated cold duck-gain experiment used the same A–B–B–A order. First PCM was 3,345 and 3,323 ms with the established stereo expression, and 2,818 and 2,959 ms with the shared gain. The mean fell by 13.4%. The mean from final worker launch to first PCM fell from 2,023 to 1,537 ms. Every trial matched the frozen PCM. The first attempted acquisition used a relative graph path after changing the worker's directory and failed before filter evaluation in all four trials.

The integrated full source verification measured 2,870 ms to cold late first PCM, 2,227 ms for the adjacent range and 2,118 ms for the late revisit. Fresh Composited took 3,484 ms. The exact cached Composited response took 14.5 ms. These are one integrated source observation per operation. Continuous source, final WAV and preview FLAC sample digests were preserved.

### Initial Windows candidate

The baseline and candidate used the same 48 kHz stereo Realtek endpoint, requested 480-frame recorder periods and captured the isolated WebView AudioService with WASAPI process loopback. The comparison retains the existing 100 ms command grace and 10 ms output probes. The raw controls stop an `AudioBufferSourceNode` or gate a Native worklet in a separate Web Audio context. Each command retains its request and reply bracket, and a 1 ms check reports the last audible bin. Owner listening and speaker acoustics remain separate checks.

The PR #35 baseline passed Original and Native steady transport. Proxy had a valid 570 ms dropout and 200 ms unmatched interval after the late cache boundary near sequence time 104.107 s. Baseline Pause and Stop passed on all three routes. In the separate cold Native Play and Pause probe, the pending Play stayed armed and produced 2,650 ms of audible output beyond the grace period. No clock or page error occurred. The same run exercised warm Pause and Play at roughly 55 ms command spacing.

| Route | Baseline start / resume / backward / late / replay / rapid reseek (ms) | Candidate (ms) | Candidate transport result |
| --- | --- | --- | --- |
| Composited with originals | 236 / 120 / 210 / 3,710 / 190 / 209 | 218 / 120 / 200 / 3,510 / 194 / 200 | All programme intervals and Stop passed. Pause exceeded the gate. |
| Composited with proxy pictures | 1,041 / 120 / 200 / 3,530 / 199 / 200 | 854 / 110 / 200 / 3,320 / 179 / 180 | All programme intervals and Stop passed. Pause exceeded the gate. |
| Native | 110 / 80 / 620 / 3,590 / 315 / 550 | 113 / 80 / 480 / 2,950 / 325 / 480 | Complete standard transport gate passed. |

The table gives single command-to-matching-audio upper bounds rounded to milliseconds. The initial candidate clips crossed the late cache boundary without the baseline proxy dropout. Original and Proxy each had two audible 10 ms bins beyond the 100 ms Pause grace period. The last audible 1 ms bins were 114 ms after command reply for Original and 112 ms for Proxy, with call brackets of 4.575 and 5.357 ms. The candidate's three direct buffer-stop bins were 112, 108 and 114 ms, with brackets of 4.404, 4.032 and 3.539 ms. Two of those direct controls failed the same coarse gate. Direct worklet bins were 110, 109 and 107 ms and passed the coarse gate. Native editor Pause passed with a last audible bin at 103 ms. The application synchronously stops and disconnects the scheduled Composited audio nodes. The two editor failures match tails observed in the direct buffer controls within the command timing uncertainty. This acquisition left strict Pause unqualified on both Composited routes.

The candidate cold Native Play cancellation stayed paused and emitted zero audible output. The rapid warm Native command interval failed the uninterrupted-window detector because the recording still contained buffered old audio at the resume reply. A separate edge audit measured 45 ms of deliberate silence at baseline and 48 ms in the candidate. Their resumed output began approximately 90 and 103 ms after the respective replies. Local edge alignments shifted by about −13 ms on both. With a fixed alignment inside the resumed region, both verified 1.53 seconds of steady output with zero measured dropout, unresolved probes or drift. The failed whole-command observation stays in the record.

The installed Split, Undo, Redo, mute, unmute and save/reopen check passed at 65 contributors. Browser offline output across a controlled seek and two joined buffers matched all 3,106 samples per channel. Ordinary installed delivery contained 3,720 pictures and 5,957,952 presented samples per channel. Decoded AAC measured −19.3 LUFS and −7.1 dBTP. Twenty retained Original and Proxy WAV/FLAC windows matched the continuous reference byte for byte. One additional observed proxy window had been evicted before the audit. The 240-picture late verification delivered exactly 384,384 samples per channel, and the seven original fixture digests matched.

The initial tested application source was `4163964b03ba91b51f9ba4fb5a1e643b14392a81`. The Development MSI SHA-256 was `ee703332766708cd3b2ef768fb62932d12acc50aa7b316af91f3fac999831167`. The tested executable SHA-256 was `330782d4ff0efa7a41d3830652ba1f3149434c74ad1d451a8ee5f809e070b778`. [Sanitized measurement and delivery receipts](benchmarks/audio-practical/practical-render-transport.json)

### Corrected ordinary Windows package

The corrected package changed the scaled picture coverage and preview cache identity. It retained the initial candidate's audio transport and DSP source. The same six operations were measured against the same PCM references and endpoint in a new acquisition. The table gives command-to-matching-audio upper bounds rounded to milliseconds.

| Route | Start / resume / backward / late / replay / rapid reseek (ms) | Corrected standard gate |
| --- | --- | --- |
| Composited with originals | 202 / 110 / 230 / 4,860 / 211 / 200 | Pass |
| Composited with proxy pictures | Invalid clock / 120 / 220 / 5,000 / 218 / 190 | Early clock, backward-seek tail and Pause failed |
| Native | 178 / 80 / 650 / 4,510 / 432 / 710 | Pass |

The corrected acquisition's late restarts were slower than the initial candidate's single observations on all three routes. Original and Native passed their complete standard gates. The corrected Proxy late interval crossed the cache boundary with zero detected dropout, repetition or drift. Its early interval contained a single 170.496 ms packet timestamp error during preroll, ending 1,098.375 ms before the first matching programme audio. Packet sample offsets were contiguous. All 2,577 early waveform probes matched, but the early capture failed the clock gate.

During the corrected Proxy backward seek, all 309 programme probes after restart matched and the packet clock was valid. The existing coarse gate counted 20 ms of non-target audio after grace. A 1 ms audit identified old-position audio through 105 ms after reply, with correlation 0.816, followed by audible output through 115 ms. The command bracket was 7.033 ms. Proxy Pause also counted two audible 10 ms bins after grace and its last audible 1 ms bin was 114 ms after reply, with a 6.355 ms command bracket. The corrected direct buffer controls passed with last bins at 106, 100 and 108 ms, and brackets of 7.343, 5.395 and 4.304 ms. All corrected direct worklet controls passed. The seek and pause paths disconnect the scheduled graph synchronously. The identifiable seek tail is within the direct-control variation, and the pause timing intervals allow overlap. The corrected acquisition leaves the Proxy Pause and backward-seek tail gates open.

Cold Native Play cancellation again stayed paused and emitted zero audible output. The rapid warm whole-command detector failed with 40 ms of silence and 60 ms unresolved. The separate edge audit measured the deliberate 45 ms silence, from about 48 through 93 ms after the resume reply. With its fixed alignment set after that silence, the following 1.53 seconds had zero measured dropout, unresolved probes or drift. The failed whole-command observation stays in the record.

The 65-contributor edit, save/reopen, Undo/Redo, mute/unmute and ordinary delivery passed again. The delivery repeated the same decoded PCM SHA-256, 3,720 pictures, 5,957,952 presented samples per channel, and −19.3 LUFS / −7.1 dBTP. Twenty retained Original and Proxy WAV/FLAC windows matched the continuous reference. One other observed Proxy window had already been evicted. The seven owned editor sessions closed with zero surviving or forced job members, no unowned process targeted and no retained premix scratch. Owner listening remains open.

The corrected tested application source was `9dfb94d7416f36b406b46f8b7e7903bbb6b28007`. The Development MSI SHA-256 was `932e542501bb6441ecbc2ad8cb0300f12f9186f795dbe471bcc6d00879ee91d7`. The tested executable SHA-256 was `ac17976e54751f55a28085f7b3cf7b0727175805814e48824251f30963e55b08`. [Sanitized measurement and delivery receipts for both candidates](benchmarks/audio-practical/practical-render-transport.json)

## Command-state analysis for retained captures

`tests/windows_audio_loopback_commands.py` reads a route's existing `events.json`, `packets.csv`, `capture.wav`, and `comparison.json` alongside the canonical programme reference. It writes a separate receipt and records the strict comparison digest and result. The original 100 ms command grace, 10 ms output probes, capture integrity rules and pass/fail gates remain in the strict comparison.

The supplemental analysis distinguishes four observations.

- A seek edge uses 5 ms waveform probes on a 1 ms grid. A prior-position match requires separated prior and target search ranges and a 0.06 correlation advantage. Audible output with unresolved identity remains visible. Silence before the first matching programme is reported as a wait. The strict comparison continues to measure dropout and discontinuity in the subsequent programme.
- A rapid Pause/Play pair requires a bounded quiet interval with matching waveform on both sides. Its duration must agree with the recorded Pause and Play bracket to within 10 ms. When the packet clock and both edge probes match, the supplement measures the source-position jump across the quiet interval. To verify a replayed window, it trims 5 ms from both quiet boundaries and requires at least 10 ms whose two captures match the canonical programme and each other within four samples. The post-pause programme uses a fresh fixed alignment established after an identified intentional pause. The whole-command failure stays in the strict receipt.
- Timestamp flags and steps, packet sample-offset steps and capture discontinuities are reported separately. A clock fault can be attributed to preroll when it ends before the first verified programme and the available sample offsets are contiguous. The timing gate still fails when its original rules require that result.
- Direct stop controls qualify for comparison when the capture scope, endpoint identity, format, effects state and gain agree. The receipt compares the editor stop tail to the observed control envelope, including command request-to-reply uncertainty and the 1 ms analysis bin. An overlap is consistent with the combined WebView and Windows audio path. The observation gives no separate measurement for either component.

Native PCM request and response-header observations identify the same frame and request query when both are recorded. Composited observations identify a foreground playback-range request and exclude paused-picture requests. These are capture harness observations on the host clock. PCM adoption and audible output remain separate timestamps.

The loopback runner samples the decoded visible Composited range, published worker-stage times, exact PCM bounds and scheduled audio coverage at a nominal 100 ms cadence. The supplement reports the earliest eligible observed sample with its command bracket. It keeps missing fields unavailable for older recordings and does not treat the sample as an exact adoption or first-audio timestamp.

```powershell
python tests/windows_audio_loopback_commands.py "$qa/capture/proxy" "$qa/control/reference.wav" --control "$qa/direct-controls/original" --output "$qa/proxy-command-audit.json"
```

Reanalyzing the retained corrected Proxy capture identifies the original 170.496 ms packet timestamp step entirely in preroll, with contiguous sample offsets and 2,577 matched programme probes. At the backward seek the last confirmed prior-position bin begins at 105 ms after reply. The corresponding command-delay interval extends through 113.032 ms. The pause tail overlaps the retained matched direct-control envelope. The strict early clock, backward-seek tail and Pause failures are retained. The corrected Native warm resume has a separate 45 ms quiet interval consistent with the requested pause, followed by 1.53 seconds of verified programme with zero detected dropout or drift. Its strict whole-command failure is retained. The synthetic checks also introduce a separate post-resume dropout and a capture sample-offset gap. Both remain visible.
