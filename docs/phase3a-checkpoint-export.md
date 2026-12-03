# Restartable Edited HDR10+ master

The editor's **HDR10+ — Edited Master** workflow has a **Save verified checkpoints for resume** option. It uses UHD60, HEVC Main10 Rec.2020/PQ, x265 Slow CRF 20, the saved 60 Mb/s setting and complete static HDR declarations. Cancel stops the active job. **Resume Export** uses the frozen job snapshot and the same output destination after an editor restart, including when a different project is open. An existing output requires confirmation before replacement.

For an excerpt, enable **Export a picture range** and enter the first and last picture numbers, both inclusive and zero-based. For example, 57694 through 57820 selects 127 pictures. The command-line tool expresses the same interval as `--frames 57694 57821` with an exclusive upper bound. The range is saved with the job. Reopening the dialog starts a new selection.

The default grid is 120 pictures anchored at each original picture scene. Picture transitions and managed effects retain their authored render clock. A compatible neutral camera on the qualified optional Windows GPU runtime uses the existing indexed source route. Its source PTS/DTS are checked independently and every raster hash is compared to the managed reference. A camera that cannot use this route and other supported effects use the managed render graph. The 600-picture grid is available through the qualification tool and has a separate identity.

Each checkpoint begins with an independently decodable closed HEVC IDR and contains a complete integer per-picture Y/U/V squared-error receipt against canonical 10-bit input. If any picture falls below 50 dB at Slow CRF 20, the coordinator retries the whole checkpoint once with full-picture ROI `qoffset=-1/10`. It reuses that slot's attested Main10 raster, checks that the effective reconstruction changed, requires the full HEVC configuration to match, and applies the same all-picture floor. If either the repair or an integrity check fails, the coordinator keeps the diagnostics and stops before master publication.

## Code and upstream behavior

