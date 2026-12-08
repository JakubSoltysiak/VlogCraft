"""Exercise managed luminance authoring in the isolated Windows editor."""
import argparse
from copy import deepcopy
import ctypes
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'benchmarks')]
import color_management
from project_history import ProjectHistory
import project_store
import server
import timing
from windows_editing_tools import command, ffmpeg
from windows_grade_editor import audition, compare_picture, composited, decoded, image, ref, ref_after_save, show
from windows_project_switcher import close_child, wait_for, window
from windows_session import session

RATE = timing.rate('30000/1001')
FRAME = 7
CURVE = {'version': 1, 'enabled': True, 'luminanceCurveNits': [38, 165, 440]}


def make_projects(root):
    original = root/'Generated neutral patches.mp4'
    ffmpeg('-f','lavfi','-i','color=0x787878:s=640x360:r=30000/1001:d=1.5',
           '-f','lavfi','-i','sine=frequency=550:sample_rate=48000:duration=1.5',
           '-vf','drawbox=x=iw/2:y=0:w=iw/2:h=ih:color=0xa2a2a2:t=fill,format=yuv420p',
           '-c:v','libx264','-c:a','aac','-shortest',original)
    state = server.default_state()
    state['name'] = 'Managed luminance study'
    state['output'].update(width=640,height=360,fps=str(RATE),preset='ultrafast',encoder='libx264',
                           color=dict(version=1,workingSpace=color_management.WORKING,output='sdr',sdrWhiteNits=160))
    source = dict(server.probe(original),id='patches',kind='video',path=str(original),name=original.name)
    state['assets'] = [source]
    video = server.default_clip(source)
    video.update(id='one',end=float(24/RATE),inputColor={'profile':'rec709','range':'limited','pixelAspect':'square'},
                 hdrExposure=.2,contrast=1.05,saturation=.94,volume=.72)
    second = deepcopy(video)
    second.update(id='two',position=float(30/RATE),hdrExposure=-.1,contrast=1.02,volume=.5)
    state['tracks'][1]['clips'] = [video, second]
    cue = dict(server.default_title(0),id='cue',textLayout='caption',text='Generated caption',end=float(10/RATE),
               fadeIn=0,fadeOut=0,titleAlign='lower',captionBackground=True)
    state['tracks'].insert(0,dict(server.make_track('video',3),role='captions',clips=[cue]))
    state['markers'] = [dict(id='first-picture-marker',label='Patch comparison',positionTick=FRAME*4004)]
    project = root/'Managed luminance study.vlogcraft'
    other = root/'Other luminance project.vlogcraft'
    project_store.save(project,timing.encode(state),server.validate_document)
    state['name'] = 'Other luminance project'
    project_store.save(other,timing.encode(state),server.validate_document)
    return project, other, original


def clip(page, ident):
    return page.evaluate('id=>state.tracks.flatMap(t=>t.clips).find(c=>c.id===id)', ident)


def apply(page):
    with page.expect_response(lambda r:r.url.endswith('/api/grade/check')) as response:
        page.click('#gradeApply')
    assert response.value.ok,response.value.text()
    page.locator('#colorGradeDialog').wait_for(state='detached')


def keyboard(page, chord):
    page.locator('#timelineScroller').focus()
    page.keyboard.press(chord)


def set_output(page, mode):
    page.click('#exportBtn')
    page.wait_for_function("!$('encoderChoice').disabled")
    page.select_option('#colorOutput',mode)
    page.locator('#applyColorSetup').evaluate("button=>{for(let node=button.parentElement;node;node=node.parentElement)if(node.tagName==='DETAILS')node.open=true;}")
    if mode=='sdr':page.fill('#sdrWhiteNits','160')
    page.click('#applyColorSetup')
    page.wait_for_function("mode=>(state.output.color?.output||'legacy')===mode && persisted===modified",arg=mode)
    page.click('[data-close="exportModal"]')


