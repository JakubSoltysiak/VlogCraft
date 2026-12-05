"""Decoded text, range dependencies and audio clocks for authored captions."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

import checkpoint_export
import color_management
import export_jobs
import hdr10plus_master
from hdr10plus_bitstream import probe_streams
import hdr_layers
from original_timeline_audio import render_pcm, verify_aac
import preview_dependencies
from programme_dependencies import recipe
import render_engine
import server
import timing
from test_hdr10plus_master import verify_master
from test_hdr_color import CONTRACT, source


def run(command, cwd):
    result = subprocess.run(command, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace'))
    return result.stdout


def pictures(path, width, height, *, pq=False):
    pix_fmt = 'yuv420p10le' if pq else 'yuv420p'
    raw = run(['ffmpeg','-v','error','-i',path,'-map','0:v:0','-pix_fmt',pix_fmt,
               '-fps_mode','passthrough','-f','rawvideo','-'], path.parent)
    return np.frombuffer(raw, dtype='<u2' if pq else 'uint8').reshape(-1, width*height*3//2)


def raster(state, first, last, work, quality):
    output = state['output']
    fps = timing.rate(output['fps'])
    pq = bool(output.get('color')) and quality == 'final'
    command = render_engine.segment_command(state,float(first/fps),float(last/fps),work/'raw.mov',
                                             work,quality,'video')
    finish = command.index('-map')+2
    raw = run([*command[:finish],'-an','-frames:v',str(last-first),'-fps_mode','passthrough',
               '-c:v','rawvideo','-threads','1','-pix_fmt','yuv420p10le' if pq else 'yuv420p',
               '-f','rawvideo','-'], work)
    return np.frombuffer(raw, dtype='<u2' if pq else 'uint8').reshape(-1,output['width']*output['height']*3//2)


def monitor_code(nits):
    """Neutral patch through the monitor's Hable curve and limited BT.709."""
    def hable(value):
        a,b,c,d,e,f = .15,.50,.10,.20,.02,.30
        return (value*(a*value+c*b)+d*e)/(value*(a*value+b)+d*f)-e/f

    return round(16+219*(hable(nits/100)/hable(100))**(1/2.4))


def caption(clip_id, first, last, rate, text, **style):
    cue = server.default_title(float(first/rate))
    cue.update(id=clip_id, end=float((last-first)/rate), text=text, textLayout='caption',
               titleAlign='lower', fadeIn=0, fadeOut=0, captionBackground=True, **style)
    return cue


def make_state(rate, width, height, audio, final, cues):
    state = server.default_state()
    state['output'].update(width=width,height=height,fps=str(rate),preset='ultrafast',crf=12,
                           mastering={'version':1,'limiter':{'ceilingDbtp':-3}})
    asset = dict(id='tone', kind='audio', path=str(audio), name=audio.name, **server.probe(audio))
    state['assets'] = [asset]
    sound = server.default_clip(asset)
    sound.update(end=float((final-1)/rate),volume=.8,pan=.1,
                 mastering={'version':1,'compressor':{'thresholdDb':-17,'ratio':2,'attackMs':12,
                            'releaseMs':180,'kneeDb':6,'makeupDb':3}})
    title = server.default_title(0)
    title.update(text='VlogCraft',end=float(final/rate),fadeIn=0,fadeOut=0)
    state['tracks'] = [
        {'id':'captions','type':'video','role':'captions','clips':cues},
        {'id':'titles','type':'video','clips':[title]},
        {'id':'audio','type':'audio','clips':[sound]},
    ]
    return state


