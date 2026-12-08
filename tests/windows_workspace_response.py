"""Bounded installed comparison of switch cost, DOM/heap and owned-process memory."""
import argparse
import json
import os
from pathlib import Path
import psutil

from windows_workspace import slates
from windows_session import session


def run(exe, results):
    results = results.resolve()
    results.mkdir(parents=True, exist_ok=False)
    os.environ['VLOGCRAFT_PREFERENCES_DIR'] = str(results/'preferences')
    sources = slates(results/'generated')
    with session(exe,results/'session',offline=True) as (page,proc,_,errors):
        thumbs=[]
        page.on('response', lambda r: thumbs.append([r.status,'restore=1' in r.url])
                if '/thumb/' in r.url else None)
        page.evaluate('paths=>importNative(paths)',sources)
        page.wait_for_function('state.assets.length===6 && editingIds().length===1')
        page.evaluate("""() => {
          const t=state.tracks.find(t=>t.type==='video');
          t.clips=Array.from({length:36},(_,i)=>{const c=clipFromAsset(state.assets[i%6],i*4,'video');c.end=4;return c});
          redraw();seek(6);select(t.clips[1].id);
        }""")
        page.wait_for_function("!$('toast').classList.contains('visible')")
        page.wait_for_timeout(2000)
        cdp=page.context.new_cdp_session(page)
        cdp.send('Performance.enable')
        def snapshot():
            tree={}
            for p in [psutil.Process(proc.pid),*psutil.Process(proc.pid).children(recursive=True)]:
                try:
                    role=next((v[7:] for v in p.cmdline() if v.startswith('--type=')),p.name())
                    item=tree.setdefault(role,[0,0,0]);m=p.memory_info()
                    item[0]+=1;item[1]+=m.rss;item[2]+=m.private
                except (psutil.NoSuchProcess,psutil.AccessDenied):
                    continue
            metrics={m['name']:m['value'] for m in cdp.send('Performance.getMetrics')['metrics']}
            return dict(processes=tree,js_heap_used=metrics['JSHeapUsedSize'],
                        js_heap_total=metrics['JSHeapTotalSize'],dom=cdp.send('Memory.getDOMCounters'))
        observations={'baseline':snapshot(),'samples':[]}
        for cycle in range(12):
            for name in ('Color','Audio','Edit'):
                timing=page.evaluate("""async name=>{
                  await new Promise(requestAnimationFrame);
                  const t=performance.now(),p=$('workspacePreset');
                  p.value=name;p.dispatchEvent(new Event('change'));
                  const sync=performance.now()-t;
                  await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
                  return {sync_ms:sync,present_ms:performance.now()-t,nodes:document.querySelectorAll('*').length};
                }""",name)
                observations['samples'].append(dict(cycle=cycle,preset=name,**timing))
            if cycle in (1,5,11):
                observations[f'cycle_{cycle}']=snapshot()
        page.wait_for_timeout(3000)
        observations['settled']=snapshot()
        observations['thumbs']=thumbs
        observations['thumbnail_styles']=page.locator('.track-clip .clip-bg').first.evaluate("""el=>{
          const s=getComputedStyle(el),u=s.backgroundImage;
          return {hasImage:u!=='none',width:el.clientWidth,height:el.clientHeight,
                  backgroundSize:s.backgroundSize,visibility:s.visibility,opacity:s.opacity};
        }""")
        assert not errors,errors
    (results/'results.json').write_text(json.dumps(observations,indent=2),encoding='utf8')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe',type=Path)
    parser.add_argument('results',type=Path)
    args=parser.parse_args()
    run(args.exe,args.results)

