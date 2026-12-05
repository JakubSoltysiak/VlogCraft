"""Qualify the installed offline editor with native subtitle pickers and generated media."""
import argparse
import base64
import ctypes
from ctypes import wintypes
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time
from unittest.mock import patch

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'benchmarks')]
import captions
import server
import timing
from project_store import save
from windows_audio_mastering import make_study
from windows_editing_tools import command, export_project
from windows_export_workflow import complete_dialog, native_dialog
from windows_project_switcher import window
from windows_session import session

RATE = timing.rate('30000/1001')
TEXT = 'Łódź 100% <film>\nDrugi plan'
CUES = [(238,242,TEXT), (242,243,'Następny'), (290,291,'Koniec')]


def pixels(path):
    raw = subprocess.check_output(['ffmpeg','-v','error','-i',path,'-map','0:v:0','-an','-vf',
                                  'scale=320:180,format=rgb24','-f','rawvideo','-'])
    return np.frombuffer(raw,np.uint8).reshape(-1,180,320,3)


def file_command(page, pid, label, file):
    command(page,'Timeline',label)
    dialog = native_dialog(pid)
    if file is None:
        assert ctypes.windll.user32.PostMessageW(wintypes.HWND(dialog),0x111,2,0)
    else:
        complete_dialog(dialog,file)
    page.wait_for_function('!subtitleFileBusy',timeout=20000)


def preview(page, frame, root):
    status=page.evaluate("frame=>request('preview','POST',{frame,width:640,proxies:false,foreground:true})",frame)
    hit=status.get('cacheHit',False)
    deadline=time.monotonic()+120
    while status['status'] in ('queued','rendering'):
        if time.monotonic()>deadline:
            raise TimeoutError('Caption preview range did not complete')
        page.wait_for_timeout(100)
        status=page.evaluate("id=>request('preview/status?id='+id)",status['id'])
    assert status['status']=='ready',status
    dest=root/(status['id']+'.mp4')
    if not dest.exists():
        response=page.request.get(page.url.split('/api/')[0].rstrip('/')+status['url'])
        assert response.ok
        dest.write_bytes(response.body())
    return status,hit,dest


