"""Bounded diagnostic of the actual 960-pixel-wide camera monitor recipe. Keep files local."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time
import preview_dependencies
import render_engine
import timing
from windows_editor_workflow import read_project
from windows_managed_rgb_delivery import power_line

def main(executable,project,result):
    result=result.resolve()
    rows=[]
    def record(label,sections,elapsed):
        rows.append(dict(operation=label,requested_pictures=sections,seconds=round(elapsed,4)))
        result.write_text(json.dumps({'scope':'Separate cumulative processes on a warm filesystem; not additive.',
                                     'ac':power_line(),'measurements':rows},indent=2))
    state=read_project(project);result.parent.mkdir(parents=True,exist_ok=True)
    assert power_line()=='AC' and timing.rate(state['output']['fps'])==60
    with tempfile.TemporaryDirectory(dir=result.parent) as temp:
        wd=Path(temp)
        def timed(cmd):
            cmd[0]=str(executable);begin=time.perf_counter()
            subprocess.run(cmd,cwd=wd,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=90,check=True)
            return time.perf_counter()-begin
        record('FFmpeg process and version query',0,timed(['ffmpeg','-version']))
        for count in (1,8):
            begin=time.perf_counter()
            one=count==1
            _,snap=preview_dependencies.project(state,2,2+count,960,picture=one)
            path=wd/('monitor.png' if one else 'window.mp4')
            cmd=render_engine.segment_command(snap,2/60,(2+count)/60,path,wd,
                                              'frame' if one else 'preview',None if one else 'video')
            record('project selection and graph construction',count,time.perf_counter()-begin)
            gi=cmd.index('-/filter_complex')+1
            lines=Path(cmd[gi]).read_text(encoding='utf8').strip().split(';\n')
            def prefix(label,graph,output):
                gp=wd/'prefix.txt';gp.write_text(graph,encoding='utf8')
                args=cmd[:cmd.index('-map')]+['-map',output,'-an','-frames:v',str(count),'-threads','1','-c:v','wrapped_avframe','-f','null','-']
                args[gi]=str(gp);record(label,count,timed(args))
            if one:
                layer=next(l for l in lines if l.startswith('[1:v]'))
                terms=re.findall(r"(?:[^,']|'[^']*')+",layer)
                prefix('camera seek and source decode','[1:v]null[probe]','[probe]')
                linear=next(i for i,v in enumerate(terms) if v.startswith('setsar='))
                prefix('through input conversion',','.join(terms[:linear+1])+'[probe]','[probe]')
            join=next(i for i,v in enumerate(lines) if v.endswith('[patched1]'))
            prefix('through grade and composition',';\n'.join(lines[:join+1]),'[patched1]')
            prefix('through monitor output conversion',';\n'.join(lines),'[finished]')
            record('encoded paused image' if one else 'encoded window video',count,timed(cmd))
    assert power_line()=='AC'
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('exe','project','out'):p.add_argument(k,type=Path)
    a=p.parse_args();main(a.exe.resolve(),a.project.resolve(),a.out)
