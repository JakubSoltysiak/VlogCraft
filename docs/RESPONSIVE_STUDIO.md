# Responsive editing and finishing

## Using the installed candidate

- **Open or seek in Composited.** The current decoded picture appears at the selected monitor size. Press Play to request the movie and its audio. Slow camera grades can visibly prepare again. Reference, a grade audition and the timeline may request the same underlying picture.
- **Organize a camera shoot.** Choose Camera Profiles to inspect documented capabilities, then use Metadata on a selected clip to review evidence and apply an interpretation. Organize can group clips into bins or save a filter as a smart collection. See [camera ingest, profiles and export privacy](CAMERA_MEDIA_LIBRARY.md) for the differences between linking, making a copy and staging a phone transfer.
- **Grade a shot.** Open its managed grade dialog, select a tonal range and use the colour wheel or numeric stop fields. Enable local correction to add a feathered selection, then turn on the selection display to check its edges. For a shot match, choose a reference frame, calculate the proposal, adjust its strength and preview it before Apply. A user preset can be removed from the library after use without changing a grade already saved in a project.
- **Install or maintain the Development editor.** Keep Setup and its matching MSI together. Open Setup to install or repair, or open the editor's maintenance controls to check the configured feed or remove this channel. [Setup, update and removal](WINDOWS_MAINTENANCE.md) includes actual window captures, artifact digests, exceptions and user-data retention.

[Installed shot-match proposal](images/responsive-studio/shot-match.png) · [Installed selection and keys](images/responsive-studio/selective-grading.png). Both images use generated charts. Owner design and listening acceptance remain open.

## Qualification contract

The installed parent and candidate open separate cold copies of the same project using the same offline session harness, monitor size, AC power and Balanced plan. Record launch to decoded visible picture separately from command to seek completion, Play to media advance, playback buffer boundaries, audio continuity and post-Pause worker quiescence. Crossing the established 150-second ready gate remains a failure even if supplementary acquisition finishes later. Keep every observed arm. A PNG alone cannot qualify playback or audio. A one-second first playback window and up to four seconds of continuation are provisional until measured. Neither policy changes project cadence, resolution or the final renderer.

## Playback preparation

The playback window begins at the requested frame. A measured single-frame render sets the initial budget to roughly 1.2 seconds of work, between eight pictures and one sequence second. Without a local measurement the window defaults to one second. For an unmastered project, a continuation uses the preceding render's video, audio and mux wall time to target 75% of remaining coverage, bounded between half a second and four seconds. After two installed routes starved, mastered Play and continuations request four seconds each. Interactive audio can reuse up to eight eight-second blocks of uncompressed stereo PCM from the original continuous DSP, keyed by the programme, DSP version and source identity. The maximum retained PCM is 11.72 MiB per live preview worker and is released on close. A speculative read-ahead failure retries the demanded interval. These are preparation heuristics. Slow rendering can still underrun. Frame and sample endpoints remain rational and exclusive. A verified ready movie that contains the requested frame can be reused after a seek.

## Installed observations

The PR #36 Development package and build 2 opened separate cold copies of the same camera project on AC. Times are from the ordinary process launch or command to an observed decoded picture or playing media. They include client observation delay. The Play value is separate from digital device output measured by WASAPI.

| Six seconds of UHD PQ camera footage, 960 × 540 monitor | PR #36 | Build 2 |
| --- | ---: | ---: |
| First visible picture | 141.905 s | 4.888 s |
| Seek to picture 2 | 0.050 s | 2.595 s |
| Play after seek | 0.307 s | 5.425 s |
| Initial movie coverage | 360 pictures | 8 pictures |
| After Pause, time to one full second with no media worker | 1.094 s | 1.079 s |
| Remaining owned processes | 0 | 0 |

Build 2 shifts work from paused viewing to Play. This pair does not establish a general playback or export speedup. The isolated grade workflow demonstrated a 1280 × 720 current picture, matched a profiled translucent target to a chosen reference, and reduced the measured linear RGB median distance from 0.1034084 to zero on the controlled chart. It also exercised mask inspection, a wheel key at frame 6, preset save/load/removal, Cancel, Undo/Redo, save/reopen and source integrity.

Installed ordinary software exports passed the independent clock, picture and audio checks on 12 SDR pictures and 24 UHD60 Main10 PQ pictures. SDR endpoint was 19,219 samples per channel and HDR endpoint was 19,200. Maximum picture code error was 1.535 for SDR and 1.060 for HDR. Separate static and authored HDR outputs had identical decoded pictures. All 24 authored pictures carried the expected independently checked HDR10+ statistics, with zero maximum metadata error on this neutral-chroma chart. The chart does not qualify every possible colour distribution or a feature-length master.

