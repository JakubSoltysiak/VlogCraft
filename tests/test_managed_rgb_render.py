"""Independent float and pre-encode tests for managed RGB curves and 3D LUTs."""
import copy
import itertools
import math
from pathlib import Path
import subprocess
import tempfile
import unittest

import numpy as np
from PIL import Image

import grading
import hdr_layers
import hdr_render
import managed_grade
from server import default_clip, default_title
from test_hdr_color import project
from test_managed_grade_render import (
    FPS, HEIGHT, MIX_LIFT, REC2020_Y, WIDTH, curve_reference, curve_vectors,
    decoded_input, float_data, graph_command, output_codes, settings, source_asset, unpack_float,
)


IDENTITY = (18, 100, 400)
CURVES = {
    'master': [28, 132, 330],
    'red': [14, 64, 510],
    'green': [8, 84, 220],
    'blue': [40, 125, 580],
}
FLOAT_ERROR = dict(atol=2e-6, rtol=3e-6)
COMPOSE_ERROR = dict(atol=2.5e-5, rtol=3e-4)


def grade(*, rgb=None, luminance=IDENTITY, lut=None, enabled=True):
    return {'version': 2, 'enabled': enabled, 'luminanceCurveNits': list(luminance),
            'rgbCurves': copy.deepcopy(rgb or {}), 'lut': copy.deepcopy(lut)}


def lut_choice(ident, strength=1, enabled=True):
    return {'id': ident, 'interpretation': 'linear-rec2020-1000-v1', 'enabled': enabled, 'strength': strength}


def node(r, g, b):
    return (.72*r + .29*g - .19*b + .18*r*g + .04,
            -.22*r + .78*g + .26*b + .17*g*b + .02,
            .18*r - .28*g + 1.24*b - .17*r*b - .05)


def embedded_cube(fn=node, size=4):
    data = np.array([fn(r/(size-1), g/(size-1), b/(size-1))
                     for b, g, r in itertools.product(range(size), repeat=3)], dtype='<f4')
    text = f'LUT_3D_SIZE {size}\n' + '\n'.join('%.9g %.9g %.9g' % tuple(row) for row in data)
    ident, asset = grading.import_cube(text, 'display-linear.cube')
    return ident, {ident: asset}, data.reshape(size, size, size, 3)


def sample_table(table, coordinates):
    size = table.shape[0]
    grids = [min(1, max(0, v)) * (size - 1) for v in coordinates]
    lower = [min(math.floor(v), size - 2) for v in grids]
    fractions = [point - base for point, base in zip(grids, lower)]
    weights = [(1 - part, part) for part in fractions]
    value = np.zeros(3, dtype=np.float64)
    for r, g, b in itertools.product(range(2), repeat=3):
        cell = table[lower[2]+b, lower[1]+g, lower[0]+r].astype(np.float64)
        value += weights[0][r] * weights[1][g] * weights[2][b] * cell
    return value


def rgb_reference(rgb, authored, table=None):
    source = np.asarray(rgb, dtype=np.float64)
    if not authored['enabled']:
        return source
    result = curve_reference(source, authored['luminanceCurveNits'])
    curves = authored['rgbCurves']
    for i, channel in enumerate(('red', 'green', 'blue')):
        for key in ('master', channel):
            if key in curves:
                v = result[..., i]
                mapped = np.interp(np.abs(v), [0, .18, 1, 4, 10], np.asarray([0, *curves[key], 1000]) / 100)
                result[..., i] = np.where(np.abs(v) >= 10, v, np.copysign(mapped, v))
    lut = authored['lut']
    if lut and lut['enabled'] and lut['strength']:
        for pixel in result.reshape(-1, 3):
            u = np.clip(pixel / 10, 0, 1)
            pixel += 10 * lut['strength'] * (sample_table(table, u) - u)
    return result


def ffmpeg(cmd, root, data=None):
    job = subprocess.run(cmd, cwd=root, input=data, capture_output=True)
    if job.returncode:
        raise AssertionError(job.stderr.decode(errors='replace'))
    return job.stdout


