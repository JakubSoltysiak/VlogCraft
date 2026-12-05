# VC-AUD-011 audio mastering

## Authoring

Open the **Audio** workspace. Choose a clip and open **Audio mix** in its Clip Inspector. The Project Inspector contains the track selector and final programme controls.

| Control | Scope and operation |
| --- | --- |
| Loudness normalization | Select a clip or a track. Set a target, maximum boost and scope peak limit. Choose **Analyze**, inspect the measured and projected LUFS/dBTP, then **Apply**. The default dialogue target is −18 LUFS. A measured static gain is stored separately from manual volume. A target limited by the allowed boost, peak limit or gate has a constraint message. |
| Gentle compression | Select a clip and set threshold, ratio, attack, release, knee and optional manual makeup. Enable the process. Bypass returns to the saved legacy compressor. |
| Music ducking | In the Project Inspector select the music track and an explicit foreground track. Set depth, RMS activity threshold, attack, hold and release. Analyze, review the result and apply. The frozen envelope uses sequence sample positions. Review its points or remove it in the Inspector. Muting the foreground afterward lets the editor audition the music alone. |
| Final true-peak protection | Enable protection on the master and choose the ceiling. **Measure final mix** measures the canonical programme. The completed export reports an independent reading of decoded AAC. |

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
