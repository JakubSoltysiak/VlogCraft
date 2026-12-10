"""Isolate rectangular composition on the ordinary smooth UHD graph.

This produces three quantized frames per invocation. It does not time the
installed export or stand in for the balanced six-picture comparisons.
"""
import argparse,json,subprocess,sys,time
from pathlib import Path
from unittest.mock import patch


def measure(repo,doc,dest,mode):
    sys.path.insert(0,str(repo))
    import hdr_layers,hdr_render,timing
    state=timing.decode(json.loads(doc.read_bytes()))
    dest.mkdir(parents=True,exist_ok=False)
    original=getattr(hdr_layers,'creative_region',lambda *args:None)
    def region(c,*args):
        if mode=='old-video' and c['kind']=='video' or mode=='old-title' and c['kind']=='title':return None
        return original(c,*args)
    with patch.object(hdr_layers,'creative_region',region,create=True):
        cmd=hdr_render.command(state,0,3/60,dest/'layout.mp4',dest)
    args=cmd[:cmd.index('-map')+2]+['-an','-frames:v','3','-fps_mode','passthrough',
         '-threads','1','-c:v','rawvideo','-f','framehash','-hash','sha256','-']
    start=time.perf_counter();content=subprocess.check_output(args,cwd=dest,timeout=120)
    duration=time.perf_counter()-start;frames=[line.decode().strip() for line in content.splitlines() if not line.startswith(b'#')]
    assert len(frames)==3
    d=dict(layout=mode,seconds=duration,quantized_frame_records=frames);(dest/'observation.json').write_text(json.dumps(d,indent=2))
    print(mode,round(duration,3),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('repo','doc','dest'):p.add_argument(k,type=Path)
    p.add_argument('mode',choices=('parent','current','old-video','old-title'))
    a=p.parse_args();measure(a.repo.resolve(),a.doc.resolve(),a.dest.resolve(),a.mode)
