"""Installed chrome contrast, media boundaries and physical native child-window placement."""
import argparse
import ctypes
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'benchmarks'),str(ROOT)]
from window_geometry import alignment, owned_window, resize
from windows_session import session
from native_playback import SETUP


# Resolve the WebView's computed sRGB *and* OKLCH colors to display sRGB with its
# own canvas, then independently calculate WCAG relative luminance in Python.
PAIRS = """selectors => {
  const ctx=document.createElement('canvas').getContext('2d',{willReadFrequently:true});
  const rgba=color=>{ctx.clearRect(0,0,1,1);ctx.fillStyle=color;ctx.fillRect(0,0,1,1);return [...ctx.getImageData(0,0,1,1).data]};
  return selectors.map(([selector,property])=>{
    const el=document.querySelector(selector);
    if(!el||!el.getClientRects().length)throw Error('Invisible contrast target '+selector);
    let bg=[0,0,0];
    const stack=[];for(let p=el;p;p=p.parentElement)stack.unshift(p);
    for(const n of stack) {
      const px=rgba(getComputedStyle(n).backgroundColor),a=px[3]/255;
      bg=bg.map((c,i)=>Math.round(px[i]*a+c*(1-a)));
    }
    const fg=rgba(getComputedStyle(el)[property]);
    return [selector,property,fg.slice(0,3).map((v,i)=>Math.round(v*fg[3]/255+bg[i]*(1-fg[3]/255))),bg];
  });
}"""


def luminance(rgb):
    values=[v/255 for v in rgb]
    linear=[v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4 for v in values]
    return sum(a*b for a,b in zip(linear,(.2126,.7152,.0722)))


def run(exe,media,results):
    results=results.resolve()
    results.mkdir(parents=True,exist_ok=False)
    report={'contrast':[], 'geometry':{}}
    with session(exe,results/'session',offline=True) as (page,proc,_,errors):
        page.set_default_timeout(12000)
        def contrast(targets):
            for selector,prop,fg,bg in page.evaluate(PAIRS,targets):
                light,dark=sorted((luminance(fg),luminance(bg)),reverse=True)
                ratio=(light+.05)/(dark+.05)
                report['contrast'].append(dict(selector=selector,property=prop,fg=fg,bg=bg,ratio=round(ratio,2)))
                assert ratio >= (4.5 if prop=='color' else 3), report['contrast'][-1]
        contrast([('#menuEdit','color'),('#exportBtn','color'),('#linkBtn','color'),
                  ('.panel-heading h2','color'),
                  ('.workspace-nav button[aria-current=true]','color')])
        report['oklch']=page.evaluate("CSS.supports('color','oklch(50% 0 0)')")
        assert report['oklch']
        page.locator('#menuEdit').focus()
        contrast([('#menuEdit','outlineColor')])
        page.keyboard.press('ArrowDown')
        contrast([('#commandMenu [role=menuitem]:focus','color')])
        page.keyboard.press('Escape')
        assert page.evaluate("document.activeElement.id==='menuEdit'")
        page.emulate_media(reduced_motion='reduce')
        assert page.locator('#exportBtn svg').evaluate("e=>getComputedStyle(e).transitionDuration")=='0s'
        page.emulate_media(forced_colors='active')
        report['forced_colors']=page.evaluate("matchMedia('(forced-colors:active)').matches")
        assert report['forced_colors']
        page.emulate_media(reduced_motion='no-preference',forced_colors='none')
        data=page.evaluate("p=>request('import','POST',{paths:[p],autoProxy:false})",str(media.resolve()))
        assert not data['errors']
        page.evaluate(SETUP,{'assets':data['assets'],'seconds':5,'cut':1})
        contrast([('#searchAssets','color'),('#searchAssets','borderTopColor')])
        page.locator('#playbackEngine').select_option('native')
        page.wait_for_function('nativeState.prepared&&nativeState.metrics?.completed_frames>0',timeout=30000)
        hwnd=ctypes.c_void_p(owned_window(proc))
        def measure(label):
            last=None
            deadline=time.monotonic()+4
            while time.monotonic()<deadline:
                try:
                    last=alignment(page,proc)
                    if max(last['absolute_error_pixels'])<=3:
                        report['geometry'][label]=last
                        return
                except AssertionError:
                    pass
                page.wait_for_timeout(80)
            raise AssertionError((label,last))
        def workspace(name):
            page.locator(f'[data-workspace-preset="{name}"]').click()
        measure('initial')
        resize(proc,1800,1150)
        page.wait_for_timeout(200)
        measure('resize')
        workspace('Color')
        measure('color')
        ctypes.windll.user32.ShowWindow(hwnd,3)
        page.wait_for_timeout(200)
        measure('maximized')
        ctypes.windll.user32.ShowWindow(hwnd,9)
        page.wait_for_timeout(200)
        measure('restored')
        page.click('#exportBtn')
        page.wait_for_function("nativeState.bounds && JSON.parse(nativeState.bounds)[1]===false")
        page.keyboard.press('Escape')
        measure('after-dialog')
        workspace('Edit')
        measure('edit')
        ancestors=page.locator('#previewStage').evaluate("""el=>{
          const chain=[];for(let n=el;n;n=n.parentElement){const s=getComputedStyle(n);
          chain.push([n.tagName,s.opacity,s.filter,s.mixBlendMode]);}return chain}""")
        assert all(row[1:]==['1','none','normal'] for row in ancestors), ancestors
        assert not errors,errors
    (results/'results.json').write_text(json.dumps(report,indent=2),encoding='utf8')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('exe','media','results'):
        parser.add_argument(name,type=Path)
    args=parser.parse_args()
    run(args.exe,args.media,args.results)

