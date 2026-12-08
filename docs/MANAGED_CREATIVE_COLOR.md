# Managed creative color

## Version 1 luminance curve

The curve works in the existing display-linear Rec.2020/D65 compositor. The RGB planes use FP32, with one working unit equal to 100 cd/m². PQ input uses the existing display EOTF. Rec.709 input uses the display-referred ideal-black BT.1886 interpretation and retains the project's SDR reference white (80–300 cd/m², default 100). The knot positions and gain policy are VlogCraft design decisions. [ITU-R BT.2100-3](https://www.itu.int/rec/R-REC-BT.2100-3-202502-I/en) · [OpenColorIO grading semantics by encoding](https://opencolorio.readthedocs.io/en/v2.4.2/api/grading_transforms.html).

The optional clip field `managedGrade` stores the three interior outputs in order at input luminances 18, 100 and 400 cd/m². The fixed endpoints are (0, 0) and (1000, 1000) cd/m². This example lifts shadows and midtones and lowers the 400 cd/m² point.

```json
{"managedGrade":{"version":1,"enabled":true,"luminanceCurveNits":[36,150,300]}}
```

Each output must be a finite JSON number. Inclusive standalone bounds are 4.5–72, 25–400 and 100–1000 cd/m², respectively. All outputs must be nondecreasing. Invalid settings and unknown versions raise an error, including when bypassed. The field only applies to video clips. Absent, disabled and exactly identity `[18,100,400]` settings take the existing neutral path. Preview and frozen render identity for an active operation use the full authored values and the transform implementation identity.

The function `F` linearly interpolates the five knots. Given straight working RGB, use `Y = 100 × (0.2627 × R + 0.6780 × G + 0.0593 × B)` and `A = abs(Y)`, in cd/m². Multiply all three channels by the same gain.

| Luminance magnitude `A` | Gain |
| --- | --- |
| 0 through 18 | `outputAt18 / 18` |
| Above 18 and below 1000 | `F(A) / A` |
| 1000 and above | `1` |

This odd extension preserves linear RGB ratios and individual component signs up to FP32 rounding. Black stays black and signed nonblack samples at zero luminance use the same constant shadow gain as their neighbors. Gain is bounded by ¼ and 4 because interpolation between two positive input anchors makes `F(A)/A` a weighted mean of their gains. Inputs in the existing compositor's supported range leave ample margin to the FP32 maximum when multiplied by four. A luminance magnitude of 1000 cd/m² anchors the shoulder and higher luminance tail. Individual components may exceed delivery range at lower luminance.

Media interpretation, orientation and spatial reconstruction stay in their existing order. The spatial branch reconstructs premultiplied video through fitting, masks and geometry, then unpremultiplies and applies the existing exposure, reference-white, contrast and saturation calculation. The curve sees that straight RGB. The coverage plane passes through the curve exactly, and coverage mixing occurs afterward. The direct full-canvas branch applies the curve after linear-light resize and includes the existing exposure/reference-white scale before evaluating the curve. Transition endpoints are individually composed downstream of each clip grade, then blended with the existing transition weights. Titles, captions, stills and ungraded background video use their own original layer values.

## Independent numerical checks

Run `python -m unittest discover -s tests -p test_managed_grade_render.py -v` from the checkout using its normal Python and installed FFmpeg. Fixtures are deterministic generated float planes and lossless tagged video. The oracle evaluates the formulas independently in binary64, starting with the actual FP32 values or exact source code values. The test samples output directly from the production graph before encoding, and tests output conversion at its own quantization stage. The following limits apply before the first candidate measurement.

