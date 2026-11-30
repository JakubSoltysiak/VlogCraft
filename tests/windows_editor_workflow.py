"""Exercise VC-EDIT-001 with a visible Windows editor and disposable project copies."""
from argparse import ArgumentParser
from contextlib import contextmanager
from pathlib import Path
import hashlib
import json
import os
import shutil
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'benchmarks')]
import timing


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def read_project(path):
    document = json.loads(path.read_text(encoding='utf-8-sig'))
    return timing.decode(document) if document['version'] == 4 else document


def source_controls(page, asset, control):
    return page.locator(f'[data-asset="{asset["id"]}"] [data-{control}]')


def media_fixture(malta, apartment):
    assets = {a['id']: a for a in malta['assets']}
    track = next(t for t in malta['tracks'] if t['type'] == 'video' and t['clips'])
    candidates = {}
    for c in sorted(track['clips'], key=lambda clip: clip['position']):
        a = assets.get(c['assetId'])
        if (a and a['kind'] == 'video' and a.get('hasAudio') and a.get('duration', 0) >= 3
                and Path(a['path']).suffix.lower() == '.mp4' and Path(a['path']).is_file()):
            candidates.setdefault(a['id'], (c['position'], a))
    smallest = sorted(candidates.values(), key=lambda item: item[1]['size'])[:3]
    if len(smallest) != 3:
        raise ValueError('The first project needs three accessible MP4 sources with camera audio.')
    footage = [asset for _, asset in sorted(smallest, key=lambda row: row[0])]
    photo = next(a for a in assets.values() if a['kind'] == 'image' and Path(a['path']).is_file())
    soundtrack = next(a for a in apartment['assets'] if
                      a['kind'] == 'audio' and a.get('duration', 0) >= 18 and Path(a['path']).is_file())
    return footage, photo, soundtrack


def arrange(page, footage, soundtrack):
    page.evaluate("""() => {
        stopPlayback(); snapshot();
        for (const track of state.tracks) track.clips=[];
        selectedId=null; multiple.clear(); playhead=0; delete state.output.color;
        state.output.width=1280; state.output.height=720;
        $('playbackEngine').value='interactive';
        $('previewSource').value='original';
        $('previewSource').dispatchEvent(new Event('change'));
        redraw(); save();
    }""")
    for a in footage:
        page.evaluate('path => importNative([path])', a['path'])
        assert page.evaluate('sel()?.clip.kind') == 'video'
        assert page.evaluate("""() => commitEdit('trimRight', {
            frames: frameIndex(3)-frameIndex(lengthOf(sel().clip))
        })""")
        if page.locator('#menuEdit').count():
            page.locator('#menuEdit').click()
        page.locator('#editCommands').click()
        page.locator('dialog[open] [name=command]').select_option('extractAudio')
        page.locator('dialog[open] button.primary').click()
        page.wait_for_function("!document.querySelector('dialog[open]')")
    page.evaluate('path => importNative([path])', soundtrack['path'])
    assert page.evaluate('sel()?.clip.kind') == 'audio'
    assert page.evaluate("""() => commitEdit('trimRight', {
        frames: frameIndex(18)-frameIndex(lengthOf(sel().clip))
    })""")


def positions(page, asset_ids):
    return page.evaluate("""ids => Object.fromEntries(ids.map(id => [id,
        state.tracks.flatMap(t => t.clips.filter(c => c.assetId === id).map(c => ({
            kind: c.kind, track: t.id, position: frameIndex(c.position),
            link: c.linkId, start: c.start, end: c.end
        })))
    ]))""", asset_ids)