### Dense mastered playback

On build 2, the installed Original route requested 22 consecutive 15-frame windows. Adjacent requests were 1.859–2.243 s apart for 0.5005 s of new programme. Strict late-play WASAPI dropout measured 1,730 ms Original and 1,670 ms Proxy. The recovered-end probes measured 640 ms on both. Both routes also failed intended playback around the authored silence. Native passed. These were valid-clock failures after lock. The short residual old-position audio after seek was measured separately. No failed arm was discarded. [Per-interval build 2 results](benchmarks/responsive-audio-build2.json) retain the failed and successful measurements.

After correcting read-ahead, a source run on that same dense programme checked integer PCM windows against the independent full-programme WAV. Starting at frame 3200, the first 120 pictures took 3.309 s. The next 120, 120, 120 and 40 took 2.204, 0.199, 2.231 and 0.181 s. All 832,832 samples/channel matched. A previously computed range was returned in 0.018 s. This source result alone cannot qualify device output.

Build 3 on the same endpoint removed the long-play starvation on both Composited routes. All measured intended-play intervals had zero detected dropout after lock. Late through end crossed seven buffer starts and twelve ordinary cuts. Start-to-matching-output upper bounds were 2.950 s Original, 3.040 s Proxy and 2.780 s Native. Original failed its separate valid-clock Pause check at 20 ms audible beyond the 100 ms grace. Proxy and Native passed their full standard routes. [Full standard measurements](benchmarks/responsive-loopback-3.json).

All three rapid-command arms retained their strict failures. Cold cancel was silent on every route. On Original and Proxy, the 54 ms quiet interval agreed with the commands, but two independently identified copies of the same original programme also appeared around the silence. Conservative interior overlaps were 48.812 and 52.062 ms. The two captures correlated at 0.962 and 0.957. The continuing 1.59 s matched without another detected discontinuity. Native did not provide enough interior samples to establish repeated programme, and its short quiet interval remained ambiguous. [Rapid-command and matched-control measurements](benchmarks/responsive-intent-3.json).

On investigation the Composited monitor froze the playhead at the sample currently audible through the device. Web Audio had already submitted later samples which the endpoint continued playing after Pause. Build 4 separates the audible cursor used for display from the submitted cursor used for resuming. A real Windows monitor regression also exposed an edit-order bug. A redraw could request the paused picture just before Save advanced the revision, making the request ineligible to display. Build 4 reissues that demand once the synchronous edit finishes. A stamped, obsolete response cannot replace the current picture.

### Matched Windows checks

Use the same six-picture smooth, separable and cross-channel UHD controls and the 360-picture real PQ sequence as PR #36. Record one corrected installed arm in that order and one PR #36 arm in reverse order. Each uses a new project copy and cache, AC Balanced, a one-second worker-quiet interval with the unchanged 150 s deadline, a complete ordinary export and independent decoded picture/audio hashes. Report each result separately. A single pair per fixture is descriptive. All previously timed-out observations remain in the PR #36 record. For workspace switching, the first three cycles per workspace remain subject to the existing +3 ms median second-frame gate, with nine cycles retained. Physical audio captures and builds use separate serial slots.

The installed workspace comparison used the same six-still, 36-clip project on PR #36 and Builds 3 and 4. All three arms ran on AC Balanced with the same viewport and WebView version, kept the editor in the foreground for all 27 observations, and released all owned processes. The initial CPU sample was 33.1% for the parent, 14.7% for Build 3 and 10.3% for Build 4.

| Workspace | PR #36 median | Build 3 median and change | Build 4 median and change |
| --- | ---: | ---: | ---: |
| Audio | 16.4 ms | 16.5 ms (+0.1) | 19.9 ms (+3.5, failed) |
| Edit | 27.8 ms | 22.2 ms (−5.6) | 19.4 ms (−8.4) |
| Color | 19.2 ms | 16.8 ms (−2.4) | 18.7 ms (−0.5) |

These are dispatch-to-second-callback medians from the first three cycles. Build 3 passed all three gates. The principal Build 4 comparison failed on Audio. The first three Audio second-callback times were 79.6, 16.3 and 16.4 ms on PR #36 and 71.3, 16.2 and 19.9 ms on Build 4. Time between the first and second callbacks was 2.3, 1.2 and 2.4 ms on PR #36 and 46.7, 2.2 and 6.3 ms on Build 4. The corresponding dispatch handler medians were 7.3 and 7.1 ms. The descriptive nine-cycle Audio second-callback medians were 17.1 and 16.7 ms. [All workspace timing and focus samples](benchmarks/responsive-workspace-timing.json).

