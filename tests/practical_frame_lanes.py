"""Isolated test of whole-frame input conversion on independent FFmpeg filtergraphs."""
import argparse,hashlib,json,subprocess,threading,time
from pathlib import Path
import psutil


def main(chart,camera,destination):
    destination.mkdir(parents=True,exist_ok=False)
    files=[('chart',next(a['path'] for a in json.loads(chart.read_bytes())['assets'] if a['width']==3840)),
           ('camera',json.loads(camera.read_bytes())['assets'][0]['path'])]
    rows=[]
    for label,source in files:
        good=None
        for n in (1,2,2,1):
            # Keep the cadence, serial zimg, full chroma context, orientation,
            # filter ordering, precision, and post-scale dimensions identical.
            linear='zscale=threads=1:agamma=0:pin=bt2020:tin=smpte2084:min=bt2020nc:rin=limited:p=2020:t=linear:m=gbr:r=full:npl=100,format=gbrpf32le'
            if label=='camera':linear+=',transpose=2'
            linear+=',zscale=threads=1:w=640:h=320:filter=bilinear,format=gbrpf32le'
            cad='fps=60:start_time=0:round=up,trim=end_frame=12'
            if n==1:filters=['-filter_complex',f'[0:v]{cad},{linear}[out]']
            else:
                filters=['-filter_complex',f"[0:v]{cad},tpad=stop={n}:stop_mode=clone,select=n={n}:e='mod(n,{n})+1'"+''.join(f'[in{i}]' for i in range(n))]
                for i in range(n):filters+=['-filter_complex',f'[in{i}]{linear}[done{i}]']
                filters+=['-filter_complex',''.join(f'[done{i}]' for i in range(n))+f'interleave=nb_inputs={n}:duration=longest,settb=1/60,setpts=N[out]']
            args=['ffmpeg','-nostdin','-v','error','-noauto_conversion_filters','-noautorotate','-filter_complex_threads','8','-threads','1','-i',source,*filters,
                  '-map','[out]','-an','-frames:v','12','-fps_mode','passthrough','-threads','1','-c:v','rawvideo','-f','framehash','-hash','sha256','-']
            start=time.perf_counter();proc=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            peak=[];stop=threading.Event()
            def sample():
                p=psutil.Process(proc.pid)
                while not stop.is_set():
                    try:peak.append(p.memory_info().private)
                    except (psutil.NoSuchProcess,psutil.AccessDenied):break
                    stop.wait(.07)
            t=threading.Thread(target=sample);t.start()
            try:raw,err=proc.communicate(timeout=90)
            except subprocess.TimeoutExpired:
                proc.kill();proc.communicate();raise
            finally:stop.set();t.join()
            if proc.returncode:raise RuntimeError(err.decode(errors='replace'))
            frames=[l for l in raw.splitlines() if not l.startswith(b'#')]
            witness=hashlib.sha256(b'\n'.join(frames)).hexdigest()
            if good is None:good=witness
            row=dict(source=label,lanes=n,seconds=time.perf_counter()-start,peak_private_mib=round(max(peak)/2**20,2),
                     frames=len(frames),exact=witness==good)
            rows.append(row);(destination/'trials.json').write_text(json.dumps(rows,indent=2));print(row,flush=True)
            assert len(frames)==12 and witness==good,row


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('chart','camera','out'):p.add_argument(k,type=Path)
    a=p.parse_args();main(a.chart,a.camera,a.out)
