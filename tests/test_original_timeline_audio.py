from pathlib import Path
import tempfile
import unittest
import wave

from hdr10plus_bitstream import probe_streams
from native_project_plan import run_capture
from original_timeline_audio import encode_aac, render_pcm, samples, verify_aac
from test_hdr10plus_export import command
from test_hdr_color import project
import render_engine
import server


class OriginalTimelineAudioTests(unittest.TestCase):
    def test_mid_music_uses_the_original_44100_hz_resampling_context(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            music = work/'music.wav'
            command('ffmpeg','-v','error','-f','lavfi','-i',
                    'aevalsrc=0.3*sin(2200*t*t)|0.25*sin(3600*t*t):s=44100:d=1',str(music))
            asset = dict(id='music', kind='audio', path=str(music), name=music.name, **server.probe(music))
            state = project([])
            clip = server.default_clip(asset)
            clip.update(end=0.8, volume=0.75, fadeIn=0.05, fadeOut=0.1)
            state['assets'] = [asset]
            state['tracks'] = [dict(id='mix', type='audio', name='Mix', volume=0.9, clips=[clip])]
            state['output']['fps'] = 60
            full, piece, rebased = (work/name for name in ('full.wav','piece.wav','rebased.wav'))

            def run(command, cwd):
                run_capture(command, cwd=cwd)

            receipt = render_pcm(state,0,48,full,work,run,lambda:False)
            self.assertEqual(receipt['samples_per_channel'],38400)
            receipt = render_pcm(state,13,37,piece,work,run,lambda:False)
            self.assertEqual(receipt['original_sample_range'],[10400,29600])
            run(render_engine.segment_command(state,13/60,37/60,rebased,work,'final','audio'),work)
            with (wave.open(str(full),'rb') as original, wave.open(str(piece),'rb') as exact,
                  wave.open(str(rebased),'rb') as restarted):
                (expected,) = samples(original,10400,29600)
                self.assertEqual(exact.readframes(19200),expected)
                self.assertNotEqual(restarted.readframes(19200),expected)

            aac = work/'original.m4a'
            encode_aac(piece,aac,run,work)
            stream, = probe_streams(aac)['streams']
            audio = verify_aac(aac,stream,19200,work/'decoded.wav',run,lambda:False)
            self.assertEqual(audio['audio_endpoint_samples'],19200)
            self.assertEqual(audio['aac_priming_samples'],1024)
