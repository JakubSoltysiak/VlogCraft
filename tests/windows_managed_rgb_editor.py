"""Exercise managed RGB/LUT authoring in the isolated installed Windows editor."""
import argparse
import ctypes
from ctypes import wintypes
from hashlib import sha256
import json
import os
from pathlib import Path
import time
from unittest.mock import patch

import numpy as np
import psutil

from windows_managed_grade_editor import (
    FRAME, ProjectHistory, apply, audition, clip, command, compare_picture, composited,
    decoded, hold_real_preview, image, make_projects, project_store, ref, ref_after_save,
    server, session, show,
)
from windows_export_workflow import complete_dialog
from windows_inspector_key_draft import workspace
from windows_project_switcher import close_child, wait_for, window


INTERPRETATION = 'linear-rec2020-1000-v1'
CURVES = {
    'luminance': [32, 132, 395],
    'master': [24, 115, 425],
    'red': [35, 136, 440],
    'green': [14, 86, 386],
    'blue': [21, 112, 415],
}


def cube_file(root):
    cube = root/'Creative linear Rec.2020.cube'
    entries = [f'{.56*r+.07*g:.3f} {.72*g+.10*b:.3f} {1.15*b-.12*r:.3f}'
               for b in (0, 1) for g in (0, 1) for r in (0, 1)]
    cube.write_text('LUT_3D_SIZE 2\n'+'\n'.join(entries)+'\n', encoding='utf-8')
    return cube


def native_cube_picker(page, pid, path=None):
    """Activate the real WebView file input and operate its owned Win32 dialog."""
    user = ctypes.windll.user32
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    page.locator('#importLut').press('Enter')
    until = time.monotonic()+15
    picker = None
    while not picker and time.monotonic()<until:
        family = {pid, *(process.pid for process in psutil.Process(pid).children(recursive=True))}
        dialogs = []

        @callback
        def find(hwnd, _):
            owner = wintypes.DWORD()
            user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value in family and user.IsWindowVisible(hwnd):
                name = ctypes.create_unicode_buffer(80)
                user.GetClassNameW(hwnd, name, len(name))
                if name.value == '#32770':
                    dialogs.append(hwnd)
            return True

        user.EnumWindows(find, 0)
        assert len(dialogs) <= 1, 'Expected one native file picker in the owned process tree'
        if dialogs:
            picker = dialogs[0]
        else:
            time.sleep(.05)
    assert picker, 'The WebView native .cube file chooser did not open'
    handle = wintypes.HWND(picker)
    try:
        if path is None:
            assert user.PostMessageW(handle, 0x0111, 2, 0)
        else:
            complete_dialog(picker, path)
        wait_for(lambda: not user.IsWindow(handle))
    finally:
        if user.IsWindow(handle):
            user.PostMessageW(handle, 0x0111, 2, 0)


def import_with_delayed_adoption(page, host, cube):
    show(page, 'one', FRAME)
    page.click('#gradeLibrary > summary')
    native_cube_picker(page, host.pid)
    assert page.locator('#gradeImport').is_disabled()
    assert page.evaluate('Object.keys(state.luts).length') == 0
    native_cube_picker(page, host.pid, cube)
    page.wait_for_function("!$('gradeImport').disabled && $('importLut').files.length===1")
    page.evaluate("""()=>{
      const send=request;
      request=async (...args)=>{
        const result=await send(...args);
        if(args[0]==='lut/import'){
          request=send;
          window.importedLutId=result.id;
          await new Promise(resolve=>window.releaseLutImport=resolve);
        }
        return result;
      };
    }""")
    with page.expect_request(lambda r:r.url.endswith('/api/lut/import')) as sent:
        page.click('#gradeImport')
    assert sent.value.post_data_json['interpretation'] == INTERPRETATION
    page.wait_for_function('typeof window.releaseLutImport==="function"')
    ident = page.evaluate('window.importedLutId')
    page.click('#gradeCancel')
    show(page, 'two', 35)
    page.select_option('#managedCurveChannel', 'blue')
    page.fill('#managedCurve100', '104')
    page.evaluate("()=>{window.releaseLutImport();delete window.releaseLutImport;delete window.importedLutId;}")
    page.wait_for_function("id=>Array.from($('gradeLut').options).some(o=>o.value===id)", arg=ident)
    assert page.input_value('#gradeLut') == ''
    assert page.input_value('#managedCurve100') == '104'
    assert page.locator('#gradeImportStatus').inner_text() == ''
    assert 'managedGrade' not in clip(page, 'one') and 'managedGrade' not in clip(page, 'two')
    page.click('#gradeCancel')
    return ident