| Stage | Samples and metric | Limit |
| --- | --- | --- |
| Raw curve, FP32 RGB and alpha | Every sample of neutral ramps and signed, colored and extended-range tiles. Compare channel values and sign, gain bounds, near-zero continuity, knot/shoulder boundaries and neutral-ramp monotonicity. | 4 FP32 ULP per RGB component against correctly rounded reference. Alpha bitwise identical. The inputs have one FP32 rounding and FFmpeg evaluates the coefficient arithmetic in binary64 before one FP32 store. Four ULP cover expression ordering and the exposure/alpha stage has its separate budget below. |
| Existing technical interpretation | First frame, RGB at the center of each flat limited-range Rec.709 or PQ patch with inactive curve. White scale 203 cd/m² for Rec.709. | Rec.709 error ≤ 0.000005 working units + 0.000005 times reference magnitude. PQ error ≤ 0.000005 working units + 0.00020 times reference magnitude, covering the powered transfer's sensitivity to FP32 arithmetic at the upper end. |
| Graded working compositor | Center-patch RGB through direct, spatial and nested paths. First frame, cut-adjacent frames and each frame through the four-picture dissolve. Sample unaffected background, opaque glyph and separate half-covered video patches. | Error ≤ 0.000025 working units + 0.00030 times reference magnitude, allowing the same transfer input error followed by the curve and FP32 matte, coverage and blend stores. Unchanged background and glyph samples match the neutral graph bitwise. |
| Inactive settings | Full working frame bytes at all fixture positions for absent, disabled and identity settings. Compare graph and command construction. | Bitwise equality and identical command/graph. |
| Output conversions | Rec.2020 RGB to PQ/Rec.2020 limited-range 10-bit and the existing SDR monitor transform to BT.709 limited-range 8-bit. Sample interiors of constant 2×2-aligned patches, all three planes, including negative, saturated, PQ-peak and over-range tiles. Compare integer code values against independent transfer/matrix calculations. | Maximum absolute error 2 codes per plane before encoding. The budget permits error-diffusion dither and FP32 transfer/matrix rounding. |

The raw and patch limits measure the working or pre-encode output only. Decoded codec error and installed acceptance have separate evidence and limits.

## Output policy

HDR10 uses the existing Rec.2020 PQ inverse EOTF, nonconstant-luminance matrix and limited-range 10-bit quantization. The transfer floors nonpositive RGB components at zero. The current zimg forward calculation extends into positive headroom above the nominal 10,000 cd/m² PQ reference peak, followed by Y′CbCr quantization into the storage range. The neutral 10,000, 15,000 and 100,000 cd/m² generated patches produce luma codes 940, 977 and 1023, respectively. Code 1023 is the storage ceiling. Values beyond PQ's reference range are unsuitable for display-luminance inference. [zimg transfer implementation](https://github.com/sekrit-twc/zimg/blob/master/src/zimg/colorspace/gamma.cpp).

