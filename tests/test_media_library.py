"""Local media identity, evidence, copy ownership and export privacy regressions."""
from copy import deepcopy
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from PIL import Image

import camera_profiles
import media_ingest
import media_metadata
import media_privacy
from project_store import io_path
import render_engine
import server
import timing
from test_export_workflow import ffmpeg


GPS = '+00.0000000+000.0000000/'
SERIAL = 'SYNTHETIC-CAMERA-FIXTURE'


def tagged_video(path, *, make='Samsung', model='SM-S938B', stream_model=None, tags=True):
    capture = [
        '-metadata', f'com.android.make={make}',
        '-metadata', f'com.android.model={model}',
        '-metadata', f'com.apple.quicktime.location.ISO6709={GPS}',
        '-metadata', f'com.apple.quicktime.serialnumber={SERIAL}',
    ] if tags else []
    if stream_model:
        # A Matroska stream retains arbitrary per-stream tags. The two
        # observations must be surfaced independently when they disagree.
        capture.extend(('-metadata:s:v:0', f'model={stream_model}'))
    container = ['-movflags', '+use_metadata_tags'] if path.suffix.casefold()=='.mp4' else []
    ffmpeg('-f','lavfi','-i','testsrc2=s=160x90:r=30000/1001:d=0.3',
           '-f','lavfi','-i','sine=frequency=600:sample_rate=48000:duration=0.3',
           '-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p',
           '-color_range','tv','-colorspace','bt709','-color_primaries','bt709','-color_trc','bt709',
           '-c:a','aac',*capture,*container,'-shortest',path)
    return path


def output_info(path):
    return json.loads(subprocess.check_output(['ffprobe','-v','error','-show_format','-show_streams',
                                              '-show_packets','-show_data_hash','SHA256','-of','json',str(path)]))