def author_curves(page):
    assert page.locator('#managedCurveEnabled').evaluate('e=>e===document.activeElement')
    page.locator('#managedCurveEnabled').press('Space')
    for channel, values in CURVES.items():
        page.select_option('#managedCurveChannel', channel)
        assert 'output at 100 cd/m²' in page.locator('#managedCurve100').get_attribute('aria-label')
        for knot, value in zip((18, 100, 400), values):
            field = page.locator(f'#managedCurve{knot}')
            field.click()
            field.press('Control+a')
            field.press_sequentially(str(value - (knot == 100)))
            if knot == 100:
                field.press('ArrowUp')
            assert field.input_value() == str(value)
    page.click('#managedResetChannel')
    assert page.input_value('#managedCurve100') == '100'
    page.fill('#managedCurve18', '21')
    page.fill('#managedCurve100', '112')
    page.fill('#managedCurve400', '415')
    page.select_option('#managedCurveChannel', 'master')
    assert page.input_value('#managedCurve100') == '115'
    page.select_option('#managedCurveChannel', 'luminance')
    assert page.input_value('#managedCurve100') == '132'


def check_workspace_draft(page):
    workspace(page, 'Edit')
    page.locator('[data-tab=project]').click()
    signature = 'JSON.stringify([state.tracks,state.output,undoStack,redoStack,editingIds(),playhead])'
    before = page.evaluate(signature)
    page.select_option('#sequenceAspect', 'custom')
    page.fill('#sequenceWidth', '1280')
    for name in ('Audio', 'Color', 'Edit'):
        workspace(page, name)
    assert page.input_value('#sequenceWidth') == '1280'
    assert page.evaluate(signature) == before


def return_to_grade_after_workspace_change(page, ident, expected):
    signature = 'JSON.stringify([state.tracks,state.output,undoStack,redoStack,editingIds(),playhead,modified])'
    before = page.evaluate(signature)
    page.select_option('#managedCurveChannel', 'blue')
    page.click('#gradeReturn')
    page.locator('#colorGradeDialog').wait_for(state='detached')
    for name in ('Audio', 'Edit', 'Color'):
        workspace(page, name)
    assert page.evaluate(signature) == before
    page.click('#colorWorkspaceGrade')
    assert page.input_value('#managedCurveChannel') == 'blue'
    assert page.input_value('#managedCurve100') == '112'
    assert page.input_value('#gradeLut') == ident
    assert page.input_value('#gradeStrengthValue') == '40'
    assert page.locator('#managedCurveEnabled').is_checked()
    assert page.locator('#managedLutEnabled').is_checked()
    assert page.locator('#gradePreviewImage').is_hidden()
    assert np.array_equal(audition(page, '#gradePreview'), expected)
    assert page.evaluate(signature) == before


