# Camera profiles and local media

## Import and organize

**Link files** opens the Windows multi-file picker. Explorer drops of ordinary filesystem files or folders also link to those originals. A library asset keeps its identity when moved between bins. If that path becomes unavailable, use **Relink** on the asset and select a compatible replacement. VlogCraft checks timeline out-points and required audio before reconnecting it.

**Copy, folder or phone** lets you link an entire folder or create copies in a chosen destination. Folder imports recurse through ordinary subfolders and skip unsupported file extensions. Local copies display byte progress in the library. Cancellation leaves completed imports in the project and removes the partial file. An interrupted process cleans up its own staged partial files at the next project open. A complete copy interrupted just before registration remains available at the destination for linking.

For a USB phone listed under **This PC**, choose **USB phone / Explorer** and a permanent local destination. Unlock the phone and select its USB file-transfer mode. Copy the desired items from the phone's media folder in Explorer. Explorer owns progress, cancellation and reconnection for MTP. Then choose the local copies in Studio or drag them in from the destination. A virtual phone location cannot act as a persistent file link. This workflow needs only the USB data connection and Windows Explorer.

**Organize** creates bins and smart collections and moves the visible selection among bins. Ctrl-click or Ctrl-Space extends the selection. View filters combine with each other and with the current smart collection using AND. Search matches every entered word across the asset name and shown media attributes. Sorting and combined filters persist with the project. **Clear** returns to All media and import order. Deleting a bin or smart collection leaves its media assets and timeline references intact. An empty smart rule includes all library media.

## Camera Profiles and Metadata

**Camera Profiles** searches local manufacturer and model names, model identifiers, lenses and modes. Favorite profiles appear first in the profile selectors. The bundled Galaxy S25 Ultra entry lists its five camera modules, the documented 4K and 8K modes, slow motion, 10-bit HDR, Samsung Log, stabilization and microphone options. Each capability cites its manufacturer source and revision or access date. A source may document a capability across regions or camera versions while leaving exact per-lens, per-rate and firmware pairings unspecified.

Create a local camera by entering its manufacturer and model. The JSON editor can add lenses, mode aliases, facts and source references. Save edits as new revisions. Import and export use the same validated `vlogcraft.camera-profile/1` JSON format. The supplied profile file shows the structure and optional raster/rate signatures for later models. The registry stores immutable user revisions and favorites in each product channel's editor data directory. Project assignments retain a profile ID, version and selected names, so an unavailable or revised description does not erase the saved assignment.

Select one or more assets and open **Metadata**. FFprobe container and primary stream data and still-image EXIF are read locally. Camera matching uses exact embedded names or documented aliases. Model-only evidence, competing candidates and conflicts are visible. A known camera and a matching raster/rate are clues about a recording mode. A specific embedded mode tag is a distinct observation. Focal length and aperture stay as captured evidence when a physical lens cannot be confirmed.

The inspector shows the encoded raster, derived orientation, aspect, exact nominal and average rates, codec/profile, bit depth, chroma and color tags, optional HDR side data and audio properties. **Read original metadata** updates legacy assets and samples up to 384 video packets for timestamp cadence. One-tick timestamp variation can reflect quantization. Uniform first packets cannot establish an unchecked remainder. Changes in file size or recorded modification time require relinking. Reading metadata does not change saved raster, timing or interpretation.

**Apply interpretation** can record a camera, lens or mode assignment and an optional independent technical input default. New timeline placements use an explicit default. Select **Also change existing unlocked timeline clips** to apply the input interpretation to established uses in the same project edit. Undo, Redo and recovery include the result. HLG uses the named 1000-nit reference-display interpretation. Samsung Log requires a confirmed capture setting and the separately versioned technical transform. The controls link to the current managed color contract and do not infer a color transfer or lens correction from the device. **Match sequence to source** proposes display dimensions and a supported rate from the actual asset and updates the ordinary export defaults after approval.

The local readout can include GPS, capture date, camera identifiers and owner fields. The app extracts the listed fields from recognized container tags and available EXIF. Camera vendor blocks and proprietary tags that the shipped tools cannot decode remain unknown.

## Export privacy

