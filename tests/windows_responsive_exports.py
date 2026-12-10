"""One unchanged complete software export per retained PR #36 fixture, with decoded witnesses."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import threading
import time
from unittest.mock import patch

import psutil
from windows_edit_stability_timing import ready,observe
from windows_managed_rgb_delivery import power_line,session,timed
from verify_edit_stability_trials import sha_media


def trial(exe,source,root):
    root.mkdir(parents=True,exist_ok=False)
    doc=root/'Programme.vlogcraft'
    shutil.copyfile(source/'Short UHD.vlogcraft',doc)
    witness=json.loads((source/'witness.json').read_bytes())
    row={'fixture_sha256':hashlib.sha256(doc.read_bytes()).hexdigest(),'ac_start':power_line(),
         'start_cpu_pct':psutil.cpu_percent(interval=.5),'start_available_mib':round(psutil.virtual_memory().available/2**20)}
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
    row.update(ac_end=power_line(),
               video=sha_media(output,'0:v:0',['-pix_fmt','yuv420p10le','-fps_mode','passthrough']),
               audio=sha_media(output,'0:a:0',['-c:a','pcm_s16le']))
    row['decoded_matches_control']=row['video']==witness['video'] and row['audio']==witness['pcm']
    row['survivors']=json.loads((root/'session/process-ownership.json').read_bytes())['remaining_owned_processes']
    save()
    assert row['ac_end']=='AC' and row['decoded_matches_control'] and row['survivors']==0,row
    print(source.name,row['client_seconds'],row['decoded_matches_control'],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('exe','fixtures','out'):p.add_argument(name,type=Path)
    p.add_argument('cases',nargs='+',choices=['1-combined','2-sharp','3-cross','4-long'])
    a=p.parse_args()
    for case in a.cases:trial(a.exe.resolve(),a.fixtures.resolve()/case,a.out.resolve()/case)
