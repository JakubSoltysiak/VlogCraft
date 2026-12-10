"""Compare the actual paused image, Reference, audition, movie and frozen SDR export."""
import argparse
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
from urllib.parse import urljoin
from unittest.mock import patch

import numpy as np
from PIL import Image

from windows_editor_workflow import read_project
from windows_grade_editor import audition, compare_picture, decoded, image, ref, show
from windows_managed_color_delivery import start, wait_export
from windows_session import session
from verify_edit_stability_trials import sha_media
from windows_managed_grade_editor import clip, command
import project_store


def adopted(page, selector):
    url=page.eval_on_selector(selector,'e=>e.src')
    response=page.request.get(url)
    assert response.ok
    return np.array(Image.open(BytesIO(response.body())).convert('RGB'))


def run(exe, project, dest):
    dest.mkdir(parents=True,exist_ok=False)
    doc=dest/'Agreement.vlogcraft'
    shutil.copyfile(project,doc)
    before=read_project(doc)
    paths=[Path(a['path']) for a in before['assets']]
    hash_source=lambda p: hashlib.sha256(p.read_bytes()).digest()
    original={p:hash_source(p) for p in paths}
    record={}
    def save(): (dest/'agreement.json').write_text(json.dumps(record,indent=2))
    with patch.dict(os.environ,{'VLOGCRAFT_PREFERENCES_DIR':str(dest/'preferences')}):
        with session(exe,dest/'session',project_path=doc,offline=True) as (page,host,_,errors):
            frame=6
            page.select_option('#programResolution','960')
            page.evaluate('f=>seek(atFrame(f))',frame)
            page.wait_for_function("pausedDemand?.frame===6&&pausedDemand.ready&&$('pausedProgramImage').naturalWidth===960")
            paused=adopted(page,'#pausedProgramImage')
            legacy=image(ref(page,frame))
            assert np.array_equal(paused,legacy)
            record['paused_matches_legacy']=True;save()
            page.click('#monitorSettings');page.click('#referenceButton')
            page.wait_for_function("!$('referenceImage').hidden&&$('referenceImage').naturalWidth===960")
            assert np.array_equal(paused,adopted(page,'#referenceImage'))
            record.update(paused_matches_legacy_and_reference=True,png_rgb_sha256=hashlib.sha256(paused.tobytes()).hexdigest());save()
            page.click('#monitorSettings');page.click('#referenceButton');show(page,'target',frame)
            assert np.array_equal(paused,audition(page,'#gradePreview'))
            page.click('#gradeCancel');record['audition_matches']=True;save()
            for index,(mode,first,count) in enumerate([('start',frame,4),('continue',frame+4,4)]):
                job=page.evaluate("""async a=>{let j=await request('preview','POST',{...previewContext(),...a,width:960,proxies:false,foreground:true,owner:[crypto.randomUUID(),1]});
                  while(['queued','rendering'].includes(j.status))j=await request('preview/status?id='+j.id+'&wait=1');return j;}""",dict(mode=mode,frame=first,frames=count))
                assert job['status']=='ready' and [job['firstFrame'],job['lastFrame']]==[first,first+count],job
                response=page.request.get(urljoin(page.url,job['url']));assert response.ok
                movie=dest/(mode+'.mp4');movie.write_bytes(response.body())
                record[mode]={}
                for rel in (0,count-1):
                    expected=image(ref(page,first+rel))
                    record[mode][rel]=compare_picture(decoded(movie,rel,(960,540)),expected)
                save()
            control=dest/'control.mp4';frozen=dest/'frozen.mp4'
            start(page,control,'render');status=wait_export(page,control)
            assert status['status']=='done',status
            record['delivery_frame6']=compare_picture(decoded(control,frame,(960,540)),paused);save()
            start(page,frozen,'render')
            page.evaluate("""async()=>{const c=state.tracks.flatMap(t=>t.clips).find(c=>c.id==='target');
                snapshot();c.managedGrade.enabled=false;save();await flushSave();}""")
            status=wait_export(page,frozen);assert status['status']=='done',status
            commands=[('0:v:0',['-pix_fmt','yuv420p10le','-fps_mode','passthrough']),('0:a:0',['-c:a','pcm_s16le'])]
            record['frozen_hashes']={}
            for stream,options in commands:
                d=sha_media(control,stream,options)
                assert sha_media(frozen,stream,options)==d
                record['frozen_hashes'][stream]=d
            command(page,'Edit','Undo')
            expected=before['tracks'][0]['clips'][0]['managedGrade']
            page.wait_for_function("state.tracks[0].clips[0].managedGrade.enabled!==false")
            page.locator('[data-clip="target"]').first.click();command(page,'Clip','Copy color grade')
            page.locator('[data-clip="reference"]').first.click()
            untouched=clip(page,'reference')
            command(page,'Clip','Paste color grade')
            page.wait_for_function("sel()?.clip.managedGrade?.version===3")
            assert clip(page,'reference')==dict(untouched,managedGrade=expected)
            command(page,'Edit','Undo');assert clip(page,'reference')==untouched
            command(page,'Edit','Redo');command(page,'File','Save project');page.wait_for_function('modified===persisted')
            record['selective_copy_paste_undo_redo']=True;save()
            assert not errors,errors
        recovery=dest/'Recover.vlogcraft'
        recovery.write_text('deliberately damaged disposable copy',encoding='utf8')
        project_store.backup_path(recovery).write_bytes(doc.read_bytes())
        with session(exe,dest/'recovery',project_path=recovery,offline=True) as (page,_,__,errors):
            assert page.evaluate('state.recovered') and clip(page,'target')['managedGrade']==clip(page,'reference')['managedGrade']==expected
            assert np.array_equal(image(ref(page,frame)),paused)
            assert not errors,errors
        record['recovered_picture_and_grades_exact']=True
    assert {p:hash_source(p) for p in paths}==original
    assert json.loads((dest/'session/process-ownership.json').read_bytes())['remaining_owned_processes']==0
    assert json.loads((dest/'recovery/process-ownership.json').read_bytes())['remaining_owned_processes']==0
    record.update(sources_unchanged=True,remaining_processes=0);save()
    print(json.dumps(record),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('exe','project','out'):p.add_argument(key,type=Path)
    a=p.parse_args();run(a.exe.resolve(),a.project.resolve(),a.out.resolve())
