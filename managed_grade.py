"""Versioned per-video creative grades for display-linear Rec.2020."""
from functools import lru_cache
import hashlib
import math
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

import numpy as np

import grading
import managed_selective as selective
from project_store import io_path


FIELD = 'managedGrade'
VERSION = 1
IMPLEMENTATION = 'managed-luminance-v1'
RGB_VERSION = 2
RGB_IMPLEMENTATION = 'managed-rgb-lut-v2-tiles2'
RGB_LUT_INTERPRETATION = 'linear-rec2020-1000-v1'
KNOTS = (0, 18, 100, 400, 1000)
CHANNELS = ('master', 'red', 'green', 'blue')
IDENTITY = KNOTS[1:-1]


def validate(value):
    """Return canonical settings. Call only when the clip field is present."""
    if not isinstance(value, dict):
        raise ValueError('Invalid managed luminance curve settings')
    version = value.get('version')
    if type(version) not in (int, float) or version not in (VERSION, RGB_VERSION,3):
        raise ValueError('Unsupported managed luminance curve version')
    fields = {'version', 'enabled', 'luminanceCurveNits'}
    if version>=RGB_VERSION:
        fields.update(('rgbCurves', 'lut'))
    if version==3:fields.add('selective')
    if set(value) != fields or type(value['enabled']) is not bool:
        if version == RGB_VERSION:
            raise ValueError('Invalid managed grade settings; provide an enable state, luminance curve, RGB curves and LUT selection')
        raise ValueError('Invalid managed luminance curve settings; provide an enable state and three outputs')
    result = {'version': int(version), 'enabled': value['enabled'],
              'luminanceCurveNits': _curve_outputs(value['luminanceCurveNits'], 'luminance')}
    if version>=RGB_VERSION:
        curves = value['rgbCurves']
        if not isinstance(curves, dict) or set(curves) - set(CHANNELS):
            raise ValueError('Managed RGB curves require a Master, Red, Green or Blue channel')
        result['rgbCurves'] = {key: _curve_outputs(outputs, key) for key, outputs in curves.items()}
        result['lut'] = _lut_settings(value['lut'])
    if version==3:result['selective']=selective.validate(value['selective'])
    return result


def _curve_outputs(outputs, name):
    if not isinstance(outputs, list) or len(outputs) != 3:
        raise ValueError(f'Managed {name} curve requires three output values in cd/m²')
    for knot, output in zip(IDENTITY, outputs):
        low, high = knot / 4, min(4 * knot, KNOTS[-1])
        if type(output) not in (int, float) or not low <= output <= high or not math.isfinite(output):
            raise ValueError(f'The {knot} cd/m² curve point needs a finite output from {low:g} to {high:g} cd/m²')
    if not outputs[0] <= outputs[1] <= outputs[2]:
        raise ValueError(f'Managed {name} curve outputs must be nondecreasing from left to right')
    return list(map(float, outputs))


def _check_lut_id(ident):
    if not isinstance(ident, str) or re.fullmatch(r'[0-9a-f]{64}', ident) is None:
        raise ValueError('Invalid managed LUT ID. Select an embedded LUT or remove it from the clip.')


def _lut_settings(lut):
    if lut is None:
        return None
    if (not isinstance(lut, dict) or set(lut) != {'id', 'interpretation', 'enabled', 'strength'}
            or type(lut['enabled']) is not bool):
        raise ValueError('Invalid managed LUT settings; select a LUT, its interpretation, enable state and strength')
    _check_lut_id(lut['id'])
    if lut['interpretation'] != RGB_LUT_INTERPRETATION:
        raise ValueError('Unsupported managed LUT interpretation. Select a display-linear Rec.2020/D65 0–1000 cd/m² LUT.')
    return {**lut, 'strength': grading.validate_strength(lut['strength'])}


