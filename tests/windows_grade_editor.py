"""Installed legacy SDR grading and managed-color refusal using a disposable linked project."""
import argparse
import base64
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from unittest.mock import patch

import numpy as np
from PIL import Image,ImageDraw

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests'),str(ROOT/'benchmarks')]
import color_management
from hdr10plus_bitstream import probe_streams
from original_timeline_audio import render_pcm,verify_aac
from project_history import ProjectHistory
from project_store import save
import server
import timing
from windows_audio_mastering import make_study
from windows_checkpoint_editor import run_media
from windows_editing_tools import command,export_project
from windows_native_project_export import wait_until_done
from windows_project_switcher import window,wait_for,close_child
from windows_session import session

RATE=timing.rate('30000/1001')
GRADE_COMMAND='Color grade…'


def make_project(root):
    doc,sources,*_=make_study(root)
    state=server.validate_document(json.loads(doc.read_bytes()))
    state['output'].update(width=1280,height=720,crf=16,bitrate=0,mastering={'version':1,'limiter':{'ceilingDbtp':-1}})
    patch_image=Image.new('RGB',(640,360),(60,110,162))
    draw=ImageDraw.Draw(patch_image)
    draw.rectangle((240,0,639,359),fill=(160,90,64))
    photo=root/'Patches.png'
    patch_image.save(photo)
    asset=dict(server.probe(photo),id='patches',path=str(photo),kind='image',name=photo.name)
    state['assets'].append(asset)
    first=state['tracks'][1]['clips'][0]
    first.update(id='one',end=float(120/RATE))
    second=server.default_clip(asset,position=float(120/RATE))
    second.update(id='two',end=float(164/RATE),saturation=.94)
    state['tracks'][1]['clips'].append(second)
    cue=dict(server.default_title(float(20/RATE)),id='cue',textLayout='caption',text='Łódź 100%',end=float(20/RATE),
             fadeIn=0,fadeOut=0,titleAlign='lower',captionBackground=True)
    state['tracks'].insert(0,dict(server.make_track('video',3),role='captions',clips=[cue]))
    state['markers']=[dict(id='mark',label='Scene',positionTick=20*4004)]
    save(doc,timing.encode(state),server.validate_document)
    managed=deepcopy(state)
    managed['output']['color']=dict(version=1,workingSpace=color_management.WORKING,output='sdr',sdrWhiteNits=100)
    managed['tracks'][2]['clips'][0].update(look={'red':[0,.4,.5,.75,1]})
    other=root/'Managed study.vlogcraft'
    save(other,timing.encode(managed),server.validate_document)
    cube=root/'Swapped channels.cube'
    cube.write_text('LUT_3D_SIZE 2\n'+'\n'.join(f'{b} {g} {r}' for b in (0,1) for g in (0,1) for r in (0,1)),encoding='utf-8')
    return doc,other,cube,sources+[photo],state


def show(page,cid,frame=None):
    if frame is not None:page.evaluate('f=>seek(atFrame(f))',frame)
    page.locator(f'[data-clip="{cid}"]').first.click()
    if frame is not None:page.evaluate('f=>seek(atFrame(f))',frame)
    command(page,'Clip',GRADE_COMMAND)
    page.locator('.grading-dialog[open]').wait_for()


def ref(page,frame):
    return page.evaluate("f=>request('program/frame','POST',{frame:f}).then(r=>r.image)",frame)


def image(value):
    return np.array(Image.open(BytesIO(base64.b64decode(value.split(',')[1]))).convert('RGB'))


