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
| Continuous processing | `mastering_dsp.py` uses FFmpeg's resampler, `acompressor`, floating-point mixing, an authored gain envelope and oversampled `alimiter`. Input context starts on the original timeline. A requested range trims the processed output at integer sample positions. Seeking far into a dense mix can require more preparation. |
| Programme monitoring | Mastered Live layers uses the Composited monitor for SDR. With HDR footage the user chooses the monitoring route. Composited picture can use an eligible proxy, while its audio uses a separate projection of original sources. Each programme range carries lossless FLAC in MP4 and connects directly to the monitor bus. Native playback's generation-scoped PCM stream calls the same compiler. |
| Export | The managed renderer produces independent picture spans and a continuous original-timeline audio programme for the final mux. Checkpoint exports retain their picture proofs and bind the mastered audio receipt to the authored recipe and original inputs. Active mastering requires the sequence's frame rate and an edited HDR10+ route. |
| Scope | Flat mono/stereo timelines. The active FFmpeg graph admits up to 64 audible input clips through the requested prefix and validates the ordinary RIFF workspace limit. Analysis is bounded to 45 minutes per request. Source files keep their normal import/drag-and-drop size support. Speech classification, restoration and multichannel mastering remain open. |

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