MP4 delivery defaults to **Strip capture tags**. The final mux disables automatic source tag and chapter inheritance. It leaves compressed picture and audio data, timestamps, color and HDR signalling on their existing render and mux paths.

**Retain from the sole source** uses the one source asset referenced by the timeline. **Copy from a selected source** chooses one asset used in a mixed timeline. The export freezes the choice and recognized values at submission. VlogCraft writes supported, unambiguous fields using MP4 metadata keys for capture date, make, model, serial, software, owner, lens ID and valid ISO 6709 GPS coordinates. Unknown, unsupported and conflicting values are omitted. Receiving players differ in which keys they display. The policy controls capture tags in the container. Scene pixels, sound and original camera data inside preserved compressed video may convey identity or location independently.

These policies apply to ordinary MP4, CPU-authored HDR10+ and the packet-preserving HDR10+ route. Checkpoint and experimental GPU delivery apply the Strip policy. Review MP4s always strip capture tags. Ordinary export jobs report the effective policy and number of fields written.

## Verification

`tests/test_media_library.py` exercises the versioned registry, recognized and conflicting evidence, EXIF, media organization persistence, the cancellable worker, and actual MP4 tags. Generated strip, retain and copy exports compare compressed packet hashes and timestamps. Source hashes are checked separately.

`tests/windows_camera_library.py` is the installed offline qualification entry point. Development build 3 used synthetic tagged files, native Windows file and folder dialogs, an isolated editor data directory and real editor controls. It exercised copy cancellation with a 1,536 MiB sparse fixture, mixed-media batch correction, organization, camera settings and relinking after reopen. The ordinary MP4 Strip, Retain and Copy tests inspected actual tags and compared encoded packet hashes and timestamps. All originals stayed byte-identical.

The profile search result appeared in 75 ms and the metadata read completed visibly in 257 ms. The interval from native copy-picker confirmation through cancellation was 980 ms. Each is a single installed observation on the disposable fixture. The retained Windows path-identity failure reproduced against the previous candidate and passed after the fix. Folder-dialog and export polling harness retries also remain in the receipt. Every attempt released its owned processes.

Phone staging exercised local copies of generated media using the explicit Explorer handoff workflow. A connected MTP device remains a separate physical check. [Installed setup, passed checks and retained attempts](benchmarks/responsive-camera-library.json).

`tests/windows_camera_identity.py` opened a saved extended 8.3 path in installed Development build 4. The native picker reused the original identity through both Windows path spellings. Relink preserved the original asset, clip and profile assignment after the source moved. During the privacy export the live project saved a second profile revision and switched to Strip. The export kept the frozen Retain choice and wrote the four expected fields.

That full arm failed its picture count. The synthetic file contains eight pictures and slightly longer audio on each of 36 nine-tick clips. Both the parent and build 4 delivered 288 picture packets with 35 double-length packet durations at clip joins. On the exact frozen project the bounded held-picture correction produced 324 contiguous pictures at 30000/1001. Independent raw-frame checks verified the held picture, normal cut, leading gap and transparent layer. The installed qualification keeps the nine-tick assertion and offers a separate aligned-picture control. [Installed identity, privacy and matched picture results](benchmarks/responsive-camera-identity.json).

Installed Development build 5 completed the original nine-tick test. The delivered MP4 contained 324 pictures with contiguous rational timestamps and the four frozen capture fields. Both native spellings reused the saved identity, relink preserved the original assignment, and the synthetic original remained byte-identical. Both editor sessions released their owned processes. [Build 5 installed result](benchmarks/responsive-camera-identity.json).

Legacy opaque SDR picture pulls that start after a known video end use one source tick of seek margin and the existing decode preroll. On the eight-picture fixture the split and unsplit images match at 0.5×, 1× and 2× for the paused picture, preview and final graphs. A tail-only pull requires a recorded time base and a seek value that remains inside the stream at demuxer precision. Preview ranges that use the held picture have their own cache recipe. [Tail-only raw-picture checks](benchmarks/responsive-camera-identity.json).

[Camera Profiles recording modes](images/windows-camera/camera-profiles.png) · [Metadata and explicit interpretation](images/windows-camera/media-metadata.png) · [Saved smart collection in the Media Library](images/windows-camera/media-library.png).