def study(exe,root):
    root.mkdir(parents=True,exist_ok=False)
    doc,sources,*_=make_study(root)
    state=server.validate_document(json.loads(doc.read_bytes()))
    state['output']['mastering']={'version':1,'limiter':{'ceilingDbtp':-1}}
    save(doc,timing.encode(state),server.validate_document)
    initial={p:sha256(p.read_bytes()).digest() for p in sources}
    clips=[dict(position=float(a/RATE),end=float((b-a)/RATE),text=label) for a,b,label in CUES]
    srt=root/'Wejście.srt'
    srt.write_bytes(b'\xef\xbb\xbf'+captions.serialize(clips,RATE,'srt').replace(b'\n',b'\r\n'))
    receipts={}
    with patch.dict(os.environ,{'VLOGCRAFT_PREFERENCES_DIR':str(root/'prefs')}):
        with session(exe,root/'author',project_path=doc,offline=True) as (page,host,_,errors):
            page.set_default_timeout(12000)
            pid=wintypes.DWORD()
            ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(window(doc)),ctypes.byref(pid))
            receipts['physical']=page.evaluate('({dpr:devicePixelRatio,width:innerWidth,height:innerHeight})')
            page.screenshot(path=str(root/'before.png'))
            page.evaluate('seek(atFrame(160))')
            command(page,'Timeline','Insert lower third')
            page.wait_for_function("sel()?.clip.textLayout==='title' && sel().clip.titleAlign==='lower'")
            command(page,'Edit','Undo')
            command(page,'Timeline','Insert title')
            page.wait_for_function("sel()?.clip.textLayout==='title'")
            page.fill('#graphicText','Opening')
            page.fill('#graphicLast','170')
            page.click('#graphicEditForm button[type=submit]')
            page.wait_for_function("sel().clip.text==='Opening'")
            page.evaluate('seek(0)')
            command(page,'Timeline','Add caption at playhead')
            page.wait_for_function("sel()?.clip.textLayout==='caption'")
            page.fill('#graphicText','Plan')
            page.keyboard.press('End')
            page.keyboard.press('Enter')
            page.keyboard.type('S')
            assert page.input_value('#graphicText')=='Plan\nS'
            page.keyboard.press('Escape')
            assert page.input_value('#graphicText')=='Plan\nS'
            page.fill('#graphicLast','1')
            page.click('#graphicEditForm button[type=submit]')
            page.wait_for_function("captionLane().clips[0].text.includes('Plan')")
            before=page.evaluate("JSON.stringify(captionLane().clips)")
            command(page,'Edit','Duplicate clips')
            assert page.evaluate('new Set(captionLane().clips.map(c=>c.id)).size')==2
            command(page,'Edit','Undo')
            assert page.evaluate("JSON.stringify(captionLane().clips)")==before
            cue_id=page.evaluate("captionLane().clips[0].id")
            page.locator(f'[data-clip="{cue_id}"]').first.click()
            command(page,'Edit','Cut clips')
            page.evaluate('seek(atFrame(6))')
            command(page,'Edit','Paste clips')
            assert page.evaluate('id=>captionLane().clips[0].id!==id && frameIndex(captionLane().clips[0].position)===6',cue_id)
            command(page,'Edit','Undo')
            command(page,'Edit','Undo')
            assert page.evaluate("JSON.stringify(captionLane().clips)")==before
            file_command(page,pid.value,'Import subtitles…',None)
            assert page.evaluate('captionLane().clips.length')==1
            vtt=root/'Scena.vtt'
            vtt.write_text('WEBVTT\n\nscene\n00:01.000 --> 00:01.400\nChapter\n',encoding='utf-8')
            file_command(page,pid.value,'Import subtitles…',vtt)
            assert page.evaluate('captionLane().clips.length')==2
            command(page,'Edit','Undo')
            assert page.evaluate('captionLane().clips.length')==1
            file_command(page,pid.value,'Import subtitles…',srt)
            assert page.evaluate('captionLane().clips.length')==4
            command(page,'Edit','Undo')
            assert page.evaluate('captionLane().clips.length')==1
            command(page,'Edit','Redo')
            assert page.evaluate('captionLane().clips.length')==4
            page.evaluate('seek(0)')
            command(page,'Timeline','Next caption')
            assert page.evaluate('frameIndex(playhead)')==238
            command(page,'Timeline','Previous caption')
            assert page.evaluate('frameIndex(playhead)')==0
            command(page,'Timeline','Caption lane style…')
            dialog=page.locator('dialog[open]')
            dialog.locator('[name=titleFont]').select_option('arial')
            dialog.locator('button[value=all]').click()
            page.wait_for_function("captionLane().clips.every(c=>c.titleFont==='arial')")
            for w,h in ((1366,768),(1920,1080)):
                page.set_viewport_size(dict(width=w,height=h))
                command(page,'Timeline','Caption list…')
                dialog=page.locator('dialog[open]')
                assert dialog.locator('button').first.is_visible()
                assert dialog.evaluate('d=>d.getBoundingClientRect().right<=innerWidth && d.getBoundingClientRect().bottom<=innerHeight')
                page.screenshot(path=str(root/f'caption-list-{w}.png'))
                page.keyboard.press('Escape')
            for fmt,label in [('srt','Export SRT sidecar…'),('vtt','Export WebVTT sidecar…')]:
                path=root/('Film.'+fmt)
                file_command(page,pid.value,label,path)
                assert [(r['first'],r['last'],r['text']) for r in captions.parse(path.read_bytes(),fmt,RATE)]==[(0,1,'Plan\nS'),*CUES]
            # Reopen independently of the imported sidecar, while retaining the original bytes.
            srt.rename(root/'Imported source kept.srt')
            page.evaluate('flushSave()')
            assert not errors,errors
        with session(exe,root/'reopen',project_path=doc,offline=True) as (page,host,_,errors):
            assert page.evaluate("captionLane().clips.length===4 && captionLane().captionStyle.titleFont==='arial'")
            page.evaluate('seek(atFrame(240))')
            page.wait_for_function("renderedCurrent?.firstFrame===240",timeout=60000)
            page.screenshot(path=str(root/'caption-monitor.png'))
            page.evaluate('seek(atFrame(238))')
            page.wait_for_function("renderedCurrent?.firstFrame===0",timeout=60000)
            page.click('#playBtn')
            page.wait_for_function("isPlaying && frameIndex(playhead)>241 && renderedCurrent?.firstFrame===240",timeout=30000)
            page.click('#playBtn')
            page.evaluate('seek(atFrame(290))')
            page.click('#playBtn')
            page.wait_for_function('!isPlaying && frameIndex(playhead)>=290')
            page.click('#playBtn')
            page.wait_for_function('isPlaying && frameIndex(playhead)<100 && renderedCurrent?.firstFrame===0',timeout=30000)
            page.click('#playBtn')
            receipts['window_transition_and_replay']=True
            export_project(page,root/'burn-in.mp4')
            frames=pixels(root/'burn-in.mp4')
            assert len(frames)==291,len(frames)
            ranges={}
            psnr=[]
            for frame in [0,1,159,160,169,170,237,238,239,240,241,242,243,289,290]:
                key=frame//240
                if key not in ranges:
                    status,_,file=preview(page,frame,root)
                    ranges[key]=(status,pixels(file))
                status,decoded=ranges[key]
                r=page.evaluate("frame=>request('program/frame','POST',{frame})",frame)
                ref=np.array(Image.open(BytesIO(base64.b64decode(r['image'].split(',')[1]))).convert('RGB')).astype(float)
                for image in [frames[frame],decoded[frame-status['firstFrame']]]:
                    mse=np.square(image.astype(float)-ref).mean()
                    db=10*np.log10(255**2/max(.000001,mse))
                    assert db>=32,(frame,db)
                    psnr.append(db)
            assert preview(page,239,root)[1]
            receipts['min_reference_psnr_db']=min(psnr)
            cue_id=page.evaluate("captionLane().clips.find(c=>frameIndex(c.position)===238).id")
            page.locator(f'[data-clip="{cue_id}"]').first.click()
            page.fill('#graphicText','Updated')
            page.locator('#graphicEditForm [name=titleAlign]').select_option('center')
            page.click('#graphicEditForm button[type=submit]')
            page.wait_for_function("sel()?.clip.text==='Updated'")
            page.evaluate('flushSave()')
            amended,_,updated=preview(page,239,root)
            assert amended['id']!=ranges[0][0]['id']
            revised=pixels(updated)
            assert np.array_equal(revised[100],ranges[0][1][100])
            assert np.abs(revised[239].astype(int)-ranges[0][1][239]).max()>32
            command(page,'Edit','Undo')
            page.evaluate('flushSave()')
            restored,hit,_=preview(page,239,root)
            assert hit and restored['id']==ranges[0][0]['id']
            receipts['restored_cached_edit']=True
            page.click('#exportBtn')
            page.wait_for_function("!$('startRender').disabled")
            page.uncheck('#captionBurnIn')
            page.evaluate('flushSave()')
            page.fill('#exportPath',str(root/'titles-only.mp4'))
            with page.expect_response(lambda resp: resp.url.endswith('/api/export')) as submitted:
                page.click('#startRender')
            assert submitted.value.ok,submitted.value.json()
            from windows_native_project_export import wait_until_done
            completed=wait_until_done(page)
            assert completed['status']=='done',completed
            bypass=pixels(root/'titles-only.mp4')
            assert len(bypass)==len(frames)
            def changed(i):
                return int((np.abs(bypass[i].astype(int)-frames[i]).max(axis=2)>24).sum())
            for i in [0,238,239,240,241,242,290]:
                assert changed(i)>20,(i,changed(i))
            for i in [1,159,160,169,170,237,243,289]:
                assert changed(i)<12,(i,changed(i))
            def sound(path):
                return subprocess.check_output(['ffmpeg','-v','error','-i',path,'-map','0:a:0','-f','s16le','-'])
            assert sound(root/'titles-only.mp4')==sound(root/'burn-in.mp4')
            receipts['decoded_aac_identical']=True
            receipts['pictures']=len(frames)
            from windows_checkpoint_editor import run_media
            from hdr10plus_export import probe_streams
            from original_timeline_audio import verify_aac
            count=timing.sample_at(len(frames),RATE)
            for name in ('burn-in','titles-only'):
                delivery=root/(name+'.mp4')
                audio=next(s for s in probe_streams(delivery)['streams'] if s['codec_type']=='audio')
                verify_aac(delivery,audio,count,root/(name+'.wav'),run_media,lambda:False)
            receipts['final_audio_samples']=count
            assert not errors,errors
    assert all(sha256(p.read_bytes()).digest()==h for p,h in initial.items())
    print(json.dumps(dict(receipts,os_build=platform.version(),source_hashes=len(initial))))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe',type=Path)
    parser.add_argument('results',type=Path)
    args=parser.parse_args()
    study(args.exe.resolve(),args.results.resolve())
