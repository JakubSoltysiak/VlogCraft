# Explicit camera input interpretation

Technical input color on a video clip stores a versioned profile and a range override. It never writes to the source file. Rec.709 and PQ keep their previous behavior. Generic HDR flags, device names, container filenames and arbitrary look LUTs cannot select a camera transfer. A tagged HLG source needs an explicit choice of display assumptions. Legacy unqualified HLG and Samsung selections remain distinguishable on reopen.

## HLG reference display

`hlg-bt2100-1000-v1` uses BT.2020 non-constant-luminance Y′CbCr, D65 and the HLG system from [ITU-R BT.2100](https://www.itu.int/rec/R-REC-BT.2100/en). Expand the selected range and undo the matrix first. Clamp each encoded component to the nominal 0–1 domain, then apply the inverse HLG OETF. The reference OOTF uses a 1000 cd/m² ideal-black display with system gamma 1.2. If scene luminance is Y, each scene-linear component becomes 10 × component × Y^0.2 in the editor’s display-linear Rec.2020 working space. Signal 0.75 on a neutral patch is about 203 cd/m². This version does not adapt to the physical monitor or use ambient sensors.

## Samsung Log

`samsung-log-2025-v1` follows [Samsung’s Log technical specification](https://developer.samsung.com/mobile/samsung-log-video.html), using the 2025 white paper’s normalized inverse transfer, Rec.2020 primaries and D65. A [pinned copy of the manufacturer’s paper](https://github.com/thatcherfreeman/aces-transforms/blob/50b385ae3b0dfe35e8179ed57960a690a3242525/specs/Samsung%2BLog%2BWhite%2BPaper_En.pdf) gives both transfer directions and example exposure codes. Scene-linear reflectance 1 maps to the project’s SDR white. Signed toe values and scene values above one are retained. The white paper’s inverse assigns −0.05 below zero. This implementation clamps above nominal signal 1 to its published upper endpoint. The equations use the published decimal coefficients, including the small discontinuity at signal zero. This is an input normalization with an explicit exposure convention. It does not apply Samsung’s finishing look.

## Rendering and qualification boundaries

Both interpretations expand full or limited video range before transfer inversion. Auto range uses the source’s range metadata and refuses an unknown range. Technical exposure follows normalization, before the saved creative operations. Software managed Composited monitoring, paused Reference and the ordinary managed SDR, HDR10 and edited HDR10+ master share the conversion. SDR monitoring of an HDR project is a tone-mapped view. Unsupported native, checkpoint, review or packet-preserving routes cannot silently skip a camera interpretation.

The mathematical checks use generated 10-bit Y′CbCr ramp and chromatic samples and independent forward functions, including both ranges and foot/headroom. The available camera set includes conventional PQ and an ambiguously tagged recording. It provides no verified real HLG or Samsung Log capture. Real-camera and calibrated-display qualification remain separate gates.

The offline [Camera Profiles and local media guide](CAMERA_MEDIA_LIBRARY.md) covers manufacturer provenance, source evidence, asset defaults, collection rules and capture-tag privacy. A saved camera assignment and a technical input transform are independent choices.
