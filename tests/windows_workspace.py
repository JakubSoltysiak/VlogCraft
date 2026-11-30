"""Physical WebView2 workspace checks. Only generated slates may enter screenshot evidence."""
import argparse
import json
import os
from pathlib import Path
import sys

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'benchmarks'))
sys.path.insert(0, str(ROOT))
from windows_session import session


def slates(folder):
    palette = ['#576876', '#b28e72', '#547877', '#90889b', '#849291', '#7c8490']
    folder.mkdir(parents=True)
    for i, color in enumerate(palette):
        image = Image.new('RGB', (960, 540), color)
        draw = ImageDraw.Draw(image)
        for x in range(0, 960, 80):
            draw.line((x, 0, x, 539), fill='#abb6bc', width=1)
        for y in range(30, 540, 80):
            draw.line((0, y, 959, y), fill='#abb6bc', width=1)
        draw.ellipse((360, 150, 600, 390), outline='#e6eeee', width=4)
        draw.line((400, 270, 560, 270), fill='white', width=2)
        draw.line((480, 190, 480, 350), fill='white', width=2)
        draw.text((32, 472), f'COLOR STUDY   /   {i+1:02}', fill='white', font_size=32)
        image.save(folder / f'Study {i+1:02}.png')
    return [str(p) for p in sorted(folder.glob('*.png'))]


def verify_workspace(page, results):
    signature = """() => JSON.stringify([state.tracks,state.output,editingIds(),playhead,
        isPlaying,$('previewSource').value,$('playbackEngine').value])"""
    baseline = page.evaluate(signature)
    audit = {}
    for label in ('File','Edit','Timeline','Clip','View','Tools','Help'):
        menu = page.locator('#menu'+label)
        menu.focus()
        page.keyboard.press('ArrowDown')
        page.wait_for_selector('#commandMenu:visible')
        audit[label] = page.locator('#commandMenu :is(button,label)').all_inner_texts()
        assert audit[label] and page.evaluate("document.activeElement.closest('#commandMenu')!==null")
        page.keyboard.press('End')
        page.keyboard.press('Escape')
        assert menu.evaluate("n=>n===document.activeElement")
    assert page.evaluate(signature)==baseline
    for name in ('Color','Audio','Export','Edit'):
        page.locator('#workspacePreset').select_option(name)
        if name=='Export':
            page.wait_for_selector('#exportModal:visible')
            page.keyboard.press('Escape')
        assert page.evaluate(signature)==baseline
    for key in ('Media Library','Inspector'):
        for _ in range(2):
            page.locator('#menuView').click()
            page.get_by_role('menuitem',name='Toggle '+key,exact=True).click()
        assert page.evaluate(signature)==baseline
    page.locator('#quickTrack').click()
    page.locator('#addAudioTrack').click()
    assert page.evaluate('state.tracks.at(-1).type')=='audio'
    page.locator('#undoBtn').click()
    assert page.evaluate(signature)==baseline
    page.locator('#monitorSettings').click()
    assert page.locator('#scopeChoice').is_visible()
    page.keyboard.press('Escape')
    page.locator('#menuTools').click()
    page.locator('#aiBtn').click()
    page.wait_for_selector('#aiModal:visible')
    page.keyboard.press('Escape')
    page.locator('#menuHelp').click()
    page.locator('#helpBtn').click()
    page.wait_for_selector('#helpModal:visible')
    page.keyboard.press('Escape')
    for id_, key in [('panelResize','ArrowUp'),('inspectorResize','ArrowLeft'),('libraryResize','ArrowRight')]:
        page.locator('#'+id_).focus()
        page.keyboard.press(key)
    saved = page.evaluate("async()=>{await editorPreferenceWrite;return (await request('editor-preferences')).workspace}")
    assert saved['preset']=='Edit' and all(saved.get(n,0)>0 for n in ('libraryWidth','inspectorWidth','timelineHeight'))
    (results/'commands.json').write_text(json.dumps(audit,indent=2),encoding='utf8')
    return saved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('executable', type=Path)
    parser.add_argument('results', type=Path)
    parser.add_argument('--entrypoint', type=Path)
    parser.add_argument('--before', action='store_true')
    args = parser.parse_args()
    args.results.mkdir(parents=True, exist_ok=False)
    os.environ['VLOGCRAFT_PREFERENCES_DIR'] = str((args.results/'user-preferences').resolve())
    sources = slates(args.results / 'generated')
    with session(args.executable, args.results/'session', offline=True, entrypoint=args.entrypoint) as (page, _, _, errors):
        page.set_default_timeout(12000)
        page.evaluate('paths => importNative(paths)', sources)
        page.wait_for_function('state.assets.length===6 && editingIds().length===1')
        page.evaluate('() => {seek(6);select(null)}')
        page.wait_for_function("Array.from(document.querySelectorAll('#previewLayers img')).some(i=>i.complete && i.naturalWidth)")
        page.wait_for_function("!$('toast').classList.contains('visible')")
        for width, height in [(1366, 768), (1920, 1080), (2560, 1440)]:
            page.set_viewport_size({'width':width,'height':height})
            page.wait_for_function('document.documentElement.clientWidth===window.innerWidth')
            page.wait_for_timeout(180)
            if not args.before:
                geometry = page.evaluate("""() => {const a=$('previewStage').getBoundingClientRect(), b=document.querySelector('.timeline-toolbar');return [a.width/a.height,b.scrollWidth-b.clientWidth,document.body.scrollWidth-innerWidth]}""")
                assert abs(geometry[0]-16/9)<.02 and max(geometry[1:])<=1, (width,geometry)
            page.screenshot(path=str(args.results/f'workspace-{width}.png'), animations='disabled')
        if not args.before:
            saved=verify_workspace(page, args.results)
        assert not errors, errors
    if not args.before:
        with session(args.executable, args.results/'reopened', offline=True, entrypoint=args.entrypoint) as (page, _, _, errors):
            assert page.evaluate("getComputedStyle($('timelinePane')).getPropertyValue('--timeline-height').trim()")==str(saved['timelineHeight'])+'px'
            assert not errors, errors


if __name__ == '__main__':
    main()
