"""Witness the independent pictures in a fractional-rate legacy SDR clip."""
from fractions import Fraction
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import preview_dependencies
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


def generated_source(root, *, frames=SOURCE_FRAMES, rate=RATE):
    raw = root / 'eight-pictures.yuv'
    raw.write_bytes(b''.join(frames))
    source = root / 'picture-and-longer-audio.mp4'
    ffmpeg('-f','rawvideo','-pixel_format','yuv420p','-video_size',f'{WIDTH}x{HEIGHT}',
           '-framerate',rate,'-i',raw,'-f','lavfi','-i','anullsrc=r=48000:cl=mono:d=0.3',
           '-vf','setsar=1','-c:v','libx264','-qp','0','-threads','1','-preset','ultrafast',
           '-video_track_timescale',rate.numerator,'-c:a','aac',source)
    return source


def read_segment(state, first, last, folder, quality='final'):
    target = folder / 'legacy.mov'
    stream = None if quality == 'frame' else 'video'
    command = render_engine.segment_command(state, at(first), at(last), target, folder, quality, stream)
    graph = (folder / f'graph_{target.stem}.txt').read_text(encoding='utf-8')
    decoded = subprocess.check_output([
        *command[:command.index('-map')+2], '-an','-fps_mode','passthrough','-threads','1',
        '-c:v','rawvideo','-pix_fmt','yuv420p','-f','rawvideo','pipe:1',
    ], cwd=folder, timeout=20)
    return picture_rows(decoded), graph


class LegacyVideoTailTests(unittest.TestCase):
    def test_only_affected_legacy_preview_keys_change(self):
        state=server.default_state()
        state['output'].update(width=WIDTH,height=HEIGHT,fps=str(RATE))
        asset={'id':'short-picture','name':'offline.mp4','path':str(Path('offline.mp4').resolve()),'kind':'video',
               'width':WIDTH,'height':HEIGHT,'sampleAspectRatio':'1:1','pixelFormat':'yuv420p',
               'duration':.3,'videoEnd':at(8),'timeBase':'1/30000'}
        state['assets']=[asset]
        clip=server.default_clip(asset)
        cases=(('normal',0,8,False,{},None,False),
               ('crossing',0,9,False,{},None,True),
               ('tail movie',8,9,False,{},None,True),
               ('tail picture',8,9,True,{},None,True),
               ('true gap',0,2,False,{'position':at(2)},None,False),
               ('transparent',8,9,True,{'opacity':0},None,False),
               ('managed',8,9,True,{}, {'output':'sdr'},False))
        for label,first,last,picture,style,color,changes in cases:
            state['tracks'][0]['clips']=[{**clip,**style}]
            if color:
                state['output']['color']=color
            with self.subTest(label=label):
                with patch.object(render_engine,'legacy_preview_recipe',return_value=None):
                    before,_=preview_dependencies.project(state,first,last,WIDTH,picture=picture)
                after,_=preview_dependencies.project(state,first,last,WIDTH,picture=picture)
                self.assertEqual(before!=after,changes)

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

    def test_tail_only_uses_the_same_last_source_picture_as_unsplit_across_routes(self):
        with tempfile.TemporaryDirectory() as work:
            folder=Path(work)
            source=generated_source(folder)
            asset={'id':'short-picture','name':source.name,'path':str(source),'kind':'video',**server.probe(source)}
            state=server.default_state()
            state['output'].update(width=WIDTH,height=HEIGHT,fps=str(RATE),preset='ultrafast')
            state['assets']=[asset]
            for speed in (.5,1,2):
                first_after_eof=int(8/speed)
                clip={**server.default_clip(asset),'speed':speed,'end':at(24)}
                state['tracks'][0]['clips']=[clip]
                for quality,count in (('frame',1),('preview',5),('final',5)):
                    with self.subTest(speed=speed, quality=quality):
                        stop=first_after_eof+count
                        before,_=read_segment(state,0,first_after_eof,folder,quality)
                        unsplit,_=read_segment(state,0,stop,folder,quality)
                        tail,_=read_segment(state,first_after_eof,stop,folder,quality)
                        self.assertEqual(tail,(SOURCE_FRAMES[-1],)*count)
                        self.assertEqual(unsplit,before+tail)

    def test_one_picture_one_tick_stream_can_recover_its_only_picture(self):
        with tempfile.TemporaryDirectory() as work:
            folder=Path(work)
            sole=SOURCE_FRAMES[:1]
            source=generated_source(folder,frames=sole,rate=Fraction(30))
            asset={'id':'one-tick','name':source.name,'path':str(source),'kind':'video',**server.probe(source)}
            self.assertEqual(asset['videoEnd'],float(Fraction(asset['timeBase'])))
            state=server.default_state()
            state['output'].update(width=WIDTH,height=HEIGHT,fps=str(RATE),preset='ultrafast')
            state['assets']=[asset]
            state['tracks'][0]['clips']=[server.default_clip(asset)]
            tail,_=read_segment(state,1,2,folder,'preview')
            self.assertEqual(tail,sole)


if __name__ == '__main__':
    unittest.main()