class MediaLibraryTests(unittest.TestCase):
    def test_profile_versions_sources_and_explicit_assignment(self):
        builtin = camera_profiles.bundled()
        self.assertEqual(len(builtin['lenses']), 5)
        self.assertTrue(all(entry['sources'] for entry in builtin['modes']))
        self.assertEqual(camera_profiles.assignment(builtin,'tele-3','log')['version'],1)
        candidate={'kind':'video','width':2160,'height':3840,
                   'captureMetadata':{'video':{'nominalRate':'60/1'}}}
        self.assertEqual(camera_profiles.possible_modes(candidate,builtin),['4K UHD · 60 fps'])
        candidate['captureMetadata']['video']['nominalRate']='60000/1001'
        self.assertEqual(camera_profiles.possible_modes(candidate,builtin),[])
        with tempfile.TemporaryDirectory() as work:
            local = camera_profiles.Library(Path(work))
            draft = camera_profiles.create('Maker', 'Studio camera')
            local.put(draft)
            local.favorite(draft['id'], True)
            saved = camera_profiles.assignment(draft)
            revised = {**draft, 'model':'Revised name', 'version':2}
            local.put(revised)
            with self.assertRaisesRegex(ValueError,'different content'):
                local.put({**revised,'notes':'different'})
            self.assertEqual(local.get(draft['id'],1)['model'],saved['model'])
            self.assertEqual(local.get(draft['id'],1),draft)
            self.assertEqual(local.list()[0]['model'],'Revised name')
            self.assertTrue(local.list()[0]['favorite'])
            with self.assertRaises(ValueError):
                local.put({**draft,'id':'../profile'})

    def test_container_exif_missing_and_conflicting_evidence(self):
        builtin = camera_profiles.bundled()
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            source = tagged_video(root/'generated.mp4')
            before = server.probe(source)
            tags = before['captureMetadata']
            result = camera_profiles.recognize(tags,[builtin])
            self.assertEqual(result['status'],'high')
            self.assertEqual(result['profile']['id'],builtin['id'])
            self.assertIsNone(result['profile']['mode'])
            self.assertEqual(tags['video']['nominalRate'],'30000/1001')
            self.assertEqual(tags['audio']['codec'],'aac')
            self.assertEqual(tags['video']['chroma'],'4:2:0')
            self.assertFalse(before['hdr'])
            no_tags = server.probe(tagged_video(root/'SM-S938B.mp4',tags=False))
            self.assertEqual(camera_profiles.recognize(no_tags['captureMetadata'],[builtin])['status'],'unknown')
            conflict = server.probe(tagged_video(root/'conflicting.mkv',stream_model='Synthetic model B'))
            check = camera_profiles.recognize(conflict['captureMetadata'],[builtin])
            self.assertEqual(check['status'],'conflicting')
            self.assertEqual(len(check['evidence']['model']),2)
            still = root/'tagged-still.jpg'
            exif = Image.Exif()
            exif[271], exif[272], exif[274] = 'Samsung','Galaxy S25 Ultra',6
            Image.new('RGB',(90,160),'navy').save(still,exif=exif)
            image = server.probe(still)['captureMetadata']
            self.assertEqual(camera_profiles.recognize(image,[builtin])['status'],'high')
            self.assertEqual(image['tags']['orientation'][0]['value'],'6')
            self.assertEqual(media_metadata.sampled_cadence([{'pts':0},{'pts':1001},{'pts':2002}],True),'constant')
            self.assertEqual(media_metadata.sampled_cadence([{'pts':0},{'pts':1001},{'pts':3003}],False),'variable')

    def test_reopened_bins_and_interpretation_keep_asset_and_clip_ids(self):
        state=server.default_state()
        source={'id':'scene','kind':'video','name':'fixture.mp4','path':str(Path('fixture.mp4').resolve()),
                'duration':2,'width':160,'height':90}
        state['assets']=[source]
        clip=server.default_clip(source)
        state['tracks'][0]['clips']=[clip]
        state['output']['mediaLibrary']={
            'version':1,'bins':[{'name':'Cutaways','id':'cutaways'}],'membership':{'scene':'cutaways'},
            'smart':[{'name':'Portrait PQ','id':'portrait-pq','filters':{'orientation':'portrait','mode':'pq'}}],
            'view':{'collection':'portrait-pq','filters':{'codec':'hevc'},'sort':'date','descending':True},
            'assignments':{'scene':{
                'profile':camera_profiles.assignment(camera_profiles.bundled(),'tele-3','log'),
                'input':{'profile':'samsung-log-2025-v1','range':'limited','pixelAspect':'square'}
            }}
        }
        reopened=server.validate_document(timing.encode(state))
        self.assertEqual(reopened['output']['mediaLibrary'],state['output']['mediaLibrary'])
        self.assertEqual(reopened['tracks'][0]['clips'][0]['id'],clip['id'])
        self.assertEqual(reopened['tracks'][0]['clips'][0]['assetId'],'scene')
        self.assertNotIn('inputColor',reopened['tracks'][0]['clips'][0])
        broken=deepcopy(state)
        broken['output']['mediaLibrary']['membership']['scene']='unknown-bin'
        with self.assertRaisesRegex(ValueError,'asset or bin'):
            server.validate_document(timing.encode(broken))

    def test_copy_cancellation_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            source, destination, journal = root/'clip.mp4',root/'Local copies',root/'journal'
            destination.mkdir()
            source.write_bytes(b'a'*(media_ingest.COPY_BYTES+2))
            (destination/source.name).write_bytes(b'pre-existing')
            parent=threading.Event()
            def demand():
                parent.set()
                return True
            cancelled=media_ingest.Task('copy','Copy',demand)
            def stop_when_waiting():
                self.assertTrue(parent.wait(3))
                cancelled.stop.set()
            stop=threading.Thread(target=stop_when_waiting)
            stop.start()
            with self.assertRaises(media_ingest.Cancelled):
                media_ingest.copy_original(source,destination,journal,cancelled,lambda _:
                                          self.fail('Cancelled copy was registered'))
            stop.join()
            self.assertEqual(list(destination.iterdir()),[destination/source.name])
            self.assertFalse(list(journal.glob('*.json')))
            ready=media_ingest.Task('retry','Copy',lambda:False)
            final=media_ingest.copy_original(source,destination,journal,ready,lambda path:path)
            self.assertNotEqual(final.name,source.name)
            self.assertEqual(final.read_bytes(),source.read_bytes())
            self.assertEqual((destination/source.name).read_bytes(),b'pre-existing')

    def test_deep_unicode_copy_and_capture_probe(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            source=tagged_video(root/'source.mp4')
            tree=root/'deep'
            directory=tree.joinpath(*(['Głębokie ujęcie archiwum 012345']*10))
            io_path(directory).mkdir(parents=True)
            try:
                task=media_ingest.Task('deep','Copy',lambda:False)
                final=media_ingest.copy_original(source,directory,root/'journal',task,lambda path:path)
                path=final.with_name('Źródło kamery.mp4')
                final.rename(path)
                result=server.probe(path)
                self.assertEqual(result['captureMetadata']['video']['nominalRate'],'30000/1001')
                self.assertEqual(result['captureMetadata']['tags']['deviceId'][0]['value'],SERIAL)
                self.assertEqual(path.read_bytes(),source.read_bytes())
                with patch.multiple(server,STATE=server.default_state(),PROJECT=root/'deep-project.json',
                                    CACHE_WORKERS=Mock()):
                    ordinary=directory/path.name
                    first=server.add_asset(ordinary,auto_add=False)
                    second=server.add_asset(path,auto_add=False)
                    self.assertEqual(first['id'],second['id'])
                    self.assertEqual(len(server.STATE['assets']),1)
            finally:
                self.assertEqual(tree.resolve().parent,root.resolve())
                shutil.rmtree(io_path(tree))

    @unittest.skipUnless(os.name=='nt','Win32 extended path aliases')
    def test_windows_copy_and_picker_link_share_one_asset_identity(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            source=tagged_video(root/'device-original.mp4')
            local=root/'Copies'
            local.mkdir()
            task=media_ingest.Task('copy','Copy',lambda:False)
            with patch.multiple(server,STATE=server.default_state(),PROJECT=root/'project.json',
                                CACHE_WORKERS=Mock()):
                copy=media_ingest.copy_original(source,local,root/'journal',task,
                    lambda path:server.add_asset(path,auto_add=False,ingest_kind='copy'))
                plain=local/source.name
                imported=server.add_asset(plain,auto_add=False,ingest_kind='linked')
                self.assertEqual(imported['id'],copy['id'])
                self.assertEqual(len(server.STATE['assets']),1)
                self.assertEqual(Path(copy['path']).parent,local.resolve())
                server.STATE['assets'][0]['path']=str(io_path(plain))
                legacy=server.add_asset(plain,auto_add=False)
                self.assertEqual(legacy['id'],copy['id'])
                replacement=server.relink_asset(copy['id'],io_path(plain))
                self.assertEqual(replacement['id'],copy['id'])
                self.assertEqual(Path(replacement['path']).parent,local.resolve())

    @unittest.skipUnless(os.name=='nt','Win32 DOS file aliases')
    def test_existing_short_windows_path_reuses_asset_on_long_path_import(self):
        import ctypes
        from ctypes import wintypes

        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            directory=root/'A long camera transfer folder'
            directory.mkdir()
            source=tagged_video(directory/'A long recording name.mp4')
            short_name=ctypes.WinDLL('kernel32',use_last_error=True).GetShortPathNameW
            short_name.argtypes=[wintypes.LPCWSTR,wintypes.LPWSTR,wintypes.DWORD]
            short_name.restype=wintypes.DWORD
            length=short_name(str(source),None,0)
            if not length:
                raise ctypes.WinError(ctypes.get_last_error())
            buffer=ctypes.create_unicode_buffer(length)
            if not short_name(str(source),buffer,length):
                raise ctypes.WinError(ctypes.get_last_error())
            alias=Path(buffer.value)
            if os.path.normcase(str(alias))==os.path.normcase(str(source.resolve())):
                self.skipTest('This volume provides no separate 8.3 alias for the fixture')
            self.assertTrue(alias.samefile(source))
            with patch.multiple(server,STATE=server.default_state(),PROJECT=root/'project.json',
                                CACHE_WORKERS=Mock()):
                canonical=server.add_asset(source.resolve(),auto_add=False)
                server.STATE['assets'][0]['path']=str(io_path(alias))
                imported=server.add_asset(source.resolve(),auto_add=False)
                self.assertEqual(imported['id'],canonical['id'])
                self.assertEqual(len(server.STATE['assets']),1)

    def test_foreground_defers_worker_and_cancel_releases_subprocess(self):
        busy=threading.Event()
        busy.set()
        jobs=media_ingest.Jobs(busy.is_set,lambda status:None)
        command=[sys.executable,'-c','import time; time.sleep(20)']
        task=jobs.start('Probe',lambda item:item.run(command,timeout=25))
        self.addCleanup(jobs.close)
        deadline=time.monotonic()+3
        while task.stage!='waiting for preview' and time.monotonic()<deadline:
            time.sleep(.02)
        self.assertEqual(task.stage,'waiting for preview')
        busy.clear()
        deadline=time.monotonic()+3
        while task.stage=='waiting for preview' and time.monotonic()<deadline:
            time.sleep(.02)
        time.sleep(.2)
        jobs.cancel(task.id)
        task.thread.join(3)
        self.assertFalse(task.thread.is_alive())
        self.assertEqual(task.status,'cancelled')

    def test_privacy_mux_does_not_change_encoded_picture_audio_or_clocks(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            original=tagged_video(root/'source.mp4')
            before=hashlib.sha256(original.read_bytes()).digest()
            state=server.default_state()
            state['output'].update(width=160,height=90,fps='30000/1001',encoder='libx264',preset='ultrafast')
            asset={'id':'source','name':original.name,'path':str(original),'kind':'video',**server.probe(original)}
            state['assets']=[asset]
            state['tracks'][0]['clips']=[server.default_clip(asset)]
            states=[]
            for name in ('strip','retain','copy'):
                state['output']['capturePrivacy']={'policy':name,**({'assetId':'source'} if name=='copy' else {})}
                state['_captureTags']=media_privacy.freeze(state)
                target=root/(name+'.mp4')
                render_engine.render(state,target,root/(name+'-scratch'))
                states.append(output_info(target))
            for mode, output in zip(('strip','retain','copy'),states,strict=True):
                observed={key.casefold():value for key,value in output['format'].get('tags',{}).items()}
                self.assertEqual(observed.get('com.apple.quicktime.serialnumber'),None if mode=='strip' else SERIAL)
                self.assertEqual(observed.get('com.apple.quicktime.location.iso6709'),None if mode=='strip' else GPS)
            def packets(record):
                return [{key:value for key,value in packet.items() if key!='pos'} for packet in record['packets']]
            self.assertEqual(packets(states[0]),packets(states[1]))
            self.assertEqual(packets(states[0]),packets(states[2]))
            self.assertEqual(hashlib.sha256(original.read_bytes()).digest(),before)


if __name__=='__main__':
    unittest.main()