@lru_cache(maxsize=4)
def _validated_grid(ident, size, payload):
    samples = grading.unpack(ident, size, payload)
    if samples.min() < -1 or samples.max() > 2:
        raise ValueError('Managed LUT samples must be within −1 to 2 for the display-linear Rec.2020/D65 interpretation')
    axis = (np.arange(size) / (size - 1)).astype('<f4')
    identity = (np.all(samples[..., 0] == axis[None, None, :]),
                np.all(samples[..., 1] == axis[None, :, None]),
                np.all(samples[..., 2] == axis[:, None, None]))
    changed = tuple(plane for plane, same in zip('rgb', identity) if not same)
    if not changed:
        return samples, changed, 0

    residual = _grid_residual(samples)
    max_sample = np.max(np.abs(residual), axis=(0, 1, 2))
    neighbor_delta = sum(np.max(np.abs(np.diff(residual, axis=i)), axis=(0, 1, 2)) for i in range(3))
    # Bound coordinate error in native lut3d: it multiplies the input by an
    # FP32 grid scale, clips the result, then subtracts the cell index exactly.
    # Trilinear values are Lipschitz in the sum of the three maximum edge deltas.
    last = size - 1
    native_scale = np.float32(.1) * np.float32(last)
    half_step = (last - float(np.nextafter(np.float32(last), np.float32(0)))) / 2
    coord_error = 10 * abs(float(native_scale) - last / 10) + half_step
    # The residual sample store costs one rounding of sample magnitude M.
    # Each lerp uses two operations on its edge delta D and one on M.
    # The slack covers rounding already present in the earlier lerp endpoints.
    unit_roundoff = 2 ** -24
    error = 10 * (coord_error * neighbor_delta + unit_roundoff * (4 * max_sample + 2 * neighbor_delta)) + 1e-10
    return samples, changed, max(float(error['rgb'.index(plane)]) for plane in changed)


def _lut_details(ident, library):
    _check_lut_id(ident)
    if not isinstance(library, dict):
        raise ValueError('Invalid project LUT library. Restore the embedded LUT or remove it from the clip.')
    entry = library.get(ident)
    if entry is None:
        raise ValueError('Missing managed LUT. Restore the embedded LUT or remove it from the clip.')
    if not isinstance(entry, dict) or type(entry.get('size')) is not int or not isinstance(entry.get('data'), str):
        raise ValueError('Invalid stored managed LUT. Reimport a compatible LUT or remove it from the clip.')
    try:
        return _validated_grid(ident, entry['size'], entry['data'])
    except ValueError as exc:
        raise ValueError(f'{exc}. Reimport a compatible LUT or remove it from the clip.') from exc


def validate_lut(ident, library):
    """Validate embedded samples for this interpretation and return their unchanged FP32 grid."""
    return _lut_details(ident, library)[0]


def for_clip(clip):
    if FIELD not in clip:
        return None
    if clip.get('kind') not in ('video','image'):
        raise ValueError('Managed creative grades apply only to video and still-image clips')
    return validate(clip[FIELD])


def validate_dependencies(clip, library):
    """Require a valid selected table even when the grade or table is bypassed."""
    settings = for_clip(clip)
    lut = settings and settings.get('lut')
    return validate_lut(lut['id'], library) if lut is not None else None


def active_curve(clip):
    settings = for_clip(clip)
    if settings and settings['enabled']:
        outputs = tuple(settings['luminanceCurveNits'])
        if outputs != IDENTITY:
            return outputs
    return None


def active(clip):
    settings = for_clip(clip)
    if not settings or not settings['enabled']:
        return False
    lut = settings.get('lut')
    return (tuple(settings['luminanceCurveNits']) != IDENTITY
            or any(tuple(outputs) != IDENTITY for outputs in settings.get('rgbCurves', {}).values())
            or bool(lut and lut['enabled'] and lut['strength']) or selective.active(settings.get('selective')))


def has_rgb_work(clip, library):
    """True only for a non-identity component operation beyond the v1 curve."""
    settings = clip.get(FIELD) or {}
    if settings.get('version') not in (RGB_VERSION,3) or not settings.get('enabled'):
        return False
    if selective.active(settings.get('selective')):return True
    if any(tuple(values) != IDENTITY for values in settings.get('rgbCurves', {}).values()):
        return True
    lut = settings.get('lut')
    return bool(lut and lut['enabled'] and lut['strength'] and _lut_details(lut['id'], library)[1])


def float_filter(outputs, *, exposure=1, alpha=False):
    """Emit a straight RGB geq pass from a validated active curve."""
    # Express each segment as y = slope*x + intercept. Only the interior
    # branches divide by luminance. GEQ's registers are local to each slice.
    y = (0, *outputs, 1000)
    gain = '1'
    for i in reversed(range(1, len(KNOTS) - 1)):
        lo, hi = KNOTS[i:i + 2]
        slope = (y[i + 1] - y[i]) / (hi - lo)
        intercept = y[i] - slope * lo
        gain = f'if(lt(ld(0),{hi}),{slope!r}+({intercept!r})/ld(0),{gain})'
    gain = f'if(lte(ld(0),18),{outputs[0] / 18!r},{gain})'
    scale = f'*{exposure:.12g}' if exposure != 1 else ''
    setup = f'st(0,abs(26.27*r(X,Y)+67.80*g(X,Y)+5.93*b(X,Y)){scale});'
    expressions = [f"{plane}='{setup}{plane}(X,Y){scale}*{gain}'" for plane in 'rgb']
    if alpha:
        expressions.append("a='alpha(X,Y)'")
    return 'geq=' + ':'.join(expressions) + ':i=nearest'


