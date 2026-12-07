from copy import deepcopy
from itertools import product
from pathlib import Path
import json
import tempfile
import unittest

import numpy as np
from PIL import Image

import grading
import checkpoint_export
import export_jobs
import hdr10plus_export
import hdr10plus_master
import hdr_render
import mixed_export
import native_plan
import native_project_plan
from original_timeline_audio import render_pcm, verify_aac
import preview_dependencies
from programme_dependencies import recipe
import render_engine
import server
import timing
from hdr10plus_bitstream import probe_streams
from test_caption_rendering import caption, pictures, raster, run
from test_hdr_color import CONTRACT


LOOK = {
    'red': [.03, .14, .67, .55, .95],
    'green': [0, .24, .43, .80, 1],
    'blue': [.02, .16, .51, .73, .96],
    'master': [.02, .20, .51, .78, .96],
    'midtones': [.24, -.17],
}
PATCHES = [(79, 156, 31), (166, 54, 117), (48, 120, 196)]
TABLE_ATOL = .008
RGB_ATOL = 8


def affine(rgb):
    r, g, b = rgb
    return np.array([.18 + .55*b, .12 + .65*r, .20 + .50*g])


def cube_for(transform, size=2):
    axis = np.linspace(0, 1, size)
    samples = [transform((r, g, b)) for b, g, r in product(axis, repeat=3)]
    return f'LUT_3D_SIZE {size}\n' + '\n'.join(' '.join(map(str, sample)) for sample in samples)


def exact_grade(rgb, strength):
    """Evaluate the affine LUT and creative steps without a compiled grid."""
    def curve(channel, value):
        x = min(1., max(0., value)) * 4
        point = min(int(x), 3)
        a, b = LOOK[channel][point:point+2]
        return a + (b-a) * (x-point)

    color = (1-strength)*rgb + strength*affine(rgb)
    r, g, b = color
    luminance = .2126*r + .7152*g + .0722*b
    x, y = LOOK['midtones']
    wheel = (x, -x/2+.8660254*y, -x/2-.8660254*y)
    wheel_luminance = sum(channel*weight for channel, weight in zip(wheel, (.2126, .7152, .0722)))
    weight = .22*4*luminance*(1-luminance)
    corrected = (value + weight*(offset-wheel_luminance) for value, offset in zip(color, wheel))
    return np.array([curve('master', curve(channel, value))
                     for channel, value in zip(('red', 'green', 'blue'), corrected)])


def sample_compiled(values, rgb):
    size = len(values)
    scaled = rgb * (size-1)
    start = np.minimum(scaled.astype(int), size-2)
    fraction = scaled-start
    result = np.zeros(3)
    for offset in product((0, 1), repeat=3):
        weights = [delta if up else 1-delta for up, delta in zip(offset, fraction)]
        r, g, b = start + offset
        result += np.prod(weights) * values[b, g, r]
    return result


