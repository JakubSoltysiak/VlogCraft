# Titles and timed captions

Open **Timeline → Insert title** for a centered title, or **Insert lower third** for a lower-third title. Select the clip and use the Clip Inspector to edit its text and appearance. Newly authored titles and captions use a shared text raster. Earlier titles retain their original rendering style. The AI-generated association between a legacy title and its video clip remains available.

## Author a caption

1. Place the playhead on a free frame and choose **Timeline → Add caption at playhead**. The first cue creates a caption lane above the picture tracks.
2. In the Clip Inspector, enter text on one or more lines. Set **First frame** and **End frame (exclusive)**. A cue from frame 10 to frame 11 appears on frame 10 alone. Apply the edit to create one history entry.
3. Choose **Timeline → Caption list…** to select a cue and jump to it. **Previous caption** and **Next caption** navigate the sequence. Caption commands are available in keyboard shortcut settings. Normal text editing works inside the Inspector.
4. Use **Timeline → Caption lane style…** to set defaults or apply them to all cues. Text color, font, size, placement and the contrast background belong to the caption lane and its cues. Ordinary titles retain their own styling. Font size is relative to project width. The renderer wraps caption words inside safe margins and reports text that cannot fit.
5. The caption burn-in setting in Export controls caption pixels in the monitor and delivered video. Switch it off for a video with ordinary titles only. Authored cues, sidecar export and a final cue's contribution to sequence duration remain available.

Independent cues follow sequence time. Moving a video alone leaves its cue in place. Explicit caption edits and participating timeline insertions follow the track lock and ripple rules. Copy, Cut, Paste and Duplicate on supported cue selections generate new identities for new clips. Overlapping cues require another representation and are refused by this flat lane. An associated legacy title or a nested sequence has separate editing constraints.

## Exchange subtitles locally

Use **Timeline → Import subtitles…** and select a UTF-8 SRT or WebVTT file. An optional UTF-8 BOM, LF/CRLF, multiline payloads, cue identifiers and Polish characters are supported. Import validates the whole incoming set together with the existing lane and commits it as one undoable edit. Saving the project stores the actual cues. The imported file can subsequently be moved.

Use **Timeline → Export SRT sidecar…** or **Export WebVTT sidecar…** for the full sequence. Both start their clock at sequence zero, order cues by position, escape literal special characters, and exclude ordinary titles. The Windows file picker handles the destination. Publication replaces the destination only after all bytes have been staged successfully. A sidecar is a separate file.

| Property | Contract |
|---|---|
| Time | Input milliseconds round once to the nearest sequence frame, ties upward. Both endpoints use the same conversion. Output rounds each frame boundary independently to the nearest millisecond, with at most 0.5 ms error. All supported sequence rates round-trip to the same frames. |
| Text | Up to 4,096 Unicode code points per cue, 10,000 cues per flat lane and 8 MiB per sidecar. Blank lines separate cues. Use escaped literals such as `&lt;`, `&gt;` and `&amp;` in subtitle files. |
| WebVTT subset | Plain `WEBVTT` header, blank line and ordinary timestamp/text blocks. Styling, regions, NOTE blocks, voice/ruby/timed markup and cue settings are outside this subset. |
| SRT subset | Comma-separated milliseconds, optional cue identifiers and plain text. Rich subtitle markup and ASS positioning are outside this subset. |
| Validation | Malformed UTF-8, reversed ranges, intervals which round to zero frames, conflicts, unsupported syntax and text overflow produce errors. |

