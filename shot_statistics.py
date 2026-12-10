"""Local linear-light statistics for editable shot-matching proposals."""
from pathlib import Path
import numpy as np
import render_engine
import timing

def isolate(state,cid,frame):
    if not state['output'].get('color'):raise ValueError('Choose managed output for shot matching')
    fps=timing.rate(state['output']['fps'])
    if type(frame) is not int or frame<0:raise ValueError('Choose a project frame')
    visible,_=render_engine.active_clips(state,float(frame/fps),float((frame+1)/fps))
    for track,c in visible:
        if c['id']==cid and c['kind'] in ('video','image'):
            c=dict(c)
            c.pop('transitionIn',None)
            state={**state,'tracks':[{**track,'clips':[c]}],'_shotStatistics':True}
            return state
    raise ValueError('Choose a visible video or still and a frame within it')

def summarize(raw,output):
    w,h=output['width'],output['height']
    if not 2<=w<=160 or not 2<=h<=160 or Path(raw).stat().st_size!=w*h*12:
        raise ValueError('Incomplete bounded working-space sample')
    g,b,r=np.fromfile(raw,dtype='<f4').reshape(3,-1).astype('float64')
    rgb=np.column_stack((r,g,b))
    y=rgb@np.array([.2627,.678,.0593])
    rgb=rgb[np.isfinite(rgb).all(axis=1)&(y>1e-4)]
    if len(rgb)<16:raise ValueError('Too few lit pixels for a reliable match')
    median=np.median(rgb,axis=0)
    if np.min(median)<1e-5:raise ValueError('One or more channels have insufficient signal for a colour match')
    return {'version':1,'median':median.tolist(),'samples':len(rgb)}