class CaptionRendering(unittest.TestCase):
    def assert_decoded(self, actual, expected, *, mean, peak):
        diff = np.abs(actual.astype(np.int16)-expected.astype(np.int16))
        self.assertLessEqual(float(diff.mean()), mean)
        self.assertLessEqual(int(diff.max()), peak)

    def test_sdr_shared_raster_and_fractional_window_boundaries(self):
        for rate, (width,height) in [('30000/1001',(320,180)),('60000/1001',(180,320)),('25',(320,180))]:
            with self.subTest(rate=rate), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                fps = timing.rate(rate)
                block = round(float(fps)*8)
                final = block + 5
                audio = root/'tone.wav'
                run(['ffmpeg','-v','error','-f','lavfi','-i','sine=f=613:r=44100:d=9',audio], root)
                cues = [caption('zero',0,1,fps,'Zażółć'),
                        caption('adjacent',1,2,fps,'<Żółć> 50%'),
                        caption('crossing',block-1,block+2,fps,'Gęślą jaźń\n"100%" < >'),
                        caption('end',final-1,final,fps,'Koniec')]
                state = make_state(fps,width,height,audio,final,cues)
                # The ordinary title ends one frame early. Caption burn-in does not
                # own either output endpoint, even when the last cue extends it.
                title = state['tracks'][1]['clips'][0]
                title.update(end=float((final-1)/fps))
                off = deepcopy(state)
                off['output']['captionBurnIn'] = False
                self.assertEqual(render_engine.sequence_duration(off),float(final/fps))
                encoded, disabled = root/'on.mp4', root/'off.mp4'
                render_engine.render(state,encoded,root/'on-work')
                render_engine.render(off,disabled,root/'off-work')
                delivery, clean = (pictures(p,width,height) for p in (encoded,disabled))
                self.assertEqual((len(delivery),len(clean)),(final,final))
                samples = timing.sample_at(final,fps)
                pcm = []
                aac = []
                for name, project, path in [('on',state,encoded),('off',off,disabled)]:
                    work = root/(name+'-work')
                    proof = render_pcm(project,0,final,root/f'{name}.wav',work,run,lambda:False)
                    self.assertEqual(proof['samples_per_channel'],samples)
                    pcm.append(proof['pcm_sha256'])
                    info = probe_streams(path)['streams'][1]
                    aac.append(verify_aac(path,info,samples,root/f'{name}-aac.wav',run,lambda:False))
                self.assertEqual(*pcm)
                self.assertEqual(*aac)

                changed = np.max(np.abs(delivery.astype(np.int16)-clean.astype(np.int16)), axis=1)
                self.assertEqual(list(np.flatnonzero(changed>36)),[0,1,block-1,block,block+1,final-1])
                for first,last in [(block,final),(0,block),(block,final)]:
                    key, snapshot = preview_dependencies.project(state,first,last,width)
                    monitor = root/f'{key}.mp4'
                    exact = raster(snapshot,first,last,root,'preview')
                    if not monitor.exists():
                        render_engine.render_range(snapshot,float(first/fps),float(last/fps),monitor,root,'preview',
                                                   picture_only=True)
                    preview = pictures(monitor,width,height)
                    for frame in sorted({0,1,2,block-2,block-1,block,block+1,block+2,final-2,final-1}):
                        if first <= frame < last:
                            ref = raster(state,frame,frame+1,root,'final')[0]
                            np.testing.assert_array_equal(exact[frame-first],ref,err_msg=f'frame {frame}')
                            self.assert_decoded(preview[frame-first],ref,mean=.7,peak=32)
                            self.assert_decoded(delivery[frame],ref,mean=.25,peak=16)

    def test_layout_passes_literal_polish_and_rejects_overflow(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fps = timing.rate(25)
            cue = caption('cue',0,1,fps,'Cześć 100% <tak>\nZażółć gęślą jaźń!')
            identity = hdr_layers.text_recipe(cue)
            self.assertEqual(len(identity['sha256']),64)
            self.assertTrue(Path(identity['path']).is_file())
            full = hdr_layers.title_image(cue,320,180,root)
            self.assertEqual(full,hdr_layers.title_image(cue,320,180,root,canvas_size=(320,180)))
            small = hdr_layers.title_image(cue,160,90,root,canvas_size=(320,180))
            with Image.open(full) as original, Image.open(small) as resized:
                self.assertEqual(original.resize(resized.size,Image.Resampling.LANCZOS).tobytes(),resized.tobytes())
                left, top, right, bottom = original.getbbox()
                self.assertGreaterEqual(left,round(320*.08))
                self.assertLessEqual(right,320-round(320*.08)+1)
                self.assertGreaterEqual(top,round(180*.08))
                self.assertLessEqual(bottom,180-round(180*.08)+1)
            plain = hdr_layers.title_image({**cue,'captionBackground':False},320,180,root)
            self.assertNotEqual(full.read_bytes(),plain.read_bytes())
            hdr_layers.validate_text_layout({**cue,'text':'Several words fit after wrapping across lines.'},320,180)
            with self.assertRaisesRegex(ValueError,'word is too wide'):
                hdr_layers.validate_text_layout({**cue,'text':'Długa'*100},320,180)
            with self.assertRaisesRegex(ValueError,'does not fit'):
                hdr_layers.validate_text_layout({**cue,'text':'Ł\n'*30},320,180)

    def test_cache_keys_picture_recipe_and_frozen_edits(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fps = timing.rate(60)
            audio = root/'tone.wav'
            run(['ffmpeg','-v','error','-f','lavfi','-i','sine=d=1:r=48000',audio], root)
            state = make_state(fps,320,180,audio,60,[caption('near',15,30,fps,'Zażółć')])
            quiet, _ = preview_dependencies.project(state,0,12,320)
            before, frozen = preview_dependencies.project(state,12,36,320)
            cue = state['tracks'][0]['clips'][0]
            audio_recipe = recipe(state)
            cue.update(text='Nowy tekst!',captionBackground=False,fontScale=.05)
            changed, after = preview_dependencies.project(state,12,36,320)
            self.assertNotEqual(before,changed)
            self.assertEqual(preview_dependencies.project(state,0,12,320)[0],quiet)
            self.assertEqual(recipe(state),audio_recipe)
            self.assertEqual(frozen['tracks'][0]['clips'][0]['text'],'Zażółć')
            self.assertNotEqual(raster(frozen,15,16,root,'preview').tobytes(),
                                raster(after,15,16,root,'preview').tobytes())
            with patch.object(hdr_layers,'text_recipe',return_value=('different font identity',)):
                self.assertNotEqual(preview_dependencies.project(state,12,36,320)[0],changed)
            state['output'].update(color=deepcopy(CONTRACT), encoder='libx265', bitrate=0)
            picture = checkpoint_export.picture_project(state)
            slot = checkpoint_export.Slot(15,30,15,30)
            tracks = checkpoint_export.slot_tracks(picture,slot,[])
            fonts = checkpoint_export.title_fonts([tracks])
            pins = {str(path):'font-bytes' for path in fonts.values()}
            bound = checkpoint_export.slot_recipe(picture,slot,tracks,pins,fonts,{},None,120,'managed')
            self.assertEqual(tuple(bound['text_renderer']),hdr_layers.TEXT_RENDERER)
            self.assertEqual(bound,json.loads(json.dumps(bound)))
            self.assertEqual(set(bound['fonts']),set(pins))
            self.assertEqual(bound['tracks'][0]['clips'][0]['text'],'Nowy tekst!')
            state['output']['captionBurnIn'] = False
            picture = checkpoint_export.picture_project(state)
            self.assertEqual([t['id'] for t in checkpoint_export.slot_tracks(picture,slot,[])],['titles'])
            self.assertEqual(recipe(state),audio_recipe)

    def test_export_receipt_freezes_text_font_and_excludes_receipt_fields_on_resume(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fps = timing.rate(25)
            state = server.default_state()
            state['output'].update(width=320,height=180,fps=25,captionBurnIn=True)
            cue = caption('cue',1,3,fps,'Zażółć')
            state['tracks'].insert(0,{'id':'captions','type':'video','role':'captions','clips':[cue]})
            saved = deepcopy(state)
            receipt = export_jobs.start(root,saved,root/'out.mp4',{'checkpoint_export':True},{'status':'cancelled'})
            job = receipt['job_id']
            cue.update(text='Edited later',captionBackground=False)
            state['output']['captionBurnIn'] = False
            record, frozen = checkpoint_export.open_resume(root,job)
            self.assertEqual(frozen['tracks'][0]['clips'][0]['text'],'Zażółć')
            self.assertTrue(frozen['output']['captionBurnIn'])
            self.assertNotIn('_textFonts',frozen)
            stored = json.loads((root/'export-jobs'/job/'project.json').read_bytes())['_textFonts']
            self.assertEqual(stored,hdr_layers.project_text_fonts(frozen))
            self.assertEqual(stored,saved['_textFonts'])
            self.assertEqual(record['job_id'],job)
            with patch.object(checkpoint_export,'project_text_fonts',return_value={}):
                with self.assertRaisesRegex(ValueError,'font or renderer changed'):
                    checkpoint_export.open_resume(root,job)

    def test_authored_text_does_not_split_unmastered_audio(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fps = timing.rate('30000/1001')
            audio = root/'tone.wav'
            run(['ffmpeg','-v','error','-f','lavfi','-i','sine=f=501:r=44100:d=1',audio], root)
            base = make_state(fps,320,180,audio,24,[])
            base['output'].pop('mastering')
            sound = base['tracks'][2]['clips'][0]
            sound.pop('mastering')
            sound.update(fadeIn=.09,fadeOut=.1)
            edited = deepcopy(base)
            edited['tracks'][0]['clips'] = [caption('cue',3,10,fps,'Zażółć')]
            self.assertNotEqual(render_engine.frame_spans(base,fps),render_engine.frame_spans(edited,fps))
            self.assertEqual(render_engine.frame_spans(base,fps),
                             render_engine.frame_spans(edited,fps,authored_text_cuts=False))
            digests = []
            titled = deepcopy(base)
            title = caption('new-title',3,10,fps,'Lower third')
            title['textLayout'] = 'title'
            titled['tracks'][1]['clips'].append(title)
            for name,state in [('old',base),('captions',edited),('title',titled)]:
                work = root/(name+'-work');work.mkdir()
                digests.append(render_pcm(state,0,24,root/f'{name}.wav',work,run,lambda:False)['pcm_sha256'])
            self.assertEqual(digests[0],digests[1])
            self.assertEqual(digests[0],digests[2])
            target = root/'captions.mp4'
            render_engine.render(edited,target,root/'delivery')
            verify_aac(target,probe_streams(target)['streams'][1],timing.sample_at(24,fps),root/'aac.wav',
                       run,lambda:False)

    def test_hdr10plus_authors_visible_cue_pictures_and_exact_audio(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fps = timing.rate('30000/1001')
            width,height,final = 320,180,10
            audio = root/'tone.wav'
            run(['ffmpeg','-v','error','-f','lavfi','-i','sine=f=404:r=44100:d=1',audio], root)
            cue = caption('cue',2,5,fps,'Zażółć\n"50%" <A>')
            state = make_state(fps,width,height,audio,final,[cue])
            state['output'].update(encoder='libx265',crf=6,color=deepcopy(CONTRACT))
            state['tracks'][1]['clips'].clear()
            base = source(root,'background',nits=15,width=width,height=height)
            state['assets'].append(base)
            clip = server.default_clip(base)
            clip.update(end=float(final/fps))
            state['tracks'].append({'id':'base','type':'video','clips':[clip]})
            static, master = root/'static.mp4', root/'plus.mp4'
            work = root/'work'
            render_engine.render(state,static,work)
            hdr10plus_master.author(static,master,work,fps,final,render_engine._run,lambda *_:None,lambda:False)
            levels = verify_master(self,static,master,fps,final,width,height)
            self.assertEqual([index for index,value in enumerate(levels) if value != levels[1]],[2,3,4],levels)
            pq = pictures(master,width,height,pq=True)
            canonical = np.concatenate([raster(state,first,last,work,'final')
                                        for first,last in render_engine.frame_spans(state,fps)])
            for frame in range(final):
                difference = pq[frame].astype(np.float64)-canonical[frame]
                rms = float(np.sqrt(np.mean(difference*difference)))
                self.assertLessEqual(rms,1023/10**(50/20),f'Main10 picture {frame}')
            _, snapshot = preview_dependencies.project(state,0,final,width)
            monitor = root/'monitor.mp4'
            render_engine.render_range(snapshot,0,float(final/fps),monitor,work,'preview',picture_only=True)
            monitor_info = probe_streams(monitor)['streams'][0]
            self.assertEqual(monitor_info['color_transfer'],'bt709')
            sdr = pictures(monitor,width,height)
            pq_pixels = pq[:,:width*height]
            sdr_pixels = sdr[:,:width*height]
            original_white = color_management.pq_to_nits((int(pq_pixels[3].max())-64)/876)
            self.assertAlmostEqual(float(original_white),100,delta=4)
            self.assertAlmostEqual(int(sdr_pixels[3].max()),monitor_code(100),delta=4)
            pq_threshold = int(pq_pixels[1].max())+100
            threshold_nits = float(color_management.pq_to_nits((pq_threshold-64)/876))
            pq_mask = pq_pixels[3]>pq_threshold
            sdr_mask = sdr_pixels[3]>monitor_code(threshold_nits)
            self.assertGreater(np.count_nonzero(pq_mask&sdr_mask)/np.count_nonzero(pq_mask|sdr_mask),.93)
            self.assertEqual(np.flatnonzero(np.max(sdr_pixels,axis=1)>int(sdr_pixels[1].max())+25).tolist(),[2,3,4])
            endpoint = timing.sample_at(final,fps)
            pcm = render_pcm(state,0,final,root/'canonical.wav',work,run,lambda:False)
            self.assertEqual(pcm['samples_per_channel'],endpoint)
            self.assertEqual(verify_aac(master,probe_streams(master)['streams'][1],endpoint,root/'decoded.wav',
                                       run,lambda:False)['audio_endpoint_samples'],endpoint)
