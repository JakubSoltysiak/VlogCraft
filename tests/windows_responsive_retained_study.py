"""Verify the same disposable mixed camera, grade, bin and preset study across install changes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
from unittest.mock import patch

import project_store
import server
import timing
from windows_camera_library import digest
from windows_editor_workflow import read_project
from windows_grade_editor import image, ref, show
from windows_session import session

PRESET='Combined study colour'

def run(exe, root, stage):
    root=root.resolve()
    doc=root/'Combined.vlogcraft'
    qa=root.parent
    if stage=='seed':
        root.mkdir(exist_ok=False)
        study=read_project(qa/'grade-2'/'Grading.vlogcraft')
        library=read_project(qa/'library-build3d'/'Media study.vlogcraft')
        source=next(c for t in library['tracks'] for c in t['clips'])
        study['tracks'][0]['clips'].append(dict(source,position=4,end=.25))
        study['assets'].extend(library['assets'])
        study['output'].update({k:library['output'][k] for k in ('mediaLibrary','capturePrivacy')})
        study['output'].update(width=320,height=180)
        study['name']='Combined study'
        encoded=timing.encode(study)
        server.validate_document(encoded)
        project_store.save(doc,encoded,server.validate_document)
        shutil.copytree(qa/'library-build3d'/'preferences'/'camera-profiles',root/'preferences'/'camera-profiles')
    state=read_project(doc)
    paths={a['id']:Path(a['path']) for a in state['assets']}
    before={k:digest(p) for k,p in paths.items()}
    with patch.dict(os.environ,{'VLOGCRAFT_PREFERENCES_DIR':str(root/'preferences')}):
        with session(exe,root/stage,project_path=doc,offline=True) as (page,host,_,errors):
            actual=page.evaluate("""()=>({grade:state.tracks.flatMap(t=>t.clips).find(c=>c.id==='target').managedGrade,
                library:state.output.mediaLibrary,privacy:state.output.capturePrivacy,ids:state.assets.map(a=>a.id)})""")
            assert actual['grade']['version']==3 and actual['grade']['selective']['flags']['ellipse']
            assert len(actual['library']['assignments'])==3 and actual['library']['bins'] and actual['library']['smart']
            assert actual['privacy']['policy']=='copy' and len(actual['ids'])==6
            sample=[hashlib.sha256(image(ref(page,f)).tobytes()).hexdigest() for f in (6,97)]
            assert len(set(sample))==2
            show(page,'target',6)
            page.get_by_text('Creative presets',exact=True).click()
            if stage=='seed':
                page.get_by_label('New user preset').fill(PRESET)
                with page.expect_response(lambda r:r.url.endswith('/api/grade/presets') and r.request.post_data_json.get('operation')=='save') as response:
                    page.get_by_role('button',name='Save draft as preset').click()
                assert response.value.ok,response.value.text()
            choice=page.locator('.selective-field').filter(has_text='Preset').locator('select').first
            choice.select_option(label=PRESET)
            with page.expect_response(lambda r:r.url.endswith('/api/grade/presets') and r.request.post_data_json.get('operation')=='load') as response:
                page.get_by_role('button',name='Load into draft').click()
            assert response.value.ok
            page.click('#gradeCancel');assert not errors,errors
    assert {k:digest(p) for k,p in paths.items()}==before
    assert json.loads((root/stage/'process-ownership.json').read_bytes())['remaining_owned_processes']==0
    receipt={'project_state':actual,'reference_pictures':sample,'sources':before,'user_preset_loaded':True}
    if stage!='seed':
        assert receipt==json.loads((root/'seed.json').read_bytes())
    (root/(stage+'.json')).write_text(json.dumps(receipt,indent=2),encoding='utf8')
    print(stage,'passed; six assets, three assignments, two decoded pictures, preset recall, sources and process cleanup')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('exe',type=Path);p.add_argument('root',type=Path);p.add_argument('stage',choices=('seed','updated','reinstalled'));a=p.parse_args()
    run(a.exe,a.root,a.stage)
