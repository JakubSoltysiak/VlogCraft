"""Independent numeric fixtures for the managed creative luminance curve."""
import copy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import numpy as np
from PIL import Image

import hdr_layers
import hdr_render
import managed_grade
from test_hdr_color import project
from server import default_clip, default_title, probe


WIDTH, HEIGHT, FPS = 128, 72, 24
ANCHORS = (0, 18, 100, 400, 1000)
MIX_LIFT = (36, 150, 300)
MIX_LOWER = (4.5, 50, 1000)
MAX_GAIN = (72, 400, 1000)
REC2020_Y = np.array([.2627, .6780, .0593])
REC709_Y = np.array([.2126, .7152, .0722])
TO_2020 = np.array([[.627403896, .329283038, .043313066],
                    [.069097289, .919540395, .011362316],
                    [.016391439, .088013308, .895595253]])


def settings(outputs=MIX_LIFT, *, enabled=True):
    return {'version': 1, 'enabled': enabled, 'luminanceCurveNits': list(outputs)}


def curve_reference(rgb, outputs):
    straight = np.asarray(rgb, dtype=np.float64)
    luminance = np.abs(straight @ REC2020_Y) * 100
    mapped = np.interp(luminance, ANCHORS, [0, *outputs, 1000])
    gain = np.ones(luminance.shape)
    np.divide(mapped, luminance, where=(luminance > 18) & (luminance < 1000), out=gain)
    gain = np.where(luminance <= 18, outputs[0] / 18, gain)
    return straight * gain[..., None]


def pq_signal(nits):
    # zimg uses the positive-domain equation above the nominal PQ reference peak.
    positive = np.maximum(0, np.asarray(nits, dtype=np.float64))
    linear = (positive / 10000) ** (2610 / 16384)
    signal = ((3424 / 4096 + 2413 / 128 * linear) / (1 + 2392 / 128 * linear)) ** (2523 / 32)
    return np.where(positive > 0, signal, 0)


def pq_nits(signal):
    power = np.maximum(0, np.asarray(signal, dtype=np.float64)) ** (32 / 2523)
    return 10000 * (np.maximum(0, power - 3424 / 4096) / (2413 / 128 - 2392 / 128 * power)) ** (16384 / 2610)


def matrix_codes(signal, weights, depth):
    y = signal @ weights
    scale = 2 ** (depth - 8)
    cb = (signal[..., 2] - y) / (2 * (1 - weights[2]))
    cr = (signal[..., 0] - y) / (2 * (1 - weights[0]))
    return np.stack((16 + 219 * y, 128 + 224 * cb, 128 + 224 * cr), axis=-1) * scale


def decoded_input(codes, *, hdr, white=100):
    y, cb, cr = (np.asarray(codes) - [64, 512, 512]) / [876, 896, 896]
    weights = REC2020_Y if hdr else REC709_Y
    r, b = y + 2 * (1 - weights[0]) * cr, y + 2 * (1 - weights[2]) * cb
    g = (y - weights[0] * r - weights[2] * b) / weights[1]
    if hdr:
        return pq_nits([r, g, b]) / 100
    return (np.maximum([r, g, b], 0) ** 2.4) @ TO_2020.T * (white / 100)


def hable(x):
    return (x * (.15 * x + .05) + .004) / (x * (.15 * x + .50) + .06) - (.02 / .30)


def output_codes(rgb, *, hdr):
    rgb = np.asarray(rgb, dtype=np.float64)
    if hdr:
        return np.clip(matrix_codes(pq_signal(rgb * 100), REC2020_Y, 10), 0, 1023)
    rgb709 = rgb @ np.linalg.inv(TO_2020).T
    peak = np.maximum(np.max(rgb709, axis=-1), .000001)
    mapped = np.maximum(0, rgb709 * (hable(peak) / (peak * hable(100)))[..., None])
    return np.clip(matrix_codes(mapped ** (1 / 2.4), REC709_Y, 8), 0, 255)


def run(cmd, *, data=None):
    job = subprocess.run(cmd, input=data, capture_output=True)
    if job.returncode:
        raise AssertionError(job.stderr.decode(errors='replace'))
    return job.stdout


def float_data(pixels):
    order = [1, 2, 0, 3] if pixels.shape[-1] == 4 else [1, 2, 0]
    return pixels[..., order].transpose(2, 0, 1).astype('<f4').tobytes()


