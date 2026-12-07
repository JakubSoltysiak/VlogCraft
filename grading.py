"""Portable SDR .cube assets and shared RGB transforms for FFmpeg and the monitor."""
import base64
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import zlib

import numpy as np

AXIS=np.linspace(0,1,5)
BANDS=('shadows','midtones','highlights')
CHANNELS=('master','red','green','blue')
MANAGED_ERROR = ('Creative presets, curves, tonal wheels and LUTs require legacy SDR. '
                 'Clear the creative grade to use managed SDR or HDR.')


def import_cube(text, name):
    if not isinstance(text, str):
        raise ValueError('Choose a text .cube file')
    size = None
    rows = []
    domains = {'DOMAIN_MIN': [0, 0, 0], 'DOMAIN_MAX': [1, 1, 1], 'LUT_3D_INPUT_RANGE': [0, 1]}
    for line_number, line in enumerate(text.removeprefix('\ufeff').splitlines(), 1):
        words = line.partition('#')[0].split()
        if not words or words[0] == 'TITLE':
            continue
        tag = words[0]
        if tag.startswith('LUT_1D'):
            raise ValueError('Choose a 3D .cube without a 1D LUT or shaper table')
        if tag == 'LUT_3D_SIZE':
            if size is not None or len(words) != 2 or not words[1].isascii() or not words[1].isdecimal():
                raise ValueError('Expected one LUT_3D_SIZE header with a whole number')
            size = int(words[1])
            if not 2 <= size <= 65:
                raise ValueError('Choose an SDR cube with 2–65 grid points per channel')
            continue
        if tag in domains:
            try:
                domain = [float(value) for value in words[1:]]
            except ValueError as exc:
                raise ValueError(f'Invalid LUT input domain on line {line_number}') from exc
            if domain != domains[tag]:
                raise ValueError('This SDR workspace requires a 0–1 LUT input domain')
            continue
        if size is None:
            raise ValueError(f'Expected a LUT_3D_SIZE header before samples (line {line_number})')
        if len(rows) >= size**3:
            raise ValueError(f'3D LUT has more than the expected {size**3} RGB samples')
        try:
            if len(words) != 3:
                raise ValueError
            rows.append(tuple(map(float, words)))
        except ValueError as exc:
            raise ValueError(f'Expected three RGB sample values on line {line_number}') from exc
    if size is None:
        raise ValueError('Missing LUT_3D_SIZE header')
    if len(rows) != size**3:
        raise ValueError(f'Incomplete 3D LUT: expected {size**3} RGB samples, found {len(rows)}')
    # Keep finite out-of-range data unchanged in storage and clamp at the
    # established SDR evaluation stage.
    with np.errstate(over='ignore'):
        samples = np.asarray(rows, dtype='<f4')
    if not np.isfinite(samples).all():
        raise ValueError('LUT samples must be finite values within the 32-bit float range')
    raw = samples.tobytes()
    ident = hashlib.sha256(raw).hexdigest()
    return ident, {'name': Path(name).name[:150], 'size': size,
                   'data': base64.b64encode(zlib.compress(raw)).decode('ascii')}


