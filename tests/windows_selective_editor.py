"""Qualify still grading, mask audition, matching and preset recall through installed controls."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PIL import Image

import project_store
import server
import timing
from test_hdr_color import project
from test_still_icc import matrix_profile, P3_PRIMARIES
from windows_grade_editor import audition,show
from windows_managed_grade_editor import apply
from windows_session import session


def make(root):
    rgb=np.zeros((90,160,4),'u1')
    rgb[:,:,:]=[76,83,101,255];rgb[30:60,40:90]=[110,130,128,255];rgb[:,0:8,3]=0
    assets=[]
    for cid,scale in [('target',1.),('reference',1.25)]:
        path=root/(cid+'.png');chart=rgb.copy()
        chart[:,:,:3]=np.rint(chart[:,:,:3]*scale).astype('u1')
        Image.fromarray(chart).save(path,icc_profile=matrix_profile(P3_PRIMARIES))
        assets.append(dict(id=cid,name=path.name,kind='image',path=str(path),**server.probe(path)))
    state=project(assets,1280,720)
    track=state['tracks'][0]
    clips=[server.default_clip(a,position=i*2) for i,a in enumerate(assets)]
    for c,a in zip(clips,assets):c.update(id=a['id'],end=2)
    track['clips']=clips;state['tracks']=[track];state['name']='Grading studio'
    state['output']['color']['output']='sdr';state['output']['encoder']='libx264'
    doc=root/'Grading.vlogcraft';project_store.save(doc,timing.encode(state),server.validate_document)
    return doc, {Path(a['path']):hashlib.sha256(Path(a['path']).read_bytes()).hexdigest() for a in assets}


def stats(page,cid,f):
    return np.array(page.evaluate("""async ([clipId,frame])=>{
      await gradeAtRevision(gradeContext());
      let j=await request('preview','POST',{...previewContext(),clipId,frame,width:160,mode:'statistics',
        foreground:true,owner:[crypto.randomUUID(),1],proxies:false});
      while(['queued','rendering'].includes(j.status))j=await request('preview/status?id='+j.id+'&wait=1');
      if(j.status!=='ready')throw Error(j.error);return (await(await fetch(j.url)).json()).median;
    }""",[cid,f]))


def main(exe,root):
    root.mkdir(parents=True,exist_ok=False)
    doc,originals=make(root);report={}
    def write(stage):
        report['last_completed']=stage;(root/'results.json').write_text(json.dumps(report,indent=2));print(stage,flush=True)
    with patch.dict(os.environ,{'VLOGCRAFT_PREFERENCES_DIR':str(root/'prefs')}):
        with session(exe,root/'author',project_path=doc,offline=True) as (page,host,_,errors):
            page.wait_for_function("document.querySelector('#pausedProgramImage:not([hidden])')?.naturalWidth>0")
            page.select_option('#programResolution','1280')
            page.wait_for_function("document.querySelector('#pausedProgramImage:not([hidden])')?.naturalWidth===1280")
            write('selected 1280 by 720 current picture')
            ref=stats(page,'reference',48);before=stats(page,'target',0)
            show(page,'target',0)
            page.get_by_text('Match a reference shot',exact=True).click()
            page.get_by_role('button',name='Calculate proposal').click()
            page.get_by_text('Proposal in draft.',exact=False).wait_for(timeout=45000)
            draft=audition(page,'#gradePreview')
            saved=audition(page,'#gradeCompare')
            assert np.abs(draft.astype(float)-saved).mean()>1
            page.locator('#colorGradeDialog').screenshot(path=str(root/'shot-match.png'))
            assert page.locator('#gradeApply').is_enabled()
            apply(page)
            after=stats(page,'target',0)
            report['median_distance']=[float(np.linalg.norm(before-ref)),float(np.linalg.norm(after-ref))]
            assert report['median_distance'][1]<.05*report['median_distance'][0],report
            write('accepted editable match reduced linear RGB median distance')
            page.evaluate("restoreHistory(undoStack,redoStack)")
            page.wait_for_function("!state.tracks[0].clips[0].managedGrade")
            page.evaluate("restoreHistory(redoStack,undoStack)")
            page.wait_for_function("state.tracks[0].clips[0].managedGrade?.version===3")
            show(page,'target',6)
            page.get_by_text('Colour wheels and keyframes',exact=True).click()
            page.get_by_label('Write a key at this source frame').check()
            red=page.locator('.selective-field').filter(has_text='Red stops').locator('input[type=number]')
            red.fill('.125');red.press('Tab')
            page.get_by_text('Secondary correction and mask',exact=True).click()
            page.get_by_label('Enable local correction').check()
            page.get_by_label('Use programme-frame ellipse').check()
            ev=page.locator('.selective-field').filter(has_text='Local exposure (stops)').locator('input[type=number]')
            ev.fill('1');ev.press('Tab')
            page.locator('#managedSelectionView').check()
            matte=audition(page,'#gradePreview')
            assert matte.max()>matte.min()+32
            page.locator('#managedSelectionView').uncheck()
            corrected=audition(page,'#gradePreview')
            assert not np.array_equal(matte,corrected)
            page.get_by_text('Creative presets',exact=True).click()
            page.get_by_label('New user preset').fill('Evening portrait')
            with page.expect_response(lambda r:r.url.endswith('/api/grade/presets') and r.request.post_data_json.get('operation')=='save') as response:
                page.get_by_role('button',name='Save draft as preset').click()
            assert response.value.ok,response.value.text()
            page.locator('#colorGradeDialog').screenshot(path=str(root/'selective-grading.png'))
            apply(page);page.evaluate('flushSave()')
            snapshot=page.evaluate("state.tracks[0].clips[0].managedGrade")
            assert snapshot['selective']['keys']['global_r']==[[30000,.125]],snapshot
            assert snapshot['selective']['flags']['ellipse']
            write('wheel key at frame 6, secondary, selection audition, preset and apply')
            assert not errors,errors
        with session(exe,root/'reopen',project_path=doc,offline=True) as (page,_,__,errors):
            assert page.evaluate("state.tracks[0].clips[0].managedGrade")==snapshot
            show(page,'target',6)
            page.get_by_text('Creative presets',exact=True).click()
            choice=page.locator('.selective-field').filter(has_text='Preset').locator('select').first
            choice.select_option(label='Evening portrait')
            with page.expect_response(lambda r:r.url.endswith('/api/grade/presets') and r.request.post_data_json.get('operation')=='load') as response:
                page.get_by_role('button',name='Load into draft').click()
            assert response.value.ok
            with page.expect_response(lambda r:r.url.endswith('/api/grade/presets') and r.request.post_data_json.get('operation')=='remove') as response:
                page.get_by_role('button',name='Remove user preset').click()
            assert response.value.ok
            page.click('#gradeCancel');assert page.evaluate("state.tracks[0].clips[0].managedGrade")==snapshot
            assert not errors,errors
    for p,d in originals.items():assert hashlib.sha256(p.read_bytes()).hexdigest()==d
    for stage in ('author','reopen'):assert json.loads((root/stage/'process-ownership.json').read_bytes())['remaining_owned_processes']==0
    write('reopen, preset application and removal, Cancel, originals and process cleanup')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('exe',type=Path);p.add_argument('out',type=Path)
    a=p.parse_args();main(a.exe.resolve(),a.out.resolve())
