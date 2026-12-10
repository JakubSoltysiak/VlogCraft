"""Apply a retained selective still preset to a video shot in an offline installed study."""
import argparse
import json
import os
from pathlib import Path
import shutil
from unittest.mock import patch

import numpy as np
from windows_responsive_retained_study import PRESET
from windows_camera_library import digest
from windows_editor_workflow import read_project
from windows_grade_editor import audition, image, ref, show
from windows_managed_grade_editor import apply, command
from windows_session import session
from windows_managed_color_delivery import start, wait_export
from verify_edit_stability_trials import sha_media

def run(exe, study, out):
    study=study.resolve();out=out.resolve();out.mkdir(exist_ok=False)
    doc=out/'Video grade.vlogcraft'
    shutil.copyfile(study/'Combined.vlogcraft',doc)
    shutil.copytree(study/'preferences',out/'preferences')
    state=read_project(doc);camera=next(c for t in state['tracks'] for c in t['clips'] if c['kind']=='video')
    path=Path(next(a['path'] for a in state['assets'] if a['id']==camera['assetId']))
    original=digest(path);cid=camera['id'];frame=97;results={}
    with patch.dict(os.environ,{'VLOGCRAFT_PREFERENCES_DIR':str(out/'preferences')}):
        with session(exe,out/'author',project_path=doc,offline=True) as (page,host,_,errors):
            neutral=image(ref(page,frame))
            show(page,cid,frame)
            page.get_by_text('Creative presets',exact=True).click()
            choice=page.locator('.selective-field').filter(has_text='Preset').locator('select').first
            choice.select_option(label=PRESET)
            with page.expect_response(lambda r:r.url.endswith('/api/grade/presets') and r.request.post_data_json.get('operation')=='load') as response:
                page.get_by_role('button',name='Load into draft').click()
            assert response.value.ok
            draft=audition(page,'#gradePreview')
            apply(page);page.evaluate('flushSave()')
            final=image(ref(page,frame))
            assert np.array_equal(draft,final)
            results['changed_pixel_count']=int(np.any(neutral!=final,axis=2).sum())
            assert results['changed_pixel_count']>0
            graded=page.evaluate('id=>state.tracks.flatMap(t=>t.clips).find(c=>c.id===id)',cid)
            assert graded['inputColor']==camera['inputColor'] and graded['managedGrade']['selective']['flags']['ellipse']
            command(page,'Edit','Undo');page.evaluate('flushSave()')
            assert np.array_equal(neutral,image(ref(page,frame)))
            command(page,'Edit','Redo');page.evaluate('flushSave()')
            assert np.array_equal(final,image(ref(page,frame)))
            control, frozen=out/'control.mp4',out/'frozen.mp4'
            start(page,control,'render');assert wait_export(page,control)['status']=='done'
            show(page,cid,frame)
            page.get_by_text('Creative presets',exact=True).click()
            choice=page.locator('.selective-field').filter(has_text='Preset').locator('select').first
            choice.select_option(label=PRESET)
            start(page,frozen,'render')
            assert page.evaluate("request('jobs').then(j=>j.export.status)")=='rendering'
            with page.expect_response(lambda r:r.url.endswith('/api/grade/presets') and r.request.post_data_json.get('operation')=='remove') as response:
                page.get_by_role('button',name='Remove user preset').click()
            assert response.value.ok
            assert page.evaluate("request('jobs').then(j=>j.export.status)")=='rendering'
            page.click('#gradeCancel');assert wait_export(page,frozen)['status']=='done'
            for stream,options in (('0:v:0',['-pix_fmt','yuv420p10le','-fps_mode','passthrough']),('0:a:0',['-c:a','pcm_s16le'])):
                assert sha_media(control,stream,options)==sha_media(frozen,stream,options)
            results['live_preset_removal_frozen_decoded_video_and_pcm_equal']=True
            assert not errors,errors
    results.update(camera_original_unchanged=digest(path)==original,
        audition_applied_reference_exact=True,video_undo_redo_exact=True,
        zero_remaining_processes=json.loads((out/'author/process-ownership.json').read_bytes())['remaining_owned_processes']==0)
    assert results['camera_original_unchanged'] and results['zero_remaining_processes']
    (out/'results.json').write_text(json.dumps(results,indent=2),encoding='utf8')
    print(results,flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('exe','study','out'):p.add_argument(k,type=Path)
    a=p.parse_args();run(a.exe,a.study,a.out)