def unpack_float(data, width, height, planes=3):
    order = [2, 0, 1, 3] if planes == 4 else [2, 0, 1]
    return np.frombuffer(data, dtype='<f4').reshape(-1, planes, height, width).transpose(0, 2, 3, 1)[..., order]


def filter_float(pixels, graph, output_format):
    height, width, planes = pixels.shape
    input_format = 'gbrapf32le' if planes == 4 else 'gbrpf32le'
    return run(['ffmpeg', '-v', 'error', '-nostdin', '-noauto_conversion_filters', '-filter_threads', '2',
                '-f', 'rawvideo', '-pixel_format', input_format, '-video_size', f'{width}x{height}', '-i', 'pipe:0',
                '-vf', graph, '-frames:v', '1', '-pix_fmt', output_format, '-threads', '1',
                '-f', 'rawvideo', 'pipe:1'], data=float_data(pixels))


def source_asset(root, name, codes, *, hdr=True):
    path = root / (name + '.mkv')
    primary, transfer, matrix = ('bt2020', 'smpte2084', 'bt2020nc') if hdr else ('bt709', 'bt709', 'bt709')
    parameters = f'setsar=1,setparams=range=limited:color_primaries={primary}:color_trc={transfer}:colorspace={matrix}'
    data = np.broadcast_to(np.array(codes, dtype='<u2')[:, None, None], (3, HEIGHT, WIDTH)).tobytes()
    run(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pixel_format', 'yuv444p10le',
         '-video_size', f'{WIDTH}x{HEIGHT}', '-framerate', str(FPS), '-i', 'pipe:0', '-vf', parameters,
         '-c:v', 'ffv1', '-g', '1', '-threads', '1', str(path)], data=data * 12)
    return dict(id=name, kind='video', name=name, path=str(path), **probe(path))


def graph_command(state, root, name, first, last):
    target = root / (name + '.mp4')
    cmd = hdr_render.command(state, first / FPS, last / FPS, target, root)
    return cmd, root / ('hdr_graph_' + name + '.txt')


def working_frames(state, root, name, first=0, last=1):
    cmd, script = graph_command(state, root, name, first, last)
    # Sample the original managed graph at finished working RGB before side-data
    # stripping and output conversion. Input, timing and layer logic are unchanged.
    original = script.read_text(encoding='utf8')
    picture = original[:original.index(',sidedata=mode=delete')]
    script.write_text(picture + '[finished]\n', encoding='utf8')
    samples = run(cmd[:cmd.index('-map') + 2] + ['-an', '-frames:v', str(last - first), '-fps_mode', 'passthrough',
                  '-c:v', 'rawvideo', '-pix_fmt', 'gbrpf32le', '-threads', '1', '-f', 'rawvideo', 'pipe:1'])
    frames = unpack_float(samples, WIDTH, HEIGHT)
    if len(frames) != last - first:
        raise AssertionError(f'Expected {last - first} pictures, got {len(frames)}')
    return frames


def curve_vectors():
    above = np.array([18, 100, 400, 1000, 10000], dtype=np.float64) / 100
    edges = np.concatenate((above - .000001, above, above + .000001))
    n = np.concatenate((np.linspace(-20, 20, 301), -edges, edges, [0, 1e-10, -.00002, 13, 110, 150]))
    neutrals = np.repeat(n[:, None], 3, axis=1)
    signed = [[.678, -.2627 + perturb, 0] for perturb in (-1e-6, -1e-8, 0, 1e-8, 1e-6)]
    colors = [[1.8, .03, -.01], [0, 0, 110], [70, -.7, .3], [-2, 1, 7], [-8, -8, .1]]
    vectors = np.concatenate((neutrals, signed, colors)).astype('<f4')
    return vectors