def drag_photo(page, photo, results, screenshots):
    source = source_controls(page, photo, 'select')
    source.scroll_into_view_if_needed()
    card = source.bounding_box()
    center = {'x': card['x'] + card['width']/2, 'y': card['y'] + card['height']/2}
    assert page.evaluate("""({x,y}) =>
        document.elementFromPoint(x,y)?.closest('[data-asset]')?.dataset.asset""", center) == photo['id']
    track_id = page.evaluate("state.tracks.find(t => t.type === 'video' && t.clips.length).id")
    lane = page.locator(f'[data-lane="{track_id}"]').bounding_box()
    point = {'x': lane['x'] + 5.9*page.evaluate('zoom'), 'y': lane['y'] + lane['height']/2}
    assert point['x'] < page.evaluate('innerWidth')
    private_cdp = page.context.new_cdp_session(page)
    drags = []
    private_cdp.on('Input.dragIntercepted', lambda event: drags.append(event))
    started = False
    try:
        private_cdp.send('Input.setInterceptDrags', {'enabled': True})
        private_cdp.send('Input.dispatchMouseEvent', {'type': 'mouseMoved', **center})
        private_cdp.send('Input.dispatchMouseEvent',
                         {'type': 'mousePressed', **center, 'button': 'left', 'buttons': 1, 'clickCount': 1})
        for i in (1, 2, 3):
            private_cdp.send('Input.dispatchMouseEvent', {'type': 'mouseMoved',
                             'x': center['x']+5*i, 'y': center['y']+2*i, 'button': 'left', 'buttons': 1})
        page.wait_for_function('!!libraryDragAsset')
        assert drags, 'The trusted tile drag did not start'
        event = {**point, 'data': drags[0]['data']}
        started = True
        private_cdp.send('Input.dispatchDragEvent', {'type': 'dragEnter', **event})
        private_cdp.send('Input.dispatchDragEvent', {'type': 'dragOver', **event})
        marker = page.locator('.drop-insertion-line')
        assert '00:00:06:00' in marker.inner_text()
        assert page.locator('.drop-shift-range').count() == 2
        if screenshots:
            page.screenshot(path=results/'snapped-insertion.png')
        private_cdp.send('Input.dispatchDragEvent', {'type': 'drop', **event})
        started = False
    finally:
        if started:
            private_cdp.send('Input.dispatchDragEvent', {'type': 'dragCancel', **event})
        private_cdp.send('Input.setInterceptDrags', {'enabled': False})
        private_cdp.detach()


