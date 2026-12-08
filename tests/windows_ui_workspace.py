"""Compare the same populated, synthetic sequence in installed parent and candidate editors."""
import argparse
import ctypes
import json
import os
import platform
import sys
import time
from pathlib import Path

import psutil

from windows_workspace import slates
from window_geometry import owned_window, resize
from windows_session import session


def viewport(page):
    return page.evaluate("({width:innerWidth,height:innerHeight,dpr:devicePixelRatio})")


def settled(page):
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")


def run(executable, results):
    results = results.resolve()
    results.mkdir(parents=True, exist_ok=False)
    os.environ['VLOGCRAFT_PREFERENCES_DIR'] = str(results / 'preferences')
    sources = slates(results / 'generated')
    with session(executable, results / 'session', offline=True) as (page, process, _, errors):
        page.set_default_timeout(12000)
        capture = lambda name: page.screenshot(path=str(results / (name + '.png')), animations='disabled')
        capture('empty')
        page.evaluate('paths => importNative(paths)', sources)
        page.wait_for_function('state.assets.length===6 && editingIds().length===1')
        # Construct a repeatable 36-shot fixture through the editor's clip factory.
        page.evaluate("""() => {
          const track=state.tracks.find(t=>t.type==='video');
          track.clips=Array.from({length:36},(_,i)=>clipFromAsset(state.assets[i%6],i*4,'video'));
          state.markers=[{id:'cue1',positionTick:240000,label:'First reveal'},
                         {id:'cue2',positionTick:960000,label:'Cutaway'}];
          renderTimeline();seek(6);select(track.clips[1].id);
        }""")
        page.wait_for_function("Array.from(document.querySelectorAll('#previewLayers img')).some(i=>i.complete && i.naturalWidth)")
        page.wait_for_function("!$('toast').classList.contains('visible')")
        hwnd = ctypes.c_void_p(owned_window(process))
        user = ctypes.windll.user32
        metrics = dict(platform=platform.platform(), launch_seconds=page._vlogcraft_launch_seconds,
                       dpi=user.GetDpiForWindow(hwnd), initial=viewport(page), operations=[], layouts={})
        family = psutil.Process(process.pid)

        def rss():
            processes = [family] + family.children(recursive=True)
            sizes = []
            for item in processes:
                try:
                    sizes.append(item.memory_info().rss)
                except psutil.NoSuchProcess:
                    pass
            return round(sum(sizes) / 1048576, 1)

        metrics['rss_before_mib'] = rss()
        resources = []
        page.on('request', lambda r: resources.append(r.url.split('?')[0].rsplit('/', 1)[-1]))
        for _ in range(3):
            for preset in ('Color', 'Audio', 'Edit'):
                start = time.perf_counter()
                page.locator('#workspacePreset').evaluate("(el,name)=>{el.value=name;el.dispatchEvent(new Event('change'))}",preset)
                settled(page)
                metrics['operations'].append([preset, round((time.perf_counter()-start)*1000, 2)])
        metrics['rss_after_mib'] = rss()
        page.evaluate("() => {document.querySelector('[data-tab=clip]').click();select(state.tracks.find(t=>t.type==='video').clips[1].id)}")
        for selector in ('#menuEdit', '#menuView', '#menuTools', '#menuHelp'):
            page.locator(selector).hover()
        settled(page)
        # Measure hover alone, excluding layout preference writes.
        resources.clear()
        for selector in ('#menuEdit', '#menuView', '#menuTools', '#menuHelp'):
            page.locator(selector).hover()
        settled(page)
        metrics['hover_requests'] = resources.copy()
        capture('edit-physical')
        for action, name in ((3,'maximized'),(9,'restored')):
            user.ShowWindow(hwnd,action)
            page.wait_for_timeout(200)
            metrics['layouts'][name] = viewport(page)
        resize(process,960,640)
        page.wait_for_timeout(250)
        metrics['layouts']['minimum-request'] = viewport(page)
        capture('minimum')
        metrics['minimum_track_access']=page.locator('.timeline-scroller').evaluate("""s=>{
            const top=s.scrollTop,last=s.querySelectorAll('.track-head');
            s.scrollTop=s.scrollHeight;
            const bottom=last[last.length-1].getBoundingClientRect().bottom;
            const edge=s.getBoundingClientRect().top+s.clientHeight;
            const result={scrollRange:s.scrollHeight-s.clientHeight,lastTrackBottom:bottom,visibleBottom:edge};
            s.scrollTop=top;
            return result;
        }""")
        access=metrics['minimum_track_access']
        assert access['lastTrackBottom']<=access['visibleBottom']+1,access
        for width,height in ((1366,768),(1920,1080),(2560,1440)):
            page.set_viewport_size(dict(width=width,height=height))
            settled(page)
            capture(f'edit-{width}')
            metrics['layouts'][f'css-{width}'] = viewport(page)
        page.set_viewport_size(dict(width=1366,height=768))
        for preset in ('Color','Audio','Edit'):
            page.locator('#workspacePreset').evaluate("(el,name)=>{el.value=name;el.dispatchEvent(new Event('change'))}",preset)
            settled(page)
            if preset!='Edit':
                capture(preset.lower())
        for menu,label,name in (('Edit','Advanced timeline edits…','editing'),('File','Project switcher…','switcher'),
                                ('Help','Keyboard shortcuts…','shortcuts'),('File','Export…','export')):
            page.locator('#menu'+menu).click()
            item=page.get_by_role('menuitem',name=label,exact=True)
            if not item.count():
                metrics.setdefault('absent_labels',[]).append(label)
                page.keyboard.press('Escape')
                continue
            item.click()
            settled(page)
            capture(name)
            page.keyboard.press('Escape')
        metrics['errors'] = errors
        (results/'results.json').write_text(json.dumps(metrics,indent=2),encoding='utf8')
        assert not errors, errors


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe',type=Path)
    parser.add_argument('results',type=Path)
    args = parser.parse_args()
    run(args.exe,args.results)

