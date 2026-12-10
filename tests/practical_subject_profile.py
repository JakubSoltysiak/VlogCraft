"""Locate six-picture cost within the real 3840x1920 chart foreground branch."""
import argparse,json,re,subprocess,sys,time
from pathlib import Path


def main(repo,doc,folder):
    sys.path.insert(0,str(repo))
    import timing,hdr_render
    folder.mkdir(parents=True,exist_ok=False)
    state=timing.decode(json.loads(doc.read_bytes()))
    state['_textCanvas']=[state['output']['width'],state['output']['height']]
    state['output'].update(width=640,height=360)
    cmd=hdr_render.command(state,0,6/60,folder/'temp.mp4',folder)
    gi=cmd.index('-/filter_complex')+1
    script=Path(cmd[gi]).read_text().split(';\n')
    line=next(v for v in script if v.startswith('[2:v]'))
    # Quoted geq register expressions contain commas; graph separators do not.
    items=re.findall(r"(?:[^,']|'[^']*')+",line)
    phases=[('decode',0),('cadence',next(i for i,v in enumerate(items) if v.startswith('fps='))),
            ('linear',next(i for i,v in enumerate(items) if v.startswith('setsar=')))]
    for i,v in enumerate(items):
        if v.startswith('unpremultiply=') or (v.startswith('format=') and i and ':w=640:' in items[i-1]):phases.append(('fit-'+str(i),i))
        if v.startswith('geq='):phases.append(('luminance' if '26.27' in v else 'component-or-matte-'+str(i),i))
    results=[]
    for name,i in phases:
        chain=('[2:v]null' if name=='decode' else re.sub(r'\[\w+\]$','',','.join(items[:i+1])))+'[out]'
        f=folder/f'{name}.txt';f.write_text(chain)
        args=cmd[:cmd.index('-map')]+['-map','[out]','-an','-frames:v','6','-c:v','wrapped_avframe','-f','null','-']
        args[gi]=str(f);start=time.perf_counter();r=subprocess.run(args,cwd=folder,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        if r.returncode:raise RuntimeError(r.stderr.decode(errors='replace'))
        row=dict(stage=name,process_seconds=time.perf_counter()-start);print(row,flush=True);results.append(row)
    (folder/'stages.json').write_text(json.dumps(results,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('repo','doc','folder'):p.add_argument(k,type=Path)
    a=p.parse_args();main(*(v.resolve() for v in vars(a).values()))
