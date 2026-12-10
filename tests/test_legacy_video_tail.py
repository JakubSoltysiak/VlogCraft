"""Witness the independent pictures in a fractional-rate legacy SDR clip."""
from fractions import Fraction
from pathlib import Path
import subprocess
import tempfile
import unittest

import render_engine
import server
from test_export_workflow import ffmpeg


WIDTH, HEIGHT = 32, 18
RATE = Fraction(30000, 1001)
LUMA = WIDTH * HEIGHT
FRAME_BYTES = LUMA * 3 // 2
SOURCE_FRAMES = tuple(bytes([52 + index * 14]) * LUMA + bytes([88]) * (LUMA // 4) + bytes([158]) * (LUMA // 4)
                      for index in range(8))


def at(frame):
    return float(frame / RATE)


def picture_rows(raw):
    if len(raw) % FRAME_BYTES:
        raise ValueError('Partial video picture')
    return tuple(raw[index:index + FRAME_BYTES] for index in range(0, len(raw), FRAME_BYTES))


def generated_source(root):
    raw = root / 'eight-pictures.yuv'
    raw.write_bytes(b''.join(SOURCE_FRAMES))
    source = root / 'picture-and-longer-audio.mp4'
    ffmpeg('-f','rawvideo','-pixel_format','yuv420p','-video_size',f'{WIDTH}x{HEIGHT}',
           '-framerate',RATE,'-i',raw,'-f','lavfi','-i','anullsrc=r=48000:cl=mono:d=0.3',
           '-vf','setsar=1','-c:v','libx264','-qp','0','-threads','1','-preset','ultrafast','-c:a','aac',source)
    return source


def read_segment(state, first, last, folder):
    target = folder / 'legacy.mov'
    command = render_engine.segment_command(state, at(first), at(last), target, folder, 'final', 'video')
    graph = (folder / f'graph_{target.stem}.txt').read_text(encoding='utf-8')
    decoded = subprocess.check_output([
        *command[:command.index('-map')+2], '-an','-fps_mode','passthrough','-threads','1',
        '-c:v','rawvideo','-pix_fmt','yuv420p','-f','rawvideo','pipe:1',
    ], cwd=folder, timeout=20)
    return picture_rows(decoded), graph


class LegacyVideoTailTests(unittest.TestCase):
    def test_complete_cut_held_opaque_tail_and_background_are_separate(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            path = generated_source(folder)
            self.assertEqual(picture_rows(ffmpeg('-i',path,'-map','0:v:0','-fps_mode','passthrough',
                                                '-pix_fmt','yuv420p','-f','rawvideo','pipe:1')), SOURCE_FRAMES)
            asset = {'id':'short-picture','name':path.name,'path':str(path),'kind':'video',**server.probe(path)}
            self.assertAlmostEqual(asset['videoEnd'], at(8))
            self.assertAlmostEqual(asset['duration'], .3)
            self.assertEqual(asset['sampleAspectRatio'], '1:1')
            state = server.default_state()
            state['output'].update(width=WIDTH, height=HEIGHT, fps=str(RATE), preset='ultrafast')
            state['assets'] = [asset]
            track = state['tracks'][0]
            clip = server.default_clip(asset)
            track['clips'] = [{**clip, 'end':at(5)}]
            normal, graph = read_segment(state, 0, 5, folder)
            self.assertEqual(normal, SOURCE_FRAMES[:5])
            self.assertIn('setsar=1[base', graph)
            self.assertNotIn('tpad=', graph)

            track['clips'] = [clip]
            extended, _ = read_segment(state, 0, 9, folder)

            track['clips'] = [{**clip, 'position':at(2)}]
            gap, graph = read_segment(state, 0, 2, folder)
            self.assertNotIn('tpad=', graph)
            canvas, = picture_rows(ffmpeg('-f','lavfi','-i',f'color=c=0x10131a:s={WIDTH}x{HEIGHT}:r={RATE}',
                                           '-frames:v','1','-pix_fmt','yuv420p','-f','rawvideo','pipe:1'))
            self.assertEqual(gap, (canvas, canvas))

            track['clips'] = [{**clip, 'opacity':0}]
            transparent, graph = read_segment(state, 0, 9, folder)
            self.assertIn('eof_action=pass', graph)
            self.assertNotIn('tpad=', graph)
            self.assertEqual(len(transparent), 9)
            self.assertLessEqual(max(abs(actual - expected) for frame in transparent
                                     for actual, expected in zip(frame, canvas)), 2)

            self.assertEqual([frame[0] for frame in extended],
                             [frame[0] for frame in (*SOURCE_FRAMES, SOURCE_FRAMES[-1])])
            self.assertEqual(extended, (*SOURCE_FRAMES, SOURCE_FRAMES[-1]))


if __name__ == '__main__':
    unittest.main()