def linked_edits(page):
    page.locator('[data-clip="one"]').first.click()
    keyboard(page,'Control+d')
    assert page.evaluate("state.tracks.flatMap(t=>t.clips).filter(c=>c.managedGrade).length")==3
    keyboard(page,'Control+z')
    page.locator('[data-clip="one"]').first.click()
    command(page,'Edit','Advanced timeline edits…')
    page.select_option('dialog[open] [name=command]','extractAudio')
    page.get_by_role('button',name='Apply',exact=True).click()
    assert clip(page,'one')['managedGrade']==CURVE
    assert page.evaluate("state.tracks.flatMap(t=>t.clips).some(c=>c.kind==='audio'&&c.linkId&&!Object.hasOwn(c,'managedGrade'))")
    page.locator('[data-clip="one"]').first.click()
    page.evaluate('seek(atFrame(12))')
    keyboard(page,'s')
    assert page.evaluate("state.tracks.flatMap(t=>t.clips).filter(c=>c.linkId && c.kind==='video' && c.managedGrade).length")==2
    keyboard(page,'Control+z')
    page.locator('[data-clip="one"]').first.click()
    command(page,'Edit','Advanced timeline edits…')
    page.select_option('dialog[open] [name=command]','move')
    page.fill('dialog[open] [name=offset]','2')
    page.get_by_role('button',name='Apply',exact=True).click()
    assert page.evaluate("state.tracks.flatMap(t=>t.clips).filter(c=>c.linkId).every(c=>frameIndex(c.position)===2)")
    keyboard(page,'Control+z')
    page.locator('[data-clip="one"]').first.click()
    baseline = page.evaluate('JSON.stringify(state.tracks)')
    keyboard(page,'Control+c')
    page.evaluate('seek(duration())')
    keyboard(page,'Control+v')
    assert page.evaluate("state.tracks.flatMap(t=>t.clips).filter(c=>frameIndex(c.position)===54).length")==2
    assert page.evaluate("state.tracks.flatMap(t=>t.clips).some(c=>frameIndex(c.position)===54&&c.kind==='video'&&c.managedGrade)")
    keyboard(page,'Control+x')
    assert page.evaluate('JSON.stringify(state.tracks)')==baseline
    keyboard(page,'Control+v')
    assert page.evaluate("state.tracks.flatMap(t=>t.clips).filter(c=>frameIndex(c.position)===54).length")==2
    keyboard(page,'Control+z')
    assert page.evaluate('JSON.stringify(state.tracks)')==baseline


def hold_real_preview(page):
    """Delay adoption of one real compositor result while controls change."""
    page.evaluate("""()=>{
      const original=request;
      request=async (...args)=>{
        const result=await original(...args);
        if(args[0]==='grade/frame'){
          request=original;
          await new Promise(resolve=>window.releaseGradePreview=resolve);
        }
        return result;
      };
    }""")


