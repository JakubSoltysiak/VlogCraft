"""Localize a rejected multithread conversion without retaining camera pixels."""
import argparse,json,subprocess,tempfile
from pathlib import Path
import numpy as np


def main(doc,out):
    asset=json.loads(doc.read_bytes())['assets'][0]
    width,height=asset['width'],asset['height'];out.mkdir(parents=True,exist_ok=False)
    witnesses=[]
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        maps=[]
        try:
            for n in (1,4,8):
                raw=Path(tmp)/f'{n}.raw'
                args=['ffmpeg','-nostdin','-v','error','-noautorotate','-filter_threads','8','-threads','1','-i',asset['path'],
                      '-map','0:v:0','-an','-vf',f'zscale=threads={n}:agamma=0:pin=bt2020:tin=smpte2084:min=bt2020nc:rin=limited:p=2020:t=linear:m=gbr:r=full:npl=100,format=gbrpf32le',
                      '-frames:v','2','-fps_mode','passthrough','-threads','1','-c:v','rawvideo','-f','rawvideo',str(raw)]
                subprocess.run(args,check=True)
                m=np.memmap(raw,dtype='<f4',mode='r',shape=(2,3,height,width));maps.append(m)
                if n==1:continue
                rows=set();total=0;worst=0.;peak_ratio=0.
                for y in range(0,height,24):
                    a,b=maps[0][:,:,y:y+24],m[:,:,y:y+24]
                    error=np.abs(a.astype(np.float64)-b)
                    different=a.view(np.uint32)!=b.view(np.uint32)
                    rows.update(y+int(i) for i in np.flatnonzero(different.any(axis=(0,1,3))))
                    total+=int(different.sum());worst=max(worst,float(error.max()))
                    peak_ratio=max(peak_ratio,float((error/(2e-6+3e-6*np.abs(a))).max()))
                row=dict(threads=n,pictures=2,differing_components=total,changed_row_count=len(rows),
                         changed_rows=sorted(rows) if len(rows)<100 else None,max_abs=worst,max_fraction_of_working_limit=peak_ratio)
                witnesses.append(row);print(row,flush=True)
        finally:
            for mm in maps:mm._mmap.close()
    (out/'difference.json').write_text(json.dumps(witnesses,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('doc',type=Path);p.add_argument('out',type=Path)
    a=p.parse_args();main(a.doc,a.out)