def raw_grade(pixels, authored, library, root, *, exposure=1, tail='', output_fmt=None):
    height, width, planes = pixels.shape
    input_fmt = 'gbrapf32le' if planes == 4 else 'gbrpf32le'
    filters = []
    chain, _ = managed_grade.append_filters(
        filters, '[0:v]null', 'grade', {'kind': 'video', 'managedGrade': authored},
        library, root, canvas=(width, height), exposure=exposure, alpha=planes == 4,
    )
    filters.append(chain + tail + '[finished]')
    return ffmpeg(['ffmpeg', '-v', 'error', '-nostdin', '-noauto_conversion_filters', '-filter_complex_threads', '2',
                   '-f', 'rawvideo', '-pixel_format', input_fmt, '-video_size', f'{width}x{height}', '-i', 'pipe:0',
                   '-filter_complex', ';'.join(filters), '-map', '[finished]', '-frames:v', '1',
                   '-pix_fmt', output_fmt or input_fmt, '-threads', '1', '-f', 'rawvideo', 'pipe:1'],
                  root, float_data(pixels))


def composed(state, root, name, first=0, last=1, *, working=True):
    cmd, script = graph_command(state, root, name, first, last)
    fmt = 'yuv420p10le' if state['output']['color']['output'] == 'hdr10' else 'yuv420p'
    if working:
        picture = script.read_text(encoding='utf8').partition(',sidedata=mode=delete')[0]
        script.write_text(picture + '[finished]\n', encoding='utf8')
        fmt = 'gbrpf32le'
    samples = ffmpeg(cmd[:cmd.index('-map') + 2] + [
        '-an', '-frames:v', str(last-first), '-fps_mode', 'passthrough',
        '-c:v', 'rawvideo', '-pix_fmt', fmt, '-threads', '1', '-f', 'rawvideo', 'pipe:1',
    ], root)
    if working:
        frames = unpack_float(samples, WIDTH, HEIGHT)
        if len(frames) != last-first:
            raise AssertionError(f'Expected {last-first} pictures, got {len(frames)}')
        return frames
    return samples


