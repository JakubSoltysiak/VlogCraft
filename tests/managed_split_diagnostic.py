"""Split the six-picture managed graph at its *actual* 10-bit encoder input.

This diagnostic adds raw disk I/O. It cannot replace ordinary installed timings.
"""
import hashlib, json, os, subprocess, sys, tempfile, time
from pathlib import Path
import hdr_render, timing
from original_timeline_audio import encode_aac, render_pcm


def main(project, expected, report, *, audit=False):
    state=timing.decode(json.loads(project.read_bytes()))
    assert state['output']['width']==3840 and state['output']['height']==2160 and timing.rate(state['output']['fps'])==60
    contract=state['output'].get('color',{})
    assert contract.get('output')=='hdr10', 'This split diagnostic is qualified only for the UHD60 PQ fixture'
    result={}
    def watch(key,fn):
        start=time.perf_counter();value=fn();result[key]=time.perf_counter()-start;return value
    def run(args,cwd):
        job=subprocess.run(args,cwd=cwd,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        if job.returncode:raise RuntimeError(job.stderr.decode(errors='replace')[-900:])
        return job.stdout
    def picture_hash(path,cwd):
        return run(['ffmpeg','-nostdin','-v','error','-i',path,'-map','0:v:0','-pix_fmt','yuv420p10le','-fps_mode','passthrough','-f','hash','-hash','sha256','-'],cwd).decode().strip()
    report.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=report.parent) as temp:
        w=Path(temp);raw=w/'encoder-input.yuv';encoded=w/'encoded.mp4';pcm=w/'original.wav';aac=w/'original.m4a'
        args=watch('graph_seconds',lambda:hdr_render.command(state,0,6/60,encoded,w))
        i=args.index('-map')
        watch('source_to_preencode_disk_seconds',lambda:run(args[:i+2]+['-an','-frames:v','6','-pix_fmt','yuv420p10le','-c:v','rawvideo','-threads','1','-f','rawvideo',raw],w))
        assert raw.stat().st_size==6*3840*2160*3
        result['raster_bytes']=raw.stat().st_size
        with raw.open('rb') as f:result['raw_sha256']=hashlib.file_digest(f,'sha256').hexdigest()
        # A headerless raster loses signal interpretation and SAR. Restore the
        # encoder-input contract measured in the ordinary graph on these fixtures.
        prefix=['ffmpeg','-nostdin','-v','error','-f','rawvideo','-pixel_format','yuv420p10le','-s','3840x2160',
                '-framerate','60','-color_range','tv','-color_primaries','bt2020','-colorspace','bt2020nc',
                '-color_trc','smpte2084','-chroma_sample_location','left','-i',raw,'-map','0:v:0','-vf','setsar=1']
        watch('encode_from_raster_seconds',lambda:run(prefix+args[i+2:],w))
        watch('original_pcm_seconds',lambda:render_pcm(state,0,6,pcm,w,run,lambda:False))
        watch('aac_seconds',lambda:encode_aac(pcm,aac,run,w))
        pending=w/'pending.mp4';published=w/'published.mp4'
        watch('mux_seconds',lambda:run(['ffmpeg','-nostdin','-v','error','-i',encoded,'-i',aac,'-map','0:v:0','-map','1:a:0','-c','copy','-movflags','+faststart',pending],w))
        watch('rename_seconds',lambda:os.replace(pending,published))
        result['matches_installed_decoded_video']=picture_hash(published,w)==picture_hash(expected,w)
        if audit:
            # Preserve the ordinary graph's frame properties in the direct control.
            # The raw-file split deliberately has no per-frame side data.
            import numpy as np
            direct=w/'direct.mov'
            run([*args[:-1],direct],w)
            result['direct_matches_installed']=picture_hash(direct,w)==picture_hash(expected,w)
            def raster(path,name):
                f=w/name
                run(['ffmpeg','-nostdin','-v','error','-i',path,'-map','0:v:0','-pix_fmt','yuv420p10le',
                     '-fps_mode','passthrough','-f','rawvideo',f],w)
                return np.memmap(f,dtype='<u2',mode='r',shape=(6,2160*3840*3//2))
            base=raster(expected,'installed.yuv')
            for name,path in [('split',published),('direct',direct)]:
                measured=raster(path,name+'.yuv');rows=[]
                for x,y in zip(base,measured,strict=True):
                    delta=np.abs(x.astype(np.int16)-y)
                    rows.append(dict(changed=int(np.count_nonzero(delta)),mae=float(delta.mean()),max_code_error=int(delta.max())))
                del measured,x,y
                result[name+'_decoded_differences']=rows
            del base
        start=time.perf_counter()
    result['scratch_removal_seconds']=time.perf_counter()-start
    report.write_text(json.dumps(result,indent=2));print(json.dumps(result),flush=True)
    assert result['matches_installed_decoded_video'], 'Raw split differed from ordinary installed delivery; see report'


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ('project','expected','report'):parser.add_argument(arg,type=Path)
    parser.add_argument('--audit',action='store_true',help='Also compare ordinary direct encoding and every decoded sample')
    args=parser.parse_args()
    main(args.project.resolve(),args.expected.resolve(),args.report.resolve(),audit=args.audit)
