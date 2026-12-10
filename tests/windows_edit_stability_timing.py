"""Paired ordinary installed-software timings using PR #34's two UHD grades."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import threading
import time
from unittest.mock import patch

import psutil
from windows_managed_rgb_delivery import image, power_line, ref, session, timed, write_chart


def ready(host, page, timeout=150):
    page.evaluate('document.fonts.ready.then(()=>true)')
    owner = psutil.Process(host.pid)
    started = time.monotonic()
    quiet = None
    while time.monotonic() - started < timeout:
        running = False
        for child in owner.children(recursive=True):
            try:
                running |= child.name().lower() in ('ffmpeg.exe', 'ffprobe.exe')
            except psutil.NoSuchProcess:
                pass
        now = time.monotonic()
        quiet = None if running else (quiet or now)
        if quiet and now - quiet >= 1:
            return now - started
        time.sleep(.1)
    raise TimeoutError(f'No one-second media-worker idle interval within {timeout} seconds')


def preview(page, timeout=150):
    started = time.perf_counter()
    status = page.evaluate("request('preview','POST',{frame:2,width:640,proxies:false,foreground:true})")
    hit = bool(status.get('cacheHit'))
    while status['status'] in ('queued', 'rendering'):
        if time.perf_counter() - started > timeout:
            raise TimeoutError(f'Composited request exceeded {timeout} seconds')
        time.sleep(.05)
        status = page.evaluate("id=>request('preview/status?id='+id)", status['id'])
    assert status['status'] == 'ready', status
    return dict(seconds=time.perf_counter()-started, hit=hit, key=status['id'])


def observe(host, stop, rows):
    parent = psutil.Process(host.pid)
    while not stop.is_set():
        for proc in parent.children(recursive=True):
            try:
                if proc.name().lower() != 'ffmpeg.exe':
                    continue
                args = proc.cmdline()
                kind = ('video filter graph and encode' if '-an' in args and 'libx265' in args else
                        'audio' if '-vn' in args or any(str(a).endswith('.wav') for a in args[-1:]) else 'mux or other media')
                now = time.perf_counter()
                row = rows.setdefault((proc.pid,proc.create_time()), dict(kind=kind,first=now,last=now,cpu_s=0.))
                if 'whole_frame_input' not in row:
                    row['whole_frame_input']=any('colorLane' in arg for arg in args)
                    row['tiled_general_lut']=False
                    if '-/filter_complex' in args:
                        script=Path(args[args.index('-/filter_complex')+1])
                        try:
                            if script.is_file() and script.stat().st_size<=2**20:
                                graph=script.read_text(encoding='utf8')
                                row['tiled_general_lut']=':i=bilinear,crop=' in graph
                                if os.environ.get('VLOGCRAFT_QA_STAGE_IDENTITY')=='1' and kind=='video filter graph and encode':
                                    row['stage_identity']={'graph_sha256':hashlib.sha256(graph.encode('utf8')).hexdigest(),
                                        'options':{flag:[value for key,value in zip(args,args[1:]) if key==flag]
                                                   for flag in ('-filter_complex_threads','-threads','-preset','-crf','-frames:v')}}
                        except (OSError,ValueError):
                            pass
                cpu = proc.cpu_times()
                row.update(last=now,cpu_s=cpu.user+cpu.system)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        stop.wait(.1)


def trial(exe, charts, dest, mode, *, make_project=None, preview_timeout=150, retain_reference=False, observe_late_startup=False):
    dest.mkdir(parents=True, exist_ok=False)
    doc = dest/'Short UHD.vlogcraft'
    if make_project:make_project(doc,mode)
    else:write_chart(charts/'hdr', doc, mode, frames=6)
    row = dict(mode=mode, start_power=power_line(), idle_sample_cpu_percent=psutil.cpu_percent(interval=1),
               available_start_mib=round(psutil.virtual_memory().available/2**20))
    assert row['start_power']=='AC', row
    def checkpoint(stage):
        if not make_project:return
        (dest/'timing.partial.json').write_text(json.dumps({'completed':stage,**row},indent=2))
        print(mode,stage,flush=True)

    opened=time.perf_counter()
    with patch.dict(os.environ, {'VLOGCRAFT_PREFERENCES_DIR':str(dest/'prefs')}):
        with session(exe,dest/'session',offline=True,project_path=doc) as (page,host,_,errors):
            row['window_seconds']=time.perf_counter()-opened
            startup=time.perf_counter()
            try:
                row['startup_media_seconds']=ready(host,page)
                row['startup_gate_passed']=True
            except TimeoutError:
                row['startup_gate_passed']=False
                (dest/'startup-timeout.json').write_text(json.dumps({'limit_seconds':150,'elapsed':time.perf_counter()-startup}))
                if not observe_late_startup:raise
                # Preserve the failed ordinary readiness gate. Independently collect
                # later operations after visible startup has genuinely gone quiet.
                ready(host,page,450)
                row['startup_media_seconds']=time.perf_counter()-startup
            checkpoint('startup')
            start=time.perf_counter()
            picture=image(ref(page,2))
            row.update(reference_seconds=time.perf_counter()-start,reference_sha256=hashlib.sha256(picture.tobytes()).hexdigest())
            checkpoint('reference')
            row['fresh']=preview(page,preview_timeout)
            checkpoint('fresh preview')
            row['cached']=preview(page,preview_timeout)
            assert not row['fresh']['hit'] and row['cached']['hit'] and row['fresh']['key']==row['cached']['key'],row
            checkpoint('cached preview')
            stop=threading.Event()
            sampled={}
            worker=threading.Thread(target=observe,args=(host,stop,sampled))
            worker.start()
            try:
                row.update(timed(page,host,dest,'short','render'))
            finally:
                stop.set()
                worker.join()
            row['processes']=[dict(kind=x['kind'],sampled_wall_s=x['last']-x['first'],cpu_s=x['cpu_s'],whole_frame_input=x.get('whole_frame_input',False),tiled_general_lut=x.get('tiled_general_lut',False),**({'stage_identity':x['stage_identity']} if 'stage_identity' in x else {})) for x in sampled.values()]
            assert not errors,errors
    if retain_reference:
        from PIL import Image
        Image.fromarray(picture).save(dest/'reference.png')
    result=subprocess.check_output(['ffmpeg','-v','error','-i',dest/'short.mp4','-map','0:v:0','-pix_fmt','yuv420p10le','-fps_mode','passthrough','-f','hash','-hash','sha256','-'])
    row.update(decoded_sha256=result.decode().strip().split('=')[-1],end_power=power_line())
    assert row['end_power']=='AC' and not list(dest.glob('.vlogcraft_*'))
    assert json.loads((dest/'session/process-ownership.json').read_bytes())['remaining_owned_processes']==0
    (dest/'timing.json').write_text(json.dumps(row,indent=2))
    print(mode, row['client_seconds'], row['fresh']['seconds'],flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('exe','charts','destination'):
        parser.add_argument(key,type=Path)
    parser.add_argument('modes',nargs='+',choices=['combined','sharp'])
    args=parser.parse_args()
    for i,mode in enumerate(args.modes,1):
        trial(args.exe.resolve(),args.charts.resolve(),args.destination.resolve()/f'{i}-{mode}',mode)