### Cost of the requested picture

The actual 960 × 540 camera projection at timeline frame 2 was run through the packaged FFmpeg on AC. Graph construction took 0.0069 s. A process doing only a version query took 0.0378 s. The camera seek and decode prefix took 0.604 s, the prefix through linear input conversion 2.146 s, and the complete PNG invocation 2.081 s. For the eight-picture start, graph construction took 0.166 s, processing through the graded composite 4.314 s, through monitor output conversion 4.581 s and the encoded window video 5.173 s. These were separate cumulative invocations on a warm filesystem. Subtracting them does not yield reliable per-filter timings. The result supports reducing unnecessary repeated camera conversions. Neither graph construction nor worker startup alone explains the five-second wait. [All measured stages](benchmarks/responsive-picture-stages.json).

### Corrected installed build 4

On AC, the same six-second camera sequence first painted in **4.557 s**. The window appeared at 2.198 s. Seeking to frame 2 took 2.457 s, Play took 5.933 s, and the one-second idle interval after Pause was observed at 1.109 s. Eight pictures were prepared for the first Play. PR #36 prepared 360 before the first visible picture, so its subsequent seek and Play were faster. The [three original observations](benchmarks/responsive-picture.json) preserve that tradeoff.

A stale save revision discovered on build 3 could leave the paused monitor waiting. Build 4 resubmits the current request after the saved revision arrives. The installed monitor passed checks for a populated sequence, an empty sequence, replacement during preparation, failed decoding, and unsupported renderer routes. The adopted PNG, the synchronous reference, the visible Reference and the grade dialog had identical pixels on the graded still. On the first and last pictures of both progressive windows, PSNR was 44.882 and 45.847 dB with no interior code error. The delivered graded SDR picture measured 43.663 dB and three codes. The unchanged limits were 31 dB and six codes. A live grade edit did not change the decoded picture or PCM hashes of its running export. Grade copy, paste, Undo/Redo, reopened recovery and source checks passed. [Grading measurements](benchmarks/responsive-grade-agreement.json).

Build 4 passed the [full installed WASAPI sequence](benchmarks/responsive-loopback-4.json) on all three routes. Its late-seek restart upper bounds were 2.800 s Original, 3.050 s Proxy and 2.570 s Native. None had measurable post-lock dropout or unresolved windows in that sequence. Original and Proxy now use the submitted device position when a user pauses the programme. The displayed clock continues to follow the audible position. The rapid Proxy and Native arms passed the original gate. The first rapid Original capture contained a zero packet timestamp and cannot qualify the route. A valid Original retry failed its strict gate with 40 ms dropout and 70 ms unresolved. Independent alignment found 57 ms of intentional silence for a pause command bracketed at 58.8–71.2 ms. The two programme edges correlated at 0.885 and 0.995; the measured source positions differed by −12.333 ms. No repeated window of sufficient length was verified. The following 1.54 s matched with zero dropout and zero drift. The retry remains a strict failure. [First rapid capture](benchmarks/responsive-intent-4.json) · [Original retry](benchmarks/responsive-intent-4-original-repeat.json).

A separate native Windows OLE drop on the isolated installed editor linked 4,832,149,891 bytes. The last of 120 packets started at byte 4,832,139,194, and a late decoded picture matched the small reference. Source bytes were unchanged, there was no project copy or save prompt and the process job closed empty. The earlier CDP and first OLE attempts had test-harness failures and are retained locally. [Physical drop receipt](benchmarks/responsive-windows-ole.json).

### Installed build 5

The exact short-video/longer-audio export originally delivered only 288 pictures in PR #36 and build 4. Build 5 delivered **324 contiguous pictures at 30000/1001**. The backing track, valid clip gaps and partially transparent layers retained their own behavior. Independent raw witnesses exercised normal cuts, crossing EOF and a seek entirely beyond video EOF at 0.5×, 1× and 2×. The ordinary installed export kept its frozen camera-tag policy during a live profile revision and a privacy change. See the [camera evidence](CAMERA_MEDIA_LIBRARY.md).

The same combined six-asset study retained its version 3 grade, three camera assignments, profiles, favourite, bin, smart collection and a saved user preset after the signed update. The two rendered reference pictures matched before and after the update. In a separate copy of the project, applying that still preset to a camera clip changed 57,600 pixels. The applied Reference was identical to the audition, Undo restored the previous picture and Redo restored the graded picture. Removing the preset while an ordinary export was rendering preserved every decoded video and PCM byte. The original source remained unchanged. [Installed video-grade results](benchmarks/responsive-video-grade.json).

