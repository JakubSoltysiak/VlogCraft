"""Exercise Source, Live, Composited and Reference on an isolated desktop project copy."""
import argparse
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'benchmarks'))
from windows_session import session


def observe(page, selector):
    page.wait_for_function("""s => {
      const m=document.querySelector(s);
      return m && !m.hidden && (m.tagName==='IMG' ? m.complete && m.naturalWidth :
        m.readyState>=2 && !m.seeking && m.videoWidth);
    }""", arg=selector, timeout=120000)
    element = page.locator(selector).first
    assert element.is_visible(), selector
    return element.evaluate("""m => {
      const canvas=document.createElement('canvas');
      canvas.width=24; canvas.height=32;
      const ctx=canvas.getContext('2d');
      ctx.drawImage(m,0,0,24,32);
      const rgba=ctx.getImageData(0,0,24,32).data;
      let sum=0;
      for(let i=0;i<rgba.length;i+=4)sum+=rgba[i]+rgba[i+1]+rgba[i+2];
      return {width:m.videoWidth||m.naturalWidth,height:m.videoHeight||m.naturalHeight,
        meanRGB:sum/(24*32*3),time:m.currentTime??null,
        frames:m.getVideoPlaybackQuality?.().totalVideoFrames??null,
        representation:m.currentSrc?new URL(m.currentSrc).searchParams.get('proxy'):null};
    }""")


def run(args):
    results = args.results.resolve()
    results.mkdir(parents=True, exist_ok=False)
    project = results/'monitor.vlogcraft'
    shutil.copyfile(args.project,project)
    previous = args.project.parent/(args.project.name+'.data')/'proxies'
    if previous.is_dir():
        shutil.copytree(previous,results/(project.name+'.data')/'proxies')
    rows = []
    with session(args.executable,results/'session',project_path=project,offline=True) as (page,_,__,errors):
        for mode in ('auto','original'):
            page.select_option('#previewSource',mode)
            for frame in args.frame:
                page.select_option('#playbackEngine','interactive')
                aid,source = page.evaluate("""f=>{
                  seek(atFrame(f));
                  const {c}=getActiveClips().at(-1);
                  return [c.assetId,c.start+(playhead-c.position)*c.speed];
                }""",frame)
                row = {'frame':frame,'mode':mode,'sourceTime':source}
                rows.append(row)
                row['live'] = observe(page,'#previewLayers video')
                assert abs(row['live']['time']-source)<.05, row
                page.evaluate('playPause()')
                page.wait_for_function("""n=>{
                  const m=document.querySelector('#previewLayers video');
                  return m?.getVideoPlaybackQuality().totalVideoFrames>n && !m.paused;
                }""",arg=row['live']['frames'])
                row['playing'] = observe(page,'#previewLayers video')
                page.evaluate('stopPlayback()')
                page.evaluate('a=>sourceMonitor(assetById(a))',aid)
                selector = 'dialog[open] .source-media video'
                observe(page,selector)
                page.locator(selector).evaluate('(m,t)=>{m.currentTime=t;}',source)
                row['source'] = observe(page,selector)
                assert abs(row['source']['time']-source)<.05, row
                page.locator('dialog[open] .close-source').click()
                page.evaluate('f=>seek(atFrame(f))',frame)
                if mode=='auto':
                    if page.locator('#monitorSettings').count():
                        page.click('#monitorSettings')
                    page.click('#referenceButton')
                    row['reference'] = observe(page,'#referenceImage')
                    if page.locator('#monitorSettings').count():
                        page.click('#monitorSettings')
                    page.click('#referenceButton')
                page.select_option('#playbackEngine','rendered')
                row['composited'] = observe(page,'#previewStage video.rendered-program')
                (results/'monitor-paths.json').write_text(json.dumps(rows,indent=2))
        assert not errors, errors


if __name__=='__main__':
    parser=argparse.ArgumentParser(__doc__)
    parser.add_argument('executable',type=Path)
    parser.add_argument('project',type=Path)
    parser.add_argument('results',type=Path)
    parser.add_argument('--frame',type=int,action='append',required=True)
    run(parser.parse_args())

