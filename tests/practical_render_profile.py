"""Cumulative FFmpeg process probes, separate from ordinary installed timings."""
import argparse,json,os,subprocess,sys,time
from pathlib import Path


def main(repo,dest):
    sys.path[:0]=[str(repo),str(repo/'tests')]
    import numpy as np
    import hdr_layers, hdr_render, managed_grade
    from test_managed_rgb_render import grade, CURVES, lut_choice
    from test_managed_grade_render import MIX_LIFT
    from windows_practical_render import crossed
    from color_management import HLG_REFERENCE,SAMSUNG_LOG
    import gc
    dest.mkdir(parents=True,exist_ok=False)
    ident,entry=crossed();size=640,360
    results=[]
    for mode in ('decode','linear','HLG','Samsung','luminance','component','cross','merge','pq','encode'):
        filters=[];chain='[0:v]null'
        start=time.perf_counter()
        if mode!='decode':
            if mode in ('HLG','Samsung'):
                chain+=','+hdr_layers.camera_linear(HLG_REFERENCE if mode=='HLG' else SAMSUNG_LOG,'limited',203)
            else:chain+=','+hdr_layers.luma_linear('2020','smpte2084','2020_ncl','limited')+',format=gbrpf32le'
        if mode not in ('decode','linear','HLG','Samsung'):
            g=grade(luminance=MIX_LIFT,rgb=CURVES if mode!='luminance' else {},
                    lut=lut_choice(ident,.5) if mode in ('cross','merge','pq','encode') else None)
            chain,_=managed_grade.append_filters(filters,chain,'grade',{'kind':'video','managedGrade':g},{ident:entry},dest,canvas=size)
        if mode in ('merge','pq','encode'):
            chain+=',split=2[a][b];[a][b]blend=all_opacity=0.5'
        if mode in ('pq','encode'):chain+=','+hdr_render.PQ_QUANTIZE
        filters.append(chain+'[out]');graph=dest/('graph-'+mode+'.ffgraph');graph.write_text(';'.join(filters))
        prepared=time.perf_counter()-start
        args=['ffmpeg','-nostdin','-v','error','-filter_complex_threads','8','-f','lavfi','-i',
              'testsrc2=s=640x360:r=60:d=0.1,format=yuv420p10le','-/filter_complex',str(graph),'-map','[out]','-frames:v','6']
        args+=(['-c:v','libx265','-preset','fast','-x265-params','pools=2:frame-threads=2:log-level=error'] if mode=='encode' else ['-c:v','wrapped_avframe'])
        start=time.perf_counter();subprocess.run(args+['-f','null','-'],cwd=dest,check=True,capture_output=True)
        row=dict(stage=mode,prepare_seconds=prepared,process_seconds=time.perf_counter()-start);results.append(row);print(row,flush=True)
    if len(sys.argv)>3:
        # Keep the actual saved timeline, per-layer operations and original
        # input probes, running one graph prefix per named compositor output.
        import re,timing
        doc=Path(sys.argv[3])
        state=timing.decode(json.loads(doc.read_bytes()))
        state['_textCanvas']=[state['output']['width'],state['output']['height']]
        state['output'].update(width=640,height=360)
        cmd=hdr_render.command(state,0,6/60,dest/'actual.mp4',dest)
        gi=cmd.index('-/filter_complex')+1;mi=cmd.index('-map')
        script=Path(cmd[gi]).read_text().strip().split(';\n')
        selected={}
        for i,line in enumerate(script):
            match=re.search(r'\[(base|patched)(\d+)\]$',line)
            if match:selected[int(match[2])]=(i,match[0])
        selected['quantize']=(len(script)-1,'[finished]')
        for stage,(i,out) in selected.items():
            f=dest/f'prefix-{stage}.txt';f.write_text(';\n'.join(script[:i+1])+'\n')
            a=cmd[:mi]+['-map',out,'-an','-frames:v','6','-c:v','wrapped_avframe','-f','null','-'];a[gi]=str(f)
            start=time.perf_counter()
            result=subprocess.run(a,cwd=dest,capture_output=True)
            if result.returncode:raise RuntimeError(result.stderr.decode(errors='replace'))
            row=dict(stage='actual-'+str(stage),output=out,process_seconds=time.perf_counter()-start)
            print(row,flush=True);results.append(row)
    (dest/'stages.json').write_text(json.dumps(results,indent=2))


if __name__=='__main__':main(*(Path(v).resolve() for v in sys.argv[1:3]))