class ManagedCurveValidationTests(unittest.TestCase):
    def test_strict_settings_and_exact_active_predicate(self):
        c = {'kind': 'video'}
        self.assertFalse(managed_grade.active(c))
        for value in (settings(ANCHORS[1:-1]), settings(enabled=False)):
            self.assertFalse(managed_grade.active({**c, 'managedGrade': value}))
        tiny = settings([np.nextafter(18., 19.).item(), 100, 400])
        clip = {**c, 'managedGrade': json.loads(json.dumps(tiny))}
        self.assertTrue(managed_grade.active(clip))
        self.assertEqual(managed_grade.for_clip(clip), tiny)
        for invalid in (None, {}, settings([18, 100]), settings([True, 100, 400]), settings(['18', 100, 400]),
                        settings([18, float('nan'), 400]), settings([18, 100, float('inf')]), settings([4, 100, 400]),
                        settings([18, 401, 500]), settings([18, 100, 1001]), settings([48, 25, 400]),
                        {**settings(), 'enabled': 1}, {**settings(), 'version': True},
                        {**settings(enabled=False), 'version': 2}, {**settings(), 'extra': []}):
            with self.subTest(value=invalid), self.assertRaisesRegex(ValueError, 'curve'):
                managed_grade.active({**c, 'managedGrade': invalid})
        for kind in ('image', 'title', 'audio', 'sequence'):
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, 'only to video'):
                managed_grade.active({'kind': kind, 'managedGrade': settings(enabled=False)})
        self.assertEqual(managed_grade.validate(settings([4.5, 25, 100]))['luminanceCurveNits'], [4.5, 25, 100])
        self.assertEqual(managed_grade.validate(settings([72, 400, 1000]))['luminanceCurveNits'], [72, 400, 1000])


