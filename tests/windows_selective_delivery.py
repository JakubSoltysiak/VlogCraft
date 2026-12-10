"""Ordinary installed version-three SDR/HDR/CPU HDR10+ exports with independent picture witnesses."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch
import numpy as np

import managed_grade
import project_store
import server
import timing
from original_timeline_audio import render_pcm
from test_selective_grade import grade
from windows_managed_color_delivery import fixture, inspect_delivery, read_json, run_media, session, timed


def run(exe,root):
    root.mkdir(parents=True,exist_ok=False)
    for hdr in [False,True]:
        dest=root/('hdr' if hdr else 'sdr');dest.mkdir()
        state=fixture(dest,hdr)
        subject=next(c for t in state['tracks'] for c in t['clips'] if c['id']=='subject')
        authored=grade({f'global_{k}':.5 for k in 'rgb'})
        subject['managedGrade']=authored
        doc=dest/'Selective.vlogcraft'
        project_store.save(doc,timing.encode(state),server.validate_document)
        originals={a['id']:hashlib.sha256(Path(a['path']).read_bytes()).hexdigest() for a in state['assets']}
        rows={}
        with patch.dict(os.environ,{'VLOGCRAFT_PREFERENCES_DIR':str(dest/'preferences')}):
            with session(exe,dest/'session',project_path=doc,offline=True) as (page,host,_,errors):
                page.wait_for_function("document.querySelector('#pausedProgramImage:not([hidden])')?.naturalWidth>0")
                for name,delivery in [('static','render')]+([('authored','hdr10plus-master')] if hdr else []):
                    rows[name]=timed(page,host,dest,name,delivery)
                assert not errors,errors
        kinds=['static']+(['authored-before-author','authored'] if hdr else [])
        for name in kinds:
            rows[name]=dict(rows.get(name,{}) or {},**inspect_delivery(dest/(name+'.mp4'),hdr,True,name=='authored',dest,
                                                                  reference_grade=lambda v:v*np.sqrt(2)))
        assert all(rows[name]['video_sha256']==rows['static']['video_sha256'] for name in kinds)
        receipts=list(dest.glob(doc.name+'.data/export-jobs/*/status.json'))
        assert len(receipts)==(2 if hdr else 1)
        for receipt in receipts:
            rec=read_json(receipt)
            assert rec['status']['status']=='done' and rec['options']['managedCreativeTransform']==managed_grade.RGB_IMPLEMENTATION+'+selective-v1'
            frozen=read_json(receipt.with_name('project.json'))
            assert next(c for t in frozen['tracks'] for c in t['clips'] if c['id']=='subject')['managedGrade']==authored
            with tempfile.TemporaryDirectory(dir=dest) as scratch:
                p=Path(scratch)
                pcm=render_pcm(frozen,0,rows['static']['pictures'],p/'w.wav',p,run_media,lambda:False)
                assert pcm['samples_per_channel']==rows['static']['audio']['audio_endpoint_samples']
                rows['pcm']=pcm
        assert originals=={a['id']:hashlib.sha256(Path(a['path']).read_bytes()).hexdigest() for a in state['assets']}
        assert read_json(dest/'session/process-ownership.json')['remaining_owned_processes']==0
        (dest/'verified.json').write_text(json.dumps(rows,indent=2))
        print(dest.name,{k:(rows[k]['pictures'],rows[k]['maximum_code_error']) for k in kinds},flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('exe',type=Path);p.add_argument('out',type=Path)
    a=p.parse_args();run(a.exe.resolve(),a.out.resolve())