def exercise(args):
    from windows_session import session

    results = args.results.resolve()
    results.mkdir(parents=True, exist_ok=False)
    os.environ['VLOGCRAFT_PREFERENCES_DIR'] = str(results / 'preferences')
    os.environ['VLOGCRAFT_QA_KEEP_VISIBLE'] = '1'
    sources = [args.malta_project.resolve(strict=True), args.apartment_project.resolve(strict=True)]
    footage, photo, soundtrack = media_fixture(*(read_project(source) for source in sources))
    witness = dict(zip(('projectA', 'projectB', 'camera1', 'camera2', 'camera3', 'photo', 'soundtrack'),
                       [*sources, *(Path(a['path']) for a in [*footage, photo, soundtrack])], strict=True))
    original_hashes = {label: sha256(path) for label, path in witness.items()}
    cases = [results/'Editing workflow.vlogcraft', results/'Long project.vlogcraft']
    for original, copy in zip(sources, cases, strict=True):
        shutil.copy2(original, copy)
    checks = []

    @contextmanager
    def opened(copy, label):
        with session(args.executable, results/label, offline=True, project_path=copy,
                     entrypoint=ROOT/'desktop.py') as (page, _, _, errors):
            page.set_default_timeout(12000)
            yield page
            assert not errors, errors

    try:
        with opened(cases[0], 'editing') as page:
            assert page.evaluate('sequenceRate()') == 60
            assert page.evaluate('autoAppendMedia') is True
            arrange(page, footage, soundtrack)
            soundtrack_id = page.evaluate('n => state.assets.find(a => a.name === n).id', soundtrack['name'])
            ids = [a['id'] for a in [*footage, photo]] + [soundtrack_id]
            old = positions(page, ids)
            for i, a in enumerate(footage):
                pair = old[a['id']]
                assert len(pair) == 2 and {c['kind'] for c in pair} == {'video', 'audio'}
                assert pair[0]['link'] and pair[0]['link'] == pair[1]['link']
                assert [c['position'] for c in pair] == [180*i, 180*i]
            page.locator('#autoAppendMedia').click()
            assert page.evaluate('autoAppendMedia') is False
            page.locator('#libraryResize').focus()
            page.keyboard.press('Home')
            page.wait_for_function("getComputedStyle($('assetList')).gridTemplateColumns.split(' ').length===1")
            page.keyboard.press('End')
            page.wait_for_function("getComputedStyle($('assetList')).gridTemplateColumns.split(' ').length>=2")
            drag_photo(page, photo, results, args.screenshots)
            new = positions(page, ids)
            assert new[photo['id']][0]['position'] == 360
            assert new[photo['id']][0]['end'] - new[photo['id']][0]['start'] == 5
            for a in footage[:2]:
                assert new[a['id']] == old[a['id']]
            assert new[footage[2]['id']] == [
                {**c, 'position': 660} for c in old[footage[2]['id']]
            ]
            assert new[soundtrack_id] == old[soundtrack_id]
            page.locator('#undoBtn').click()
            assert positions(page, ids) == old
            page.locator('#redoBtn').click()
            assert positions(page, ids) == new
            page.evaluate('Promise.all([editorPreferenceWrite,flushSave()])')
            page.wait_for_function('persisted===modified')
            if args.screenshots:
                page.screenshot(path=results/'linked-insertion-after-redo.png')
            checks.append('Snapped photo at frame 360, linked shift to 660, fixed soundtrack, undo and redo')

        with opened(cases[0], 'reopen') as page:
            assert page.evaluate('autoAppendMedia') is False
            assert positions(page, ids) == new
            checks.append('A fresh desktop host restored the edit and Auto-Append OFF')

        with opened(cases[1], 'long-project') as page:
            assert page.evaluate('frameIndex(duration())') == args.apartment_frames
            before = page.evaluate('state.tracks.map(t => t.clips.length)')
            removed = page.evaluate('state.output.removedMedia || []')
            used = page.evaluate("state.tracks.find(t=>t.type==='video'&&t.clips.length).clips[0].assetId")
            position = page.locator(f'[data-asset="{used}"] [data-select]')
            position.scroll_into_view_if_needed()
            position.click()
            page.keyboard.press('Delete')
            assert 'in use' in page.locator('#toast').inner_text()
            assert page.evaluate('librarySelection.size') == 1
            assert page.evaluate('state.output.removedMedia || []') == removed
            page.keyboard.press('Escape')
            assert page.evaluate('librarySelection.size') == 0
            page.locator('#libraryView').select_option('list')
            assert page.locator('.asset-description').first.is_visible()
            page.evaluate('editorPreferenceWrite')
            if args.screenshots:
                page.screenshot(path=results/'long-project-list.png')
            assert page.evaluate('state.tracks.map(t => t.clips.length)') == before
            assert page.evaluate('frameIndex(duration())') == args.apartment_frames
            checks.append('Full long project retained clip counts, in-use Delete guard, Escape and List metadata')
    finally:
        unchanged = original_hashes == {label: sha256(path) for label, path in witness.items()}
        receipt = {'checks': checks, 'sourceHashesBefore': original_hashes, 'originalsUnchanged': unchanged}
        (results/'editor-workflow.json').write_text(json.dumps(receipt, indent=2)+'\n', encoding='utf8')
        assert unchanged, 'An original project or source changed'
    for check in checks:
        print(check)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--executable', type=Path, required=True, help='Packaged Studio EXE or a Python interpreter for source testing')
    parser.add_argument('--malta-project', type=Path, required=True, help='Original 60 fps project with video and a photograph')
    parser.add_argument('--apartment-project', type=Path, required=True, help='Original long project with standalone music')
    parser.add_argument('--apartment-frames', type=int, default=78427)
    parser.add_argument('--results', type=Path, required=True, help='New local evidence directory for the disposable clones and logs')
    parser.add_argument('--screenshots', action='store_true', help='Include private screenshots in the local evidence directory')
    exercise(parser.parse_args())