A separate native OLE drop on build 5 used an ordinary 341-character Windows file path (345 characters with the extended-length prefix used by the verifier). The dropped source crossed 4.5 GB, linked without copying and decoded a reference-matching picture beyond the 4 GiB offset. There were no surviving editor processes. The initial Win32 fixture and drag-driver failures, including a timed-out drag, are recorded with the [deep-path receipt](benchmarks/responsive-windows-deep-ole.json).

### Complete export and resource measurements

One predeclared corrected-candidate arm ran in the listed order and the installed PR #36 arm ran in reverse. Each used the same saved fixture, AC Balanced, a new project/cache and ordinary software export. The first three cases delivered six UHD60 pictures. The 360-picture camera case used a UHD60 PQ source and delivered at 960 × 540. Every decoded picture, audio sample, timestamp, output profile and endpoint matched. The corrected transport build used for the candidate arm was build 3; later fixes affected the transport clock, paused adoption, Windows path identity and the separate legacy-SDR EOF branch. The measured managed software export path was unchanged.

| Fixture | PR #36 export | Candidate export | PR #36 / candidate worker idle | PR #36 / candidate peak private MiB |
| --- | ---: | ---: | ---: | ---: |
| Smooth combined | 26.087 s | 26.563 s | 4.69 / 3.00 s | 4,849 / 4,852 |
| Separable steep | 28.455 s | 28.346 s | 5.06 / 2.76 s | 4,516 / 4,572 |
| Cross-channel steep | 45.148 s | 47.002 s | 6.01 / 3.58 s | 5,012 / 4,971 |
| Real PQ camera | 125.899 s | 126.973 s | 129.38 / 3.12 s | 2,810 / 2,775 |

The cross-channel candidate was 1.854 s slower in this pair. One pair with variable background load cannot attribute that difference to a code change. The 4.1% difference remains visible. Three of four candidate complete exports took longer. The 150-second idle gate passed on all eight arms. Reduced preparation while paused helps a person begin editing; the comparison does not demonstrate faster delivery or reduced long-session memory. [Matched AC observations and worker times](benchmarks/responsive-exports.json).

### Reviewing the candidate

The matching local package files are named `VlogCraft-Studio-Development-3.6.0-Setup-x64.exe` and `VlogCraft-Studio-Development-3.6.0-x64.msi`. Check their [Build 5 hashes](WINDOWS_MAINTENANCE.md) and keep them beside each other when opening Setup. Choose **Development** for owner review. The daily installation remains independent. Screenshots of the [installed grading window](images/responsive-studio/selective-grading.png), [camera metadata](images/windows-camera/media-metadata.png), [in-app update](images/windows-maintenance/build5-editor-update.png) and [Setup completion](images/windows-maintenance/build5-reinstall-completion.png) are available without installing anything. The development feed used a controlled local publisher. No public release or production update channel has been activated.

## Selective colour math

Versions 1 and 2 retain their existing math. Version 3 operates on straight display-linear Rec.2020/D65 after technical interpretation, exposure and existing luminance, RGB and LUT operations. One unit represents 100 cd/m². Global and three tonal RGB adjustments are specified in stops. Let Y be Rec.2020 luminance and x be clamp(abs(Y),0,1). Shadows, midtones and highlights have weights (1−x)², 2x(1−x) and x². Each channel is multiplied by two raised to the sum of its global offset and its three weighted offsets. Signed inputs retain their sign and extended highlights remain extended. Zero stops give exact identity.

The optional local adjustment scales RGB equally in stops. Its strength is multiplied by a luminance window in working units and a red-minus-blue window in working units, each optionally feathered with a linear ramp. An optional ellipse uses normalized programme-raster pixel centres, two normalized radii and an inward linear feather. It stays fixed to the programme frame when a layer moves. The combined selection can be inverted. It is independent of straight coverage alpha. The selection display is an audition aid. Key positions are integer ticks of 1/120000 second in the clip source clock. Endpoints hold. Between them values interpolate linearly. Presentation evaluates the current trimmed source position plus playback speed times elapsed project frames. A nested clip uses its projected timeline position. Discrete selections never interpolate.

Before candidate measurement, the component gate for these bounded float operations is 2e−6 + 3e−6 × abs(expected), with exact alpha, bypass and unchanged channels. The existing integrated limit remains 2.5e−5 + 3e−4 × abs(expected) and the separate pre-encode limit remains two codes. Validate against independent double-precision calculations. No extension changes the unsupported-route or HDR10+ verification requirements.
