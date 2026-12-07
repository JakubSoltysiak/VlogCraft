"""Paired installed 48-picture UHD60 grading control with original-backed frame and seek timings."""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import statistics
import subprocess
import sys
import threading
import time

import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'benchmarks')]
import grading
from hdr10plus_bitstream import probe_streams
from project_store import save
import server
import timing
from windows_session import session


def study(folder):
    folder.mkdir(parents=True, exist_ok=True)
    source = folder/'pattern.mp4'
    if not source.exists():
        subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','testsrc2=s=3840x2160:r=60',
                        '-f','lavfi','-i','sine=f=501:r=48000:d=0.8','-frames:v','48','-c:v','libx264',
                        '-threads','4','-preset','ultrafast','-crf','15','-c:a','aac','-t','0.8',source],check=True)
    state = server.default_state()
    state['output'].update(width=3840,height=2160,fps=60,preset='ultrafast',encoder='libx264',crf=20)
    asset = dict(id='pattern',name='Pattern',kind='video',path=str(source),**server.probe(source))
    state['assets']=[asset]
    clip=server.default_clip(asset)
    clip.update(id='shot',position=0,end=.8)
    state['tracks'][1]['clips']=[clip]
    rows=[f'{b} {g} {r}' for b in (0,1) for g in (0,1) for r in (0,1)]
    ident,entry=grading.import_cube('LUT_3D_SIZE 2\n'+'\n'.join(rows),'Generated swap')
    state['luts']={ident:entry}
    return state,ident,source


def sample_memory(pid,stop,peaks):
    parent=psutil.Process(pid)
    while not stop.is_set():
        try:
            private=0
            for proc in [parent,*parent.children(recursive=True)]:
                try:
                    private+=proc.memory_info().private
                except (psutil.NoSuchProcess,psutil.AccessDenied):
                    continue
            peaks.append(private)
        except psutil.NoSuchProcess:
            break
        stop.wait(.1)


def wait_for_startup(page,pid):
    """Allow source/thumbnail startup media workers to finish before the paired clock."""
    page.evaluate('document.fonts.ready.then(()=>true)')
    owner=psutil.Process(pid)
    until=time.monotonic()+35
    quiet=None
    while time.monotonic()<until:
        running=False
        for proc in owner.children(recursive=True):
            try:
                running|=proc.name().lower() in ('ffmpeg.exe','ffprobe.exe')
            except psutil.NoSuchProcess:
                pass
        now=time.monotonic()
        quiet=None if running else (quiet or now)
        if quiet and now-quiet>=1:return
        time.sleep(.1)
    raise TimeoutError('Project startup media workers did not become idle')


def timed_export(page,output,poll_ms=25):
    page.evaluate("p=>request('export','POST',{path:p})",str(output))
    until=time.monotonic()+120
    while time.monotonic()<until:
        job=page.evaluate("request('jobs').then(j=>j.export)")
        if job['status']!='rendering':
            assert job['status']=='done',job
            return job.get('elapsedSeconds')
        time.sleep(poll_ms / 1000)
    raise TimeoutError('UHD grading control did not finish')


def trial_state(base, ident, mode):
    state=deepcopy(base)
    clip=state['tracks'][1]['clips'][0]
    if mode!='neutral':
        clip.update(lutId=ident,look={'red':[0,.18,.60,.7,1],'midtones':[.12,-.08]})
        if mode=='half':clip['lutStrength']=.5
    return state


def prepare_preview(page, row):
    delays=[]
    for frame in (0,33,7,47):
        start=time.perf_counter()
        response=page.evaluate("frame=>request('program/frame','POST',{frame})",frame)
        assert response['frame']==frame and response['image'].startswith('data:image/png;')
        delays.append(time.perf_counter()-start)
    row['reference_seconds']=delays
    start=time.perf_counter()
    status=page.evaluate("request('preview','POST',{frame:33,width:960,proxies:false,foreground:true})")
    while status['status'] in ('queued','rendering'):
        if time.perf_counter()-start>120:raise TimeoutError(status['status'])
        page.wait_for_timeout(40)
        status=page.evaluate("id=>request('preview/status?id='+id)",status['id'])
    assert status['status']=='ready',status
    row['cold_preview_seek_seconds']=time.perf_counter()-start
    row['preview_range']=[status['firstFrame'],status['lastFrame']]
    assert row['preview_range']==[0,48]


def measure(exe,fixture,results,modes,settled=False,poll_ms=25):
    results.mkdir(parents=True,exist_ok=False)
    base,ident,source=study(fixture)
    digest=sha256(source.read_bytes()).hexdigest()
    rows=[]
    for number,mode in enumerate(modes):
        case=results/(str(number)+'-'+mode)
        case.mkdir()
        state=trial_state(base,ident,mode)
        project=case/'Grade profile.vlogcraft'
        save(project,timing.encode(state),server.validate_document)
        row={'mode':mode,'trial':number,'source_sha256':digest}
        with session(exe,case/'session',project_path=project,offline=True) as (page,host,_,errors):
            if settled:wait_for_startup(page,host.pid)
            stop=threading.Event()
            usage=[]
            mem=threading.Thread(target=sample_memory,args=(host.pid,stop,usage))
            mem.start()
            try:
                prepare_preview(page,row)
                start=time.perf_counter()
                output=case/'output.mp4'
                row['reported_export_seconds']=timed_export(page,output,poll_ms)
                row['poll_interval_ms']=poll_ms
                row['export_seconds']=time.perf_counter()-start
                assert not errors,errors
            finally:
                stop.set()
                mem.join()
            row['peak_process_tree_private_mib']=round(max(usage)/2**20,2)
        streams=probe_streams(output)['streams']
        assert streams[0]['width']==3840 and streams[0]['height']==2160 and int(streams[0]['nb_frames'])==48
        assert timing.rate(streams[0]['avg_frame_rate'])==60
        row['decoded_video_sha256']=subprocess.check_output(['ffmpeg','-v','error','-i',output,'-map','0:v:0',
            '-c:v','rawvideo','-f','hash','-hash','SHA256','-'],text=True).strip().split('=')[-1]
        row['decoded_audio_sha256']=subprocess.check_output(['ffmpeg','-v','error','-i',output,'-map','0:a:0',
            '-c:a','pcm_s16le','-f','hash','-hash','SHA256','-'],text=True).strip().split('=')[-1]
        ownership=json.loads((case/'session/process-ownership.json').read_bytes())
        assert ownership['remaining_owned_processes']==ownership['job_members_at_cleanup']==0
        assert sha256(source.read_bytes()).hexdigest()==digest
        rows.append(row)
        (results/'results.json').write_text(json.dumps(rows,indent=2),encoding='utf-8')
        print(mode,number,round(statistics.median(delays),3),round(row['cold_preview_seek_seconds'],3),
              round(row['export_seconds'],3),row['peak_process_tree_private_mib'],flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe',type=Path)
    parser.add_argument('fixture',type=Path)
    parser.add_argument('results',type=Path)
    parser.add_argument('modes',nargs='+',choices=['neutral','legacy','half'])
    parser.add_argument('--settled',action='store_true',help='Wait for startup media workers before Reference preparation')
    parser.add_argument('--poll-ms', type=int, default=25, help='Completion polling interval for either startup policy')
    args=parser.parse_args()
    if args.poll_ms <= 0: parser.error('--poll-ms must be positive')
    measure(args.exe.resolve(),args.fixture.resolve(),args.results.resolve(),args.modes,args.settled,args.poll_ms)