def audition(page,button):
    if page.evaluate("typeof pictureRequest==='function'"):
        with page.expect_response(lambda r:r.url.endswith('/api/preview') and
                                  bool((r.request.post_data_json or {}).get('audition')),timeout=30000) as receipt:
            page.click(button)
        assert receipt.value.ok,receipt.value.text()
        url=receipt.value.json()['url']
        page.wait_for_function("url=>{const p=document.getElementById('gradePreviewImage');return p.getAttribute('src')===url&&!p.hidden&&p.complete&&p.naturalWidth>0||p.src===new URL(url,location.href).href&&!p.hidden&&p.complete&&p.naturalWidth>0}",arg=url)
        from urllib.parse import urljoin
        data=page.request.get(urljoin(page.url,url))
        assert data.ok
        return np.array(Image.open(BytesIO(data.body())).convert('RGB'))
    with page.expect_response(lambda r:r.url.endswith('/api/grade/frame'),timeout=30000) as response:
        page.click(button)
    assert response.value.ok,response.value.text()
    expected=response.value.json()['image']
    page.wait_for_function("value=>document.getElementById('gradePreviewImage').getAttribute('src')===value",arg=expected)
    return image(expected)


def select_lut(page,ident):
    page.select_option('#gradeLut',ident)


def set_curves(page):
    for ch,value in [('master','.56'),('red','.63'),('green','.43'),('blue','.37')]:
        page.select_option('#curveChannel',ch)
        page.select_option('#curvePoint','2')
        page.locator('#curveOutput').fill(value)
        page.locator('#curveOutput').press('Tab')


def decoded(path,frame,size):
    command=['ffmpeg','-nostdin','-v','error','-i',path,'-vf',
             f"select=eq(n\\,{frame}),scale={size[0]}:{size[1]},format=rgb24",'-frames:v','1',
             '-f','rawvideo','-']
    return np.frombuffer(subprocess.check_output(command),np.uint8).reshape(size[1],size[0],3)


def composited(page,frame,path):
    status=page.evaluate("frame=>request('preview','POST',{frame,width:960,proxies:false,foreground:true})",frame)
    until=time.monotonic()+120
    while status['status'] in ('queued','rendering'):
        if time.monotonic()>until:raise TimeoutError(status['status'])
        time.sleep(.1)
        status=page.evaluate("id=>request('preview/status?id='+id)",status['id'])
    assert status['status']=='ready',status
    response=page.request.get(page.url.rstrip('/')+status['url'])
    assert response.ok
    path.write_bytes(response.body())
    return status['firstFrame']


def compare_picture(actual,expected):
    error=np.abs(actual.astype(float)-expected.astype(float))
    psnr=10*np.log10(255**2/max(.000001,np.square(error).mean()))
    # Caption edges are lossy. Use independent interior patch and full picture limits.
    patch_error=abs(actual[100,100].astype(int)-expected[100,100]).max()
    assert psnr>=31 and patch_error<=6,(psnr,patch_error)
    return round(float(psnr),3),int(patch_error)


