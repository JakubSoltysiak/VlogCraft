"""Diagnostic stage times on synthetic PQ input. Each row is a whole FFmpeg invocation."""
import argparse, hashlib, json, os, subprocess, sys, time
from pathlib import Path
import numpy as np
from test_managed_rgb_render import grade, lut_choice, ffmpeg, CURVES
from test_managed_grade_render import MIX_LIFT
import grading, managed_grade as mg, hdr_layers


def main(root, threads):
    root.mkdir(exist_ok=False,parents=True)
    # Use equal 65^3 sample counts to separate grid complexity from evaluator cost.
    results=[]
    for steep in (False,True):
        n=65
        b,g,r=np.indices((n,n,n))/64
        rgb=np.stack((r,g,np.where(b<.25,.05,.9) if steep else .875*b+.125*r),axis=-1).astype('<f4')
        import base64
        raw=rgb.tobytes()
        ident=hashlib.sha256(raw).hexdigest()
        # Use the regular importer and its sample validation.
        import io
        buf=io.StringIO();np.savetxt(buf,rgb.reshape(-1,3),fmt='%.9g',header='LUT_3D_SIZE 65',comments='')
        ident,asset=grading.import_cube(buf.getvalue(),'Diagnostic.cube')
        for stage in ('decode','linear','luminance','component','lut','composite','encode'):
            filters=[]; at=time.perf_counter()
            chain='[0:v]null'
            if stage!='decode':
                chain+=','+hdr_layers.luma_linear('2020','smpte2084','2020_ncl','limited')+',format=gbrpf32le'
            if stage not in ('decode','linear'):
                settings=grade(luminance=MIX_LIFT,rgb=CURVES if stage!='luminance' else {},
                               lut=lut_choice(ident,.75) if stage in ('lut','composite','encode') else None)
                chain,_=mg.append_filters(filters,chain,'grade',{'kind':'video','managedGrade':settings},{ident:asset},root,canvas=(640,360))
            if stage in ('composite','encode'):
                chain+=',split=2[a][b];[a][b]blend=all_opacity=0.5'
            if stage=='encode':
                from hdr_render import PQ_QUANTIZE
                chain+=','+PQ_QUANTIZE
            filters.append(chain+'[out]')
            prep=time.perf_counter()-at
            cmd=['ffmpeg','-nostdin','-v','error','-filter_complex_threads',str(threads),'-f','lavfi','-i','testsrc2=s=640x360:r=60:d=0.1,format=yuv420p10le','-filter_complex',';'.join(filters),'-map','[out]','-frames:v','6']
            if stage=='encode':cmd+=['-c:v','libx265','-preset','fast','-x265-params','pools=2:frame-threads=2:log-level=error']
            else:cmd+=['-c:v','wrapped_avframe']
            cmd+=['-f','null','-']
            start=time.perf_counter(); result=subprocess.run(cmd,cwd=root,capture_output=True)
            if result.returncode:raise RuntimeError(result.stderr.decode(errors='replace'))
            row=dict(steep=steep,threads=threads,stage=stage,prep_s=prep,process_s=time.perf_counter()-start)
            print(row,flush=True);results.append(row)
    (root/'stages.json').write_text(json.dumps(results,indent=2))


if __name__=='__main__':
    main(Path(sys.argv[1]).resolve(),int(sys.argv[2]))