The reusable file format is defined by the [WebVTT specification](https://www.w3.org/TR/webvtt1/). This editor implements the subset above.

## Monitoring

Composited preview and Reference frames use the project canvas for authored text. Modern SDR text uses the same raster as delivery. For managed HDR, the existing compositor converts text from SDR reference white into the project's linear-light composition. The Composited HDR monitor is tone-mapped SDR. Native playback keeps its existing admission and fallback rules. A calibrated physical HDR display and advanced text shaping are outside this qualification.

Windows text uses Segoe UI, Arial or Georgia from the installed fonts. Cache and export recipes bind the resolved font and rendering implementation. A missing selected font for a new layout produces an actionable error. English and Polish are the tested scripts. Automatic transcription, translation, animated typography and embedded subtitle streams remain on the roadmap.

## Qualification

The separate development MSI was built from `d27950e86d35280e402af39ee73c6df4b605169a`, based on audio-mastering commit `9ca613bc62446c310bc573a66513750516e6f592`. Its filename is `VlogCraft-Studio-3.6.0-Captions-d27950e-x64.msi`, its size is 286,599,430 bytes, and its SHA-256 is `867dfd54fe682afdb66f11db400f2a0123fe380ce290f0f1a92c531ec63244c6`. The development ProductCode is `{40CF84B3-6498-496C-9099-AB41489AD44A}`. The installed bundle passed all 69 checks, including executable, modules, web assets and native runtime.

| Exercise | Measured result |
|---|---|
| Installed editing | Windows build 26300, physical scaling 175%, client 1467 × 864 CSS pixels. Centered title, lower third, manual cue, text entry with shortcuts enabled, trim, duplicate, cut/paste, Undo/Redo, both native file dialogs and picker cancellation passed. The project reopened with its cues after the imported file moved. The cue list was also inspected at emulated 1366 × 768 and 1920 × 1080. |
| SDR monitor and delivery | 291 pictures at 30000/1001. Sampled cuts included frame zero, an ordinary title, adjacent cues across the frame-240 preview boundary, a gap and a final one-picture cue. The weakest decoded monitor/export comparison against Reference was 42.52 dB, above the 32 dB test threshold. The installed transport crossed the preview boundary and replayed from the beginning. A cached cue changed on edit and Undo retrieved the first range again. |
| Source render comparisons | Landscape at 30000/1001 and 25 fps, portrait at 60000/1001. Matched pre-encode samples were identical. Decoded samples stayed within mean absolute error 0.25 and maximum 16 for delivery, and 0.70 and 32 for Composited preview, in 8-bit YUV. A separate ten-picture Main10 control exercised the tone-mapped monitor and 100-nit text reference white at CRF 6. |
| Installed HDR10+ | 24 UHD60 Main10 PQ pictures using the editor's HEVC Slow CRF 20 policy. All 24 dynamic metadata associations matched independent decoding. Minimum per-picture PSNR was 65.36 dB against the unchanged 50 dB floor. The caption covered frames 0 through 11 and disappeared on frame 12. At a common 320 × 180 comparison size the SDR and PQ text bounds differed by at most one pixel. |
| Frozen export | Edited text and placement while the HDR job was running. Cancelled during segment two, changed the saved limiter and burn-in, restarted the editor, resumed, and switched projects. One accepted checkpoint was reused. The delivered caption, original output interval and original limiter came from the frozen job. |
| Audio and originals | SDR burn-in on/off both retained 466,066 presented stereo samples per channel with identical decoded AAC. The paired HDR10+/SDR fixture retained 19,200 samples per channel. Canonical PCM measured −2.5 dBTP and both decoded deliveries measured −2.7 dBTP. Original fixture hashes matched and all five final installed sessions reported zero remaining owned processes. |
| Sidecars and history | Round trips retained the exact frame indices at all 11 supported rates. Tests cover malformed input, protected destinations, canceled writes, IDs, multiline Unicode, literal angle brackets, overflow, one-step import Undo/Redo, legacy associations, restored state, lock and clipboard rules. |

The initial installed candidate `400007f` delivered all 24 HDR pictures but reused zero checkpoints. Its in-memory text-renderer version was a tuple while the persisted JSON contained an array. Normalizing the receipt at creation restored reuse without relaxing dependency or picture checks. A separate reproduction found that an ordinary authored title changed the hash of unmastered PCM. The corrected mixer keeps the original audio scene boundaries across both kinds of new text. The focused reproductions failed before these changes and passed afterwards.

Source qualification also caught a fractional-rate extra picture for legacy SDR titles. Their visibility now ends on the exclusive frame edge. An FFmpeg overlay conversion initially shifted background values outside the caption range. Keeping the original pixel format corrected this. The HDR monitor comparison initially used an incompatible SDR intensity threshold. It now converts the test threshold through the monitor transfer and measures glyph coverage separately from the PQ picture-quality gate.

For reproduction, run the caption interchange, project, rendering and command tests, then the offline regression suite with the packaged worker. On a separate development install, run `tests/windows_caption_editor.py` with the installed executable and a fresh results directory, followed by `tests/windows_checkpoint_editor.py` with the same executable, another fresh directory and `--audio-mastering --captions`. Both installed tests generate their own study and preserve it with the receipts. They use no private footage.

For the remaining audio and release gates, see the [audio follow-up](AUDIO_MASTERING.md#practical-follow-up-on-a-two-minute-edit) and the [complete roadmap](../TODO.md).
