"""Paired six-picture bitwise control of input conversion, before resize or grade."""
import argparse,hashlib,json,sys,subprocess,time
from pathlib import Path


def main(chart,camera,destination):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from hdr_layers import luma_linear
    files=[('chart',next(a['path'] for a in json.loads(chart.read_bytes())['assets'] if a['width']==3840)),
           ('camera',json.loads(camera.read_bytes())['assets'][0]['path'])]
    destination.mkdir(parents=True,exist_ok=False)
    rows=[]
    for label,source in files:
        witness=None
        for n in (1,4,8,8,4,1):
            # Keep source range, interpretation, decoder, filter graph budget,
            # input samples and output hashing identical between arms.
            graph=luma_linear('bt2020','smpte2084','bt2020nc','limited').replace('threads=1','threads='+str(n))+',format=gbrpf32le'
            cmd=['ffmpeg','-hide_banner','-nostdin','-v','error','-noautorotate','-filter_threads','8',
                 '-threads','1','-ss','0','-i',source,'-map','0:v:0','-an','-vf',graph,'-frames:v','6',
                 '-fps_mode','passthrough','-threads','1','-c:v','rawvideo','-f','framehash','-hash','sha256','-']
            start=time.perf_counter();raw=subprocess.check_output(cmd)
            secs=time.perf_counter()-start
            digest=hashlib.sha256(b'\n'.join(l for l in raw.splitlines() if not l.startswith(b'#'))).hexdigest()
            if witness is None:witness=digest
            row=dict(source=label,threads=n,seconds=secs,sha256=digest,exact=(digest==witness));rows.append(row)
            (destination/'trials.json').write_text(json.dumps(rows,indent=2));print(row,flush=True)
    # A bad hash is retained and cannot admit the option.
    if not all(r['exact'] for r in rows):raise SystemExit('Conversion changed decoded working RGB or timestamps')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('chart','camera','out'):p.add_argument(k,type=Path)
    a=p.parse_args();main(a.chart,a.camera,a.out)
