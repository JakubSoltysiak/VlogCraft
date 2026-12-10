"""Time the original timeline compiler and verify every sample against a continuous render."""
import argparse
from hashlib import sha256
import inspect
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import wave

import psutil

ROOT=Path(os.environ.get('VLOGCRAFT_STUDY_SOURCE',Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(ROOT))
import mastering_dsp as dsp
import preview_cache
import server
import timing


def load(path):
    return server.validate_document(json.loads(path.read_bytes()))


def count(state):
    import timeline_transitions as tr
    fps=timing.rate(state['output']['fps'])
    flat=tr.audio_state(state,fps)
    assets={a['id']:a for a in flat['assets']}
    solo=any(t.get('solo') for t in flat['tracks'])
    events=[]
    for track in flat['tracks']:
        if track.get('muted') or (solo and not track.get('solo')) or track.get('volume',1)==0 or (
                track['type']=='video' and track.get('hidden')):
            continue
        for clip in track['clips']:
            a=assets.get(clip.get('assetId'),{})
            if (clip.get('audioDetached') or (clip.get('volume',1)==0 and not clip.get('keys',{}).get('volume'))
                    or not (a.get('kind')=='audio' or a.get('hasAudio'))):
                continue
            first,last=tr.clip_frames(clip,fps)
            if last>first:
                events.extend([(first,1),(last,-1)])
    live=peak=0
    for _,delta in sorted(events):
        live+=delta
        peak=max(peak,live)
    return dict(contributors=len(events)//2,peak_overlap=peak)


def reference(state, dest):
    subprocess.run(dsp.command(state,0,dsp.bounds(state),dest,graph_path=dest.with_suffix('.ffgraph')),
                   check=True,stdin=subprocess.DEVNULL)


def measure_range(state,root,first,last,label,reference_file,premix=None):
    # Source-layout probes start cold for explicitly cold trials.
    if label.startswith('cold'):
        with dsp._source_cache_lock:
            dsp._source_cache.clear()
        if premix:premix.clear()
    cache_hits=premix.hits if premix else 0
    begin=time.perf_counter()
    with tempfile.TemporaryDirectory(prefix='pcm-',dir=root) as scratch:
        scratch=Path(scratch)
        script=scratch/'measure.ffgraph'
        stages=[]
        def run_partition(cmd,cwd):
            _, report, _ = observe(cmd,cwd)
            stages.append(report)
        options={'runner':run_partition} if 'runner' in inspect.signature(dsp.command).parameters else {}
        if premix:options['premix_cache']=premix
        cmd=dsp.command(state,first,last,None,pipe=True,graph_path=script,**options)
        prepared=time.perf_counter()
        data,usage,arrived=observe(cmd,scratch,pcm=True)
        finished=time.perf_counter()
    with wave.open(str(reference_file),'rb') as wav:
        wav.setpos(first)
        expected=wav.readframes(last-first)
    assert len(data)==(last-first)*4 and data==expected,(label,first,last,len(data),len(expected))
    return dict(label=label,first=first,last=last,pcm_sha256=sha256(data).hexdigest(),
                prepare_ms=round((prepared-begin)*1000,1),spawn_to_pcm_ms=round((arrived-prepared)*1000,1),
                first_pcm_ms=round((arrived-begin)*1000,1),total_ms=round((finished-begin)*1000,1),
                partition_cache_hits=premix.hits-cache_hits if premix else 0,
                retained_partition_bytes=premix.bytes if premix else 0,
                final_worker=usage,partition_workers=stages,
                maximum_worker_mib=max(item['working_set_mib'] for item in [*stages,usage]),
                maximum_worker_handles=max(item['handles'] for item in [*stages,usage]),
                maximum_scratch_bytes=max(item['scratch_bytes'] for item in [*stages,usage]))


def observe(command,folder,*,pcm=False):
    begin=time.perf_counter()
    stop=threading.Event()
    usage={'working_set_mib':0,'handles':0,'children':0}
    with subprocess.Popen(command,cwd=folder,stdout=subprocess.PIPE,stderr=subprocess.PIPE,stdin=subprocess.DEVNULL) as p:
        owned=psutil.Process(p.pid)
        def sample():
            while not stop.is_set():
                try:
                    memory=owned.memory_info()
                    usage['working_set_mib']=max(usage['working_set_mib'],round(getattr(memory,'peak_wset',memory.rss)/2**20,2))
                    usage['handles']=max(usage['handles'],owned.num_handles() if os.name=='nt' else owned.num_fds())
                    usage['children']=max(usage['children'],len(owned.children(recursive=True)))
                except psutil.NoSuchProcess:
                    break
                stop.wait(.005)
        observer=threading.Thread(target=sample)
        observer.start()
        try:
            head=p.stdout.read(4) if pcm else b''
            arrived=time.perf_counter()
            tail,err=p.communicate(timeout=180)
            finished=time.perf_counter()
        finally:
            stop.set()
            observer.join()
        if p.returncode:
            raise RuntimeError(err.decode(errors='replace')[-1000:])
    usage.update(elapsed_ms=round((finished-begin)*1000,1),
                 scratch_bytes=sum(path.stat().st_size for path in Path(folder).iterdir() if path.is_file()))
    return head+tail,usage,arrived


def cache_check(state,root,frame,reference_file):
    phases=[]
    class ObservedPreview(preview_cache.PreviewCache):
        def _execute(self,job,command,cwd):
            start=time.perf_counter()
            try:super()._execute(job,command,cwd)
            finally:phases.append({'stage':job.get('_stage'),
                                   'worker_ms':round((time.perf_counter()-start)*1000,1)})

    cache=ObservedPreview(root/'composited')
    try:
        start=time.perf_counter()
        request=cache.prepare(state,frame,640)
        status=request
        while status['status'] in ('rendering','queued'):
            if time.perf_counter()-start>180:
                raise TimeoutError('Composited preparation')
            time.sleep(.025)
            status=cache.status(request['id'])
        if status['status']!='ready':
            raise ValueError(status['error'])
        built=time.perf_counter()
        hit=cache.prepare(state,frame,640)
        after=time.perf_counter()
        assert hit['cacheHit'] and hit['id']==request['id']
        path=root/'composited'/(hit['id']+'.mp4')
        raw=subprocess.check_output(['ffmpeg','-v','error','-i',path,'-map','0:a:0','-f','s16le','-'])
        fps=timing.rate(state['output']['fps'])
        first,last=[timing.sample_at(hit[k],fps) for k in ('firstFrame','lastFrame')]
        with wave.open(str(reference_file),'rb') as wav:
            wav.setpos(first)
            assert raw==wav.readframes(last-first)
        return dict(first=first,last=last,first_build_ms=round((built-start)*1000,1),
                    exact_revisit_ms=round((after-built)*1000,1),phases=phases,
                    bytes=path.stat().st_size,pcm_sha256=sha256(raw).hexdigest())
    finally:
        cache.close()


def run(fixture,root,compare,*,focused=False):
    root.mkdir(exist_ok=False,parents=True)
    state=load(fixture/'Admitted.vlogcraft')
    fps=timing.rate(state['output']['fps'])
    projects={}
    for name in ('Admitted','Native','Over-limit'):
        s=load(fixture/(name+'.vlogcraft'))
        try:
            dsp.admit(s)
            admission='admitted'
        except ValueError as exc:
            admission=str(exc)
        projects[name]={**count(s),'admission':admission}
    print(json.dumps(projects),flush=True)
    records={}
    reference_root=compare if focused else root
    for project,name in [('Admitted','reference.wav'),('Native','native-reference.wav')]:
        if not focused:
            reference(load(fixture/(project+'.vlogcraft')),root/name)
            if compare:
                with wave.open(str(root/name),'rb') as a,wave.open(str(compare/name),'rb') as b:
                    assert a.getparams()==b.getparams() and a.readframes(a.getnframes())==b.readframes(b.getnframes())
        records[name]=sha256((reference_root/name).read_bytes()).hexdigest()
    print('continuous references identified',flush=True)
    rows=[]
    premix=dsp.PremixCache(root) if hasattr(dsp,'PremixCache') else None
    try:
        windows=[] if focused else [('cold-first',0),('cold-middle',1800)]
        windows.extend([('cold-late',3240),('adjacent-late',3480),('revisit-late',3240)])
        for label,frame in windows:
            row=measure_range(state,root,timing.sample_at(frame,fps),timing.sample_at(frame+240,fps),
                              label,reference_root/'reference.wav',premix)
            rows.append(row)
            print(json.dumps(row),flush=True)
    finally:
        if premix:premix.close()
    cached=cache_check(state,root,3480,reference_root/'reference.wav')
    result={'projects':projects,'references':records,'samples':dsp.bounds(state),'windows':rows,'composited':cached}
    (root/'measurements.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(cached),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixture',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--compare',type=Path)
    parser.add_argument('--focused',action='store_true',help='Reuse --compare PCM references and time only late ranges')
    args=parser.parse_args()
    if args.focused and not args.compare:parser.error('--focused requires --compare')
    run(args.fixture.resolve(),args.output.resolve(),args.compare,focused=args.focused)
