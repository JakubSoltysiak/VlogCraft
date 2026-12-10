"""One unchanged complete software export per retained PR #36 fixture, with decoded witnesses."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import threading
import time
import subprocess
from fractions import Fraction
from unittest.mock import patch

import psutil
from windows_edit_stability_timing import ready,observe
from windows_managed_rgb_delivery import power_line,session,timed
from verify_edit_stability_trials import sha_media
from windows_practical_editing import power_scheme_id


def trial(exe,source,root):
    root.mkdir(parents=True,exist_ok=False)
    doc=root/'Programme.vlogcraft'
    shutil.copyfile(source/'Short UHD.vlogcraft',doc)
    witness=json.loads((source/'witness.json').read_bytes())
    row={'fixture_sha256':hashlib.sha256(doc.read_bytes()).hexdigest(),'ac_start':power_line(),
         'start_cpu_pct':psutil.cpu_percent(interval=.5),'start_available_mib':round(psutil.virtual_memory().available/2**20)}
    with exe.open('rb') as binary:row['exe_sha256']=hashlib.file_digest(binary,'sha256').hexdigest()
    row['power_scheme']=power_scheme_id(subprocess.check_output(['powercfg','/getactivescheme']))
    def save(): (root/'timing.json').write_text(json.dumps(row,indent=2))
    save();assert row['ac_start']=='AC'
    launched=time.perf_counter()
    with patch.dict(os.environ,{'VLOGCRAFT_PREFERENCES_DIR':str(root/'prefs')}):
        with session(exe,root/'session',project_path=doc,offline=True) as (page,host,_,errors):
            row['window_s']=time.perf_counter()-launched
            try:
                row['worker_quiet_s']=ready(host,page,150);row['startup_gate_passed']=True
            except TimeoutError:
                row['startup_gate_passed']=False;save()
                ready(host,page,450)
                row['later_worker_quiet_from_launch_s']=time.perf_counter()-launched
            save()
            stop=threading.Event();stages={}
            observer=threading.Thread(target=observe,args=(host,stop,stages));observer.start()
            try:row.update(timed(page,host,root,'export','render'))
            finally:stop.set();observer.join()
            row['workers']=[dict(kind=x['kind'],sampled_wall_s=x['last']-x['first'],cpu_s=x['cpu_s']) for x in stages.values()]
            save();assert not errors,errors
    output=root/'export.mp4'
    receipt,=root.glob('*.vlogcraft.data/export-jobs/*/status.json')
    state=json.loads(receipt.read_bytes())['status']
    assert state['status']=='done'
    row['app_elapsed_s']=state['elapsedSeconds']
    info=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0',
        '-show_entries','stream=width,height,time_base,codec_name,profile,pix_fmt,color_range,color_transfer,color_primaries,color_space:frame=pts',
        '-show_frames','-of','json',output]))
    v,=info['streams'];count=witness['pictures']
    assert [int(f['pts'])*Fraction(v['time_base']) for f in info['frames']]==[Fraction(i,60) for i in range(count)]
    assert tuple(v[k] for k in ('codec_name','profile','pix_fmt','color_range','color_transfer','color_primaries','color_space'))==('hevc','Main 10','yuv420p10le','tv','smpte2084','bt2020','bt2020nc')
    assert (v['width'],v['height'])==((960,540) if count==360 else (3840,2160))
    a,=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','a:0',
        '-show_entries','stream=codec_name,channels,sample_rate,start_pts,duration_ts,time_base','-of','json',output]))['streams']
    endpoint=int(a['duration_ts'])*Fraction(a['time_base'])*48000
    assert (a['codec_name'],a['channels'],int(a['sample_rate']),a['start_pts'],endpoint)==('aac',2,48000,0,witness['audio_endpoint_samples'])
    row.update(pictures=count,pcm_endpoint=int(endpoint))
    row.update(ac_end=power_line(),
               video=sha_media(output,'0:v:0',['-pix_fmt','yuv420p10le','-fps_mode','passthrough']),
               audio=sha_media(output,'0:a:0',['-c:a','pcm_s16le']))
    row['decoded_matches_control']=row['video']==witness['video'] and row['audio']==witness['pcm']
    row['survivors']=json.loads((root/'session/process-ownership.json').read_bytes())['remaining_owned_processes']
    save()
    assert row['ac_end']=='AC' and row['decoded_matches_control'] and row['survivors']==0 and not list(root.glob('.vlogcraft_*')),row
    print(source.name,row['client_seconds'],row['decoded_matches_control'],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('exe','fixtures','out'):p.add_argument(name,type=Path)
    p.add_argument('cases',nargs='+',choices=['1-combined','2-sharp','3-cross','4-long'])
    a=p.parse_args()
    for case in a.cases:trial(a.exe.resolve(),a.fixtures.resolve()/case,a.out.resolve()/case)
