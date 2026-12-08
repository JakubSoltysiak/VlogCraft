"""Reproduce or qualify keyframe draft restoration in an installed Windows editor."""
import argparse
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

from PIL import Image, ImageDraw
from playwright.sync_api import expect

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'benchmarks')]
from windows_session import session


TARGET, OTHER = 'Draft slate A.png', 'Draft slate B.png'
ORIGINAL = [{'time': 0, 'value': 0, 'mode': 'linear'},
            {'time': 1, 'value': 1, 'mode': 'ease-out'}]
HANDLES = '0.31, 0.12, 0.71, 0.96'
UPDATED = [ORIGINAL[0], {'time': 1.5, 'value': 0.7, 'mode': 'bezier',
                        'handles': [float(value) for value in HANDLES.split(',')]}]
SIGNATURE = 'JSON.stringify([state.tracks,state.output,undoStack,redoStack,editingIds(),playhead,isPlaying])'


def seed(page, results):
    paths = []
    for name, color in ((TARGET, '#557582'), (OTHER, '#80634d')):
        path = results / name
        image = Image.new('RGB', (320, 180), color)
        draw = ImageDraw.Draw(image)
        draw.line((0, 0, 319, 179), fill='#e7e7e7', width=3)
        draw.text((12, 145), path.stem, fill='white')
        image.save(path)
        paths.append(str(path))
    imported = page.evaluate("paths=>request('import','POST',{paths,autoProxy:false})", paths)
    assert not imported['errors'] and len(imported['assets']) == 2
    # Seed saved curves at an exact source clock. Editor interactions below use the UI.
    page.evaluate("""async ({names,keys})=>{
      state=await request('state');
      state.output.fps=30;
      const tracks=state.tracks.filter(t=>t.type==='video');
      for(const [index,name] of names.entries()){
        const clip=clipFromAsset(state.assets.find(a=>a.name===name));
        const x=structuredClone(keys);x[1].value=index===0?1:0.4;
        const y=structuredClone(keys);y[1].value=0.45;
        clip.keys={x,y};tracks[index].clips=[clip];
      }
      redraw();save();
    }""", {'names': [TARGET, OTHER], 'keys': ORIGINAL})
    command(page, 'File', 'Save project')
    page.wait_for_function('modified===persisted')


def command(page, menu, label):
    page.locator('#menu' + menu).click()
    page.get_by_role('menuitem', name=label, exact=True).click()


def workspace(page, name):
    nav = page.get_by_role('navigation', name='Workspaces')
    button = nav.get_by_role('button', name=name, exact=True)
    if button.is_visible():
        button.click()
        expect(button).to_have_attribute('aria-current', 'true')
        route = 'Workspaces button'
    else:
        command(page, 'View', name + ' workspace')
        route = 'View menu'
    expect(page.locator('body')).to_have_attribute('data-workspace', name)
    return route


def clip(page, name):
    page.locator('[data-tab=clip]').click()
    page.locator('.track-clip').filter(has=page.get_by_text(name, exact=True)).click()
    expect(page.locator('#inspectorContent .prop-name')).to_have_text(name)
    group = page.locator('details.inspector-group[data-section=ANIMATION]')
    panel = page.locator('#animationPanel')
    for details in (group, panel):
        if details.get_attribute('open') is None:
            details.locator(':scope > summary').click()
    expect(page.locator('#curveKeyList')).to_be_visible()


def ui_state(page):
    return page.evaluate("""()=>{
      const clip=sel()?.clip;
      const fields=Object.fromEntries(['Property','KeyList','Time','Value','Mode','Handles']
        .map(name=>[name,$('curve'+name)?.value??null]));
      return {workspace:workspacePreset,inspector_tab:insTab,clip:assetById(clip?.assetId)?.name??null,
        playhead_frame:frameIndex(playhead),fps:sequenceRate(),playing:isPlaying,
        fields,action:$('keySet')?.textContent??null,
        committed:clip?.keys?.[fields.Property]??null,undo:undoStack.length,redo:redoStack.length};
    }""")


def input_text(page, selector, text):
    field = page.locator(selector)
    field.click()
    field.press('Control+a')
    field.press_sequentially(text)
    expect(field).to_have_value(text)


