"""Version 3 selective grade. See docs/RESPONSIVE_STUDIO.md for the float contract."""
from fractions import Fraction
import math

BANDS=('global','shadows','midtones','highlights')
LIMITS={f'{band}_{ch}':(-4,4,0) for band in BANDS for ch in 'rgb'}
LIMITS.update(localEV=(-4,4,0),strength=(0,1,1),yLo=(-16,100,0),yHi=(-16,100,10),
              ySoft=(0,16,0),rbLo=(-100,100,-10),rbHi=(-100,100,10),rbSoft=(0,16,0),
              cx=(0,1,.5),cy=(0,1,.5),rx=(.001,2,.4),ry=(.001,2,.4),feather=(0,1,.1))
FLAGS={'wheels','local','qualifier','ellipse','invert'}

def number(x,lo,hi):
    if type(x) not in (int,float) or not math.isfinite(x) or not lo<=x<=hi:
        raise ValueError('Selective grade value outside its finite range')
    return float(x)

def validate(value):
    if not isinstance(value,dict) or set(value)!={'values','keys','flags'}:
        raise ValueError('Invalid selective grade settings')
    values,keys,flags=(value[k] for k in ('values','keys','flags'))
    if (not isinstance(flags,dict) or set(flags)-FLAGS or any(type(v) is not bool for v in flags.values())
            or not isinstance(values,dict) or not isinstance(keys,dict) or (values.keys()|keys.keys())-LIMITS.keys()):
        raise ValueError('Invalid selective grade controls')
    clean={k:number(v,*LIMITS[k][:2]) for k,v in values.items()}
    curves={}
    for k,points in keys.items():
        if not isinstance(points,list) or not 1<=len(points)<=32:raise ValueError('Use one to 32 ordered selective keyframes')
        curve=[]
        for p in points:
            if (not isinstance(p,list) or len(p)!=2 or type(p[0]) is not int or not 0<=p[0]<=2**48
                    or curve and p[0]<=curve[-1][0]):raise ValueError('Invalid selective keyframe source tick')
            curve.append([p[0],number(p[1],*LIMITS[k][:2])])
        curves[k]=curve
    return {'values':clean,'keys':curves,'flags':dict(flags)}

def enabled(s,key):
    return s['flags'].get(key,key=='wheels')

def changed(s,k):
    return any(v!=LIMITS[k][2] for v in ([p[1] for p in s['keys'][k]] if k in s['keys'] else
                                         [s['values'].get(k,LIMITS[k][2])]))

def active(s):
    return bool(s and (enabled(s,'wheels') and any(changed(s,k) for k in LIMITS if '_' in k) or
                       enabled(s,'local') and changed(s,'localEV')))

def source_clock(clip,first,rate):
    import timing
    offset=(first-timing.frame_at(clip['position'],rate))/rate
    step=Fraction(str(clip.get('speed',1)))*120000/rate
    base=(Fraction(str(clip['start']))+offset*Fraction(str(clip.get('speed',1))))*120000
    return f'({float(base)!r}+N*{float(step)!r})'

def expression(s,k,clock):
    points=s['keys'].get(k)
    if not points:return repr(s['values'].get(k,LIMITS[k][2]))
    expr=repr(points[-1][1])
    for (a,x),(b,y) in reversed(list(zip(points,points[1:]))):
        expr=f'if(lt({clock},{b}),({x!r}+({y-x!r})*max(0,{clock}-{a})/{b-a}),{expr})'
    return expr

def graph(s,clock,*,alpha,exposure=1,show=False):
    """Emit bounded per-pixel expressions. Nearest sampling preserves edge and alpha bits."""
    val=lambda k:expression(s,k,clock)
    selection='1'
    if enabled(s,'qualifier'):
        for sample,lo,hi,soft in [('ld(0)','yLo','yHi','ySoft'),('(r(X,Y)-b(X,Y))','rbLo','rbHi','rbSoft')]:
            l,h,w=map(val,(lo,hi,soft))
            selection+=f'*if(gt({w},0),clip(1+min(({sample}-{l}),({h}-{sample}))/max({w},1e-12),0,1),between({sample},{l},{h}))'
    if enabled(s,'ellipse'):
        dist=f"hypot((((X+.5)/W)-{val('cx')})/{val('rx')},(((Y+.5)/H)-{val('cy')})/{val('ry')})"
        w=val('feather')
        selection+=f'*if(gt({w},0),clip((1-{dist})/max({w},1e-12),0,1),lte({dist},1))'
    if enabled(s,'invert'):selection=f'(1-({selection}))'
    setup='st(0,.2627*r(X,Y)+.678*g(X,Y)+.0593*b(X,Y));st(1,clip(abs(ld(0)),0,1));'
    if exposure!=1:raise ValueError('Apply technical exposure before selective grading')
    fields=[]
    for ch in 'rgb':
        stops=[]
        if enabled(s,'wheels'):
            for band,weight in zip(BANDS,('1','(1-ld(1))^2','(2*ld(1)*(1-ld(1)))','ld(1)^2')):
                k=f'{band}_{ch}'
                if changed(s,k):stops.append(f'({val(k)}*{weight})')
        if enabled(s,'local') and changed(s,'localEV'):
            stops.append(f"({val('localEV')}*{val('strength')}*({selection}))")
        rgb=f'{ch}(X,Y)'
        output=setup+selection if show else (setup+rgb+'*pow(2,'+'+'.join(stops)+')' if stops else rgb)
        fields.append(f"{ch}='{output}'")
    if alpha:fields.append("a='alpha(X,Y)'")
    return 'geq='+':'.join(fields)+':i=nearest'