class ManagedCurveWorkingTests(unittest.TestCase):
    def test_signed_float_vectors_and_alpha(self):
        rgb = curve_vectors()
        alpha = np.linspace(0, 1, len(rgb), dtype='<f4')
        tile = np.tile(np.column_stack((rgb, alpha)), (4, 1, 1))
        for outputs in (MIX_LIFT, MIX_LOWER, MAX_GAIN):
            with self.subTest(outputs=outputs):
                data = filter_float(tile, managed_grade.float_filter(outputs, alpha=True), 'gbrapf32le')
                got = unpack_float(data, len(rgb), 4, 4)[0]
                expected = curve_reference(tile[..., :3], outputs).astype('<f4')
                self.assertTrue(np.all(np.isfinite(got)))
                self.assertEqual(got[..., 3].tobytes(), tile[..., 3].tobytes())
                ulp = np.testing.assert_array_max_ulp(got[..., :3], expected, maxulp=4)
                self.assertEqual(np.sign(got[..., :3]).tobytes(), np.sign(expected).tobytes())
                mask = rgb != 0
                measured_gain = got[0, :, :3][mask].astype('f8') / rgb[mask]
                self.assertTrue(np.all((measured_gain >= .25 - 2e-7) & (measured_gain <= 4 + 3e-7)))
                neutral_ramp = got[0, :301, 0]
                self.assertTrue(np.all(np.diff(neutral_ramp) >= 0))
                print(f'raw {outputs}: max {np.max(ulp):g} ULP, gain {measured_gain.min():.7g} to {measured_gain.max():.7g}')

    def test_existing_transfer_decode_and_full_canvas_gain(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fixtures = [('white709', (940, 512, 512), False), ('color709', (380, 392, 698), False),
                        ('colorpq', (418, 361, 665), True), ('peakpq', (940, 512, 512), True)]
            for name, codes, hdr in fixtures:
                with self.subTest(name=name):
                    state = project([source_asset(root, name, codes, hdr=hdr)])
                    state['output']['color']['sdrWhiteNits'] = 203
                    c = state['tracks'][0]['clips'][0]
                    expected = decoded_input(codes, hdr=hdr, white=203)
                    ungraded = working_frames(state, root, name + '-input')[0, 35, 63]
                    np.testing.assert_allclose(ungraded, expected, rtol=2e-4 if hdr else 5e-6, atol=5e-6)
                    c.update(managedGrade=settings(), hdrExposure=.5)
                    graded = working_frames(state, root, name + '-active')[0, 35, 63]
                    mapped = curve_reference(expected * 2 ** .5, MIX_LIFT)
                    np.testing.assert_allclose(graded, mapped, rtol=3e-4, atol=2.5e-5)
                    print(f'{name}: transfer max {np.max(np.abs(ungraded - expected)):.9g}, '
                          f'graded max {np.max(np.abs(graded - mapped)):.9g} working units')

    def test_neutral_graph_and_working_output_exact(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            state = project([source_asset(root, 'neutral', (500, 377, 620))])
            c = state['tracks'][0]['clips'][0]
            cmd, script = graph_command(state, root, 'control', 0, 4)
            graph = script.read_bytes()
            control = working_frames(state, root, 'control', 0, 4)
            for neutral in (settings(enabled=False), settings(ANCHORS[1:-1])):
                c['managedGrade'] = neutral
                current, script = graph_command(state, root, 'control', 0, 4)
                self.assertEqual(current, cmd)
                self.assertEqual(script.read_bytes(), graph)
                self.assertEqual(working_frames(state, root, 'control', 0, 4).tobytes(), control.tobytes())
            self.assertNotIn('geq=', graph.decode())
            c.update(grade='warm', managedGrade=settings())
            with self.assertRaisesRegex(ValueError, 'Clear the creative grade'):
                graph_command(state, root, 'legacy', 0, 4)
            c['grade'] = 'neutral'
            with self.assertRaisesRegex(ValueError, 'ordinary managed rendering'):
                hdr_render.command(state, 0, 4 / FPS, root / 'camera.mp4', root, camera_context=0)

    def test_spatial_coverage_background_and_caption(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fg_codes, bg_codes = (516, 464, 570), (470, 512, 512)
            fg, bg = source_asset(root, 'foreground', fg_codes), source_asset(root, 'background', bg_codes)
            state = project([fg, bg])
            c = state['tracks'][0]['clips'][0]
            c.update(managedGrade=settings(), opacity=.5, mask='rectangle', maskRadius=.30, feather=.15,
                     hdrExposure=.25, contrast=1.4, saturation=.65)
            title = default_title()
            title.update(text='TEST', textLayout='caption', titleAlign='lower', fontScale=.16, captionBackground=False,
                         fadeIn=0, fadeOut=0, end=3 / FPS)
            state['tracks'].insert(0, {'id': 'caption', 'name': 'Caption', 'type': 'video', 'clips': [title]})
            raster = np.asarray(Image.open(hdr_layers.title_image(title, WIDTH, HEIGHT, root)))
            glyph = np.all(raster == 255, axis=2)
            # The existing title decode leaves tiny residual transparency even
            # at source alpha 255. Use an opaque glyph above the ungraded
            # background so the underlying picture is controlled in both runs.
            glyph[:58] = False
            y, x = np.argwhere(glyph)[0]
            foreground = decoded_input(fg_codes, hdr=True)
            background = decoded_input(bg_codes, hdr=True)
            old_y = REC2020_Y @ foreground
            adjusted_y = max(0, .18 + (old_y * 2 ** .25 - .18) * 1.4)
            adjusted = adjusted_y * (1 + (foreground / old_y - 1) * .65)
            graded_fg = curve_reference(adjusted, MIX_LIFT)
            control = copy.deepcopy(state)
            del control['tracks'][1]['clips'][0]['managedGrade']
            base = working_frames(control, root, 'neutral-compose', 0, 4)
            render = working_frames(state, root, 'graded-compose', 0, 4)
            self.assertEqual(render[0, y, x].tobytes(), base[0, y, x].tobytes())
            self.assertEqual(render[0, 35, 2].tobytes(), base[0, 35, 2].tobytes())
            np.testing.assert_allclose(render[0, 35, 2], background, rtol=3e-4, atol=2.5e-5)
            for unchanged in (render[0, y, x], render[0, 35, 2]):
                self.assertGreater(float(np.max(np.abs(curve_reference(unchanged, MIX_LIFT) - unchanged))), .1)
            wanted = (background + graded_fg) / 2
            np.testing.assert_allclose(render[:, 35, 63], np.tile(wanted, (4, 1)), rtol=3e-4, atol=2.5e-5)
            self.assertGreater(float(np.max(np.abs(render[3, y, x] - render[0, y, x]))), .1)
            # Include a mask feather sample close to the right edge, where coverage is neither zero nor one.
            row, col = 35, 99
            distance = max(abs((col + .5) / WIDTH - .5), abs((row + .5) / HEIGHT - .5)) / .30
            coverage = .5 * np.clip((1 - distance) / .15, 0, 1)
            self.assertGreater(coverage, 0)
            self.assertLess(coverage, .5)
            feather = (1 - coverage) * background + coverage * graded_fg
            np.testing.assert_allclose(render[0, row, col], feather, rtol=3e-4, atol=2.5e-5)
            print(f'coverage RGB max {np.max(np.abs(render[0, row, col] - feather)):.9g}; '
                  f'unchanged caption {render[0, y, x].tolist()} and background {render[0, 35, 2].tolist()}')

    def test_cut_dissolve_and_flattened_nested_grade(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            left_codes, right_codes = (500, 512, 512), (641, 512, 512)
            left, right = source_asset(root, 'left', left_codes), source_asset(root, 'right', right_codes)
            state = project([left])
            state['assets'].append(right)
            outgoing = state['tracks'][0]['clips'][0]
            outgoing.update(id='left-clip', end=6 / FPS, managedGrade=settings(MIX_LOWER))
            incoming = default_clip(right, position=6 / FPS)
            incoming.update(id='right-clip', start=4 / FPS, end=10 / FPS)
            state['tracks'][0]['clips'].append(incoming)
            a = curve_reference(decoded_input(left_codes, hdr=True), MIX_LOWER)
            b = decoded_input(right_codes, hdr=True)
            before = working_frames(state, root, 'cut-left', 5, 6)[0, 35, 63]
            after = working_frames(state, root, 'cut-right', 6, 7)[0, 35, 63]
            np.testing.assert_allclose([before, after], [a, b], rtol=3e-4, atol=2.5e-5)
            incoming['transitionIn'] = {'kind': 'dissolve', 'from': outgoing['id'], 'frames': 4}
            output = working_frames(state, root, 'dissolve', 4, 8)
            weights = np.linspace(0, 1, 4)[:, None]
            expected = (1 - weights) * a + weights * b
            np.testing.assert_allclose(output[:, 35, 63], expected, rtol=3e-4, atol=2.5e-5)
            children = state['tracks']
            state['tracks'] = [{'id': 'outer', 'type': 'video', 'clips': [
                {'id': 'nest', 'kind': 'sequence', 'position': 2 / FPS, 'children': children}]}]
            nested = working_frames(state, root, 'nested', 6, 10)
            np.testing.assert_allclose(nested[:, 35, 63], expected, rtol=3e-4, atol=2.5e-5)
            print(f'dissolve max {np.max(np.abs(output[:, 35, 63] - expected)):.9g}; '
                  f'nested max {np.max(np.abs(nested[:, 35, 63] - expected)):.9g} working units')

    def test_pq_and_sdr_preencode_clipping(self):
        points = np.float32([[0, 0, 0], [.35, .50, .21], [-.40, 2, .03], [0, 0, 110],
                             [100, 100, 100], [150, 150, 150], [1000, 1000, 1000]])
        pixels = np.tile(np.repeat(points, 16, axis=0), (12, 1, 1))
        w, h = pixels.shape[1], pixels.shape[0]
        grade = managed_grade.float_filter(MIX_LOWER)
        for hdr, fmt, dtype in ((True, 'yuv420p10le', '<u2'), (False, 'yuv420p', 'u1')):
            with self.subTest(hdr=hdr):
                with tempfile.TemporaryDirectory() as folder:
                    state = project([])
                    state['output']['color']['output'] = 'hdr10' if hdr else 'sdr'
                    _, script = graph_command(state, Path(folder), 'tail', 0, 1)
                    tail = script.read_text(encoding='utf8').partition(',sidedata=mode=delete,')[2]
                    conversion = tail.strip().removesuffix('[finished]')
                result = np.frombuffer(filter_float(pixels, grade + ',' + conversion, fmt), dtype=dtype)
                y = result[:w*h].reshape(h, w)
                u, v = result[w*h:].reshape(2, h//2, w//2)
                cols = np.arange(len(points)) * 16 + 8
                samples = np.stack((y[6, cols], u[3, cols//2], v[3, cols//2]), axis=1)
                expected = output_codes(curve_reference(points, MIX_LOWER), hdr=hdr)
                np.testing.assert_allclose(samples, expected, atol=2, rtol=0)
                if hdr:
                    self.assertLessEqual(abs(int(samples[4, 0]) - 940), 1)
                    self.assertGreater(samples[5, 0], 940)
                    self.assertEqual(samples[6, 0], 1023)
                print(f'{fmt} pre-encode samples {samples.tolist()}, max {np.max(np.abs(samples - expected)):.6f} codes')
