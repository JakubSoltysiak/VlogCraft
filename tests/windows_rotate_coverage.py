"""Verify the rotated SDR layer against a plain background in installed preview and export."""
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
from windows_editing_tools import export_project, session
from windows_grade_editor import composited
import project_store
import server
import timing


def verify(exe, root):
    root.mkdir(parents=True, exist_ok=False)
    src = root/'white.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=white:s=128x72:r=24:d=1',
                    '-c:v','libx264','-threads','1',str(src)], check=True)
    asset = dict(id='a'*32, kind='video', name=src.name, path=str(src), size=src.stat().st_size, **server.probe(src))
    state=server.default_state()
    state.update(name='Rotation coverage',assets=[asset])
    state['output'].update(width=320,height=180,fps=24,crf=16,preset='veryfast')
    c=server.default_clip(asset)
    c.update(position=.25,keys={'rotation':[{'time':0,'value':-35,'mode':'linear'},
                                           {'time':1,'value':35,'mode':'linear'}]})
    state['tracks'][1]['clips']=[c]
    project=root/'Rotation.vlogcraft'
    document=timing.encode(state)
    server.validate_document(document)
    project_store.save(project,document,server.validate_document)
    preview,export=root/'composited.mp4',root/'export.mp4'
    with session(exe,root/'session',project_path=project,offline=True) as (page,_,__,errors):
        assert composited(page,17,preview)==0
        export_project(page,export)
        assert not errors,errors
    result={}
    for path in (preview,export):
        raw=subprocess.check_output(['ffmpeg','-v','error','-i',path,'-map','0:v:0','-pix_fmt','rgb24',
                                     '-fps_mode','passthrough','-f','rawvideo','-'])
        frames=np.frombuffer(raw,np.uint8).reshape(30,180,320,3)
        bg=np.median(frames[0],axis=(0,1))
        yy,xx=np.indices((180,320),dtype=float)
        x,y=xx-159.5,yy-89.5
        errors=[]
        for i,frame in enumerate(frames[6:]):
            a=np.deg2rad(-35+70*i/24)
            u,v=np.abs(x*np.cos(a)+y*np.sin(a)),np.abs(y*np.cos(a)-x*np.sin(a))
            outside=(u>168)|(v>98)
            if np.any(outside):errors.append(float(np.abs(frame[outside]-bg).mean()))
            assert np.min(frame[87:93,157:163])>=245
        assert max(errors)<2,(path.name,max(errors))
        result[path.stem]=dict(pictures=len(frames),max_background_rgb_mae=max(errors))
    (root/'verified.json').write_text(json.dumps(result,indent=2))
    print(result,flush=True)


if __name__=='__main__':verify(*(Path(arg).resolve() for arg in sys.argv[1:]))