@lru_cache(maxsize=4)
def unpack(ident, size, payload):
    if type(size) is not int or not 2 <= size <= 65:
        raise ValueError('Invalid stored LUT size')
    expected = size**3 * 12
    # Stored projects use zlib. Bound the encoded input before decoding as
    # well as the decompressed byte count.
    if not isinstance(payload, str) or len(payload) > 4 * ((expected + 65536 + 2) // 3):
        raise ValueError('Invalid stored LUT encoding size')
    decoder = zlib.decompressobj()
    try:
        raw = decoder.decompress(base64.b64decode(payload, validate=True), expected + 1)
    except (ValueError, zlib.error) as exc:
        raise ValueError('Damaged LUT encoding') from exc
    if len(raw) != expected or not decoder.eof or decoder.unused_data or hashlib.sha256(raw).hexdigest() != ident:
        raise ValueError('Damaged stored LUT')
    values = np.frombuffer(raw, dtype='<f4').reshape(size, size, size, 3)
    if not np.isfinite(values).all():
        raise ValueError('Invalid stored LUT values')
    return values


def validate_lut(ident, library):
    if ident is None or ident == '':
        return None
    if not isinstance(ident, str) or not isinstance(library, dict):
        raise ValueError('Invalid project LUT reference')
    entry = library.get(ident)
    if entry is None:
        raise ValueError('Missing project LUT. Restore the embedded LUT or remove it from the clip.')
    if not isinstance(entry, dict) or type(entry.get('size')) is not int or not isinstance(entry.get('data'), str):
        raise ValueError('Invalid stored LUT entry')
    return unpack(ident, entry['size'], entry['data'])


def validate_strength(value):
    if type(value) not in (int, float) or not 0 <= value <= 1:
        raise ValueError('LUT strength must be a number from 0 to 1 (0–100%)')
    return float(value)


def creative_active(clip):
    # An assigned LUT is part of the authored grade, including at 0%.
    return clip.get('grade', 'neutral') != 'neutral' or bool(clip.get('look') or clip.get('lutId'))


def validate(look):
    if not isinstance(look,dict) or set(look)-set(CHANNELS+BANDS):raise ValueError('Unknown color control')
    result={}
    for key,v in look.items():
        curve=key in CHANNELS
        if not isinstance(v,list) or len(v)!=(5 if curve else 2):raise ValueError('Invalid color control shape')
        if not all(type(x) in (int,float) and (-int(not curve))<=x<=1 for x in v):raise ValueError('Invalid color control value')
        if v!=(list(AXIS) if curve else [0,0]):result[key]=v
    return result


def identity_grid(size):
    b, g, r = np.meshgrid(*([np.linspace(0, 1, size)] * 3), indexing='ij')
    return np.stack((r, g, b), axis=-1)


def table(look, ident, library, strength=1):
    strength = validate_strength(strength)
    src = validate_lut(ident, library)
    return compile_table(look, src, strength)


def compile_table(look, src, strength):
    if strength == 0:
        src = None
    n=len(src) if src is not None else 33
    if src is None:
        pixels = identity_grid(n)
    elif look and n<33:
        # Preserve nonlinear curves between the input LUT's grid points.
        axis=np.linspace(0,n-1,33)
        z,y,x=np.meshgrid(axis,axis,axis,indexing='ij')
        xi,yi,zi=(np.minimum(t.astype(int),n-2) for t in (x,y,z))
        dx,dy,dz=x-xi,y-yi,z-zi
        pixels=np.zeros((*x.shape,3),dtype=float)
        for k,wz in enumerate((1-dz,dz)):
            for j,wy in enumerate((1-dy,dy)):
                for i,wx in enumerate((1-dx,dx)):
                    pixels+=src[zi+k,yi+j,xi+i]*(wx*wy*wz)[...,None]
        np.clip(pixels,0,1,out=pixels)
    else:pixels=np.clip(src,0,1).astype(float)
    if src is not None and strength != 1:
        pixels = strength * pixels + (1 - strength) * identity_grid(len(pixels))
    if any(k in look for k in BANDS):
        y=pixels@np.array([.2126,.7152,.0722])
        weights=((1-y)**2,4*y*(1-y),y*y)
        for key,weight in zip(BANDS,weights):
            x,v=look.get(key,(0,0))
            color=np.array([x,-.5*x+.8660254*v,-.5*x-.8660254*v])
            pixels+=.22*weight[...,None]*(color-color@[.2126,.7152,.0722])
    for i,key in enumerate(CHANNELS[1:]):
        if key in look:pixels[...,i]=np.interp(pixels[...,i],AXIS,look[key])
    if 'master' in look:pixels=np.interp(pixels,AXIS,look['master'])
    return np.clip(pixels,0,1).astype(np.float32)


def filter_for(clip, state, jobdir):
    look = clip.get('look', {})
    ident = clip.get('lutId')
    if not look and not ident:
        return ''
    strength = validate_strength(clip.get('lutStrength', 1))
    src = validate_lut(ident, state.get('luts', {}))
    if strength == 0:
        if not look:
            return ''
        ident = None
    key_parts = [look, ident, strength if ident else 1]
    key = hashlib.sha256(json.dumps(key_parts, sort_keys=True).encode()).hexdigest()[:24]
    path = jobdir / f'grade_{key}.cube'
    if not path.exists():
        values = compile_table(look, src, strength)
        temporary = None
        try:
            with NamedTemporaryFile(mode='w', encoding='ascii', dir=jobdir, delete=False) as file:
                temporary = Path(file.name)
                file.write(f'LUT_3D_SIZE {len(values)}\n')
                # Preserve the historical text precision and row order. Write a bounded
                # block per call instead of passing every RGB row through the file wrapper.
                rows = values.reshape(-1, 3)
                for first in range(0, len(rows), 4096):
                    block = rows[first:first + 4096].tolist()
                    file.write(''.join('%.7f %.7f %.7f\n' % (r, g, b) for r, g, b in block))
            os.replace(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    return f',lut3d=file={path.name}:interp=trilinear'