def run(exe, root):
    root.mkdir(parents=True, exist_ok=False)
    project, other, source = make_projects(root)
    cube = cube_file(root)
    source_hash = sha256(source.read_bytes()).hexdigest()
    lut_hash = sha256(cube.read_bytes()).hexdigest()
    prefs = root/'preferences'
    ProjectHistory(prefs).visit(other)
    results = {'fixture': 'Generated Rec.709 footage, caption, marker and camera audio at 30000/1001'}
    with patch.dict(os.environ, {'VLOGCRAFT_PREFERENCES_DIR': str(prefs)}):
        with session(exe, root/'author', project_path=project, offline=True) as (page, host, _, errors):
            page.set_default_timeout(20000)
            wait_for(lambda: window(project))
            results['client'] = page.evaluate('({dpr:devicePixelRatio,width:innerWidth,height:innerHeight})')
            before = image(ref(page, FRAME))
            original_clip = clip(page, 'one')
            original_cue = clip(page, 'cue')
            workspace(page, 'Color')
            ident = import_with_delayed_adoption(page, host, cube)
            assignment = dict(id=ident, interpretation=INTERPRETATION, enabled=True, strength=.4)
            grade = dict(version=2, enabled=True, luminanceCurveNits=CURVES['luminance'],
                         rgbCurves={k:v for k,v in CURVES.items() if k != 'luminance'}, lut=assignment)
            show(page, 'one', FRAME)
            assert 'Rec.2020/D65' in page.locator('#managedLutContract').inner_text()
            author_curves(page)
            page.fill('#managedCurve100', '131')
            hold_real_preview(page)
            page.click('#gradePreview')
            page.wait_for_function('typeof window.releaseGradePreview==="function"')
            page.fill('#managedCurve100', '132')
            page.evaluate("""async()=>{
              window.releaseGradePreview();delete window.releaseGradePreview;
              await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
            }""")
            assert page.locator('#gradePreviewImage').is_hidden()
            curves = audition(page, '#gradePreview')
            assert not np.array_equal(curves, before)
            page.select_option('#gradeLut', ident)
            assert page.input_value('#gradeStrengthValue') == '100'
            full = audition(page, '#gradePreview')
            page.fill('#gradeStrengthValue', '0')
            assert np.array_equal(audition(page, '#gradePreview'), curves)
            page.fill('#gradeStrengthValue', '39')
            page.locator('#gradeStrengthValue').press('ArrowUp')
            assert page.input_value('#gradeStrengthValue') == '40'
            page.locator('#managedLutEnabled').press('Space')
            assert np.array_equal(audition(page, '#gradePreview'), curves)
            page.locator('#managedLutEnabled').press('Space')
            draft = audition(page, '#gradePreview')
            assert not np.array_equal(draft, curves) and not np.array_equal(draft, full)
            return_to_grade_after_workspace_change(page, ident, draft)
            dialog = page.locator('#colorGradeDialog')
            dialog.screenshot(path=str(root/'combined-draft.png'))
            expected_time = page.locator('#gradePreviewStatus').inner_text().split(' · ')[1]
            assert np.array_equal(audition(page, '#gradeCompare'), before)
            assert page.locator('#gradePreviewStatus').inner_text().split(' · ')[1] == expected_time
            dialog.screenshot(path=str(root/'saved-comparison.png'))
            count = page.evaluate('undoStack.length')
            apply(page)
            assert page.evaluate('undoStack.length') == count+1
            assert clip(page, 'one') == dict(original_clip, managedGrade=grade)
            assert np.array_equal(image(ref_after_save(page, FRAME)), draft)
            command(page, 'Edit', 'Undo')
            assert np.array_equal(image(ref_after_save(page, FRAME)), before)
            command(page, 'Edit', 'Redo')
            assert np.array_equal(image(ref_after_save(page, FRAME)), draft)

            show(page, 'one', FRAME)
            page.click('#managedRemoveLut')
            assert np.array_equal(audition(page, '#gradePreview'), curves)
            page.locator('#managedCurveEnabled').press('Space')
            assert np.array_equal(audition(page, '#gradePreview'), before)
            page.click('#gradeCancel')
            assert clip(page, 'one')['managedGrade'] == grade
            show(page, 'one', FRAME)
            page.fill('#managedCurve100', '139')
            page.click('#gradeReturn')
            page.locator('#colorGradeDialog').wait_for(state='detached')
            page.locator('[data-clip="two"]').first.click()
            page.locator('[data-clip="one"]').first.click()
            page.click('#colorWorkspaceGrade')
            assert page.input_value('#managedCurve100') == '132'
            page.keyboard.press('Escape')
            page.locator('#colorGradeDialog').wait_for(state='detached')
            show(page, 'one', FRAME)
            page.click('#gradeReset')
            assert page.input_value('#gradeLut') == '' and page.input_value('#managedCurve100') == '100'
            assert np.array_equal(audition(page, '#gradePreview'), before)
            apply(page)
            neutral = dict(version=2, enabled=False, luminanceCurveNits=[18, 100, 400], rgbCurves={}, lut=None)
            assert clip(page, 'one') == dict(original_clip, managedGrade=neutral)
            assert clip(page, 'cue') == original_cue
            command(page, 'Edit', 'Undo')
            page.locator('[data-clip="one"]').first.click()
            command(page, 'Clip', 'Copy color grade')
            untouched = clip(page, 'two')
            page.locator('[data-clip="two"]').first.click()
            command(page, 'Clip', 'Paste color grade')
            page.wait_for_function("sel()?.clip.managedGrade?.lut?.strength===.4")
            assert clip(page, 'two') == dict(untouched, managedGrade=grade)
            command(page, 'File', 'Save project')
            page.wait_for_function('modified===persisted')
            check_workspace_draft(page)
            page.click('#projectMenu')
            try:
                page.get_by_role('button', name='Open Other luminance project', exact=True).click()
                wait_for(lambda: window(other))
            finally:
                close_child(other)
            page.locator('[data-clip="two"]').first.click()
            page.click('#menuClip')
            assert page.get_by_role('menuitem', name='Paste color grade', exact=True).get_attribute('aria-disabled') == 'true'
            page.keyboard.press('Escape')
            assert not errors, errors

        moved = root/'Moved original creative LUT.cube'
        cube.rename(moved)
        with session(exe, root/'reopen', project_path=project, offline=True) as (page, _, __, errors):
            page.set_default_timeout(20000)
            assert clip(page, 'one')['managedGrade'] == clip(page, 'two')['managedGrade'] == grade
            assert np.array_equal(image(ref(page, FRAME)), draft)
            page.select_option('#playbackEngine', 'interactive')
            page.wait_for_function("$('playbackEngine').value==='rendered' && $('previewLayers').hidden")
            path = root/'managed-preview.mp4'
            first = composited(page, FRAME, path)
            results['composited_psnr_patch_error'] = compare_picture(decoded(path, FRAME-first, (640, 360)), draft)
            assert not errors, errors

        # Stage an invalid primary and a byte-for-byte copy of the saved project as its backup.
        recovery = root/'Recover managed RGB.vlogcraft'
        recovery.write_text('damaged project fixture', encoding='utf-8')
        project_store.backup_path(recovery).write_bytes(project.read_bytes())
        with session(exe, root/'recovery', project_path=recovery, offline=True) as (page, _, __, errors):
            assert page.evaluate('state.recovered')
            assert clip(page, 'one')['managedGrade'] == clip(page, 'two')['managedGrade'] == grade
            assert np.array_equal(image(ref(page, FRAME)), draft)
            assert not errors, errors

    original_backup, _ = project_store.load(project_store.backup_path(project), server.validate_document)
    assert ident in original_backup['luts']
    assert not cube.exists()
    assert sha256(moved.read_bytes()).hexdigest() == lut_hash
    assert sha256(source.read_bytes()).hexdigest() == source_hash
    for receipt in root.glob('*/process-ownership.json'):
        ownership = json.loads(receipt.read_bytes())
        assert ownership['remaining_owned_processes'] == ownership['job_members_at_cleanup'] == 0
    results.update(lut_id=ident, moved_cube_sha256=lut_hash, source_sha256=source_hash, frame=FRAME,
                   saved_patch=before[100,100].tolist(), curves_only_patch=curves[100,100].tolist(),
                   lut_40_percent_patch=draft[100,100].tolist(), lut_100_percent_patch=full[100,100].tolist(),
                   native_cube_picker='opened, cancelled, reopened, selected; owned Win32 commands used for completion',
                   workspace_draft='pointer round trip restored the selected curve and LUT controls without saving or changing history; clip switch discarded the retained draft',
                   stale_adoption='real preview response dropped after an edit; late library import left the next clip draft intact',
                   recovery='the installed editor opened the embedded grade and LUT from a known-good backup after primary corruption')
    (root/'managed-rgb-authoring.json').write_text(json.dumps(results, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(results), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe', type=Path)
    parser.add_argument('results', type=Path)
    args = parser.parse_args()
    run(args.exe.resolve(), args.results.resolve())