class GradeTests(unittest.TestCase):
    def setUp(self):
        rows = [f'{b} {g} {r}' for b in (0, 1) for g in (0, 1) for r in (0, 1)]
        self.cube = 'LUT_3D_SIZE 2\n' + '\n'.join(rows)

    def test_grids_curves_and_wheels(self):
        ident, entry = grading.import_cube(self.cube, 'swap.cube')
        lib = {ident: entry}
        transform = grading.table({'master': [0, .1, .8, .9, 1]}, ident, lib)
        self.assertEqual(len(transform), 33)
        np.testing.assert_allclose(transform[0, 0, 16], [0, 0, .8], atol=.001)
        balanced = grading.table({'midtones': [1, 0]}, None, {})
        self.assertGreater(balanced[16, 16, 16, 0], balanced[16, 16, 16, 1] + .2)
        for invalid in (self.cube[:-4], self.cube.replace('0 0 0','nan 0 0'), 'DOMAIN_MIN -1 -1 -1\n' + self.cube):
            with self.assertRaises(ValueError):
                grading.import_cube(invalid, 'invalid.cube')

    def test_strength_blends_before_nonmonotonic_curves_and_wheels(self):
        ident, entry = grading.import_cube(cube_for(affine), 'affine.cube')
        library = {ident: entry}
        self.assertEqual(grading.validate(LOOK), LOOK)
        np.testing.assert_array_equal(grading.table(LOOK, ident, library), grading.table(LOOK, ident, library, 1))
        np.testing.assert_array_equal(grading.table(LOOK, ident, library, 0), grading.table(LOOK, None, {}))
        self.assertGreater(np.max(np.abs(grading.table(LOOK, ident, library, 0)-grading.table({}, None, {}))), .1)
        for strength in (0, .5, 1):
            values = grading.table(LOOK, ident, library, strength)
            for patch in PATCHES:
                rgb = np.asarray(patch) / 255
                with self.subTest(strength=strength, rgb=patch):
                    np.testing.assert_allclose(sample_compiled(values, rgb), exact_grade(rgb, strength),
                                               atol=TABLE_ATOL, rtol=0)

    def test_identity_gray_ramp_and_legacy_out_of_range_samples(self):
        ident, entry = grading.import_cube(cube_for(lambda rgb: rgb), 'identity.cube')
        library = {ident: entry}
        for strength in (0, .5, 1):
            values = grading.table({}, ident, library, strength)
            measured = np.array([sample_compiled(values, np.full(3, x)) for x in np.linspace(0, 1, 257)])
            np.testing.assert_allclose(measured, np.repeat(np.linspace(0, 1, 257)[:, None], 3, axis=1),
                                       atol=1e-7, rtol=0)
            self.assertTrue(np.all(np.diff(measured, axis=0) > 0))
        ident, entry = grading.import_cube(cube_for(lambda rgb: (rgb[0]*2-.5, *rgb[1:])), 'extended.cube')
        library = {ident: entry}
        raw = grading.validate_lut(ident, library)
        self.assertEqual(raw[0, 0, 0, 0], -.5)
        self.assertEqual(raw[0, 0, 1, 0], 1.5)
        np.testing.assert_array_equal(grading.table({}, ident, library)[0, 0, :, 0], [0, 1])
        curve = {'green': [0, .12, .5, .75, 1]}
        # With another stage, small legacy LUTs were expanded before clipping.
        self.assertEqual(grading.table(curve, ident, library)[0, 0, 12, 0], .25)

    def test_invalid_assets_and_strength_fail_with_existing_artifacts_and_at_zero(self):
        ident, entry = grading.import_cube(self.cube, 'swap.cube')
        for value in (True, '0.5', None, float('nan'), float('inf'), -.01, 1.01):
            with self.subTest(strength=value), self.assertRaisesRegex(ValueError, 'strength'):
                grading.table({}, ident, {ident: entry}, value)
        malformed = [
            ('LUT_1D_SIZE 2\n'+self.cube, '1D LUT or shaper'),
            ('LUT_3D_INPUT_RANGE -1 1\n'+self.cube, '0–1 LUT input domain'),
            (self.cube+'\n1 1 1', 'more than'),
            (self.cube.replace('0 0 0', '1e100 0 0'), 'finite'),
            (self.cube.replace('0 0 0', 'what 0 0'), 'three RGB'),
            (self.cube.rsplit('\n', 1)[0], 'expected 8 RGB samples, found 7'),
        ]
        for invalid, message in malformed:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                grading.import_cube(invalid, 'invalid.cube')
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            clip = {'lutId': ident, 'lutStrength': .5}
            result = grading.filter_for(clip, {'luts': {ident: entry}}, root)
            self.assertIn('interp=trilinear', result)
            self.assertEqual(len(list(root.glob('grade_*.cube'))), 1)
            graded = dict(clip, look=LOOK)
            expression = grading.filter_for(graded, {'luts': {ident: entry}}, root)
            actual = root / expression.split('file=', 1)[1].split(':', 1)[0]
            values = grading.table(LOOK, ident, {ident: entry}, .5)
            expected = root / 'historical.cube'
            with expected.open('w', encoding='ascii') as handle:
                handle.write(f'LUT_3D_SIZE {len(values)}\n')
                np.savetxt(handle, values.reshape(-1, 3), fmt='%.7f')
            self.assertEqual(expected.read_bytes(), actual.read_bytes())
            for strength in (0, .5):
                clip['lutStrength'] = strength
                with self.assertRaisesRegex(ValueError, 'Missing project LUT'):
                    grading.filter_for(clip, {'luts': {}}, root)
                with self.assertRaisesRegex(ValueError, 'Damaged LUT encoding'):
                    grading.filter_for(clip, {'luts': {ident: {**entry, 'data': '??'}}}, root)
            clip['lutStrength'] = 0
            self.assertEqual(grading.filter_for(clip, {'luts': {ident: entry}}, root), '')

    def test_embedded_lut_project_reopen_and_ffmpeg_reference(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / 'red.png'
            Image.new('RGB', (96, 64), (180, 40, 15)).save(source)
            a = dict(id='a'*32, kind='image', name=source.name, path=str(source), size=source.stat().st_size, **server.probe(source))
            s = server.default_state()
            s['output'].update(width=96, height=64, fps=24)
            s['assets'] = [a]
            ident, entry = grading.import_cube(self.cube, 'swap.cube')
            s['luts'] = {ident: entry}
            clip = server.default_clip(a)
            clip.update(lutId=ident, end=.25)
            s['tracks'][1]['clips'] = [clip]
            stored = json.loads(json.dumps(timing.encode(s)))
            server.validate_document(stored)
            reopened = timing.decode(stored)
            frame = root / 'reference.png'
            render_engine._run(render_engine.segment_command(reopened, 0, 1/24, frame, root, 'frame'), str(root))
            pixel = np.array(Image.open(frame).convert('RGB'))[32, 48].astype(int)
            np.testing.assert_allclose(pixel, [15, 40, 180], atol=8)

    def test_matched_reference_composited_and_exports_with_unchanged_caption_audio(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            rate, width, height, end = timing.rate(24), 320, 180, 8
            source = root/'patches.png'
            pixels = np.empty((height, width, 3), dtype=np.uint8)
            centers = []
            for index, rgb in enumerate(PATCHES):
                first, last = index*width//3, (index+1)*width//3
                pixels[:90, first:last] = rgb
                centers.append((first+last)//2)
            pixels[90:] = np.linspace(5, 245, width).round().astype(np.uint8)[None, :, None]
            Image.fromarray(pixels).save(source)
            audio = root/'tone.wav'
            run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'sine=f=613:r=44100:d=1', audio], root)
            state = server.default_state()
            state['output'].update(width=width, height=height, fps=str(rate), preset='ultrafast', crf=12)
            photo = {'id': 'photo', 'kind': 'image', 'path': str(source), 'name': source.name, **server.probe(source)}
            tone = {'id': 'tone', 'kind': 'audio', 'path': str(audio), 'name': audio.name, **server.probe(audio)}
            picture, sound = server.default_clip(photo), server.default_clip(tone)
            picture['end'] = sound['end'] = float(end/rate)
            sound.update(fadeIn=.025, fadeOut=.07, pan=.12)
            cue = caption('cue', 1, 4, rate, 'Color test')
            state['assets'] = [photo, tone]
            state['tracks'] = [
                {'id': 'captions', 'type': 'video', 'role': 'captions', 'clips': [cue]},
                {'id': 'video', 'type': 'video', 'clips': [picture]},
                {'id': 'audio', 'type': 'audio', 'clips': [sound]},
            ]
            ident, entry = grading.import_cube(cube_for(affine), 'affine.cube')
            state['luts'] = {ident: entry}
            bypass = deepcopy(state)
            sound_recipe = recipe(state)
            picture.update(look=LOOK, lutId=ident, lutStrength=.5)
            frozen = deepcopy(state)
            receipt = export_jobs.start(root, frozen, root/'half.mp4', {}, {'status': 'queued'})
            job = root/'export-jobs'/receipt['job_id']
            picture['lutStrength'] = 1
            entry['data'] = 'edited after enqueue'
            stored = json.loads((job/'project.json').read_bytes())
            self.assertEqual(stored, frozen)
            self.assertEqual(stored['tracks'][1]['clips'][0]['lutStrength'], .5)
            self.assertNotEqual(stored['luts'][ident]['data'], entry['data'])
            self.assertEqual(sound_recipe, recipe(stored))

            samples = timing.sample_at(end, rate)
            ungraded, pcm_orig, delivered_orig = None, None, None
            for label, strength in [('bypass', None), ('zero', 0), ('half', .5), ('full', 1)]:
                project = deepcopy(bypass if strength is None else stored)
                if strength is not None:
                    project['tracks'][1]['clips'][0]['lutStrength'] = strength
                work = root/f'{label}-work'
                work.mkdir()
                if strength == 1:
                    # The prior saved format must produce the exact same pixels.
                    old = deepcopy(project)
                    del old['tracks'][1]['clips'][0]['lutStrength']
                    np.testing.assert_array_equal(raster(old, 2, 3, work, 'final'),
                                                   raster(project, 2, 3, work, 'final'))
                reference = np.concatenate([raster(project, frame, frame+1, work, 'frame')
                                            for frame in (0, 2, 4)])
                _, projected = preview_dependencies.project(project, 0, end, width)
                exact = raster(projected, 0, end, work, 'preview')
                np.testing.assert_array_equal(exact[[0, 2, 4]], reference)
                ref_png = work/'reference.png'
                run(render_engine.segment_command(project, 2/float(rate), 3/float(rate),
                                                  ref_png, work, 'frame'), work)
                with Image.open(ref_png) as image:
                    rgb = np.asarray(image.convert('RGB'))
                if strength is not None:
                    expected = np.array([exact_grade(np.asarray(patch)/255, strength)*255 for patch in PATCHES])
                    np.testing.assert_allclose(rgb[40, centers], expected, atol=RGB_ATOL, rtol=0)

                preview, delivery = root/f'{label}-preview.mp4', root/f'{label}.mp4'
                render_engine.render_range(projected, 0, float(end/rate), preview, work, 'preview', picture_only=True)
                render_engine.render(project, delivery, work)
                for path, patch_tolerance, mean_tolerance in ((preview, 6, .9), (delivery, 3, .3)):
                    decoded = pictures(path, width, height)
                    self.assertEqual(len(decoded), end)
                    differences = np.abs(decoded.astype(np.int16)-exact.astype(np.int16))
                    self.assertLessEqual(float(differences.mean()), mean_tolerance)
                    for x in centers:
                        self.assertLessEqual(int(differences[:, 40*width+x].max()), patch_tolerance)
                        cb = width*height + 20*width//2+x//2
                        cr = cb+width*height//4
                        self.assertLessEqual(int(differences[:, [cb, cr]].max()), patch_tolerance)
                self.assertGreater(int(np.max(np.abs(exact[2].astype(int)-exact[0]))), 24)
                np.testing.assert_array_equal(exact[0], exact[4])
                pcm = render_pcm(project, 0, end, work/'audit.wav', work, run, lambda: False)
                info = probe_streams(delivery)['streams'][1]
                delivered = verify_aac(delivery, info, samples, work/'audio-delivered.wav', run, lambda: False)
                self.assertEqual(pcm['samples_per_channel'], samples)
                self.assertEqual(delivered['audio_endpoint_samples'], samples)
                self.assertEqual(recipe(project), sound_recipe)
                if strength is None:
                    ungraded, pcm_orig, delivered_orig = exact, pcm['pcm_sha256'], delivered
                else:
                    self.assertGreater(int(np.max(np.abs(exact[0].astype(int)-ungraded[0]))), 12)
                    self.assertEqual(pcm['pcm_sha256'], pcm_orig)
                    self.assertEqual(delivered, delivered_orig)

    def test_alpha_edge_stays_transparent_under_grade(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root/'alpha.png'
            pixels = np.empty((64, 96, 4), dtype=np.uint8)
            pixels[:, :, :3] = PATCHES[0]
            pixels[:, :32, 3], pixels[:, 32:64, 3], pixels[:, 64:, 3] = 255, 128, 0
            Image.fromarray(pixels).save(source)
            photo = {'id': 'photo', 'kind': 'image', 'path': str(source), 'name': source.name, **server.probe(source)}
            project = server.default_state()
            project['output'].update(width=96, height=64, fps=24)
            project['assets'] = [photo]
            clip = server.default_clip(photo)
            project['tracks'][1]['clips'] = [clip]
            ident, entry = grading.import_cube(cube_for(affine), 'alpha.cube')
            project['luts'] = {ident: entry}
            outputs = []
            for strength in (None, .5):
                if strength is not None:
                    clip.update(lutId=ident, lutStrength=strength, look=LOOK)
                target = root/f'alpha-{strength}.png'
                run(render_engine.segment_command(project, 0, 1/24, target, root, 'frame'), root)
                with Image.open(target) as image:
                    outputs.append(np.asarray(image.convert('RGB'))[32, [16, 48, 80]].astype(int))
            before, after = outputs
            np.testing.assert_array_equal(before[2], after[2])
            self.assertGreater(np.max(np.abs(after[0]-before[0])), 16)
            np.testing.assert_allclose(after[1], (after[0]+after[2])/2, atol=4, rtol=0)

    def test_preview_identity_binds_only_relevant_strength_and_embedded_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root/'source.png'
            source.write_bytes(b'picture identity')
            photo = {'id': 'photo', 'kind': 'image', 'path': str(source), 'name': source.name}
            state = server.default_state()
            state['output'].update(width=320, height=180, fps=24)
            state['assets'] = [photo]
            clip = server.default_clip(photo)
            clip.update(end=1, position=16)
            state['tracks'][1]['clips'] = [clip]
            ident, entry = grading.import_cube(self.cube, 'swap.cube')
            state['luts'] = {ident: entry}
            clip['lutId'] = ident
            old, _ = preview_dependencies.project(state, 384, 408, 320)
            unrelated, _ = preview_dependencies.project(state, 0, 192, 320)
            clip['lutStrength'] = 1
            self.assertEqual(preview_dependencies.project(state, 384, 408, 320)[0], old)
            clip['lutStrength'] = 0
            affected, frozen = preview_dependencies.project(state, 384, 408, 320)
            self.assertNotEqual(affected, old)
            entry['data'] = 'corrupt'
            self.assertNotEqual(preview_dependencies.project(state, 384, 408, 320)[0], affected)
            self.assertEqual(preview_dependencies.project(state, 0, 192, 320)[0], unrelated)
            self.assertIn(ident, frozen['luts'])
            self.assertNotEqual(frozen['luts'][ident]['data'], entry['data'])

    def test_creative_processing_admission_including_zero_strength(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            state = server.default_state()
            state['output'].update(width=3840, height=2160, fps=60, encoder='libx265', preset='slow',
                                   crf=20, bitrate=60)
            photo = {'id': 'camera', 'kind': 'video', 'path': str(root/'camera.mp4'), 'name': 'camera.mp4',
                     'duration': .4, 'codec': 'h264', 'pixelFormat': 'yuv420p', 'width': 3840, 'height': 2160,
                     'colorPrimaries': 'bt709', 'colorTransfer': 'bt709', 'colorSpace': 'bt709',
                     'colorRange': 'tv', 'sampleAspectRatio': '1:1'}
            clip = server.default_clip(photo)
            state['assets'] = [photo]
            state['tracks'][1]['clips'] = [clip]
            ident, entry = grading.import_cube(self.cube, 'swap.cube')
            state['luts'] = {ident: entry}
            clip.update(lutId=ident, lutStrength=0)
            with self.assertRaisesRegex(native_plan.Unsupported, 'Composited playback'):
                native_plan.compile_plan(state)
            with self.assertRaisesRegex(ValueError, 'preservation cannot apply effects'):
                hdr10plus_export.timeline_source(state)
            for mode in ('sdr', 'hdr10'):
                state['output']['color'] = {**CONTRACT, 'output': mode}
                with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, 'Clear the creative grade'):
                    render_engine.segment_command(state, 0, .4, root/'ref.png', root, 'frame')
                with self.assertRaisesRegex(native_plan.Unsupported, 'Clear the creative grade'):
                    native_plan.compile_plan(state)
            for route in (hdr10plus_master.preflight, checkpoint_export.preflight,
                          lambda state: mixed_export.compile_mixed(state, root),
                          lambda state: native_project_plan.compile_project(state, root)):
                with self.subTest(route=route), self.assertRaisesRegex(ValueError, 'Clear the creative grade'):
                    route(state)
            clip.pop('lutId')
            clip.pop('lutStrength')
            clip.update(hdrExposure=.2, contrast=1.1, saturation=.9)
            for mode in ('sdr', 'hdr10'):
                state['output']['color'] = {**CONTRACT, 'output': mode}
                self.assertIn('-/filter_complex', hdr_render.command(state, 0, .4, root/'ref.png', root, 'frame'))