The SDR monitor and managed SDR export convert linear RGB to Rec.709 primaries, apply the existing Hable highlight compression with desaturation disabled, then use Rec.709 delivery tagging and limited-range 8-bit quantization. The Rec.709 delivery transfer used here floors negative RGB. Hable scales RGB using the brightest component and can leave headroom above nominal white. The same three neutral patches produce luma codes 235, 236 and 237. Matrix conversion, nonlinear transfer, gamut/range clipping, chroma sampling and integer quantization can change output hue or ratios. This curve preserves ratios in the working RGB stage. [FFmpeg Hable implementation](https://ffmpeg.org/doxygen/9.0/vf__tonemap_8c_source.html) · [zimg transfer implementation](https://github.com/sekrit-twc/zimg/blob/master/src/zimg/colorspace/gamma.cpp).

The compositor strips source picture-dependent side data before final colour conversion. Explicit project mastering and content-light declarations are user-supplied. Ordinary HDR10+ Edited Master authors new per-picture data from the final PQ pictures. Unknown mastering data stays unknown.

## Editing and route selection

Select a video with supported Rec.709 or PQ interpretation and choose Export → Color setup → Managed SDR or HDR10. Open Clip → Color grade and enable the managed curve. Enter the three output luminances using the numeric fields and use the graph to see the shadow, midtone and shoulder changes. Preview draft and Compare with saved use the same paused program picture. Apply saves the curve as one history step. Cancel discards the draft, and Reset managed curve restores the neutral defaults for this operation. The Source viewer shows the original media. Project-local grade Copy/Paste works between compatible managed video clips and copies the curve settings, leaving technical source interpretation and existing adjustments in place.

| Route or clip type | Version 1 behavior |
| --- | --- |
| Ordinary Rec.709/PQ video | Managed Reference and Composited program monitoring use the existing labelled SDR monitor transform. Browser Interactive uses labelled Composited redirection. |
| Managed software export | Ordinary SDR, HDR10 Main10 and ordinary CPU HDR10+ Edited Master consume the graded picture. |
| Managed spatial/nested video | The spatial reconstruction, flat nested children and dissolve endpoints use the same straight-RGB curve as direct video. |
| Text, captions and stills | The compositor retains these existing layers. The curve controls are scoped to video clips. |
| Unsupported source | Unknown range or aspect needs an explicit supported interpretation. Camera Log and HLG remain outside the current input profiles. |
| Unsupported monitoring and delivery | Active curves require managed software output. Legacy SDR, Native/GPU or resident preview, Preserve Original/packet copy, indexed camera, experimental native project delivery, checkpointed HDR10+, Review Video, Samsung HDR10+ and YouTube HDR refuse active settings. Restore managed output or bypass the curve to proceed. |

## Source numerical results

Seven focused tests passed on Python 3.13.14 and `9.0.2-full_build-www.gyan.dev` FFmpeg, executable SHA-256 `589e50b766d251afdf181dd664d40bd94407e200b019989fd7468c7d118a28d0`. Generated lossless source files use FFV1. The checks read the production compositor before encoding and exercise the real output quantizers separately. Times and decoded codec results belong to the separate delivery qualification.

Independent neutral expected luminances in cd/m² illustrate both signed and shoulder behavior. The reproducible oracle covers each exact anchor, its neighbors, signed perturbations and the full ramp.

| Input luminance | `[36,150,300]` | `[4.5,50,1000]` |
| ---: | ---: | ---: |
| −100 | −150 | −50 |
| 0 | 0 | 0 |
| 9 | 18 | 2.25 |
| 18 | 36 | 4.5 |
| 50 | 80.487805 | 22.256098 |
| 100 | 150 | 50 |
| 250 | 225 | 525 |
| 400 | 300 | 1000 |
| 700 | 650 | 1000 |
| 1000 | 1000 | 1000 |
| 10000 | 10000 | 10000 |

| Sample | Worst absolute error / observation |
| --- | --- |
| Straight RGBA, `[36,150,300]`, `[4.5,50,1000]` and `[72,400,1000]` | 1, 0 and 1 FP32 ULP; observed gains 0.75–2, 0.25–2.5 and 1–4. Alpha bytes exact. |
| Rec.709 at 203 cd/m² white, neutral / colored | 2.67029e−7 / 3.00324e−8 working units before curve. After reference white, exposure and curve, 2.92191e−7 / 6.96320e−8. |
| PQ colored / 10000 cd/m² patches | 6.51688e−6 / 0 working units before curve. After exposure and curve, 2.96913e−6 / 3.61376e−8. |
| Spatial feather over ungraded background | 2.19090e−6 working units; half coverage and caption boundary pass. Glyph and background samples are exact against neutral at 0.99125850 and 0.63650954 working units (each RGB channel). |
| Four-picture dissolve and its nested form | Both max 1.59661e−5 working units; both adjacent straight-cut pictures pass. |
| Pre-encode limited-range HDR10 and SDR code errors | 0.604824 and 0.640225 codes maximum over the sampled patches. |
| Inactive curves against parent `a2a7a4387fb3e9968ec3033aa7de2b979017edc6` | Identical FFmpeg commands and graph text with absent, disabled and identity settings. Each direct and masked/adjusted spatial control matched all 442,368 working bytes across four pictures when sampling the parent command with the same fixture and FP32 output tap. |

For the negative/asymmetric input `[-0.40,2,0.03]` and high-blue input `[0,0,110]`, the inspected PQ Y′/Cb/Cr codes are `[421,421,264]` and `[119,984,474]`; SDR codes are `[128,67,56]` and `[32,241,118]`. The high-blue working luminance starts at 652.3 cd/m², and the curve raises its blue component from 11,000 to about 16,863 cd/m². This covers a delivery component above the reference peak below the curve's upper luminance anchor. The curve applies the same gain to every component and leaves range limiting to the existing output path.

Retained harness findings from the first attempts. The command tap initially stopped at an input `-an` option and never reached composition. Selecting the output map fixed the tap. The first caption sample overlapped the graded layer and revealed the legacy still/title decode's tiny residual transparency at source alpha 255. The white source glyph measured about 0.9913 working units, with up to 1.5e−6 of the difference from the changed underlying layer in that comparison. The exact unchanged-caption comparison now samples an opaque source glyph over the same ungraded background in both states. The test also measures the graded foreground elsewhere and the caption boundary. No render tolerance changed.