def select_key(page, keyboard, index, frame, value):
    keys = page.locator('#curveKeyList')
    keys.press(keyboard)
    expect(keys).to_have_value(str(index))
    expect(page.locator('#curveValue')).to_have_value(value)
    expect(page.locator('#keySet')).to_have_text('Update key')
    observed = ui_state(page)
    assert observed['playhead_frame'] == frame and not observed['playing'], observed


def at_a(page):
    clip(page, OTHER)
    command(page, 'Timeline', 'Go to start')
    clip(page, TARGET)
    observed = ui_state(page)
    assert observed['committed'] == ORIGINAL and observed['fps'] == 30, observed
    assert observed['fields']['Property'] == 'x' and observed['fields']['KeyList'] == '0', observed
    assert observed['fields']['Value'] == '0' and observed['playhead_frame'] == 0, observed
    assert not observed['playing'], observed
    return observed


def round_trip(page, destination):
    before = page.evaluate(SIGNATURE)
    outbound = workspace(page, destination)
    if destination == 'Audio':
        expect(page.locator('[data-tab=project]')).to_have_attribute('aria-pressed', 'true')
        expect(page.locator('#curveValue')).to_have_count(0)
    else:
        expect(page.locator('#inspectorContent > .inspector-group').first).to_have_attribute(
            'data-section', 'COLOR GRADE')
    inbound = workspace(page, 'Edit')
    assert page.evaluate(SIGNATURE) == before, 'Workspace round trip changed project state or history'
    return [outbound, inbound]


def capture(page, results, filename):
    page.locator('#curveValue').scroll_into_view_if_needed()
    page.screenshot(path=str(results / filename), animations='disabled')


def exercise(page, results, report, baseline):
    for destination in ('Color', 'Audio'):
        report['stage'] = 'Edit → ' + destination + ' → Edit'
        evidence = report['workspace_round_trips'][destination] = {'mounted_at_A': at_a(page)}
        select_key(page, 'ArrowDown', 1, 30, '1')
        evidence['selected_B'] = ui_state(page)
        input_text(page, '#curveValue', '0.7')
        evidence['pending_before'] = ui_state(page)
        capture(page, results, destination.lower() + '-pending.png')
        evidence['pointer_navigation'] = round_trip(page, destination)
        after = evidence['after_return'] = ui_state(page)
        capture(page, results, destination.lower() + '-returned.png')
        assert after['fields']['KeyList'] == '1' and after['action'] == 'Update key', after
        assert after['playhead_frame'] == 30 and after['committed'] == ORIGINAL, after
        assert after['fields']['Value'] == ('1' if baseline else '0.7'), after
        evidence['outcome'] = 'pending value lost' if baseline else 'pending value restored'
        evidence['project_and_history_unchanged'] = True

    if baseline:
        return

    report['stage'] = 'Invalidate on keyframe, parameter and clip changes'
    select_key(page, 'ArrowUp', 0, 0, '0')
    select_key(page, 'ArrowDown', 1, 30, '1')
    report['keyframe_invalidation'] = ui_state(page)
    input_text(page, '#curveValue', '0.66')
    parameter = page.locator('#curveProperty')
    parameter.press('ArrowDown')
    expect(parameter).to_have_value('y')
    expect(page.locator('#curveValue')).to_have_value('0.45')
    parameter.press('ArrowUp')
    expect(parameter).to_have_value('x')
    expect(page.locator('#curveValue')).to_have_value('1')
    report['parameter_invalidation'] = ui_state(page)

    input_text(page, '#curveValue', '0.66')
    clip(page, OTHER)
    expect(page.locator('#curveValue')).to_have_value('0.4')
    report['other_clip'] = ui_state(page)
    page.locator('#curveCopy').click()
    clip(page, TARGET)
    expect(page.locator('#curveValue')).to_have_value('1')
    report['clip_invalidation'] = ui_state(page)

    report['stage'] = 'Invalidate on committing a different curve'
    input_text(page, '#curveValue', '0.66')
    page.locator('#curvePaste').click()
    expect(page.locator('#curveValue')).to_have_value('0.4')
    round_trip(page, 'Audio')
    expect(page.locator('#curveValue')).to_have_value('0.4')
    report['committed_curve_invalidation'] = ui_state(page)
    assert report['committed_curve_invalidation']['committed'] == report['other_clip']['committed']
    command(page, 'Edit', 'Undo')

    report['stage'] = 'Restore value, source time, interpolation and Bézier handles'
    at_a(page)
    select_key(page, 'ArrowDown', 1, 30, '1')
    input_text(page, '#curveValue', '0.7')
    input_text(page, '#curveTime', '1.5')
    page.locator('#curveMode').press('End')
    expect(page.locator('#curveMode')).to_have_value('bezier')
    input_text(page, '#curveHandles', HANDLES)
    pending = report['related_fields_pending'] = ui_state(page)
    round_trip(page, 'Color')
    round_trip(page, 'Audio')
    restored = report['related_fields_restored'] = ui_state(page)
    assert restored == pending, (pending, restored)
    expect(page.locator('#curveHandles')).to_be_visible()
    capture(page, results, 'related-fields-restored.png')

    report['stage'] = 'Update key once, then Undo and Redo'
    page.get_by_role('button', name='Update key', exact=True).click()
    committed = report['updated'] = ui_state(page)
    assert committed['committed'] == UPDATED and committed['undo'] == pending['undo'] + 1, committed
    assert committed['redo'] == 0 and committed['playhead_frame'] == 45, committed
    command(page, 'Edit', 'Undo')
    clip(page, TARGET)
    select_key(page, 'End', 1, 30, '1')
    undone = report['undone'] = ui_state(page)
    assert undone['committed'] == ORIGINAL and undone['undo'] == pending['undo'] and undone['redo'] == 1, undone
    command(page, 'Edit', 'Redo')
    clip(page, TARGET)
    select_key(page, 'End', 1, 45, '0.7')
    redone = report['redone'] = ui_state(page)
    assert redone['committed'] == UPDATED and redone['undo'] == committed['undo'] and redone['redo'] == 0, redone
    report['stage'] = 'Save project through File menu'
    command(page, 'File', 'Save project')
    page.wait_for_function('modified===persisted')


