"""Bounded installed comparison of switch cost, DOM/heap and owned-process memory."""
import argparse
import json
import os
from pathlib import Path
import psutil

from windows_workspace import slates
from windows_session import session


def run(exe, results, srgb_fallback=False, cohort=False, project_control=False):
    cohort = cohort or project_control
    results = results.resolve()
    results.mkdir(parents=True, exist_ok=False)
    os.environ['VLOGCRAFT_PREFERENCES_DIR'] = str(results/'preferences')
    sources = slates(results/'generated')
    with session(exe,results/'session',offline=True) as (page,proc,_,errors):
        cdp=page.context.new_cdp_session(page)
        cdp.send('Performance.enable')
        def performance_metrics():
            return {m['name']:m['value'] for m in cdp.send('Performance.getMetrics')['metrics']}

        def snapshot():
            tree={}
            for p in [psutil.Process(proc.pid),*psutil.Process(proc.pid).children(recursive=True)]:
                try:
                    role=next((v[7:] for v in p.cmdline() if v.startswith('--type=')),p.name())
                    item=tree.setdefault(role,[0,0,0]);m=p.memory_info()
                    item[0]+=1;item[1]+=m.rss;item[2]+=m.private
                except (psutil.NoSuchProcess,psutil.AccessDenied):
                    continue
            metrics=performance_metrics()
            return dict(processes=tree,js_heap_used=metrics['JSHeapUsedSize'],
                        js_heap_total=metrics['JSHeapTotalSize'],dom=cdp.send('Memory.getDOMCounters'))
        cold = snapshot() if cohort else None
        if srgb_fallback:
            # Exercise the shipped fallback values without changing media, native
            # settings or the installed stylesheet. Only the palette @supports rule moves.
            diff=page.evaluate("""()=>{
              const sheet=[...document.styleSheets].find(s=>s.href?.endsWith('/style.css'));
              const index=[...sheet.cssRules].findIndex(r=>r instanceof CSSSupportsRule && r.conditionText.includes('oklch'));
              if(index<0) throw Error('Missing palette block');
              const keys=[...sheet.cssRules[index].cssRules[0].style];
              const ctx=document.createElement('canvas').getContext('2d',{willReadFrequently:true});
              const sample=()=>keys.flatMap(k=>{ctx.fillStyle=getComputedStyle(document.documentElement).getPropertyValue(k);
                ctx.fillRect(0,0,1,1);return [...ctx.getImageData(0,0,1,1).data]});
              const before=sample();sheet.deleteRule(index);const after=sample();
              return Math.max(...after.map((v,i)=>Math.abs(v-before[i])));
            }""")
            assert diff==0,diff
        thumbs=[]
        page.on('response', lambda r: thumbs.append([r.status,'restore=1' in r.url])
                if '/thumb/' in r.url else None)
        page.evaluate('paths=>importNative(paths)',sources)
        page.wait_for_function('state.assets.length===6 && editingIds().length===1')
        page.evaluate("""() => {
          const t=state.tracks.find(t=>t.type==='video');
          t.clips=Array.from({length:36},(_,i)=>{const c=clipFromAsset(state.assets[i%6],i*4,'video');c.end=4;return c});
          state.markers=[{id:'reveal',positionTick:240000,label:'First reveal'},
                        {id:'cutaway',positionTick:960000,label:'Cutaway'}];
          redraw();seek(6);select(t.clips[1].id);
        }""")
        page.wait_for_function("!$('toast').classList.contains('visible')")
        page.wait_for_timeout(2000)
        observations={'baseline':snapshot(),'samples':[],'srgb_fallback':srgb_fallback}
        if srgb_fallback:
            observations['palette_byte_max_delta']=diff
        if cohort:
            observations.update(cold_ready=cold, launch_seconds=page._vlogcraft_launch_seconds,
                viewport=page.evaluate('({width:innerWidth,height:innerHeight,dpr:devicePixelRatio})'),
                webview=cdp.send('Browser.getVersion')['product'],control=project_control)
        if project_control:
            # Isolate the pixels contributed by the changing Inspector. All editor render
            # handlers still run, layout dimensions stay intact and both arms show zero
            # Inspector controls. This diagnostic is separate from as-shipped acceptance.
            mask=page.add_style_tag(content='.inspector-panel > * {visibility:hidden !important}')
            page.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
        for cycle in range(12):
            for name in ('Color','Audio','Edit'):
                before=performance_metrics()
                timing=page.evaluate("""async name=>{
                  await new Promise(requestAnimationFrame);
                  const t=performance.now(),p=$('workspacePreset');
                  p.value=name;p.dispatchEvent(new Event('change'));
                  const sync=performance.now()-t;
                  await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
                  return {sync_ms:sync,present_ms:performance.now()-t,nodes:document.querySelectorAll('*').length};
                }""",name)
                after=performance_metrics()
                layout={key:after[key]-before[key] for key in
                        ('LayoutCount','LayoutDuration','RecalcStyleCount','RecalcStyleDuration')}
                observations['samples'].append(dict(cycle=cycle,preset=name,**timing,layout=layout))
                if cohort and cycle==0:
                    observations['first_'+name.lower()]=snapshot()
            if cycle in (1,5,11):
                observations[f'cycle_{cycle}']=snapshot()
        page.wait_for_timeout(3000)
        observations['settled']=snapshot()
        if cohort:
            page.wait_for_timeout(57000)
            observations['idle_60s']=snapshot()
            observations['visible_controls']=page.locator('#inspectorContent').evaluate(
                "e=>[...e.querySelectorAll('input,button,select,textarea')].filter(n=>n.getClientRects().length && getComputedStyle(n).visibility==='visible').length")

        if project_control:
            assert observations['visible_controls']==0
            mask.evaluate('el=>el.remove()')
        observations['thumbs']=thumbs
        observations['thumbnail_styles']=page.locator('.track-clip .clip-bg').first.evaluate("""el=>{
          const s=getComputedStyle(el),u=s.backgroundImage;
          return {hasImage:u!=='none',width:el.clientWidth,height:el.clientHeight,
                  backgroundSize:s.backgroundSize,visibility:s.visibility,opacity:s.opacity};
        }""")
        # The comparable screen is captured after measuring, with the same clip tab,
        # exact sequence and viewport in both builds. All media is locally generated.
        page.locator('[data-tab=clip]').click()
        page.evaluate("select(state.tracks.find(t=>t.type==='video').clips[1].id)")
        page.set_viewport_size(dict(width=1366,height=768))
        page.wait_for_function("!$('toast').classList.contains('visible')")
        page.evaluate("() => new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
        page.screenshot(path=str(results/'edit-1366.png'))
        assert not errors,errors
    (results/'results.json').write_text(json.dumps(observations,indent=2),encoding='utf8')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe',type=Path)
    parser.add_argument('results',type=Path)
    parser.add_argument('--srgb-fallback',action='store_true',help='Measure the shipped sRGB palette fallback')
    parser.add_argument('--cohort',action='store_true',help='Measure cold readiness, early switches and 60 seconds of natural idle')
    parser.add_argument('--project-control',action='store_true',help='Run the separate diagnostic with Inspector contents hidden')
    args=parser.parse_args()
    run(args.exe,args.results,args.srgb_fallback,args.cohort,args.project_control)