def _component_expression(value, outputs):
    """Map a signed RGB component in working units, including the identity tail."""
    anchors = [output / 100 for output in (0, *outputs, 1000)]
    inputs = [knot / 100 for knot in KNOTS]
    mapped = 'ld(0)'
    for i in reversed(range(1, len(inputs) - 1)):
        slope = (anchors[i + 1] - anchors[i]) / (inputs[i + 1] - inputs[i])
        segment = f'({anchors[i]!r}+(ld(1)-{inputs[i]!r})*{slope!r})'
        mapped = f'if(lt(ld(1),{inputs[i + 1]!r}),if(lt(ld(0),0),-{segment},{segment}),{mapped})'
    return (f'st(0,{value});st(1,abs(ld(0)));'
            f'if(lte(ld(1),.18),ld(0)*{outputs[0] / 18!r},{mapped})')


def _rgb_filter(curves, exposure, alpha):
    scale = f'*{exposure:.12g}' if exposure != 1 else ''
    master = curves.get('master')
    expressions = []
    for plane, channel in zip('rgb', CHANNELS[1:]):
        value = f'{plane}(X,Y){scale}'
        if master is not None:
            value = _component_expression(value, master)
        if channel in curves:
            value = _component_expression(value, curves[channel])
        expressions.append(f"{plane}='{value}'")
    if alpha:
        expressions.append("a='alpha(X,Y)'")
    return 'geq=' + ':'.join(expressions) + ':i=nearest'


def _grid_residual(samples):
    size = len(samples)
    axis = np.arange(size) / (size - 1)
    residual = samples.astype('f8')
    residual[..., 0] -= axis[None, None, :]
    residual[..., 1] -= axis[None, :, None]
    residual[..., 2] -= axis[:, None, None]
    return residual