def record_failure(page, results, report):
    try:
        report['state_at_failure'] = ui_state(page)
        page.screenshot(path=str(results / 'failure.png'), timeout=3000)
    except Exception:
        pass  # The session may have disconnected. Preserve its own lifecycle evidence.


def run(executable, results, baseline=False):
    results = results.resolve()
    results.mkdir(parents=True, exist_ok=False)
    project = results / 'Inspector key drafts.vlogcraft'
    report = {'mode': 'baseline' if baseline else 'candidate', 'status': 'incomplete',
              'stage': 'Launch installed editor', 'workspace_round_trips': {},
              'fixture': 'Generated PNGs and saved curves seeded programmatically. Assertions read the live UI and project model.',
              'interaction': 'Pointer clicks and keyboard input to the installed WebView. Reopen launches a fresh editor session with the saved project.'}
    try:
        with patch.dict(os.environ, VLOGCRAFT_PREFERENCES_DIR=str(results / 'preferences')):
            with session(executable, results / 'session', offline=True, project_path=project) as (page, _, _, errors):
                try:
                    page.set_default_timeout(12000)
                    report['stage'] = 'Create and save synthetic fixture'
                    seed(page, results)
                    exercise(page, results, report, baseline)
                    assert not errors, errors
                except Exception:
                    record_failure(page, results, report)
                    raise
            if not baseline:
                report['stage'] = 'Reopen saved project in a fresh installed editor session'
                with session(executable, results / 'reopen', offline=True, project_path=project) as (page, _, _, errors):
                    try:
                        page.set_default_timeout(12000)
                        clip(page, TARGET)
                        select_key(page, 'End', 1, 45, '0.7')
                        reopened = report['reopened'] = ui_state(page)
                        assert reopened['committed'] == UPDATED and reopened['fields']['Mode'] == 'bezier', reopened
                        assert reopened['fields']['Handles'] == HANDLES, reopened
                        capture(page, results, 'reopened-key.png')
                        assert not errors, errors
                    except Exception:
                        record_failure(page, results, report)
                        raise
        report['status'] = 'original loss reproduced' if baseline else 'candidate passed'
    except Exception as error:
        report['status'] = 'failed'
        report['failure_type'] = type(error).__name__
        raise
    finally:
        (results / 'verification.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf8')
    print(report['status'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('executable', type=Path)
    parser.add_argument('results', type=Path)
    parser.add_argument('--baseline', action='store_true', help='Verify and record the original loss.')
    run(**vars(parser.parse_args()))