| Upstream source | Mechanism and adaptation |
|---|---|
| FFmpeg `946fcce07b6dcd0331c8cc609192aeff5e1924f8` | `addroi_filter_frame` appends ROI frame side data and forwards the unchanged raster. `libx265_encode_set_roi` requires adaptive quantization, expands the ROI onto 8×8 or 16×16 blocks, and scales the value by the Main10 QP range of 63. Studio inserts this filter only after a below-floor encoding and checks the warning stream for skipped ROI. Both paths retain the same nominal CRF and preset. [Gyan 9.0.2 source pin](https://github.com/GyanD/codexffmpeg/releases/tag/9.0.2) · [Filter](https://github.com/FFmpeg/FFmpeg/blob/946fcce07b6dcd0331c8cc609192aeff5e1924f8/libavfilter/vf_addroi.c#L90) · [Wrapper](https://github.com/FFmpeg/FFmpeg/blob/946fcce07b6dcd0331c8cc609192aeff5e1924f8/libavcodec/libx265.c#L588) |
| MulticoreWare x265 `116b87573ed0cec20b75ccacd5641bf06f6e57bd`, Gyan README version `4.3-45-g116b875` | Default parameters enable AQ. `Encoder::encode` copies the input picture offsets to owned frame data before lookahead. `LookaheadTLD::calcAdaptiveQuantFrame` applies supplied offsets to the block AQ calculations. The requested normalized value corresponds to a −6.3 offset before x265's block rate-control decisions. The policy checks changed decoded hashes and the independent 50 dB verdict. [Defaults](https://github.com/Multicorewareinc/x265/blob/116b87573ed0cec20b75ccacd5641bf06f6e57bd/source/common/param.cpp#L276) · [Picture ownership](https://github.com/Multicorewareinc/x265/blob/116b87573ed0cec20b75ccacd5641bf06f6e57bd/source/encoder/encoder.cpp#L1669) · [AQ application](https://github.com/Multicorewareinc/x265/blob/116b87573ed0cec20b75ccacd5641bf06f6e57bd/source/encoder/slicetype.cpp#L590) |
| Win32 `CreateFileW` | The production Windows coordinator holds read handles that share only read access to pinned inputs and the staged video files through their use. The checkpoint store also retains an exclusive lease for the run. [Windows file sharing](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew#parameters) |

Studio uses the installed FFmpeg command-line interface. The referenced FFmpeg files carry LGPL-2.1-or-later headers. Gyan's packaged GPL build ships its GPLv3 license, and x265 is offered under GPLv2 or a commercial license. The checkpoint implementation uses these APIs without incorporating their source code. [FFmpeg licensing and build options](https://github.com/FFmpeg/FFmpeg/blob/946fcce07b6dcd0331c8cc609192aeff5e1924f8/LICENSE.md) · [x265 license](https://github.com/Multicorewareinc/x265/blob/116b87573ed0cec20b75ccacd5641bf06f6e57bd/COPYING)

## Checkpoint and final proof

The local profile stores reusable artifacts under `export-checkpoints/slots/<recipe SHA-256>/`. The recipe binds the original scene and picture range, source identity and bytes, picture recipe, encoder context, dependency and tool identities, checkpoint grid and repair policy. The candidate artifact is named for its digest and synced before publishing the verified receipt. Interrupted or rejected attempts remain diagnostic records. Changing a soundtrack changes the PCM recipe without invalidating picture proofs for unchanged video. Historical benchmark stores retain their own schemas, fingerprints and qualification commands.

On Windows, the store, frozen job records and scratch catalog use explicit extended paths for file operations. The export path shown in Studio and used in receipt identities keeps its conventional spelling. The long-store regression commits a slot and reopens its artifact, delivery receipt and job snapshot in a fresh process with `LongPathsEnabled=0`. It also checks conversion of drive and UNC paths. The actual write-and-reopen test used local NTFS.

The coordinator copies and hashes each accepted video into its owned assembly scratch, then verifies each staged digest again under the Windows read leases it holds through mux and final verification. It checks stream configuration and the exact presentation and decode clocks. Assembly renders original PCM across the requested range with existing scene/resampler history, encodes one AAC track, and verifies its priming, packet timing and endpoint. The PCM recipe captures contributors and crossfade envelopes from the same virtual audio clips the renderer consumes throughout each original scene, including scene prefix and tail outside the requested range. Title slots include the font bytes they use.

HDR10+ authoring verifies each carried picture against the metadata assigned to its presentation index. A further continuous final decode checks every joined picture against its isolated proof. The delivery's content-addressed receipt binds the final digest, verification scopes, repairs, all-audio endpoint and each accepted slot. The output MP4 becomes authoritative at the editor job's verified publication point.

The dependency fingerprint reads the executed module's code object from the PyInstaller loader in packaged builds and compiles source bytes in a checkout. It normalizes checkout filenames and includes Python and dependency identities. The authoring scope includes the Python adapter and any native statistics DLL. [PyInstaller 6.22.3 PYZ loader](https://github.com/pyinstaller/pyinstaller/blob/v6.22.3/PyInstaller/loader/pyimod02_importers.py#L438)

The coordinator runs one video encoder at a time. UHD120-picture scratch for the canonical Main10 raster can reach 2,985,984,000 bytes. UHD600-picture scratch can reach 14,929,920,000 bytes. Keep additional local space for verified checkpoint artifacts, staged copies, original PCM and simultaneous static, fragmented and authored MP4 files. The [matched standalone study](phase3a-quality-context.md) measured repair video sizes of 2.69× and 3.11× their base encodes, with repair encode time of 214.843 s versus 158.254 s for 120 pictures and 9.665 s versus 7.660 s for seven pictures. Those results characterize the saved standalone contexts.

## Isolated local qualification

Use a copy of the saved project with linked source media intact. The pinned project file declares schema version 4. The editor validates and normalizes it on admission. Keep each trial's profile, server and output separate from the daily installation. The optional runtime directory contains the project export worker, its matching shared FFmpeg DLLs and the native HDR statistics DLL. The tool calls the same export API used by the editor.

```powershell
python benchmarks/phase3a_checkpoint_job.py serve $ProjectCopy $Profile --runtime $Runtime
```

In another terminal:

```powershell
python benchmarks/phase3a_checkpoint_job.py start $Output --frames 57694 57821
python benchmarks/phase3a_checkpoint_job.py status
python benchmarks/phase3a_checkpoint_job.py cancel
```

The returned start/status job ID identifies the frozen snapshot. To exercise incomplete work, let the first repair commit and cancel while the second repair encoder is active. To exercise publication gating on a separate attempt, resume and cancel during active HDR10+ analysis after both checkpoint receipts exist. Stop the previous local server after its job has drained and launch `serve` again with the same profile.

```powershell
python benchmarks/phase3a_checkpoint_job.py resume $JobId
python benchmarks/phase3a_checkpoint_job.py watch
python benchmarks/phase3a_checkpoint_job.py verify $Profile $Output
```

The standalone verifier reconstructs each final picture's HDR10+ statistics with the Python reference, reads the encoded record for that picture's PTS and compares the values. For independent audio qualification append `--original-pcm $OriginalWave --original-pcm-sha256 $OriginalPcmSha` to `verify`. The digest covers the complete WAV sample payload. The verifier extracts the original stereo range, encodes it with the pinned AAC settings and compares priming, packet hashes, presented sample hashes and the endpoint with the delivered audio. This additional encode runs only when the verifier receives the reference WAV.

For a matched cold encode comparison, use a fresh profile and output and append `--prepared-camera` to `start`. The qualification mode checks the original PTS/DTS against the independent source decoder, extracts one prepared managed Main10 raster at that source context, and feeds the same file to the base encoder and any bounded repair. Compare each slot's canonical picture hashes, source clock, base and repaired packet and decode hashes, minimum scores, complete codec configuration and wall time through publication against the indexed control. The editor continues to use the indexed route on admitted cameras.

Look for one reused checkpoint after interrupting the second repair and two after interrupting final authoring. The quality receipt should show original ranges `[57694, 57814)` and `[57814, 57821)`, the 65 and six rejected base pictures and the passing bounded repairs. Use a fresh destination and profile for a matched cold run. A separate verified reopen of the unchanged output uses `start --overwrite` for that same original range. Full-project syntax is `start $Output` without `--frames`. The full master is a separate long-running deliverable.
