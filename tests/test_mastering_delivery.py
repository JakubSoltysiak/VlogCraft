"""Programme audio must survive the actual preview containers, seeks and final mux."""
from copy import deepcopy
from pathlib import Path
import subprocess
import tempfile
import unittest
import wave

import checkpoint_export
import mastering_dsp
import native_playback
import preview_dependencies
import render_engine
import server
import timing
from hdr10plus_bitstream import probe_streams
from original_timeline_audio import render_pcm, verify_aac


def execute(command, cwd):
    subprocess.run(command, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, check=True)


def fixture(root):
    path=root/'original.wav'
    execute(['ffmpeg','-v','error','-f','lavfi','-i',
             'aevalsrc=0.6*sin(1130*t)+0.23*sin(4291*t)|0.38*cos(2390*t):s=44100:d=9',path],root)
    asset=dict(id='music',kind='audio',name=path.name,path=str(path),**server.probe(path))
    state=server.default_state()
    state['assets']=[asset]
    state['output'].update(width=160,height=90,fps='30000/1001',encoder='libx264',preset='ultrafast',
                           mastering={'version':1,'limiter':{'ceilingDbtp':-3}})
    track=next(t for t in state['tracks'] if t['type']=='audio')
    clip=server.default_clip(asset)
    clip.update(end=8.71, fadeOut=.16,pan=.15,volume=.83,
                mastering={'version':1,'compressor':{'thresholdDb':-17,'ratio':2,'attackMs':12,
                           'releaseMs':180,'kneeDb':6,'makeupDb':3}})
    track['clips']=[clip]
    # A picture boundary must never change compressor or resampler state.
    title=server.default_title(1)
    title.update(position=2,end=.5)
    next(t for t in state['tracks'] if t['type']=='video')['clips']=[title]
    return state


class MasteringDelivery(unittest.TestCase):
    def test_bypass_retains_existing_pcm_and_ratio_only_compression(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            legacy=fixture(root)
            legacy['output'].pop('mastering')
            clip=next(c for t in legacy['tracks'] for c in t['clips'] if c['kind']=='audio')
            compressor=clip.pop('mastering')['compressor']
            clip.update(bass=3,compress=2)
            bypass=deepcopy(legacy)
            bypass['output']['mastering']={'version':1,'limiter':{'ceilingDbtp':-3,'enabled':False}}
            clip=next(c for t in bypass['tracks'] for c in t['clips'] if c['kind']=='audio')
            clip['mastering']={'version':1,'compressor':{**compressor,'enabled':False}}
            digests=[]
            for name,state in [('old',legacy),('bypassed',bypass)]:
                receipt=render_pcm(state,4,43,root/(name+'.wav'),root,execute,lambda:False)
                digests.append(receipt['pcm_sha256'])
            self.assertEqual(*digests)

    def test_half_frame_sample_endpoint_uses_authored_rational_clock(self):
        state=server.default_state()
        state['output'].update(fps=25,mastering={'version':1,'limiter':{'ceilingDbtp':-1}})
        clip=server.default_title(.01)
        clip.update(start=.001,end=.011)
        state['tracks'][0]['clips']=[clip]
        self.assertEqual(mastering_dsp.bounds(state),1920)
        self.assertEqual(render_engine.frame_spans(state,25),[(0,1)])
        self.assertEqual(render_engine.sequence_duration(state),.04)
        self.assertEqual(render_engine.frame_spans(checkpoint_export.picture_project(state),25),[(0,1)])

    def test_seek_and_adjacent_native_and_lossless_monitor_windows(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            state=fixture(root)
            rate=timing.rate(state['output']['fps'])
            end=timing.frame_at(render_engine.sequence_duration(state),rate)
            output=root/'continuous.wav'
            receipt=render_pcm(state,0,end,output,root,execute,lambda:False)
            with wave.open(str(output),'rb') as wav:
                expected=wav.readframes(wav.getnframes())
            self.assertEqual(len(expected),4*receipt['samples_per_channel'])
            native=native_playback.Controller(None,root,root)
            native.snapshot=state
            try:
                for first in (0,timing.nearest(8*rate),76):
                    count,last,stream=native.audio(native.generation,first)
                    offset=4*timing.sample_at(first,rate)
                    self.assertEqual(b''.join(stream),expected[offset:offset+count*4])
                    key,project=preview_dependencies.project(state,first,last,160)
                    monitor=root/(key+'.mp4')
                    pcm=monitor.with_suffix('.wav')
                    render_engine.render_range(project,float(first/rate),float(last/rate),monitor,
                                               root,'preview',programme=project['_programme'],programme_pcm=pcm)
                    result=subprocess.check_output(['ffmpeg','-v','error','-i',monitor,'-map','0:a:0',
                                                    '-f','s16le','pipe:1'])
                    self.assertEqual(result,expected[offset:offset+count*4])
                    with wave.open(str(pcm),'rb') as wav:
                        self.assertEqual(wav.getnframes(),count)
                        self.assertEqual(wav.readframes(count),result)
            finally:
                native.close()
            self.assertFalse(native.audio_processes)
            received=[]
            export=root/'export.mp4'
            render_engine.render(state,export,root/'export-work',on_audio_measurement=received.append)
            streams=probe_streams(export)['streams']
            self.assertEqual(int(streams[0]['nb_frames']),end)
            proof=verify_aac(export,streams[1],len(expected)//4,root/'audit.wav',execute,lambda:False)
            self.assertEqual(proof['audio_endpoint_samples'],len(expected)//4)
            self.assertEqual(received[0]['ceilingDbtp'],-3)
            self.assertLessEqual(received[0]['truePeakDbtp'],-2.95)

    def test_audio_only_change_preserves_picture_and_invalidates_history_dependent_window(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            before=fixture(root)
            after=deepcopy(before)
            clip=next(c for t in after['tracks'] for c in t['clips'] if c['kind']=='audio')
            clip['mastering']['compressor']['thresholdDb']=-24
            self.assertEqual(checkpoint_export.picture_project(before),checkpoint_export.picture_project(after))
            self.assertNotEqual(preview_dependencies.project(before,240,251,160)[0],
                                preview_dependencies.project(after,240,251,160)[0])
            pins={before['assets'][0]['path']:'immutable'}
            self.assertNotEqual(checkpoint_export.pcm_recipe(before,240,251,pins,[]),
                                checkpoint_export.pcm_recipe(after,240,251,pins,[]))