def run(exe, root):
    root.mkdir(parents=True,exist_ok=False)
    project,other,source = make_projects(root)
    source_hash = sha256(source.read_bytes()).hexdigest()
    prefs = root/'preferences'
    ProjectHistory(prefs).visit(other)
    results = {'fixture':'Generated Rec.709 neutral patches and caption at 30000/1001 with audible camera audio'}
    with patch.dict(os.environ,{'VLOGCRAFT_PREFERENCES_DIR':str(prefs)}):
        with session(exe,root/'author',project_path=project,offline=True) as (page,_,__,errors):
            page.set_default_timeout(16000)
            wait_for(lambda:window(project))
            physical = page.evaluate('({dpr:devicePixelRatio,width:innerWidth,height:innerHeight})')
            physical['window_dpi'] = ctypes.windll.user32.GetDpiForWindow(ctypes.c_void_p(window(project)))
            assert physical['window_dpi'] > 0
            physical['display_scale_percent'] = round(100*physical['window_dpi']/96,2)
            results['physical'] = physical
            before = image(ref(page,FRAME))
            show(page,'one',FRAME)
            dialog = page.locator('#colorGradeDialog')
            assert page.locator('#managedCurveEnabled').evaluate('e=>e===document.activeElement')
            page.locator('#managedCurveEnabled').press('Space')
            page.fill('#managedCurve18','73')
            assert page.locator('#gradeApply').is_disabled()
            assert '4.5 to 72' in page.locator('#gradeCommitStatus').inner_text()
            page.fill('#managedCurve18','38')
            page.fill('#managedCurve100','26')
            assert page.locator('#gradePreview').is_disabled()
            assert 'preceding' in page.locator('#gradeCommitStatus').inner_text()
            page.fill('#managedCurve100','164')
            page.locator('#managedCurve100').press('ArrowUp')
            assert page.input_value('#managedCurve100')=='165'
            page.fill('#managedCurve400','440')
            assert 'managedGrade' not in clip(page,'one')

            page.fill('#managedCurve18','37')
            hold_real_preview(page)
            page.click('#gradePreview')
            page.wait_for_function('typeof window.releaseGradePreview==="function"')
            page.fill('#managedCurve18','38')
            page.evaluate("""async()=>{
              window.releaseGradePreview();delete window.releaseGradePreview;
              await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
            }""")
            assert page.locator('#gradePreviewImage').is_hidden()
            draft = audition(page,'#gradePreview')
            assert abs(draft[100,100].astype(int)-before[100,100]).max()>=12
            dialog.screenshot(path=str(root/'managed-draft-physical.png'))
            assert np.array_equal(audition(page,'#gradeCompare'),before)
            dialog.screenshot(path=str(root/'managed-saved-comparison.png'))
            views = []
            for width,height in [(1050,650),(1440,820)]:
                page.set_viewport_size(dict(width=width,height=height))
                assert page.locator('#gradeApply').is_visible()
                assert dialog.evaluate('e=>e.getBoundingClientRect().right<=innerWidth+1&&e.getBoundingClientRect().bottom<=innerHeight+1')
                dialog.screenshot(path=str(root/f'managed-viewport-{width}x{height}.png'))
                views.append([width,height])
            results['emulated_client_sizes'] = views
            count = page.evaluate('undoStack.length')
            apply(page)
            assert page.evaluate('undoStack.length')==count+1
            assert clip(page,'one')['managedGrade']==CURVE
            assert np.array_equal(image(ref_after_save(page,FRAME)),draft)
            command(page,'Edit','Undo')
            assert np.array_equal(image(ref_after_save(page,FRAME)),before)
            command(page,'Edit','Redo')
            assert np.array_equal(image(ref_after_save(page,FRAME)),draft)

            show(page,'one',FRAME)
            page.uncheck('#managedCurveEnabled')
            assert np.array_equal(audition(page,'#gradePreview'),before)
            page.keyboard.press('Escape')
            assert clip(page,'one')['managedGrade']==CURVE
            show(page,'one',FRAME)
            page.click('#gradeReset')
            assert page.input_value('#managedCurve100')=='100'
            assert np.array_equal(audition(page,'#gradePreview'),before)
            previous = clip(page,'one')
            apply(page)
            assert clip(page,'one')==dict(previous,managedGrade={'version':1,'enabled':False,'luminanceCurveNits':[18,100,400]})
            command(page,'Edit','Undo')
            assert clip(page,'one')['managedGrade']==CURVE
            show(page,'one',FRAME)
            page.fill('#managedCurve100','148')
            page.click('#gradeCancel')
            assert clip(page,'one')['managedGrade']==CURVE
            show(page,'one',FRAME)
            page.route('**/api/grade/frame',lambda route:route.fulfill(status=400,json={'error':'Injected preview failure'}),times=1)
            page.click('#gradePreview')
            page.wait_for_function("$('gradePreviewStatus').textContent.includes('Injected preview failure')")
            dialog.screenshot(path=str(root/'preview-error.png'))
            assert np.array_equal(audition(page,'#gradePreview'),draft)
            page.click('#gradeCancel')

            page.locator('[data-clip="one"]').first.click()
            command(page,'Clip','Copy color grade')
            page.locator('[data-clip="two"]').first.click()
            untouched = clip(page,'two')
            command(page,'Clip','Paste color grade')
            page.wait_for_function("sel()?.clip.managedGrade?.luminanceCurveNits[1]===165")
            assert clip(page,'two')==dict(untouched,managedGrade=CURVE)
            linked_edits(page)

            page.evaluate('seek(atFrame(17))')
            keyboard(page,'m')
            command(page,'Timeline','Previous marker')
            assert page.evaluate('frameIndex(playhead)')==FRAME
            assert clip(page,'cue')['text']=='Generated caption'
            keyboard(page,'Control+s')
            page.wait_for_function('persisted===modified')
            set_output(page,'legacy')
            assert clip(page,'one')['managedGrade']==CURVE
            assert 'managed monitor' in page.locator('#programPreviewStatus').inner_text()
            assert page.locator('#previewLayers').is_hidden()
            show(page,'one',FRAME)
            assert page.locator('#gradePreview').is_disabled()
            assert 'Choose Managed SDR or HDR10' in page.locator('#gradePreviewStatus').inner_text()
            page.uncheck('#managedCurveEnabled')
            apply(page)
            assert clip(page,'one')['managedGrade']==dict(CURVE,enabled=False)
            command(page,'Edit','Undo')
            assert clip(page,'one')['managedGrade']==CURVE
            set_output(page,'sdr')
            assert np.array_equal(image(ref(page,FRAME)),draft)
            page.click('#projectMenu')
            try:
                page.get_by_role('button',name='Open Other luminance project',exact=True).click()
                wait_for(lambda:window(other))
            finally:
                close_child(other)
            page.locator('[data-clip="two"]').first.click()
            page.click('#menuClip')
            assert page.get_by_role('menuitem',name='Paste color grade',exact=True).get_attribute('aria-disabled')=='true'
            page.keyboard.press('Escape')
            assert not errors,errors

        with session(exe,root/'reopen',project_path=project,offline=True) as (page,_,__,errors):
            page.set_default_timeout(16000)
            assert clip(page,'one')['managedGrade']==clip(page,'two')['managedGrade']==CURVE
            assert np.array_equal(image(ref(page,FRAME)),draft)
            page.select_option('#playbackEngine','interactive')
            page.wait_for_function("$('playbackEngine').value==='rendered' && $('previewLayers').hidden")
            if page.locator('#playbackEngine option[value=native]').is_enabled():
                page.select_option('#playbackEngine','native')
                assert 'Native GPU preview cannot show' in page.locator('#programPreviewStatus').inner_text()
                assert page.locator('#previewLayers').is_hidden()
                page.select_option('#playbackEngine','rendered')
                results['native_ui_refusal'] = 'observed'
            else:
                results['native_ui_refusal'] = 'hardware option unavailable in this session'
            page.evaluate('seek(atFrame(7))')
            page.click('#monitorSettings')
            page.get_by_role('menuitem',name='Reference frame (original media)',exact=True).click()
            page.locator('#referenceColorLabel').wait_for()
            assert np.array_equal(image(page.locator('#referenceImage').get_attribute('src')),draft)
            path = root/'managed-preview.mp4'
            start = composited(page,FRAME,path)
            results['composited_psnr_patch_error'] = compare_picture(decoded(path,FRAME-start,(640,360)),draft)
            assert not errors,errors

    assert sha256(source.read_bytes()).hexdigest()==source_hash
    result,_ = project_store.load(project,server.validate_document)
    recovery = root/'Recovery copy.vlogcraft'
    recovery.write_bytes(project_store.backup_path(project).read_bytes())
    assert result['tracks'][2]['clips'][0]['managedGrade']==CURVE
    recovered,_ = project_store.load(recovery,server.validate_document)
    assert recovered['tracks'][2]['clips'][0]['managedGrade']==CURVE
    for receipt in root.glob('*/process-ownership.json'):
        ownership = json.loads(receipt.read_bytes())
        assert ownership['remaining_owned_processes']==ownership['job_members_at_cleanup']==0
    results.update(saved_patch=before[100,100].tolist(),draft_patch=draft[100,100].tolist(),
                   unchanged_generated_media_sha256=source_hash, project_switch='recent project opened and grade clipboard cleared',
                   preview_recovery='delayed real response discarded; retry after injected HTTP error matched saved settings')
    (root/'managed-authoring.json').write_text(json.dumps(results,indent=2),encoding='utf-8')
    print(json.dumps(results),flush=True)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe',type=Path)
    parser.add_argument('results',type=Path)
    args = parser.parse_args()
    run(args.exe.resolve(),args.results.resolve())