def _residual_cube(lut, samples, jobdir):
    """Job-local trilinear residual table. Original embedded samples stay intact."""
    ident = f"{RGB_IMPLEMENTATION}/{lut['interpretation']}/{lut['id']}/{lut['strength']!r}"
    key = hashlib.sha256(ident.encode('ascii')).hexdigest()
    path = io_path(jobdir) / f'managed_{key}.cube'
    if not path.exists():
        # Trilinear interpolation reproduces the identity coordinate, so L(u)-u
        # can be interpolated directly. This avoids quantizing a second picture
        # to a different encoding, or clipping extended working RGB.
        size = len(samples)
        residual = _grid_residual(samples)
        residual *= 10 * lut['strength']
        rows = residual.astype('<f4').reshape(-1, 3)
        temporary = None
        try:
            with NamedTemporaryFile(mode='w', encoding='ascii', dir=path.parent, delete=False,
                                    prefix='vc-lut-write-', suffix='.tmp') as file:
                temporary = Path(file.name)
                file.write(f'LUT_3D_SIZE {size}\nDOMAIN_MIN 0 0 0\nDOMAIN_MAX 10 10 10\n')
                for first in range(0, len(rows), 4096):
                    block = rows[first:first + 4096].tolist()
                    file.write(''.join('%.9g %.9g %.9g\n' % (r, g, b) for r, g, b in block))
            os.replace(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    return path.name


def _axis_filter(lut, samples, changed, alpha):
    """Compile exactly separable tables with few slope changes, without resampling.

    Check *every* original FP32 node for cross-axis contributions. In one
    dimension trilinear interpolation reduces to ordinary linear segments.
    Limit expression complexity, keeping the general precision path otherwise.
    """
    size = len(samples)
    fields = []
    for i, plane in enumerate('rgb'):
        value = f'{plane}(X,Y)'
        if plane in changed:
            grid = samples[..., i]
            line = (grid[0,0,:], grid[0,:,0], grid[:,0,0])[i]
            shape = ([1,1,size], [1,size,1], [size,1,1])[i]
            if not np.all(grid == line.reshape(shape)):
                return None
            delta = np.diff(line.astype(np.float64))
            starts = [0, *(np.flatnonzero(delta[1:] != delta[:-1]) + 1)]
            if len(starts) > 8:
                return None
            expr = ''
            for k in reversed(starts):
                slope = float(delta[k])
                segment = repr(float(line[k]))
                if slope:
                    segment += f'+(ld(1)-{k})*({slope!r})'
                expr = f'if(lt(ld(1),{end}),{segment},{expr})' if expr else segment
                end = k
            value = (f'st(0,{value});st(1,clip(ld(0),0,10)*{(size-1)/10!r});'
                     f'ld(0)+{lut["strength"]!r}*(10*({expr})-clip(ld(0),0,10))')
        fields.append(f"{plane}='{value}'")
    if alpha:
        fields.append("a='alpha(X,Y)'")
    return 'geq=' + ':'.join(fields) + ':i=nearest'


def _append_precise_lut(filters, chain, label, lut, samples, changed, jobdir, canvas, alpha):
    """Interpolate sharp LUT cells in binary64 using a scratch FP32 atlas."""
    width, height = canvas
    size = len(samples)
    rows = (size**3 + width - 1) // width
    fmt = 'gbrapf32le' if alpha else 'gbrpf32le'
    path = io_path(jobdir) / f"lut_{lut['id']}_{width}_{fmt}.raw"
    if not path.exists():
        atlas = np.zeros((4 if alpha else 3, rows * width), dtype='<f4')
        atlas[:3, :size**3] = samples.reshape(-1, 3).T[[1, 2, 0]]
        temporary = None
        try:
            with NamedTemporaryFile(mode='wb', dir=path.parent, delete=False,
                                    prefix='vc-lut-write-', suffix='.tmp') as file:
                temporary = Path(file.name)
                atlas.tofile(file)
            os.replace(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    source, lookup = label + 'Source', label + 'Lookup'
    params = 'setparams=colorspace=gbr:range=full'
    filters.append(f'{chain},{params}[{source}]')
    filters.append(f"movie={path.name}:f=rawvideo:dec_threads=1:"
                   f"format_opts='video_size={width}x{rows}\\:pixel_format={fmt}',{params}[{lookup}]")

    # Store cell fractions in registers 0..2 and the lower corner's flattened
    # index in 6. The atlas holds original samples in red-fastest order.
    setup = []
    for i, plane in enumerate('rgb'):
        setup.append(f'st({i},clip({plane}(X,Y),0,10)*{(size-1)/10!r});'
                     f'st({i+3},min(floor(ld({i})),{size-2}));st({i},ld({i})-ld({i+3}));')
    setup.append(f'st(6,ld(3)+{size}*ld(4)+{size**2}*ld(5));')
    expressions = []
    strength = lut['strength']
    for plane in 'rgb':
        value = f'{plane}(X,Y)'
        if plane in changed:
            corners = [f'{plane}(mod(ld(6)+{offset},W),{height}+floor((ld(6)+{offset})/W))'
                       for offset in (0, 1, size, size+1, size**2, size**2+1, size**2+size, size**2+size+1)]
            across = [f'lerp({corners[i]},{corners[i+1]},ld(0))' for i in range(0, 8, 2)]
            down = [f'lerp({across[i]},{across[i+1]},ld(1))' for i in range(0, 4, 2)]
            trilinear = f'lerp({down[0]},{down[1]},ld(2))'
            value = f'if(lt(Y,{height}),{"".join(setup)}{value}+{strength!r}*(10*{trilinear}-clip({value},0,10)),0)'
        expressions.append(f"{plane}='{value}'")
    if alpha:
        expressions.append("a='alpha(X,Y)'")
    return (f'[{source}][{lookup}]vstack=shortest=0,geq=' + ':'.join(expressions) +
            f':i=nearest,crop={width}:{height}:0:0')


def _append_tiled_lut(filters, chain, label, lut, samples, changed, jobdir, canvas, alpha):
    """Two bilinear lookups across original R/G planes and one binary64 B lerp."""
    width, height = canvas
    size = len(samples)
    if width < size:
        return _append_precise_lut(filters,chain,label,lut,samples,changed,jobdir,canvas,alpha)
    columns = min(width // size, size)
    rows = (size + columns - 1) // columns * size
    fmt = 'gbrapf32le' if alpha else 'gbrpf32le'
    key = hashlib.sha256(('rg-tiles-v1/' + lut['id']).encode('ascii')).hexdigest()
    path = io_path(jobdir) / f'lut_{key}_{width}_{fmt}.raw'
    if not path.exists():
        atlas = np.zeros((4 if alpha else 3, rows, width), dtype='<f4')
        for z, slab in enumerate(samples):
            x, y = z % columns * size, z // columns * size
            atlas[:3,y:y+size,x:x+size] = slab.transpose(2,0,1)[[1,2,0]]
        temp = None
        try:
            with NamedTemporaryFile(mode='wb',dir=path.parent,delete=False,prefix='vc-lut-write-',suffix='.tmp') as f:
                temp = Path(f.name)
                atlas.tofile(f)
            os.replace(temp,path)
        finally:
            if temp is not None:temp.unlink(missing_ok=True)
    params = 'setparams=colorspace=gbr:range=full'
    source, lookup, original = [label+s for s in ('Source','Lookup','Original')]
    keep = alpha or len(changed)!=3
    branches = f'split=2[{source}][{original}]' if keep else f'null[{source}]'
    filters.append(f'{chain},{params},{branches}')
    filters.append(f"movie={path.name}:f=rawvideo:dec_threads=1:"
                   f"format_opts='video_size={width}x{rows}\\:pixel_format={fmt}',{params}[{lookup}]")
    scale = repr((size-1)/10)
    setup = ''.join(f'st({i},clip({p}(X,Y),0,10)*{scale});' for i,p in enumerate('rgb'))
    setup += f'st(3,min(floor(ld(2)),{size-2}));'
    def read(plane,z):
        return f'{plane}(ld(0)+mod({z},{columns})*{size},ld(1)+{height}+floor(({z})/{columns})*{size})'
    fields=[]
    for p in 'rgb':
        v='0'
        if p in changed:
            interp=f'lerp({read(p,"ld(3)")},{read(p,"ld(3)+1")},ld(2)-ld(3))'
            v=(f'if(lt(Y,{height}),{setup}st(4,{p}(X,Y));'
               f'ld(4)+{lut["strength"]!r}*(10*{interp}-clip(ld(4),0,10)),0)')
        fields.append(f"{p}='{v}'")
    if alpha:fields.append("a='0'")
    out=f'[{source}][{lookup}]vstack=shortest=0,geq='+':'.join(fields)+f':i=bilinear,crop={width}:{height}:0:0'
    if keep:
        # Even a bilinear sample at integer X/Y can lose negative zero.
        # Bypass arithmetic for every unchanged component and the coverage plane.
        filters.append(out+f'[{label}Evaluated]')
        mapping=''.join(f'{int(p not in changed)}{i}' for i,p in enumerate('gbra' if alpha else 'gbr'))
        out=f'[{label}Evaluated][{original}]mergeplanes=0x{mapping}:format={fmt}'
    return out


def append_filters(filters, chain, label, clip, library, jobdir, *, canvas, exposure=1, alpha=False,clock='0',selection=False):
    """Append the straight-RGB stage and indicate whether it consumed the technical exposure."""
    settings = for_clip(clip)
    if not settings:
        return chain, False
    lut = settings.get('lut')
    selected = _lut_details(lut['id'], library) if lut else None
    if not settings['enabled']:
        return chain, False
    luminance = settings['luminanceCurveNits']
    if tuple(luminance) != IDENTITY:
        chain += ',' + float_filter(luminance, exposure=exposure, alpha=alpha)
        exposure = 1
        applied = True
    else:
        applied = False
    curves = {key: outputs for key, outputs in settings.get('rgbCurves', {}).items()
              if tuple(outputs) != IDENTITY}
    use_lut = bool(lut and lut['enabled'] and lut['strength'] and selected[1])
    if curves or (use_lut and exposure != 1):
        chain += ',' + _rgb_filter(curves, exposure, alpha)
        exposure = 1
        applied = True
    if use_lut:
        samples, changed, full_strength_error = selected
        if lut['strength'] * full_strength_error <= 1.95e-6:
            source, lookup, residual = (label + suffix for suffix in ('Source', 'Lookup', 'Residual'))
            cube = _residual_cube(lut, samples, jobdir)
            filters.append(f'{chain},split=2[{source}][{lookup}]')
            filters.append(f'[{lookup}]lut3d=file={cube}:interp=trilinear[{residual}]')
            # FP32 mix adds unclipped graded RGB. Unchanged RGB and the
            # straight coverage plane are copied from its first input.
            planes = sum(1 << 'gbr'.index(plane) for plane in changed)
            chain = f'[{source}][{residual}]mix=inputs=2:scale=1:planes={planes}:duration=first'
        else:
            axis = _axis_filter(lut, samples, changed, alpha)
            chain = chain + ',' + axis if axis else _append_tiled_lut(filters, chain, label, lut, samples, changed, jobdir, canvas, alpha)
        applied = True
    spec=settings.get('selective')
    if spec and (selective.active(spec) or selection):
        if exposure!=1:chain+=','+_rgb_filter({},exposure,alpha)
        chain+=','+selective.graph(spec,clock,alpha=alpha,show=selection)
        applied=True
    return chain, applied