class ManagedRGBRenderTests(unittest.TestCase):
    def test_lut_tables_in_long_project_cache_paths(self):
        from project_store import io_path

        ident, _, samples = embedded_cube()
        lut = lut_choice(ident)
        with tempfile.TemporaryDirectory(dir=io_path(tempfile.gettempdir())) as folder:
            cache = Path(tempfile.gettempdir()) / Path(folder).name / ('long-project-name-' * 6) / ('preview-cache-' * 8)
            io_path(cache).mkdir(parents=True)
            cube = managed_grade._residual_cube(lut, samples, cache)
            managed_grade._append_precise_lut([], '[in]', 'grade', lut, samples,
                                              'rgb', cache, (640, 360), True)
            atlas = f'lut_{ident}_640_gbrapf32le.raw'
            self.assertGreater(len(str(cache / atlas)), 260)
            self.assertEqual({p.name for p in io_path(cache).iterdir()}, {atlas, cube})
            self.assertGreater(io_path(cache / atlas).stat().st_size, 0)
            self.assertTrue(io_path(cache / cube).read_bytes().startswith(b'LUT_3D_SIZE 4'))

    def test_strict_settings_and_embedded_integrity_in_all_enable_states(self):
        ident, library, samples = embedded_cube()
        authored = grade(rgb=CURVES, lut=lut_choice(ident))
        c = dict(kind='video', managedGrade=authored)
        self.assertEqual(managed_grade.for_clip(c), authored)
        self.assertEqual(managed_grade.validate_dependencies(c, library).tobytes(), samples.tobytes())
        self.assertTrue(managed_grade.active(c))
        for mutation in (
            {'version': 3}, {'version': True}, {'lut': {}}, {'enabled': 0},
            {'rgbCurves': {'luma': [18, 100, 400]}}, {'rgbCurves': {'red': [40, 25, 100]}},
            {'rgbCurves': {'blue': [18, 100, float('inf')]}},
            {'lut': {**lut_choice(ident), 'strength': float('nan')}},
            {'lut': {**lut_choice(ident), 'id': ident.upper()}},
            {'lut': {**lut_choice(ident, enabled=False), 'interpretation': 'camera-log'}},
        ):
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                managed_grade.for_clip({**c, 'managedGrade': {**authored, 'enabled': False, **mutation}})
        too_bright, bright, _ = embedded_cube(lambda r, g, b: (2.1, g, b), size=2)
        invalid_storage = [{}, {ident: 'entry'}, {ident: {**library[ident], 'size': 2}},
                           {ident: {**library[ident], 'data': 'invalid'}},
                           {ident: {**library[ident], 'data': bright[too_bright]['data']}}]
        cases = ((True, True, 0), (False, True, 1), (True, False, 1), (True, True, 1))
        for enabled, lut_on, strength in cases:
            clip = {**c, 'managedGrade': grade(enabled=enabled, lut=lut_choice(ident, strength, lut_on))}
            self.assertEqual(managed_grade.active(clip), bool(enabled and lut_on and strength))
            for corrupted in invalid_storage:
                with self.assertRaisesRegex(ValueError, 'remove it from the clip'):
                    managed_grade.validate_dependencies(clip, corrupted)
            clip['managedGrade']['lut']['id'] = too_bright
            with self.assertRaisesRegex(ValueError, 'samples must be within'):
                managed_grade.validate_dependencies(clip, bright)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            state = project([])
            state['tracks'] = [{'id': 'video', 'type': 'video', 'clips': [
                dict(c, id='clip', start=0, end=1/FPS, position=0, assetId='unused',
                     managedGrade=grade(lut=lut_choice(ident, 0), enabled=False))]}]
            with self.assertRaisesRegex(ValueError, 'Missing managed LUT'):
                graph_command(state, root, 'invalid-dependency', 0, 1)
            self.assertFalse(list(root.iterdir()))

    def test_float_stages_signed_and_extended_order_strength_and_exact_alpha(self):
        ident, library, table = embedded_cube(size=4)
        rng = np.random.default_rng(411)
        lattice = np.array(list(itertools.product((0, 10/3, 20/3, 10), repeat=3)))
        rgb = np.concatenate((curve_vectors(), lattice, rng.uniform(-12, 22, (127, 3)),
                              [[0, 0, 0], [1e-10, -1e-10, .000001], [1.73, 2.98, 6.29]])).astype('<f4')
        alpha = np.linspace(0, 1, len(rgb), dtype='<f4')
        alpha[0] = -0.0
        pixels = np.tile(np.column_stack((rgb, alpha)), (4, 1, 1))
        combined = grade(rgb=CURVES, luminance=MIX_LIFT, lut=lut_choice(ident, .73))
        cases = [(name, grade(rgb={name: outputs}), 1) for name, outputs in CURVES.items()]
        cases += [(f'LUT {strength:g}', grade(lut=lut_choice(ident, strength)), 1) for strength in (0, .41, 1)]
        cases.extend([('combined', combined, 1), ('combined + exposure', combined, 1.414213562373),
                      ('combined at zero LUT strength', {**combined, 'lut': lut_choice(ident, 0)}, 1),
                      ('combined with LUT bypassed', {**combined, 'lut': lut_choice(ident, enabled=False)}, 1),
                      ('LUT + exposure', grade(lut=lut_choice(ident, .7)), 1.21),
                      ('RGB + exposure', grade(rgb=CURVES), .81)])
        with tempfile.TemporaryDirectory() as folder:
            for name, authored, exposure in cases:
                with self.subTest(name=name):
                    raw = raw_grade(pixels, authored, library, Path(folder), exposure=exposure)
                    result = unpack_float(raw, len(rgb), 4, 4)[0]
                    expected = rgb_reference(rgb * np.float64(exposure), authored, table)
                    self.assertEqual(result[..., 3].tobytes(), pixels[..., 3].tobytes())
                    np.testing.assert_allclose(result[0, :, :3], expected, **FLOAT_ERROR)
                    error = np.max(np.abs(result[0, :, :3] - expected))
                    print(f'{name}: max {error:.9g} working units')
        patch = np.array([1.73, 2.98, 6.29])
        correct = rgb_reference(patch, combined, table)
        lut_first = rgb_reference(rgb_reference(patch, grade(lut=combined['lut']), table),
                                  grade(rgb=CURVES, luminance=MIX_LIFT))
        channels_first = rgb_reference(rgb_reference(patch, grade(rgb={k: v for k, v in CURVES.items()
                                                                     if k != 'master'})),
                                       grade(rgb={'master': CURVES['master']}, luminance=MIX_LIFT, lut=combined['lut']),
                                       table)
        np.testing.assert_array_less(.1, [np.max(np.abs(correct - alternate)) for alternate in (lut_first, channels_first)])

    def test_allowed_sample_limits_remain_signed_and_superwhite(self):
        ident, library, table = embedded_cube(lambda r, g, b: (-1+3*r, 2-3*g, -1+3*b), size=2)
        authored = grade(lut=lut_choice(ident))
        rgb = np.array([[0, 0, 0], [10, 10, 10], [-1, 11, 12], [3.32, 6.66, 4.93]], dtype='<f4')
        pixels = np.tile(rgb, (4, 1, 1))
        with tempfile.TemporaryDirectory() as folder:
            result = unpack_float(raw_grade(pixels, authored, library, Path(folder)), len(rgb), 4)[0]
        wanted = rgb_reference(rgb, authored, table)
        np.testing.assert_allclose(result[0], wanted, **FLOAT_ERROR)
        self.assertEqual(result[0, :3].tolist(), [[-10, 20, -10], [20, -10, 20], [-11, -9, 22]])

    def test_dense_offgrid_lut_with_sharp_cell_boundaries(self):
        rng = np.random.default_rng(451)
        patch = rng.uniform((-3, -3, -3), (13, 13, 13), size=(99, 3))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for size in (58, 65):
                def alternating(r, g, b):
                    ri, gi, bi = [round(v * (size - 1)) for v in (r, g, b)]
                    return (2 if ri % 2 else -1, 2 if gi % 2 else -1,
                            2 if (ri + gi + bi) % 2 else -1)

                cells = rng.integers(0, size - 1, (100, 3))
                crossing = np.where(cells % 2, 2/3, 1/3)
                rgb = np.concatenate((patch, 10*(cells + crossing)/(size - 1),
                                      [[.00001, .000001, -.00002], [100.01, -.004, 9.9901]])).astype('<f4')
                alpha = np.linspace(0, 1, len(rgb), dtype='<f4')
                alpha[0] = -0.0
                pixels = np.tile(np.column_stack((rgb, alpha)), (4, 1, 1))
                for name, fn in (('smooth', node), ('sharp', alternating)):
                    ident, library, table = embedded_cube(fn, size)
                    for strength in (.38, 1):
                        with self.subTest(size=size, table=name, strength=strength):
                            authored = grade(lut=lut_choice(ident, strength))
                            raw = raw_grade(pixels, authored, library, root)
                            result = unpack_float(raw, len(rgb), 4, 4)[0]
                            expected = rgb_reference(rgb, authored, table)
                            self.assertEqual(result[..., 3].tobytes(), pixels[..., 3].tobytes())
                            errors = np.abs(result[0, :, :3] - expected)
                            allowed = FLOAT_ERROR['atol'] + FLOAT_ERROR['rtol'] * np.abs(expected)
                            relative = errors / allowed
                            i, c = np.unravel_index(relative.argmax(), relative.shape)
                            print(f'{size} grid {name} {strength:g}: abs max {errors.max():.9g}, '
                                  f'{relative[i,c]:.4g} times limit on {rgb[i].tolist()} channel {c} '
                                  f'({result[0,i,c]:.9g} vs {expected[i,c]:.9g})')
                            np.testing.assert_allclose(result[0, :, :3], expected, **FLOAT_ERROR)
            self.assertEqual(len(list(root.glob('managed_*.cube'))), 4)
            self.assertEqual(len(list(root.glob('lut_*.raw'))), 2)

    def test_axis_compilation_uses_original_samples_and_double_precision(self):
        for size in (58,65):
            # Independent axes with exact flats, linear slopes and discontinuities
            # in slope. Boundary-adjacent/off-grid coordinates and extended RGB.
            def steps(r,g,b):
                return (-.25 if r<.25 else .875, g, .125 if b<.5 else 1.5)
            ident,library,table=embedded_cube(steps,size=size)
            lut=lut_choice(ident,.77)
            self.assertIsNotNone(managed_grade._axis_filter(lut,table,'rb',True))
            other=table.copy()
            other[2,3,4,0]+=1/64
            self.assertIsNone(managed_grade._axis_filter(lut,other,'rb',True))
            axis=np.arange(size)*10/(size-1)
            values=np.concatenate((axis,axis-.0123,axis+.041,[-2,12]))
            pixels=np.tile(np.stack([values,values[::-1],np.roll(values,3),values/16],axis=-1).astype('<f4'),(4,1,1))
            for strength in (.25,1):
                authored=grade(lut=lut_choice(ident,strength))
                with tempfile.TemporaryDirectory() as folder:
                    got=unpack_float(raw_grade(pixels,authored,library,Path(folder)),len(values),4,4)[0]
                    self.assertFalse(list(Path(folder).glob('*.raw')))
                expected=rgb_reference(pixels[0,:,:3],authored,table)
                np.testing.assert_allclose(got[0,:,:3],expected,**FLOAT_ERROR)
                self.assertEqual(got[...,1].tobytes(),pixels[...,1].tobytes())
                self.assertEqual(got[...,3].tobytes(),pixels[...,3].tobytes())

    def test_exact_identity_components_in_both_lut_paths(self):
        rgb = np.array([[-0.0, .37, .82], [-1, 2, 1], [.63, .14, .77], [12, 0, 2]], dtype='<f4')
        alpha = np.array([-0.0, .27, .73, 1], dtype='<f4')
        pixels = np.tile(np.column_stack((rgb, alpha)), (4, 1, 1))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for fn in (lambda r, g, b: (r, .9*g + .1*b, .95*b),
                       lambda r, g, b: (r, g, -1 if (round(b*3)+round(g*3)) % 2 else 2)):
                ident, library, table = embedded_cube(fn, size=4)
                authored = grade(lut=lut_choice(ident))
                result = unpack_float(raw_grade(pixels, authored, library, root), len(rgb), 4, 4)[0]
                self.assertEqual(result[..., 0].tobytes(), pixels[..., 0].tobytes())
                self.assertEqual(result[..., 3].tobytes(), pixels[..., 3].tobytes())
                np.testing.assert_allclose(result[0, :, :3], rgb_reference(rgb, authored, table), **FLOAT_ERROR)
            self.assertEqual(len(list(root.glob('managed_*.cube'))), 1)
            self.assertEqual(len(list(root.glob('lut_*.raw'))), 1)

    def test_precise_lut_fractional_clock_and_spatial_coverage(self):
        def sharp(r, g, b):
            return (2 if r else -1, 2 if g else -1, -1 if bool(b) ^ bool(g) else 2)

        ident, library, table = embedded_cube(sharp, size=2)
        authored = grade(lut=lut_choice(ident))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            asset = source_asset(root, 'precise-pq', (450, 476, 550))
            state = project([asset])
            state['output']['fps'] = '24000/1001'
            state['luts'] = library
            clip = state['tracks'][0]['clips'][0]
            clip.update(managedGrade=authored, opacity=.5, scale=1.04)
            target = root/'fractional.mp4'
            cmd = hdr_render.command(state, 0, 4*1001/24000, target, root)
            graph = root/'hdr_graph_fractional.txt'
            text = graph.read_text(encoding='utf8')
            self.assertIn('movie=', text)
            graph.write_text(text.partition(',sidedata=mode=delete')[0] + '[finished]\n', encoding='utf8')
            raw_path = root/'raw.nut'
            ffmpeg(cmd[:cmd.index('-map')+2] + [
                '-c:v', 'rawvideo', '-pix_fmt', 'gbrpf32le', '-threads', '1',
                '-fps_mode', 'passthrough', '-f', 'nut', '-y', str(raw_path),
            ], root)
            frames = unpack_float(ffmpeg([
                'ffmpeg', '-v', 'error', '-i', str(raw_path), '-pix_fmt', 'gbrpf32le',
                '-f', 'rawvideo', 'pipe:1',
            ], root), WIDTH, HEIGHT)
            clock = ffmpeg(['ffprobe', '-v', 'error', '-show_entries', 'packet=pts_time',
                            '-of', 'csv=p=0', str(raw_path)], root)
            self.assertEqual(clock.decode().split(), ['0.000000', '0.041708', '0.083417', '0.125125'])
            foreground = decoded_input((450, 476, 550), hdr=True)
            expected = .5 * rgb_reference(foreground, authored, table)
            np.testing.assert_allclose(frames[:, 35, 63], np.tile(expected, (4, 1)), **COMPOSE_ERROR)

    def test_exact_graph_equivalence_when_inactive_and_alongside_active_v1(self):
        ident, library, _ = embedded_cube()
        identity, other, _ = embedded_cube(lambda r, g, b: (r, g, b), size=4)
        library.update(other)
        explicit_neutral = {channel: list(IDENTITY) for channel in CURVES}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            state = project([source_asset(root, 'pq', (501, 441, 631))])
            state['luts'] = library
            clip = state['tracks'][0]['clips'][0]
            clip.update(hdrExposure=.5)
            for spatial in (False, True):
                if spatial:
                    clip.update(mask='ellipse', maskRadius=.38, scale=1.08)
                for luminance in (IDENTITY, MIX_LIFT):
                    if luminance == IDENTITY:
                        clip.pop('managedGrade', None)
                    else:
                        clip['managedGrade'] = settings(luminance)
                    cmd, script = graph_command(state, root, 'control', 0, 4)
                    graph = script.read_bytes()
                    control = composed(state, root, 'control', 0, 4)
                    cases = [grade(rgb=explicit_neutral, luminance=luminance, lut=lut) for lut in
                             (None, lut_choice(identity), lut_choice(ident, strength=0), lut_choice(ident, enabled=False))]
                    if luminance == IDENTITY:
                        cases.append(grade(rgb=CURVES, luminance=MIX_LIFT, lut=lut_choice(ident), enabled=False))
                    for authored in cases:
                        clip['managedGrade'] = authored
                        actual, script = graph_command(state, root, 'control', 0, 4)
                        self.assertEqual(actual, cmd)
                        self.assertEqual(script.read_bytes(), graph)
                        result = composed(state, root, 'control', 0, 4)
                        self.assertEqual(result.tobytes(), control.tobytes())
            self.assertFalse(list(root.glob('managed_*.cube')))

    def test_direct_spatial_coverage_background_captions_and_preencode_code_values(self):
        ident, library, table = embedded_cube()
        authored = grade(rgb=CURVES, luminance=MIX_LIFT, lut=lut_choice(ident, .6))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fg_codes, bg_codes = (516, 464, 570), (470, 512, 512)
            pq = source_asset(root, 'pq', fg_codes)
            fg = source_asset(root, 'rec709', fg_codes, hdr=False)
            bg = source_asset(root, 'bg', bg_codes)
            for camera, is_hdr in ((fg, False), (pq, True)):
                state = project([camera])
                state['luts'] = library
                state['output']['color']['sdrWhiteNits'] = 203
                clip = state['tracks'][0]['clips'][0]
                clip.update(managedGrade=authored, hdrExposure=.35)
                expected = rgb_reference(decoded_input(fg_codes, hdr=is_hdr, white=203)*2**.35, authored, table)
                direct = composed(state, root, 'direct')[0, 35, 63]
                np.testing.assert_allclose(direct, expected, **COMPOSE_ERROR)
                print(f'direct {camera["id"]}: max {np.max(np.abs(direct-expected)):.9g} working units')
                for output, hdr in (('hdr10', True), ('sdr', False)):
                    state['output']['color']['output'] = output
                    result = np.frombuffer(composed(state, root, 'preencode', working=False), dtype='<u2' if hdr else 'u1')
                    y = result[:WIDTH*HEIGHT].reshape(HEIGHT, WIDTH)
                    u, v = result[WIDTH*HEIGHT:].reshape(2, HEIGHT//2, WIDTH//2)
                    actual = np.array([y[36, 64], u[18, 32], v[18, 32]])
                    codes = output_codes(expected, hdr=hdr)
                    np.testing.assert_allclose(actual, codes, atol=2, rtol=0)
                    print(f'{camera["id"]} to {output}: codes {actual.tolist()}, max {np.max(np.abs(actual-codes)):.6f}')

            state = project([pq, bg])
            state['luts'] = library
            clip = state['tracks'][0]['clips'][0]
            clip.update(managedGrade=authored, hdrExposure=.25, opacity=.5, scale=1.04,
                        mask='rectangle', maskRadius=.30, feather=.15, contrast=1.4, saturation=.65)
            title = default_title()
            title.update(text='TEST', textLayout='caption', titleAlign='lower', fontScale=.16, captionBackground=False,
                         fadeIn=0, fadeOut=0, end=3/FPS)
            state['tracks'].insert(0, {'id': 'caption', 'name': 'Caption', 'type': 'video', 'clips': [title]})
            glyph = np.all(np.asarray(Image.open(hdr_layers.title_image(title, WIDTH, HEIGHT, root))) == 255, axis=2)
            # Compare a caption pixel whose reconstructed foreground mask is
            # exactly zero. The still decoder leaves a little transparency
            # in fully white source glyphs.
            glyph[:59] = False
            y, x = np.argwhere(glyph)[0]
            actual = composed(state, root, 'spatial', 0, 4)
            del clip['managedGrade']
            control = composed(state, root, 'ungraded', 0, 4)
            self.assertEqual(actual[0, y, x].tobytes(), control[0, y, x].tobytes())
            self.assertEqual(actual[:, 35, 2].tobytes(), control[:, 35, 2].tobytes())
            self.assertGreater(float(np.max(np.abs(actual[3, y, x] - actual[0, y, x]))), .1)
            foreground = decoded_input(fg_codes, hdr=True)
            background = decoded_input(bg_codes, hdr=True)
            brightness = REC2020_Y @ foreground
            contrasted = max(0, .18 + (brightness * 2**.25 - .18)*1.4)
            adjusted = contrasted*(1 + (foreground/brightness - 1)*.65)
            graded = rgb_reference(adjusted, authored, table)
            expected = (background + graded)/2
            np.testing.assert_allclose(actual[:, 35, 63], np.tile(expected, (4, 1)), **COMPOSE_ERROR)
            row, col = (35, 100)
            source_x = (col - (WIDTH - 1)/2) / 1.04 + (WIDTH - 1)/2
            positions = [math.floor(source_x), math.ceil(source_x)]
            distances = [abs((position + .5)/WIDTH - .5) / .30 for position in positions]
            cover = np.interp(source_x, positions, np.clip((1-np.asarray(distances))/.15, 0, 1)) * .5
            self.assertTrue(0 < cover < .5)
            feather = (1-cover)*background + cover*graded
            np.testing.assert_allclose(actual[0, row, col], feather, **COMPOSE_ERROR)
            print(f'spatial center max {np.max(np.abs(actual[:, 35, 63]-expected)):.9g}, '
                  f'feather max {np.max(np.abs(actual[0, row, col]-feather)):.9g} working units')

    def test_cut_transition_and_nested_endpoints_grade_before_mix(self):
        ident, library, table = embedded_cube()
        grade_a = grade(rgb=CURVES, luminance=MIX_LIFT, lut=lut_choice(ident, .58))
        grade_b = grade(rgb={'blue': [9, 50, 200]}, lut=lut_choice(ident, .91))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            left_codes, right_codes = (500, 459, 512), (641, 512, 578)
            left, right = source_asset(root, 'left', left_codes), source_asset(root, 'right', right_codes)
            state = project([left])
            state['assets'].append(right)
            state['luts'] = library
            outgoing = state['tracks'][0]['clips'][0]
            outgoing.update(id='left-clip', end=6/FPS, managedGrade=grade_a)
            incoming = default_clip(right, position=6/FPS)
            incoming.update(id='right-clip', start=4/FPS, end=10/FPS, managedGrade=grade_b)
            state['tracks'][0]['clips'].append(incoming)
            a = rgb_reference(decoded_input(left_codes, hdr=True), grade_a, table)
            b = rgb_reference(decoded_input(right_codes, hdr=True), grade_b, table)
            before = composed(state, root, 'cut-left', 5, 6)[0, 35, 63]
            after = composed(state, root, 'cut-right', 6, 7)[0, 35, 63]
            np.testing.assert_allclose([before, after], [a, b], **COMPOSE_ERROR)
            incoming['transitionIn'] = {'kind': 'dissolve', 'from': outgoing['id'], 'frames': 4}
            weight = np.linspace(0, 1, 4)[:, None]
            expected = (1-weight)*a + weight*b
            flat = composed(state, root, 'dissolve', 4, 8)
            np.testing.assert_allclose(flat[:, 35, 63], expected, **COMPOSE_ERROR)
            children = state['tracks']
            state['tracks'] = [{'id': 'outer', 'type': 'video', 'clips': [
                {'id': 'nest', 'kind': 'sequence', 'position': 2/FPS, 'children': children}]}]
            nested = composed(state, root, 'nested', 6, 10)
            self.assertEqual(nested.tobytes(), flat.tobytes())
            print(f'dissolve and nested: max {np.max(np.abs(nested[:, 35, 63]-expected)):.9g} working units')

    def test_preencode_codes_for_signed_saturated_and_extended_float_tiles(self):
        ident, library, table = embedded_cube()
        authored = grade(rgb=CURVES, luminance=MIX_LIFT, lut=lut_choice(ident, .78))
        points = np.float32([[0, 0, 0], [.35, .50, .21], [-.40, 2, .03], [0, 0, 110],
                             [100, 100, 100], [150, 150, 150], [1000, 1000, 1000], [3.9, .1, 1.7]])
        pixels = np.tile(np.repeat(points, 16, axis=0), (12, 1, 1))
        h, w, _ = pixels.shape
        expected = rgb_reference(points, authored, table)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for hdr, fmt, dtype in ((True, 'yuv420p10le', '<u2'), (False, 'yuv420p', 'u1')):
                state = project([])
                state['output']['color']['output'] = 'hdr10' if hdr else 'sdr'
                _, script = graph_command(state, root, 'tail', 0, 1)
                tail = script.read_text(encoding='utf8').partition(',sidedata=mode=delete')[2].strip().removesuffix('[finished]')
                raw = raw_grade(pixels, authored, library, root, tail=tail, output_fmt=fmt)
                result = np.frombuffer(raw, dtype=dtype)
                y = result[:w*h].reshape(h, w)
                u, v = result[w*h:].reshape(2, h//2, w//2)
                cols = np.arange(len(points))*16 + 8
                samples = np.stack((y[6, cols], u[3, cols//2], v[3, cols//2]), axis=1)
                codes = output_codes(expected, hdr=hdr)
                np.testing.assert_allclose(samples, codes, atol=2, rtol=0)
                print(f'{fmt} pre-encode tiles {samples.tolist()}, max {np.max(np.abs(samples-codes)):.6f} codes')