def run(exe,root):
    root.mkdir(parents=True,exist_ok=False)
    doc,other,cube,originals,baseline=make_project(root)
    original_hashes={p:sha256(p.read_bytes()).digest() for p in originals}
    prefs=root/'prefs'
    ProjectHistory(prefs).visit(other)
    out={}
    frozen=root/'frozen.mp4'
    new=root/'after-reset.mp4'
    with patch.dict(os.environ,{'VLOGCRAFT_PREFERENCES_DIR':str(prefs)}):
        with session(exe,root/'author',project_path=doc,offline=True) as (page,host,_,errors):
            page.set_default_timeout(12000)
            out['display']=page.evaluate('({dpr:devicePixelRatio,width:innerWidth,height:innerHeight})')
            before=ref(page,29)
            show(page,'one',29)
            page.screenshot(path=str(root/'before.png'))
            # A picker selection is provisional until the explicit project import action.
            page.click('#gradeLibrary > summary')
            page.set_input_files('#importLut',str(cube))
            with page.expect_response(lambda r:r.url.endswith('/api/lut/import')) as imported:page.click('#gradeImport')
            assert imported.value.ok,imported.value.text()
            ident=imported.value.json()['id']
            page.click('#gradeCancel')
            page.wait_for_function("!document.querySelector('.grading-dialog[open]')")
            assert page.evaluate("id=>!!state.luts[id] && !sel().clip.lutId",ident)
            cube.rename(root/'Original LUT kept.cube')
            show(page,'one',29)
            select_lut(page,ident)
            page.fill('#gradeStrengthValue','50')
            page.locator('#gradeStrengthValue').press('Tab')
            set_curves(page)
            page.click('#gradeWheels > summary')
            page.fill('#grade-midtones-x','.13')
            page.locator('#grade-midtones-x').press('Tab')
            page.click('#gradeWheels > summary')
            page.select_option('#gradePreset','warm')
            # Keyboard and pointer adjustments remain local to the draft.
            page.locator('#curveOutput').press('ArrowUp')
            curve=page.locator('#rgbCurve').bounding_box()
            page.mouse.click(curve['x']+curve['width']/2,curve['y']+curve['height']*.67)
            page.click('#gradeResetChannel')
            assert abs(float(page.input_value('#curveOutput'))-.5)<1e-8
            set_curves(page)
            draft=audition(page,'#gradePreview')
            saved=audition(page,'#gradeCompare')
            assert np.array_equal(saved,image(before))
            assert abs(draft[100,100].astype(int)-saved[100,100]).max()>=12
            out['saved_pixel']=saved[100,100].tolist()
            out['draft_pixel']=draft[100,100].tolist()
            page.screenshot(path=str(root/'saved-comparison.png'))
            page.click('#gradeCompare')
            page.wait_for_function("document.getElementById('gradePreviewImage').alt==='Draft grade Reference frame'")
            assert np.array_equal(image(page.locator('#gradePreviewImage').get_attribute('src')),draft)
            for w,h in [(1366,768),(1920,1080)]:
                page.set_viewport_size(dict(width=w,height=h))
                dlg=page.locator('dialog[open]')
                assert dlg.evaluate('e=>e.getBoundingClientRect().right<=innerWidth+1 && e.getBoundingClientRect().bottom<=innerHeight+1')
                assert page.locator('#gradeApply').is_visible()
                page.screenshot(path=str(root/f'draft-{w}.png'))
            count=page.evaluate('undoStack.length')
            page.click('#gradeApply')
            page.wait_for_function("sel()?.clip.lutStrength===.5 && !document.querySelector('.grading-dialog[open]')")
            assert page.evaluate('undoStack.length')==count+1
            assert np.array_equal(image(ref_after_save(page,29)),draft)
            command(page,'Edit','Undo')
            assert np.array_equal(image(ref_after_save(page,29)),saved)
            command(page,'Edit','Redo')
            assert np.array_equal(image(ref_after_save(page,29)),draft)
            page.locator('[data-clip="one"]').first.click()
            command(page,'Clip','Copy color grade')
            page.locator('[data-clip="two"]').first.click()
            untouched=page.evaluate('JSON.stringify(sel().clip)')
            command(page,'Clip','Paste color grade')
            page.wait_for_function('sel().clip.lutStrength===.5')
            prior=json.loads(untouched)
            changed=page.evaluate('sel().clip')
            cosmetic={'lutId','grade','lutStrength','look'}
            assert {k:v for k,v in changed.items() if k not in cosmetic}=={k:v for k,v in prior.items() if k not in cosmetic}
            command(page,'Edit','Undo')
            assert not page.evaluate("state.tracks.flatMap(t=>t.clips).find(c=>c.id==='two').lutId")
            command(page,'Edit','Redo')
            page.evaluate('flushSave()')
            assert not errors,errors

        with session(exe,root/'reopen',project_path=doc,offline=True) as (page,_,_,errors):
            assert page.evaluate("state.tracks.flatMap(t=>t.clips).filter(c=>c.lutStrength===.5).length")==2
            assert np.array_equal(image(ref(page,29)),draft)
            committed=server.validate_document(json.loads(doc.read_bytes()))
            graded_preview=root/'composited-graded.mp4'
            first_frame=composited(page,29,graded_preview)
            size=(saved.shape[1],saved.shape[0])
            out['graded_composited_psnr_patch_error']=compare_picture(decoded(graded_preview,29-first_frame,size),draft)
            show(page,'one',29)
            select_lut(page,'')
            page.click('#gradeReset')
            # Submit a normal original-backed SDR export while this reset is still a draft.
            started=page.evaluate("p=>request('export','POST',{path:p})",str(frozen))
            page.click('#gradeApply')
            page.wait_for_function("!document.querySelector('.grading-dialog[open]') && !sel().clip.lutId")
            page.evaluate('flushSave()')
            assert page.evaluate("request('jobs').then(j=>j.export.status)")=='rendering'
            page.click('#projectMenu')
            page.get_by_role('button',name='Open Managed study',exact=True).click()
            try:
                wait_for(lambda:window(other))
                result=wait_until_done(page)
                assert result['status']=='done',result
            finally:
                close_child(other)
            export_project(page,new)
            assert not errors,errors
            # Verify program-range preview in the committed, reset state.
            path=root/'composited.mp4'
            first_frame=composited(page,29,path)
            size=(saved.shape[1],saved.shape[0])
            out['composited_psnr_patch_error']=compare_picture(decoded(path,29-first_frame,size),saved)
            # Exercise cancel through the actual Export dialog.
            page.click('#exportBtn')
            page.wait_for_function("!$('startRender').disabled")
            target=root/'cancelled.mp4'
            page.fill('#exportPath',str(target))
            with page.expect_response(lambda r:r.url.endswith('/api/export')):page.click('#startRender')
            with page.expect_response(lambda r:r.url.endswith('/api/job/cancel')):page.click('#cancelRender')
            assert wait_until_done(page)['status']=='cancelled' and not target.exists()
        with session(exe,root/'managed',project_path=other,offline=True) as (page,_,_,errors):
            show(page,'one',29)
            assert 'managed' in page.locator('dialog[open]').inner_text().lower()
            page.click('#gradeClear')
            page.wait_for_function("!Object.keys(sel()?.clip.look||{}).length")
            assert page.evaluate("state.output.color.output==='sdr' && !!state.output.mastering")
            page.evaluate('flushSave()')
            assert not errors,errors

    size=(saved.shape[1],saved.shape[0])
    out['frozen_psnr_patch_error']=compare_picture(decoded(frozen,29,size),draft)
    out['new_psnr_patch_error']=compare_picture(decoded(new,29,size),saved)
    counts=[]
    aacs=[]
    pcms=[]
    for name,delivery,state in [('frozen',frozen,committed),('after-reset',new,baseline)]:
        video,audio=probe_streams(delivery)['streams']
        count=int(video['nb_frames'])
        counts.append(count)
        samples=timing.sample_at(count,RATE)
        aacs.append(verify_aac(delivery,audio,samples,root/(name+'-decoded.wav'),run_media,lambda:False))
        work=root/(name+'-pcm')
        work.mkdir()
        pcms.append(render_pcm(state,0,count,work/'reference.wav',work,run_media,lambda:False)['pcm_sha256'])
    assert counts==[counts[0]]*2 and counts[0]==timing.frame_at(9.5,RATE),counts
    assert aacs[0]==aacs[1] and pcms[0]==pcms[1]
    out.update(pictures=counts[0],samples_per_channel=samples,pcm_sha256=pcms[0],aac_pcm_sha256=aacs[0]['decoded_pcm_sha256'])
    assert all(sha256(p.read_bytes()).digest()==h for p,h in original_hashes.items())
    out['unchanged_sources']=len(original_hashes)
    for receipt in root.glob('*/process-ownership.json'):
        r=json.loads(receipt.read_bytes())
        assert r['remaining_owned_processes']==r['job_members_at_cleanup']==0
    (root/'grading.json').write_text(json.dumps(out,indent=2),encoding='utf-8')
    print(json.dumps(out),flush=True)


def ref_after_save(page,frame):
    page.evaluate('flushSave()')
    return ref(page,frame)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe',type=Path)
    parser.add_argument('results',type=Path)
    args=parser.parse_args()
    run(args.exe.resolve(),args.results.resolve())
