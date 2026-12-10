#!/usr/bin/env python3
"""VlogCraft Studio 3 — local-only editing host.

This application binds to 127.0.0.1 and never sends footage to the internet.
Local imports link original media; browser drag-and-drop imports by copying
streamed, bounded-size chunks to the local workspace, even for files >4 GiB.
"""
from __future__ import annotations
import argparse
import hashlib
import collections
import json
import logging
import math
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import worker_process
import tempfile
import threading
import time
import uuid
import webbrowser
import zipfile
from copy import deepcopy
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from app_version import VERSION
import export_jobs
import export_scratch
import editor_preferences
import media_ingest
import media_metadata
import media_organization
import media_privacy
import media_services
import captions
import project_store
import animation
import timing
import source_frames
import proxy_clock
import sequences
import grading
import managed_grade
import managed_grade_routes
import mastering_settings
import mastering_analysis
import mastering_dsp
import encoders
import timeline_proposal
import ai_bridge
from hdr10plus_index import HDR10PlusIndex
import render_engine as engine

ROOT=Path(__file__).resolve().parent
WEB=ROOT/'web'
WORK=Path(os.environ.get('VLOGCRAFT_WORK',ROOT/'workspace'))
PROJECT=Path(os.environ.get('VLOGCRAFT_PROJECT',WORK/'project.json'))
FRAME_INDEX=source_frames.FrameIndex(WORK/'frame-index')
HDR10PLUS_INDEX=HDR10PlusIndex(WORK/'hdr10plus-index')
CACHE_WORKERS=ThreadPoolExecutor(max_workers=2,thread_name_prefix='media-cache')
THUMB_REPLACEMENTS={}
THUMB_LOCK=threading.RLock()
MEDIA=WORK/'media'; THUMBS=WORK/'thumbnails'; PROXIES=WORK/'proxies'; REVIEWS=WORK/'reviews'; EXPORTS=WORK/'exports'
AI_UNDO=WORK/'ai_undo.json'
import preview_cache
PROGRAM_PREVIEW=preview_cache.PreviewCache(WORK/'preview-cache')
MASTERING_ANALYSIS=mastering_analysis.Jobs()
NATIVE_PLAYBACK=None
PERFORMANCE_DIAGNOSTICS=None
LOCK=threading.RLock(); UPLOAD_LOCK=threading.RLock(); JOB_LOCK=threading.RLock()
# Each open project owns a server. Scope asynchronous grade actions to that lifetime.
GRADE_PROJECT_ID=uuid.uuid4().hex
GRADE_FRAME_LOCK=threading.Lock()
VIDEO={'.mp4','.mov','.mkv','.m4v','.avi','.wmv','.webm','.mpg','.mpeg','.mts','.m2ts'}
IMAGE={'.jpg','.jpeg','.png','.webp','.bmp','.tif','.tiff'}
AUDIO={'.wav','.mp3','.m4a','.aac','.flac','.ogg','.opus','.wma'}
SUPPORTED=VIDEO|IMAGE|AUDIO
MAX_CHUNK=16*1024*1024  # keep resident uploads small; NOT a file size limit
UPLOADS={}
JOBS={'export':{'status':'idle','percent':0,'message':'','path':None,'error':None},'proxy':{'status':'idle','percent':0,'message':'','assetId':None,'error':None}}
DESKTOP_ACTION=None
DESKTOP_RECOVERY=None
EXPORT_PREFERENCES=WORK/'export-location.json'
EDITOR_PREFERENCES=None
CAMERA_PREFERENCES=None
CHOOSE_MEDIA_FILES=None
CHOOSE_MEDIA_FOLDER=None
CHOOSE_CAMERA_EXPORT=None
MEDIA_JOURNAL=WORK/'media-transfers'
PROXY_QUEUE=collections.deque()
CURRENT_PROCESS={'export':None,'proxy':None}
NATIVE_PROJECT_RUNTIME=None
EXPORT_THREAD=None
EXPORT_CLOSING=False
CHOOSE_COMPARISON_MASTER=lambda:None
CANCEL={'export':threading.Event(),'proxy':threading.Event()}
AI_PREVIEW={'token':None,'digest':None,'created':0}

JOBS['motion']={'status':'idle','percent':0}
JOBS['media']={'status':'idle'}
CANCEL['motion']=threading.Event()
CURRENT_PROCESS['motion']=None


def media_job_changed(status):
    with JOB_LOCK:
        JOBS['media']={'status':status}


MEDIA_JOBS=media_ingest.Jobs(
    lambda: getattr(PROGRAM_PREVIEW,'foreground_busy',lambda:False)(), media_job_changed, lambda: not EXPORT_CLOSING
)


def motion_source(cid):
    with LOCK:
        clip=next((c for t in STATE['tracks'] for c in t['clips'] if c['id']==cid and c['kind']=='video'),None)
        if clip is None:raise ValueError('Select a video clip')
        asset=next(a for a in STATE['assets'] if a['id']==clip['assetId'])
        return deepcopy(asset),deepcopy(clip)


def clip_length(clip):return engine.clip_length(clip)
DEFAULT_TRACK_HEIGHT = 56

def make_track(kind, index):
    return {'id':uuid.uuid4().hex,'name':f'{"V" if kind=="video" else "A"}{index} · '+('Video' if kind=='video' else 'Audio'),
            'type':kind,'muted':False,'hidden':False,'locked':False,'volume':1.0,'height':DEFAULT_TRACK_HEIGHT,'clips':[]}

def default_state():
    v2,v1,a2,a1=[make_track(k,i) for k,i in [('video',2),('video',1),('audio',2),('audio',1)]]
    v2['name']='V2 · Overlays';v1['name']='V1 · Main footage';a2['name']='A2 · Music';a1['name']='A1 · Source audio'
    return {'version':3,'name':'KENYA  /  The Journey','assets':[], 'tracks':[v2,v1,a2,a1], 'markers':[],
            'output':{'width':3840,'height':2160,'fps':30,'crf':20,'preset':'medium'},
            'updated':int(time.time())}

def default_clip(asset,position=0,kind=None):
    kind=kind or asset['kind']; duration=asset['duration'] if asset['kind']!='image' else 5
    if duration<=0:duration=5
    return {'id':uuid.uuid4().hex,'assetId':asset['id'],'kind':kind,'position':round(position,3),
            'start':0.0,'end':round(duration,3),'speed':1.0,'volume':1.0,'opacity':1.0,'scale':1.0,
            'x':0.0,'y':0.0,'grade':'neutral','fit':'contain','fadeIn':0.0,'fadeOut':0.0,'locked':False}

def default_title(position=0):
    return {'id':uuid.uuid4().hex,'assetId':None,'kind':'title','position':position,'start':0.,'end':4.,
            'speed':1.,'volume':0,'opacity':1,'scale':1,'x':0,'y':0,'grade':'neutral',
            'fit':'contain','fadeIn':.25,'fadeOut':.25,'text':'KENYA','fontScale':.055,'color':'white',
            'titleAlign':'center','locked':False}

def persisted_managed_grade(src,kind,library):
    try:
        if src.get('kind')!=kind:
            raise ValueError('Managed luminance curves require a matching video clip and track')
        value=managed_grade.for_clip(src)
        managed_grade.validate_dependencies(src,library)
        return value
    except ValueError as exc:
        raise project_store.UnsafeRecoveryError(str(exc)) from exc

def migrate_v2(old):
    state=default_state();state['assets']=old.get('assets',[]);state['name']=old.get('name',state['name'])
    tracks=state['tracks'];master=next(t for t in tracks if t['type']=='video' and t['name'].startswith('V1'))
    pos=0
    for clip in old.get('timeline',[]):
        if managed_grade.FIELD in clip:raise project_store.UnsafeRecoveryError('Managed luminance curves require a current project document')
        item=next((a for a in state['assets'] if a['id']==clip.get('assetId')),None)
        if not item:continue
        c=default_clip(item,pos)
        c.update({k:clip[k] for k in ['id','start','end','volume','fit','grade'] if k in clip})
        if clip.get('fade'):c['fadeIn']=c['fadeOut']=.25
        master['clips'].append(c);pos+=clip_length(c)
        if clip.get('caption'):
            title=default_title(c['position']);title['text']=clip['caption'];title['end']=clip_length(c)
            tracks[0]['clips'].append(title)
    music=next((a for a in state['assets'] if a['id']==old.get('musicId')),None)
    if music:
        c=default_clip(music,0,'audio');c['end']=min(music['duration'],pos)
        c['volume']=old.get('musicVolume',.2)
        tracks[2]['clips'].append(c)
    out=old.get('output',{});state['output']['width']=out.get('width',3840)
    state['output']['height']=state['output']['width']*9//16
    state['output']['fps']=out.get('fps',30)
    return state

def save_state(candidate=None):
    with LOCK:
        new=deepcopy(STATE if candidate is None else candidate)
        if PROJECT.is_file() and new==STATE and not RECOVERED:return
        new['updated']=int(time.time())
        document=timing.encode(new)
        timing.decode(document)  # Reject an empty tick interval before publishing.
        project_store.save(PROJECT,document,validate_document)
        STATE.clear()
        STATE.update(new)

def probe(path, *, media_task=None):
    from audio_edit import wave_format
    runner=media_task.run if media_task else worker_process.run
    fields='format=format_name,duration,start_time:stream=time_base,start_pts,duration_ts,nb_frames,avg_frame_rate,codec_type,codec_name,profile,width,height,r_frame_rate,channels,channel_layout,sample_rate,sample_aspect_ratio,bits_per_raw_sample,color_transfer,color_primaries,color_space,color_range,pix_fmt:stream_side_data'
    fields+=f':format_tags={media_metadata.SHOW_TAGS}:stream_tags={media_metadata.SHOW_TAGS}'
    p=runner(['ffprobe','-v','error','-protocol_whitelist','file,pipe,crypto','-show_entries',fields,
                      '-of','json',*wave_format(path),str(path)],capture_output=True,text=True,
                      encoding='utf-8',errors='replace',timeout=75,
                     creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if p.returncode:raise ValueError(f'FFprobe could not read {Path(path).name}: {p.stderr[-500:]}')
    info=json.loads(p.stdout);streams=info.get('streams',[])
    v=next((x for x in streams if x.get('codec_type')=='video'),None)
    a=next((x for x in streams if x.get('codec_type')=='audio'),None)
    duration=float(info.get('format',{}).get('duration') or 0)
    if not math.isfinite(duration) or duration<0:duration=0
    rate=(v or {}).get('r_frame_rate','0/1')
    try:
        numerator,denominator=map(float,rate.split('/'))
        fps=round(numerator/denominator,3) if denominator else 0
    except (ValueError,ZeroDivisionError):fps=0
    video_end=duration
    if v and v.get('duration_ts') is not None:
        video_end=float((int(v.get('start_pts') or 0)+int(v['duration_ts']))*timing.rational(v['time_base'])-timing.rational(info.get('format',{}).get('start_time') or 0))
    import color_management
    frame=None
    if v and v.get('color_transfer') in ('smpte2084','arib-std-b67'):
        try:
            first=runner(['ffprobe','-v','error','-protocol_whitelist','file,pipe,crypto','-select_streams','v:0','-read_intervals','%+#1','-show_frames',
                '-show_entries','frame=best_effort_timestamp:frame_side_data','-of','json',str(path)],capture_output=True,text=True,timeout=30,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if first.returncode==0:frame=next(iter(json.loads(first.stdout).get('frames',[])),None)
        except (OSError,subprocess.TimeoutExpired,ValueError):pass
    return {'colorMetadata':color_management.metadata(v or {},frame),
            'captureMetadata':media_metadata.inspect(info,v,a,Path(path)),
            'container':info.get('format',{}).get('format_name',''),'duration':duration,'videoEnd':video_end,'timeBase':(v or a or {}).get('time_base','1/1000000000'),
            'nominalRate':rate,'averageRate':(v or {}).get('avg_frame_rate','0/1'),
            'formatStart':info.get('format',{}).get('start_time','0'),'streamStartPts':(v or a or {}).get('start_pts',0),
            'width':(v or {}).get('width') or 0,
            'height':(v or {}).get('height') or 0,'hasAudio':bool(a),
            'codec':(v or a or {}).get('codec_name','unknown'),'fps':fps,
            'rotation':next((d['rotation'] for d in (v or {}).get('side_data_list',[]) if 'rotation' in d),0),
            'pixelFormat':(v or {}).get('pix_fmt','unknown'),'sampleAspectRatio':(v or {}).get('sample_aspect_ratio','unknown'),
            'colorPrimaries':(v or {}).get('color_primaries','unknown'),'colorSpace':(v or {}).get('color_space','unknown'),
            'colorRange':(v or {}).get('color_range','unknown'),'audioChannels':(a or {}).get('channels'),
            'audioChannelLayout':(a or {}).get('channel_layout'),'audioSampleRate':(a or {}).get('sample_rate'),
            'colorTransfer':(v or {}).get('color_transfer','unknown'),
            'hdr':(v or {}).get('color_transfer') in ('smpte2084','arib-std-b67')}

def classify(path,meta=None):
    ext=Path(path).suffix.lower()
    if ext in VIDEO:return 'video'
    if ext in IMAGE:return 'image'
    if ext in AUDIO:return 'audio'
    if meta and meta.get('container') and meta['container'] not in ('concat','hls','dash'):
        if meta.get('width') and meta.get('duration',0)>0:return 'video'
        if meta.get('hasAudio'):return 'audio'
    raise ValueError(f'Unsupported media type: {Path(path).name}')

def add_asset(path,auto_add=True,*,media_task=None,ingest_kind=None):
    path=media_ingest.resolve_source(path)
    if not path.is_file():raise ValueError('Not a file: '+str(path))
    identity=media_ingest.comparable_path(path)
    with LOCK:
        existing=next((a for a in STATE['assets'] if media_ingest.comparable_path(a['path'])==identity),None)
        if existing:return existing
    before=media_ingest.stamp(path.stat())
    meta=probe(project_store.io_path(path),media_task=media_task)
    kind=classify(path,meta)
    if kind=='video' and not meta['width']:raise ValueError('No playable video stream: '+path.name)
    if kind=='audio' and not meta['hasAudio']:raise ValueError('No playable audio stream: '+path.name)
    if media_ingest.stamp(path.stat())!=before:raise ValueError('The source changed during import')
    a={'id':uuid.uuid4().hex,'name':path.name,'path':str(path),'kind':kind,'size':before[2],
       'sourceModifiedNs':before[3],**meta}
    if ingest_kind:a['ingest']=ingest_kind
    with LOCK:
        if media_task:media_task.check()
        existing=next((item for item in STATE['assets'] if media_ingest.comparable_path(item['path'])==identity),None)
        if existing:return existing
        new=deepcopy(STATE)
        new['assets'].append(a)
        if auto_add:
            t=next(t for t in reversed(new['tracks']) if t.get('role')!='captions' and t['type']==('audio' if kind=='audio' else 'video'))
            last=max((engine.clip_finish(c) for c in t['clips']),default=0)
            t['clips'].append(default_clip(a,last,'audio' if kind=='audio' else kind))
        save_state(new)
    CACHE_WORKERS.submit(cache_media,a)
    return a

def relink_asset(aid,path,*,media_task=None):
    path=media_ingest.resolve_source(path)
    before=media_ingest.stamp(path.stat())
    meta=probe(project_store.io_path(path),media_task=media_task)
    if media_ingest.stamp(path.stat())!=before:raise ValueError('The source changed during relink')
    with LOCK:
        if media_task:media_task.check()
        new=deepcopy(STATE)
        asset=next((a for a in new['assets'] if a['id']==aid),None)
        if not asset or classify(path,meta)!=asset['kind']:raise ValueError('Choose media of the same type')
        used=[c for c in sequences.clips(new['tracks']) if c.get('assetId')==aid]
        if asset['kind']!='image' and any(c['end']>meta['duration']+.001 for c in used):
            raise ValueError('Replacement ends before a timeline out-point')
        if asset['kind']!='audio' and not meta['width']:raise ValueError('Replacement has no video')
        if any(c['kind']=='audio' for c in used) and not meta['hasAudio']:raise ValueError('Replacement has no audio stream')
        asset.update(meta,path=str(path),size=before[2],sourceModifiedNs=before[3],name=path.name,
                     cacheId=uuid.uuid4().hex,ingest='linked')
        if mastering_settings.active(new):
            mastering_settings.validate_project(new,STATE)
        save_state(new)
    CACHE_WORKERS.submit(cache_media,asset)
    return asset


def cache_media(asset):
    create_thumbnail(asset)
    if asset.get('hasAudio'):
        import audio_cache
        audio_cache.build(asset,THUMBS/(cache_id(asset)+'.flac'))
        import waveform
        waveform.build(asset,THUMBS/(cache_id(asset)+'.wave.png'))


def create_thumbnail(asset):
    if asset['kind']=='audio':return
    THUMBS.mkdir(parents=True,exist_ok=True)
    out=THUMBS/(asset.get('cacheId',asset['id'])+'.jpg')
    if out.exists():return
    args=['ffmpeg','-hide_banner','-nostdin','-v','error','-y']
    if asset['kind']=='video':args+=['-ss',str(min(1,max(0,asset['duration']*.25)))]
    temporary=out.with_name(out.stem+'-'+uuid.uuid4().hex+'.part.jpg')
    args+=['-i',asset['path'],'-frames:v','1','-vf',
           'scale=480:270:force_original_aspect_ratio=decrease,pad=480:270:(ow-iw)/2:(oh-ih)/2:black',
           '-q:v','5',str(temporary)]
    try:
        result=worker_process.run(args,capture_output=True,timeout=55,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if result.returncode==0 and temporary.is_file():
            os.replace(temporary,out)
    except (OSError,subprocess.TimeoutExpired):pass
    finally:temporary.unlink(missing_ok=True)


def thumbnail_on_demand(asset):
    key=cache_id(asset)
    def finished(_):
        with THUMB_LOCK:THUMB_REPLACEMENTS.pop(key,None)
    with THUMB_LOCK:
        future=THUMB_REPLACEMENTS.get(key)
        if future is None:
            future=CACHE_WORKERS.submit(create_thumbnail,asset)
            THUMB_REPLACEMENTS[key]=future
            future.add_done_callback(finished)
    try:future.result(timeout=3)
    except FutureTimeout:pass

def _number(value,what,lo,hi):
    try:n=float(value)
    except (TypeError,ValueError):raise ValueError(f'{what}: not a number')
    if not math.isfinite(n) or not lo<=n<=hi:raise ValueError(f'{what} out of range ({lo}–{hi})')
    return n

def validate_markers(markers):
    if not isinstance(markers,list):raise ValueError('Invalid timeline marker list')
    checked=[];ids=set()
    for marker in markers:
        if not isinstance(marker,dict):raise ValueError('Invalid timeline marker')
        ident=marker.get('id');label=marker.get('label');tick=marker.get('positionTick')
        if not isinstance(ident,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',ident) or ident in ids:
            raise ValueError('Invalid or duplicate timeline marker ID')
        if type(tick) is not int or not 0<=tick<=2**53-1:
            raise ValueError('Invalid timeline marker position')
        if (not isinstance(label,str) or not 1<=len(label)<=90 or not label.strip()
                or re.search(r'[\x00-\x1f\x7f\ud800-\udfff]',label)):
            raise ValueError('Invalid timeline marker label')
        checked.append({'id':ident,'label':label,'positionTick':tick})
        ids.add(ident)
    return checked


def validate_state(d, base=None, *, _nested=False):
    if base is None:base=STATE
    if not isinstance(d,dict):raise ValueError('Project must be an object')
    tracks=d.get('tracks')
    if not isinstance(tracks,list) or not tracks:raise ValueError('At least one track required')
    assets={a['id']:a for a in base['assets']}
    result=deepcopy(base)
    result['name']=str(d.get('name',base['name']))[:160]
    if 'markers' in d:result['markers']=validate_markers(d['markers'])
    else:result.setdefault('markers',[])
    new=[];ids=set();clipids=set()
    for ti,t in enumerate(tracks):
        if not isinstance(t,dict) or t.get('type') not in ('video','audio'):raise ValueError('Invalid track kind')
        tid=str(t.get('id',uuid.uuid4().hex))[:64]
        if not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',tid) or tid in ids:raise ValueError('Duplicate track ID')
        ids.add(tid)
        items=t.get('clips',[])
        if not isinstance(items,list):raise ValueError('Too many clips in track')
        out={'id':tid,'type':t['type'],'name':str(t.get('name','Track'))[:90],
             'muted':bool(t.get('muted',False)),'hidden':bool(t.get('hidden',False)),
             'locked':bool(t.get('locked',False)), 'volume':_number(t.get('volume',1),'Track volume',0,3),'clips':[]}
        caption_lane = t.get('role') == 'captions'
        if caption_lane:
            if _nested or t['type'] != 'video' or any(track.get('role') == 'captions' for track in new):
                raise ValueError('Use one flat video caption lane per project')
            if t.get('solo'):
                raise ValueError('Caption lanes do not participate in audio solo')
            out['role'] = 'captions'
            if 'captionStyle' in t:
                out['captionStyle'] = captions.style(t['captionStyle'])
        out['solo']=bool(t.get('solo',False))
        out['height']=int(_number(t.get('height',DEFAULT_TRACK_HEIGHT),'Track height',42,150))
        color=t.get('color','#ad95da' if t['type']=='audio' else '#79b4de')
        if not isinstance(color,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',color):raise ValueError('Invalid track color')
        out['color']=color
        if 'mastering' in t:
            checked = mastering_settings.validated_settings(t['mastering'], 'track')
            if checked:
                out['mastering'] = checked
        for src in items:
            if not isinstance(src,dict):raise ValueError('Invalid clip')
            cid=str(src.get('id',uuid.uuid4().hex))[:64]
            if not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',cid) or cid in clipids:raise ValueError('Duplicate clip ID')
            clipids.add(cid)
            kind=src.get('kind');asset=assets.get(src.get('assetId'))
            layout = src.get('textLayout')
            if layout is not None and (layout not in ('caption','title') or kind != 'title'):
                raise ValueError('Invalid text layout')
            if (layout == 'caption') != caption_lane:
                raise ValueError('Independent captions belong on the caption lane; other clips require another track')
            if layout and (src.get('captionFor') or (caption_lane and (src.get('linkId') or src.get('speed',1) != 1))):
                raise ValueError('Independent text cannot be attached to a legacy caption or retimed caption source')
            if kind=='sequence':
                if t['type']!='video':raise ValueError('Place nested sequences on a video track')
                if managed_grade.FIELD in src:
                    persisted_managed_grade(src,kind,base.get('luts',{}))
                if 'mastering' in src:
                    raise ValueError('Mastering requires source audio on a flat timeline')
                children=validate_state({'tracks':src.get('children')},base,_nested=True)['tracks']
                extent=max((engine.clip_finish(c) for child in children for c in child['clips']),default=0)
                if extent<=0:raise ValueError('Empty nested sequence')
                out['clips'].append({'id':cid,'kind':'sequence','assetId':None,'children':children,
                    'name':str(src.get('name','Nested sequence'))[:90],'start':0,'end':extent,'speed':1,
                    'position':_number(src.get('position',0),'Sequence position',0,1e12),'locked':bool(src.get('locked',False))})
                continue
            if kind=='title':
                if t['type']!='video':raise ValueError('Titles belong on video tracks')
                assetId=None
            else:
                if not asset:raise ValueError('Unknown asset in clip')
                if t['type']=='audio' and asset['kind'] not in ('video','audio'):
                    raise ValueError('Audio tracks require audio or video media')
                if t['type']=='video' and asset['kind']=='audio':raise ValueError('Audio cannot play on video tracks')
                kind='audio' if t['type']=='audio' else asset['kind'];assetId=asset['id']
            start=_number(src.get('start',0),'Source in',0,100000)
            end=_number(src.get('end',4),'Source out',.001,100000)
            if end<=start:raise ValueError('Source out must follow source in')
            if asset and asset['kind']!='image' and end>float(asset['duration'])+.12:
                raise ValueError('Clip exceeds source duration: '+asset['name'])
            if kind in ('image','title') and start!=0:raise ValueError('Still/title in-point must be zero')
            speed=_number(src.get('speed',1),'Playback speed',.1,4)
            c={'id':cid,'assetId':assetId,'kind':kind,
               'position':_number(src.get('position',0),'Position',0,1e12),'start':start,'end':end,
               'speed':speed,'volume':_number(src.get('volume',1),'Clip volume',0,3),
               'opacity':_number(src.get('opacity',1),'Opacity',0,1),
               'scale':_number(src.get('scale',1),'Scale',.1,3),
               'x':_number(src.get('x',0),'X offset',-2,2),
               'y':_number(src.get('y',0),'Y offset',-2,2),
               'grade':src.get('grade','neutral'),'fit':src.get('fit','contain'),
               'fadeIn':_number(src.get('fadeIn',0),'Fade in',0,30),
               'fadeOut':_number(src.get('fadeOut',0),'Fade out',0,30),
               'locked':bool(src.get('locked',False))}
            import color_management
            if 'inputColor' in src:
                c['inputColor']=color_management.validate_input(src['inputColor'])
                if c['inputColor']['profile']==color_management.STILL_SRGB_OVERRIDE and kind!='image':
                    raise ValueError('The sRGB interpretation override applies to still pictures')
            if 'hdrExposure' in src:c['hdrExposure']=_number(src['hdrExposure'],'HDR linear exposure',-8,8)
            for prop,default in [('rotation',0),('brightness',0),('contrast',1),('saturation',1),('maskRadius',.5)]:
                c[prop]=_number(src.get(prop,default),prop,*animation.LIMITS[prop])
            if src.get('wipe','none') not in ('none','left','right','up','down'):raise ValueError('Unknown wipe direction')
            if src.get('wipe','none')!='none':
                c['wipe']=src['wipe'];c['wipeDuration']=_number(src.get('wipeDuration',.5),'Wipe duration',.001,30)
            c['mask']=src.get('mask','none')
            if c['mask'] not in ('none','ellipse','rectangle'):raise ValueError('Unknown clip mask')
            c['feather']=_number(src.get('feather',.1),'Mask feather',0,1)
            c['chroma']=bool(src.get('chroma',False))
            c['keyColor']=src.get('keyColor','#00ff00')
            if not isinstance(c['keyColor'],str) or not re.fullmatch(r'#[a-fA-F0-9]{6}',c['keyColor']):raise ValueError('Invalid key color')
            c['similarity']=_number(src.get('similarity',.16),'Key similarity',.01,1)
            c['keyBlend']=_number(src.get('keyBlend',.08),'Key blend',0,1)
            for prop,lo,hi,default in [('pan',-1,1,0),('bass',-18,18,0),('treble',-18,18,0),('compress',1,16,1)]:
                c[prop]=_number(src.get(prop,default),prop,lo,hi)
            if src.get('linkId'):
                if not isinstance(src['linkId'],str) or not re.fullmatch(r'[\w-]{1,64}',src['linkId']):raise ValueError('Invalid link group')
                c['linkId']=src['linkId']
            if kind=='video' and src.get('audioDetached'):c['audioDetached']=True
            if managed_grade.FIELD in src:
                c[managed_grade.FIELD]=persisted_managed_grade(src,kind,base.get('luts',{}))
            if src.get('look'):c['look']=grading.validate(src['look'])
            if src.get('lutId'):
                grading.validate_lut(src['lutId'],base.get('luts',{}))
                c['lutId']=src['lutId']
            if 'lutStrength' in src:
                strength=grading.validate_strength(src['lutStrength'])
                if src.get('lutId') and strength!=1:c['lutStrength']=strength
            if 'keys' in src:c['keys']=animation.validate(src['keys'])
            if src.get('transitionIn'):
                import timeline_transitions
                c['transitionIn']=timeline_transitions.spec(src['transitionIn'],t['type'])
            if c['grade'] not in engine.GRADES:raise ValueError('Invalid color grade')
            if c['fit'] not in ('contain','cover'):raise ValueError('Invalid fit')
            if kind=='title':
                from hdr_layers import TITLE_FONTS
                font=src.get('titleFont','segoe')
                if not isinstance(font,str) or font not in TITLE_FONTS:raise ValueError('Unsupported title font')
                if font!='segoe':c['titleFont']=font
                if layout:
                    c.update(textLayout=layout, **captions.style(src, clip=True))
                c.update(text=captions.text_value(src.get('text','Title'), caption_lane),
                         color=src.get('color','white') if src.get('color','white') in ('white','yellow','cyan','black','#ffffff','#f5ce8a','#a6ffdf') else 'white',
                         titleAlign=src.get('titleAlign','center') if src.get('titleAlign') in ('center','lower') else 'center',
                         fontScale=_number(src.get('fontScale',.048),'Title size',.01,.15))
            if kind=='title' and isinstance(src.get('captionFor'),str):c['captionFor']=src['captionFor'][:64]
            if 'mastering' in src:
                checked = mastering_settings.validated_settings(src['mastering'], 'clip')
                if checked:
                    c['mastering'] = checked
            out['clips'].append(c)
        new.append(out)
    result['tracks']=new
    output=d.get('output',base['output'])
    w=int(output.get('width',3840));fps=timing.persisted_rate(output.get('fps',30));crf=int(output.get('crf',20))
    preset=output.get('preset','medium')
    h=int(output.get('height',w*9//16))
    if min(w,h)<16 or max(w,h)>16384 or w%2 or h%2:raise ValueError('Invalid export resolution or FPS')
    if crf<15 or crf>30 or preset not in ('ultrafast','veryfast','fast','medium','slow'):
        raise ValueError('Invalid quality or encoder preset')
    encoder=output.get('encoder','libx264')
    if encoder not in encoders.NAMES:raise ValueError('Unknown video encoder')
    result['output']={'width':w,'height':h,'fps':fps,'crf':crf,'preset':preset,'encoder':encoder,
                      'bitrate':_number(output.get('bitrate',0),'Video bitrate',0,2000)}
    if 'captionBurnIn' in output:
        if type(output['captionBurnIn']) is not bool:
            raise ValueError('Caption burn-in must be on or off')
        result['output']['captionBurnIn'] = output['captionBurnIn']
    if 'mediaLibrary' in output:
        result['output']['mediaLibrary']=media_organization.validate(output['mediaLibrary'],assets)
    if 'capturePrivacy' in output:
        result['output']['capturePrivacy']=media_privacy.validate(output['capturePrivacy'],assets)
    for track in new:
        spans = []
        for clip in track['clips']:
            if not clip.get('textLayout'):
                continue
            from hdr_layers import validate_text_layout
            rate = timing.rate(fps)
            first = timing.frame_at(clip['position'], rate)
            length = timing.frame_at(clip['end'], rate)
            if length < 1:
                raise ValueError('A text clip must occupy at least one sequence frame')
            clip.update(position=float(first / rate), end=float(length / rate))
            validate_text_layout(clip, w, h)
            if track.get('role') == 'captions':
                spans.append(dict(first=first,last=first+length))
        captions.ordered(spans)
    if 'mastering' in output:
        checked = mastering_settings.validated_settings(output['mastering'], 'master')
        if checked:
            result['output']['mastering'] = checked
    if output.get('defaultMotion') is not None:
        result['output']['defaultMotion']=animation.validate_default_motion(output['defaultMotion'])
    for key,track_type in (('defaultVideoTransition','video'),('defaultAudioTransition','audio')):
        if key in output:
            import timeline_transitions
            raw=output[key]
            if not isinstance(raw,dict) or 'from' in raw:raise ValueError('Invalid default transition')
            resolved=timeline_transitions.spec({**raw,'from':'template'},track_type)
            result['output'][key]={name:value for name,value in resolved.items() if name!='from'}
    removed=output.get('removedMedia',[])
    if not isinstance(removed,list) or any(not isinstance(ident,str) or ident not in assets for ident in removed):
        raise ValueError('Invalid removed media list')
    if removed:
        removed_ids=set(removed)
        if any(c.get('assetId') in removed_ids for c in sequences.clips(new)):
            raise ValueError('Media referenced by a timeline clip cannot be removed from the project')
        result['output']['removedMedia']=sorted(removed_ids)
    if output.get('color') is not None:
        import color_management
        result['output']['color']=color_management.validate_output(output['color'])
        if result['output']['color']['output']=='hdr10' and encoder!='libx265':raise ValueError('Managed HDR10 output currently requires HEVC CPU (libx265)')
    if not _nested:
        mastering_settings.validate_project(result, base)
    return result

def client_state():
    with LOCK:
        snapshot={k:deepcopy(v) for k,v in STATE.items() if k!='luts'}
        snapshot['luts']={k:{'name':v['name'],'size':v['size']} for k,v in STATE.get('luts',{}).items()}
        snapshot['projectId']=GRADE_PROJECT_ID
    for asset in snapshot['assets']:asset['missing']=not Path(asset['path']).is_file()
    snapshot['desktop']=DESKTOP_ACTION is not None
    snapshot['recovered']=RECOVERED
    snapshot['desktopEpoch']=DESKTOP_RECOVERY.model.epoch if DESKTOP_RECOVERY else 0
    if mastering_settings.active(snapshot):
        try:
            mastering_dsp.check_admission(snapshot)
        except mastering_dsp.AdmissionError as error:
            snapshot['masteringAdmission'] = error.response()
    return snapshot


def validate_document(document):
    if not isinstance(document,dict):raise ValueError('Invalid project document')
    if document.get('version')==4:document=timing.decode(document)
    if document.get('version')==2:document=migrate_v2(document)
    if document.get('version')!=3:raise ValueError('Unsupported project version')
    library=document.get('luts',{})
    if not isinstance(library,dict):
        raise ValueError('The project LUT library must be a collection of embedded 3D LUTs')
    for ident,entry in library.items():
        if not isinstance(ident,str) or not re.fullmatch(r'[0-9a-f]{64}',ident):
            raise ValueError('Invalid embedded LUT content identifier')
        if not isinstance(entry,dict) or not isinstance(entry.get('name'),str):
            raise ValueError('Invalid embedded LUT display name')
    assets=document.get('assets')
    if not isinstance(assets,list):raise ValueError('Missing media inventory')
    known=set()
    for asset in assets:
        if not isinstance(asset,dict):raise ValueError('Invalid asset')
        aid=asset.get('id','')
        if not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',aid) or aid in known:raise ValueError('Invalid asset ID')
        if not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',asset.get('cacheId',aid)):raise ValueError('Invalid cache ID')
        known.add(aid)
        if not Path(asset['path']).is_absolute() or classify(asset['path'],asset)!=asset['kind']:
            raise ValueError('Invalid media path or type')
        if not isinstance(asset['name'],str) or not math.isfinite(float(asset['duration'])):
            raise ValueError('Invalid media metadata')
        if 'captureMetadata' in asset:
            media_metadata.validate(asset['captureMetadata'])
    # A readable document with an incompatible selected managed LUT must be
    # preserved, even when an older valid backup exists. Validate clip uses
    # first so their recovery policy and interpretation-specific errors apply.
    checked=validate_state(document,document)
    for ident in library:
        grading.validate_lut(ident,library)
    return checked


STATE,RECOVERED=project_store.load(PROJECT,validate_document)
if STATE is None:STATE=default_state()

def choose_subtitle(fmt):
    from tkinter import Tk, filedialog
    root = Tk()
    root.withdraw()
    try:
        if fmt:
            return filedialog.asksaveasfilename(parent=root, defaultextension='.'+fmt,
                                                filetypes=[(fmt.upper(), '*.'+fmt)])
        return filedialog.askopenfilename(parent=root, filetypes=[('Subtitles', '*.srt *.vtt')])
    finally:
        root.destroy()


def choose_files():
    if os.name=='nt':
        ps=('Add-Type -AssemblyName System.Windows.Forms; '
            '$d=New-Object System.Windows.Forms.OpenFileDialog; '
            '$d.Title="Link original media files (no copying)"; '
            '$d.Multiselect=$true; $d.Filter="Media|*.mp4;*.m4v;*.mov;*.mkv;*.webm;*.mts;*.avi;*.wmv;*.jpg;*.jpeg;*.png;*.webp;*.mp3;*.wav;*.m4a;*.flac|All files|*.*"; '
            'if($d.ShowDialog() -eq "OK") { ConvertTo-Json -Compress -InputObject @($d.FileNames) }')
        r=worker_process.run(['powershell.exe','-NoProfile','-STA','-Command',ps],capture_output=True,text=True,timeout=300)
        if r.returncode:raise RuntimeError(r.stderr[-500:])
        return json.loads(r.stdout.strip()) if r.stdout.strip() else []
    from tkinter import filedialog,Tk
    tk=Tk();tk.withdraw();tk.attributes('-topmost',True)
    try:return list(filedialog.askopenfilenames(title='Link original media'))
    finally:tk.destroy()

def export_dialog_defaults(suggested=''):
    folder = PROJECT.resolve().parent
    try:
        previous = Path(json.loads(EXPORT_PREFERENCES.read_text(encoding='utf8'))['folder'])
        if previous.is_dir():
            folder = previous
    except (OSError, ValueError, TypeError, KeyError):
        pass
    name = PROJECT.stem + '.mp4'
    if isinstance(suggested, str) and suggested.strip():
        proposed = Path(suggested.strip())
        if proposed.is_absolute() and proposed.parent.is_dir():
            folder = proposed.parent
        if proposed.name:
            name = proposed.name
    return folder, name


def export_destination(value, assets):
    from pathlib import PureWindowsPath

    if not isinstance(value, str) or not value.strip():
        raise ValueError('Enter an output filename and folder')
    path = Path(value.strip()).expanduser()
    if not path.is_absolute():
        path = export_dialog_defaults()[0] / path
    if not path.suffix:
        path = path.with_suffix('.mp4')
    if path.suffix.lower() != '.mp4':
        raise ValueError('Choose an MP4 output file')
    if PureWindowsPath(path.name).is_reserved() or any(ord(c)<32 or c in '<>:"|?*' for c in path.name):
        raise ValueError('Enter a valid Windows output filename')
    path = path.resolve()
    local = project_store.io_path(path)
    if not local.parent.is_dir() or (local.exists() and not local.is_file()):
        raise ValueError('Choose an existing output folder and an MP4 filename')
    for asset in assets:
        source = Path(asset['path']).resolve()
        if path == source or (local.exists() and project_store.io_path(source).exists() and local.samefile(project_store.io_path(source))):
            raise ValueError('Refusing to overwrite your original footage')
    return path


def remember_export_folder(dest):
    try:
        EXPORT_PREFERENCES.parent.mkdir(parents=True, exist_ok=True)
        project_store.atomic_write(EXPORT_PREFERENCES, json.dumps({'folder':str(dest.parent)}).encode('utf8'))
    except OSError:
        pass


def choose_save_path(suggested=''):
    folder, name = export_dialog_defaults(suggested)
    if os.name=='nt':
        ps=('Add-Type -AssemblyName System.Windows.Forms; '
            '$d=New-Object System.Windows.Forms.SaveFileDialog; $d.Filter="MP4 video|*.mp4"; '
            '$d.DefaultExt="mp4"; $d.FileName=$env:VLOGCRAFT_EXPORT_NAME; '
            '$d.InitialDirectory=$env:VLOGCRAFT_EXPORT_FOLDER; '
            'if($d.ShowDialog() -eq "OK") {$d.FileName}')
        r=worker_process.run(['powershell.exe','-NoProfile','-STA','-Command',ps],capture_output=True,text=True,timeout=300,
                             env={**os.environ,'VLOGCRAFT_EXPORT_NAME':name,'VLOGCRAFT_EXPORT_FOLDER':str(folder)})
        if r.returncode:raise RuntimeError(r.stderr[-500:])
        return r.stdout.strip() or None
    from tkinter import filedialog,Tk
    tk=Tk();tk.withdraw();tk.attributes('-topmost',True)
    try:return filedialog.asksaveasfilename(defaultextension='.mp4',initialfile=name,initialdir=str(folder),filetypes=[('MP4','*.mp4')]) or None
    finally:tk.destroy()

def reconcile_export_jobs():
    with JOB_LOCK:
        try:
            status = export_jobs.reconcile(WORK)
        except (OSError, ValueError):
            logging.exception('Reconciling local export receipts')
            return
        if (JOBS['export']['status'] == 'idle' and status and
                (status['status'] == 'interrupted' or status.get('recoveredPublication') or
                 status.get('resumable') and status['status'] in {'error','cancelled'})):
            JOBS['export'] = status


def record_export_progress(job, force=False):
    record = job.get('_receipt')
    now = time.monotonic()
    if record is None or (not force and now - job['_last_receipt'] < 5):
        return
    job['_last_receipt'] = now
    status = {key: value for key, value in job.items() if not key.startswith('_')}
    status['elapsedSeconds'] = round(job.get('_finished', now) - job['_started'], 1)
    try:
        export_jobs.write(WORK, record, status)
    except (OSError, ValueError):
        logging.exception('Saving local export progress')


def job_status(which,**kw):
    with JOB_LOCK:
        job = JOBS[which]
        job.update(kw)
        if which == 'export':
            record_export_progress(job, force=job['status'] != 'rendering')


def require_export_slot():
    # Called under JOB_LOCK at actual admission as well as preliminary validation.
    if EXPORT_CLOSING:
        raise ValueError('This project window is closing')
    if JOBS['export']['status'] == 'rendering':
        raise ValueError('Another export is active')


def stop_background_jobs():
    global EXPORT_CLOSING
    with JOB_LOCK:
        EXPORT_CLOSING = True
        PROXY_QUEUE.clear()
        for event in CANCEL.values():
            event.set()
        for process in CURRENT_PROCESS.values():
            if process and process.poll() is None:
                try:
                    process.terminate()
                except ProcessLookupError:
                    pass
        thread = EXPORT_THREAD
    try:
        try:
            MEDIA_JOBS.close(seal=False)
        finally:
            MASTERING_ANALYSIS.close()
    finally:
        if thread:
            thread.join(timeout=10)
            if thread.is_alive():
                with JOB_LOCK:
                    process = CURRENT_PROCESS['export']
                    if process and process.poll() is None:
                        process.kill()
                thread.join(timeout=3)
                if thread.is_alive():
                    raise TimeoutError('The export owner did not finish draining before shutdown')

def mastering_context(epoch):
    if DESKTOP_RECOVERY:
        DESKTOP_RECOVERY.model.check_epoch(epoch)
    return str(PROJECT), epoch


def check_mastering_edit(snapshot, data, context):
    scope, target, effect = data.get('scope'), data.get('target'), data.get('effect')
    if not isinstance(scope, str) or not isinstance(effect, str) or effect not in mastering_settings.SCOPES.get(scope, ()):
        raise ValueError('Unknown mastering effect or scope')
    owner, _ = mastering_analysis.find(snapshot, scope, target)
    action = data.get('action')
    prior = owner.get('mastering', {}).get(effect)
    if action == 'apply':
        if effect in ('normalization', 'duck'):
            recipe = MASTERING_ANALYSIS.receipt(snapshot, data, context)
        else:
            recipe = mastering_settings.recipe_for(effect, data.get('recipe'))
    elif action == 'bypass' and prior:
        recipe = {**prior, 'enabled': False}
    elif action == 'enable' and prior:
        stale = mastering_analysis.freshness(snapshot, scope, target, effect, prior)
        if stale:
            raise ValueError(stale)
        recipe = {name: value for name, value in prior.items() if name != 'enabled'}
    elif action == 'remove':
        recipe = None
    else:
        raise ValueError('Choose an authored mastering effect')
    candidate = deepcopy(snapshot)
    updated, _ = mastering_analysis.find(candidate, scope, target)
    mastering_settings.set_recipe(updated, effect, recipe)
    validated = validate_state(candidate, snapshot)
    if action in ('apply', 'enable') and mastering_settings.active(validated):
        mastering_dsp.admit(validated, cancelled=lambda: MASTERING_ANALYSIS.closed)
    saved_owner, _ = mastering_analysis.find(validated, scope, target)
    return {'mastering': saved_owner.get('mastering')}


def exec_process(command,cwd,which):
    if CANCEL[which].is_set():raise RuntimeError('Cancelled')
    creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
    with tempfile.TemporaryFile() as errors, ExitStack() as ownership:
        cmd=[command[0],'-progress','pipe:1',*command[1:]]
        if which == 'export' and os.name == 'nt':
            from windows_export_process import launch
            p=ownership.enter_context(launch(cmd,cwd,errors))
        else:
            p=worker_process.popen(cmd,cwd=cwd,stdout=subprocess.PIPE,stderr=errors,creationflags=creationflags)
        with JOB_LOCK:
            CURRENT_PROCESS[which]=p
            if CANCEL[which].is_set():p.terminate()
        try:
            fields = {}
            for line in p.stdout:
                key, _, value = line.strip().partition(b'=')
                if key in (b'frame', b'fps', b'out_time_us'):
                    fields[key] = value
                if key == b'progress':
                    update_export_progress(fields)
                    fields.clear()
            p.wait()
            if CANCEL[which].is_set():raise RuntimeError('Cancelled')
            if p.returncode:
                errors.seek(0,2);errors.seek(max(0,errors.tell()-1600))
                raise RuntimeError('FFmpeg: '+errors.read().decode(errors='replace'))
        finally:
            p.stdout.close()
            if p.poll() is None:
                p.kill()
                p.wait()
            with JOB_LOCK:CURRENT_PROCESS[which]=None


EXPORT_STAGES = {
    'video': ('Encoding video', 0, .90),
    'audio': ('Rendering audio', .90, .08),
    'segment-mux': ('Joining segment streams', .98, .02),
    'final-mux': ('Muxing final MP4', 0, 1),
}
AUTHORED_DELIVERIES = {'hdr10plus-master','samsung-hdr10plus'}
HDR_DELIVERY_PROFILES = {
    'samsung-hdr10plus': {'width':3840,'height':2160,'fps':60,'crf':17,'bitrate':0},
    'youtube-hdr': {'width':3840,'height':2160,'fps':60,'crf':20,'bitrate':75},
}


def update_export_progress(fields):
    with JOB_LOCK:
        job = JOBS['export']
        stage = job.get('stage')
        if stage not in EXPORT_STAGES:
            return
        try:
            seconds = int(fields.get(b'out_time_us', 0)) / 1e6
        except ValueError:
            seconds = 0
        try:
            frames = int(fields.get(b'frame', 0))
            fps = float(fields.get(b'fps', 0))
        except ValueError:
            frames, fps = 0, 0
        segment_length = job['_end'] - job['_start']
        # Video PTS may lag submissions due to B-frame reordering.
        fraction = frames / max(1, job['_frames']) if stage == 'video' else seconds / max(.001, segment_length)
        fraction = min(1, max(job['stageFraction'], fraction))
        if fraction > job['stageFraction']:
            job['_activity'] = time.monotonic()
        _, offset, weight = EXPORT_STAGES[stage]
        pct = 96 + 3 * fraction if stage == 'final-mux' else 2 + 94 * (
            job['_start'] + segment_length * (offset + weight * fraction)
        ) / job['duration']
        if job.get('delivery') in AUTHORED_DELIVERIES:
            pct*=.92
        job.update(percent=max(job['percent'], min(99, int(pct))),stageFraction=fraction)
        if stage == 'video':
            job['frames'] = job['_first'] + round(job['_frames'] * fraction)
            job['encodedSeconds'] = job['_start'] + segment_length * fraction
            job['fps'] = fps if math.isfinite(fps) and fps > 0 else None
        record_export_progress(job)


def publish_export(part, dest, assets, overwrite):
    export_destination(str(dest), assets)
    # Preserve the ordinary short-path publication boundary and expose clean
    # paths in receipts. Extended spelling is only needed for long OS calls.
    if os.name == 'nt' and any(len(str(p).encode('utf-16-le',errors='surrogatepass'))//2 >= 248 for p in (part,dest)):
        part,dest=project_store.io_path(part),project_store.io_path(dest)
    if overwrite:
        os.replace(part,dest)
    elif os.name == 'nt':
        os.rename(part,dest)  # Windows rejects an existing destination.
    else:
        os.link(part,dest)  # Atomic no-clobber publication on POSIX.


def publish_job_export(job_id, part, destination, assets, overwrite):
    part, destination = Path(part), Path(destination)
    with JOB_LOCK:
        job = JOBS['export']
        record = job.get('_receipt')
        if ((record or {}).get('job_id') != job_id or job.get('_published') or
                (record is not None and job.get('status') != 'rendering')):
            raise RuntimeError('This export no longer owns publication')
        job['_publishing'] = True
    signature = None
    if record:
        signature = export_jobs.prepare_publication(WORK, record, part, destination, CANCEL['export'].is_set)
    with JOB_LOCK:
        if (JOBS['export'] is not job or job.get('_published') or CANCEL['export'].is_set() or
                (record is not None and job.get('status') != 'rendering')):
            raise RuntimeError('Export cancelled or superseded before publication')
        if signature is not None and not export_jobs.still_staged(part, signature):
            raise ValueError('Export file changed before publication')
        publish_export(part, destination, assets, overwrite)
        job['_published'] = True


def start_checkpoint_job(snapshot, destination, overwrite, frame_range, grid, camera_mode='indexed', x265_pool=2,
                         raster_overlap=False):
    import checkpoint_export

    count = checkpoint_export.preflight(snapshot)
    if camera_mode not in ('indexed', 'prepared'):
        raise ValueError('Unknown checkpoint camera mode')
    checkpoint_export.require(type(x265_pool) is int and x265_pool in checkpoint_export.X265_POOLS,
                              'Choose an x265 pool of 2 or 8 workers')
    checkpoint_export.require(type(raster_overlap) is bool, 'Choose whether to overlap checkpoint rasterization')
    picture = checkpoint_export.picture_project(sequences.playback(snapshot))
    slots = checkpoint_export.slots_for(picture, count, frame_range, grid)
    if mastering_settings.active(snapshot):
        mastering_dsp.check_admission(snapshot, timing.sample_at(slots[-1].last, checkpoint_export.RATE))
    with JOB_LOCK:
        global EXPORT_THREAD
        require_export_slot()
        CANCEL['export'].clear()
        status = dict(status='rendering', percent=0, path=None, error=None, message='Preparing checkpoint export',
                      stage='checkpoint-preparing', encoder='HEVC Slow CRF 20', frames=0, encodedSeconds=0,
                      delivery='hdr10plus-master', resumable=True, resumeDestination=str(destination))
        if raster_overlap:
            status['checkpointRasterOverlap'] = True
        record = export_jobs.start(WORK, snapshot, destination, {
            'checkpoint_export': True, 'overwrite': overwrite, 'frame_range': frame_range,
            'grid': grid, 'camera_mode': camera_mode,
            **({'x265_pool': x265_pool} if x265_pool != 2 else {}),
            **({'raster_overlap': True} if raster_overlap else {}),
        }, status)
        started = time.monotonic()
        JOBS['export'] = dict(record['status'], _started=started, _last_receipt=started, _receipt=record)
        thread = threading.Thread(target=run_checkpoint_export,
                                  args=(snapshot, destination, overwrite, record['job_id'], frame_range, grid,
                                        camera_mode, x265_pool, raster_overlap),
                                  daemon=True)
        EXPORT_THREAD = thread
        try:
            thread.start()
        except RuntimeError:
            EXPORT_THREAD = None
            job_status('export', status='error', message='Could not start the checkpoint export worker',
                       _finished=time.monotonic())
            raise
    return record['job_id']


def run_checkpoint_export(snapshot, destination, overwrite, job_id, frame_range, grid, camera_mode='indexed',
                          x265_pool=2, raster_overlap=False):
    import checkpoint_export

    cancelled = CANCEL['export'].is_set

    def progress(stage, message, percent, **fields):
        job_status('export', stage=stage, message=message, percent=percent, _activity=time.monotonic(), **fields)

    def own_analysis(process):
        with JOB_LOCK:
            CURRENT_PROCESS['export'] = process
            if process and cancelled() and process.poll() is None:
                process.terminate()

    try:
        result = checkpoint_export.export(
            snapshot, destination, WORK, NATIVE_PROJECT_RUNTIME, cancelled=cancelled, progress=progress,
            publish=lambda part, target: publish_job_export(job_id, part, target, snapshot['assets'], overwrite),
            own_analysis=own_analysis, frame_range=frame_range, grid=grid, camera_mode=camera_mode, x265_pool=x265_pool,
            raster_overlap=raster_overlap,
        )
        with JOB_LOCK:
            checkpoint_export.check(lambda: cancelled() and not JOBS['export'].get('_published'))
            JOBS['export']['_published'] = True
            job_status('export', status='done', percent=100, path=str(destination), resumable=False,
                       message='Verified HDR10+ master completed', _finished=time.monotonic(), **result)
    except Exception as error:
        job_status('export', status='cancelled' if cancelled() else 'error', error=str(error),
                   message='Checkpoint export stopped. Verified checkpoints are available to resume.',
                   _finished=time.monotonic())


def run_export(snapshot,path,review=False,overwrite=False,delivery='render',authored_frames=0,comparison=None,first_time=False,*,mixed=False):
    dest=Path(path)
    job_id = JOBS['export'].get('_receipt', {}).get('job_id')
    owned=ExitStack()
    try:
        temp,publication=export_scratch.render_directories(owned,WORK,dest)
        encoder=snapshot['output'].get('encoder','libx264')
        fallback=''
        if not review and encoder.split('_')[-1] in encoders.BACKENDS and encoder not in encoders.available():
            replacement=encoders.CODECS[encoder.split('_')[0]][0]
            snapshot['output']['encoder']=replacement
            fallback=' · used '+encoders.NAMES[replacement]+' (hardware unavailable)'
        job_status('export',duration=engine.sequence_duration(snapshot),fallback=fallback.strip(' ·'))
        def stage(name,index,count,start,end,fps):
            first,last = timing.frame_at(start,fps),timing.frame_at(end,fps)
            job_status('export',stage=name,message=EXPORT_STAGES[name][0],segment=index,segments=count,
                       _start=start,_end=end,_first=first,_frames=last-first,_activity=time.monotonic(),
                       stageFraction=0,fps=None,encoder='libx264' if review else snapshot['output'].get('encoder','libx264'))
        mastering_measurement={}
        def publish(part,target):
            if delivery in AUTHORED_DELIVERIES:
                import hdr10plus_master

                def authoring_stage(message,percent):
                    job_status('export',stage='hdr10plus-authoring',message=message,percent=percent,
                               segment=None,segments=None,fps=None,_activity=time.monotonic())

                def own_analysis(process):
                    with JOB_LOCK:
                        CURRENT_PROCESS['export']=process
                        if process and CANCEL['export'].is_set() and process.poll() is None:
                            process.terminate()

                authored=temp/'master.partial.mp4'
                hdr10plus_master.author(part,authored,temp,snapshot['output']['fps'],authored_frames,
                                        lambda c,d:exec_process(c,d,'export'),authoring_stage,
                                        CANCEL['export'].is_set,own_analysis,
                                        capture_tags=snapshot.get('_captureTags'))
                if CANCEL['export'].is_set():raise RuntimeError('Export cancelled')
                part=authored
            from mastering_settings import get
            limiter=get(snapshot['output'],'limiter')
            if limiter and delivery in AUTHORED_DELIVERIES:
                from mastering_dsp import verify_peak
                mastering_measurement.update(verify_peak(part,limiter['ceilingDbtp'],cancelled=CANCEL['export'].is_set),
                                            ceilingDbtp=limiter['ceilingDbtp'])
            if mixed and comparison is not None:
                from mixed_project_delivery import protect_comparison_master
                protect_comparison_master(target,comparison)
            part=export_scratch.stage_for_publication(part,publication,CANCEL['export'].is_set)
            publish_job_export(job_id,part,target,snapshot['assets'],overwrite)
        def deliver():
            return engine.render(snapshot,dest,temp,review=review,cancelled=CANCEL['export'].is_set,
                                 audio_bitrate='384k' if delivery=='youtube-hdr' else '192k',
                                 popen=lambda c,d:exec_process(c,d,'export'),
                                 on_stage=stage,publish=publish,on_audio_measurement=mastering_measurement.update)
        def deliver_native():
            from hdr10plus_fast import author_options
            from native_project_render import export_native

            runtime=NATIVE_PROJECT_RUNTIME
            def progress(percent,message):
                job_status('export',stage='native-project',percent=percent,message=message,_activity=time.monotonic())
            def reference_fallback():
                job_status('export',percent=1,stage='preparing',frames=0,encodedSeconds=0,
                           fallback='Reference fallback after GPU admission or verification',
                           message='Rendering with the reference backend')
                deliver()
            if mixed:
                from mixed_project_delivery import export_mixed_editor
                progress(1,'Preparing mixed GPU project render')
                receipt=export_mixed_editor(snapshot,dest,comparison,runtime,temp,
                                            cancelled=CANCEL['export'].is_set,progress=progress,
                                            fallback=reference_fallback,
                                            publish=lambda part,target:publish_job_export(job_id,part,target,snapshot['assets'],overwrite))
                job_status('export',**receipt)
                return
            progress(1,'Preparing GPU project render')
            try:
                authoring=author_options(runtime/'hdr-statistics.dll')
            except (OSError,ValueError):
                reference_fallback()
                return
            receipt=export_native(snapshot,dest,comparison,runtime/'VlogCraftProject.exe',runtime,
                                  authoring=authoring,cancelled=CANCEL['export'].is_set,progress=progress,timeout=1200,
                                  fallback=reference_fallback,scratch=temp,first_time=first_time,
                                  publish=lambda part,target:publish_job_export(job_id,part,target,snapshot['assets'],overwrite))
            job_status('export',deliveredBackend=receipt['delivered_backend'],
                       verificationPolicy=receipt['verification_policy'])
        try:
            if comparison is None and not first_time and not mixed:
                deliver()
            else:
                deliver_native()
        except mastering_dsp.AdmissionError:
            raise
        except Exception:
            chosen=snapshot['output'].get('encoder','libx264')
            if review or JOBS['export'].get('_publishing') or CANCEL['export'].is_set() or chosen.split('_')[-1] not in encoders.BACKENDS:raise
            replacement=encoders.CODECS[chosen.split('_')[0]][0]
            snapshot['output']['encoder']=replacement
            fallback=' · used '+encoders.NAMES[replacement]+' after hardware encoder failure'
            job_status('export',percent=1,stage='preparing',frames=0,encodedSeconds=0,
                       fallback=fallback.strip(' ·'),message='Hardware encoder failed. Retrying with '+encoders.NAMES[replacement])
            deliver()
        message='Verified edited HDR10+ master completed' if authored_frames else 'Export completed'+fallback
        terminal=dict(status='done',percent=100,path=str(dest),message=message)
        if mastering_measurement:
            terminal['masteringMeasurement']=mastering_measurement
    except Exception as ex:
        terminal=dict(status='cancelled' if CANCEL['export'].is_set() else 'error',error=str(ex),message='Export stopped')
    try:
        owned.close()
    except Exception as cleanup_error:
        logging.exception('Closing export scratch')
        terminal['cleanupWarning'] = str(cleanup_error)
    if JOBS['export'].get('_published') and terminal['status'] != 'done':
        terminal = dict(status='done',percent=100,path=str(dest),error=None,
                        message='Export completed with a cleanup warning',cleanupWarning=terminal['error'])
    job_status('export',**terminal,_finished=time.monotonic())


def run_hdr10plus_copy(snapshot,path,overwrite):
    import hdr10plus_export

    dest = Path(path)
    job_id = JOBS['export'].get('_receipt', {}).get('job_id')
    cancelled = CANCEL['export'].is_set

    def stage(message,percent):
        job_status('export',stage='preservation',message=message,percent=percent,
                   encoder='HEVC stream copy',_activity=time.monotonic())

    try:
        stage('Checking original HDR10+ pictures and metadata',1)
        with ExitStack() as stack:
            scratch, publication = export_scratch.render_directories(stack,WORK,dest)
            part = scratch/'preserved.mp4'
            frames = hdr10plus_export.render(snapshot,part,lambda c,d:exec_process(c,d,'export'),stage,cancelled,
                                            capture_tags=snapshot.get('_captureTags'))
            if cancelled():
                raise RuntimeError('Export cancelled')
            part=export_scratch.stage_for_publication(part,publication,cancelled)
            publish_job_export(job_id,part,dest,snapshot['assets'],overwrite)
        job_status('export',status='done',percent=100,path=str(dest),frames=frames,
                   message='Verified HDR10+ copy completed',_finished=time.monotonic())
    except Exception as error:
        job_status('export',status='cancelled' if cancelled() else 'error',error=str(error),
                   message='HDR10+ copy stopped',_finished=time.monotonic())


def cache_id(asset):
    return asset.get('cacheId',asset['id'])


def storage_usage(snapshot):
    def size(path):
        try:
            return path.stat().st_size if path.is_file() else 0
        except OSError:
            return 0

    def folder_size(folder):
        folder = project_store.io_path(folder)
        if not folder.is_dir() or not folder.resolve().is_relative_to(project_store.io_path(WORK).resolve()):
            return 0
        return sum(size(path) for path in folder.rglob('*') if not path.is_symlink())

    sources={Path(a['path']).resolve() for a in snapshot['assets']}
    return {
        'Source dependencies':sum(size(path) for path in sources),
        'Project and backup':size(PROJECT)+size(project_store.backup_path(PROJECT)),
        'Recovery':sum(size(path) for path in WORK.glob('recovery-*.json')),
        'Thumbnails and audio caches':folder_size(THUMBS),
        'Proxies':folder_size(PROXIES),
        'Preview cache':folder_size(WORK/'preview-cache'),
        'HDR10+ metadata indexes':folder_size(WORK/'hdr10plus-index'),
        'Registered export scratch':export_scratch.usage(WORK),
        'Verified export checkpoints':folder_size(WORK/'export-checkpoints'),
    }


def clear_removed_thumbnails(snapshot):
    gone=set(snapshot['output'].get('removedMedia',[]))
    if not THUMBS.is_dir() or THUMBS.resolve()!=WORK.resolve()/'thumbnails':
        return 0
    required={Path(a['path']).resolve() for a in snapshot['assets']}
    active={cache_id(a) for a in snapshot['assets'] if a['id'] not in gone}
    removed=0
    for a in snapshot['assets']:
        name=cache_id(a)
        if a['id'] not in gone or name in active or not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',name):
            continue
        path=THUMBS/(name+'.jpg')
        if path.is_file() and not path.is_symlink() and path.resolve() not in required:
            path.unlink()
            removed+=1
    return removed


LEGACY_PROXY_REQUESTS = set()


def proxy_path(asset):
    return PROXIES/(cache_id(asset)+'.pts-v1.mp4')


def needs_proxy(asset):
    return (asset['kind']=='video' and
            (asset['width']>=3840 or asset['size']>=2**32 or asset['codec'] not in ('h264','vp8','vp9') or
             Path(asset['path']).suffix.lower() not in ('.mp4','.m4v','.webm')))


def queue_proxy(asset):
    with JOB_LOCK:
        key=cache_id(asset)
        if proxy_path(asset).is_file() or any(cache_id(a)==key for a in PROXY_QUEUE):return
        if JOBS['proxy']['status']=='rendering' and JOBS['proxy'].get('cacheId')==key:return
        PROXY_QUEUE.append(deepcopy(asset))
        if JOBS['proxy']['status']!='rendering':start_next_proxy()


def start_next_proxy():
    if not PROXY_QUEUE:return
    asset=PROXY_QUEUE.popleft()
    CANCEL['proxy'].clear()
    job_status('proxy',status='rendering',percent=0,message='Preparing proxy',assetId=asset['id'],cacheId=cache_id(asset),error=None)
    threading.Thread(target=run_proxy,args=(asset,),daemon=True).start()


def run_proxy(asset):
    dest=proxy_path(asset)
    tmp=dest.with_suffix('.partial.mp4')
    try:
        PROXIES.mkdir(parents=True,exist_ok=True)
        cmd=['ffmpeg','-hide_banner','-nostdin','-v','error','-y','-progress','pipe:1','-i',asset['path'],
             '-map','0:v:0','-map','0:a:0?','-vf','scale=1280:720:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1',
             '-c:v','libx264','-preset','veryfast','-crf','24','-pix_fmt','yuv420p','-g','24',
             '-fps_mode:v','passthrough','-enc_time_base:v','demux',
             '-c:a','aac','-b:a','160k','-movflags','+faststart',str(tmp)]
        with tempfile.TemporaryFile() as errors:
            flags=getattr(subprocess,'CREATE_NO_WINDOW',0) | getattr(subprocess,'BELOW_NORMAL_PRIORITY_CLASS',0)
            with worker_process.popen(cmd,stdout=subprocess.PIPE,stderr=errors,creationflags=flags) as proc:
                with JOB_LOCK:
                    CURRENT_PROCESS['proxy']=proc
                    if CANCEL['proxy'].is_set():proc.terminate()
                for line in proc.stdout:
                    if line.startswith(b'out_time_us='):
                        try:seconds=int(line.split(b'=')[1])/1000000
                        except ValueError:continue
                        percent=min(99,int(100*seconds/max(.01,asset['duration'])))
                        job_status('proxy',percent=percent,message='Proxy: '+asset['name'])
                if CANCEL['proxy'].is_set():raise ValueError('Proxy cancelled')
                if proc.wait():
                    errors.seek(0);raise ValueError(errors.read()[-1200:].decode(errors='replace'))
        proxy_clock.verify(asset['path'],tmp,CANCEL['proxy'].is_set)
        if CANCEL['proxy'].is_set():raise ValueError('Proxy cancelled')
        os.replace(tmp,dest)
        result=dict(status='done',percent=100,message='Proxy ready')
    except Exception as exc:
        result=dict(status='cancelled' if CANCEL['proxy'].is_set() else 'error',error=str(exc),message='Proxy stopped')
    finally:
        tmp.unlink(missing_ok=True)
        with JOB_LOCK:
            CURRENT_PROCESS['proxy']=None
            job_status('proxy',**result)
            start_next_proxy()

def _legacy(s):
    video=next((t for t in reversed(s['tracks']) if t['type']=='video' and t.get('role')!='captions'),None)
    timeline=[]
    for c in sorted(video['clips'],key=lambda x:x['position']) if video else []:
        if c.get('assetId'):
            timeline.append({'id':c['id'],'originalId':c['id'],'assetId':c['assetId'],'start':c['start'],'end':c['end'],
                             'volume':c['volume'],'fade':bool(c.get('fadeIn') or c.get('fadeOut')),
                             'caption':next((title['text'] for track in s['tracks'] for title in track['clips'] if title.get('captionFor')==c['id']),''),'fit':c.get('fit','contain'),'grade':c.get('grade','neutral')})
    a2=next((t for t in s['tracks'] if t['type']=='audio' and t['clips']),None)
    musicId=a2['clips'][0]['assetId'] if a2 and a2['clips'] else None
    musicVolume=a2['clips'][0].get('volume',.2) if musicId else .2
    return {'name':s['name'],'assets':s['assets'],'timeline':timeline,
            'musicId':musicId,'musicVolume':musicVolume,'output':s['output']}

def _apply_legacy(current,legacy):
    result=deepcopy(current)
    v1=next((t for t in reversed(result['tracks']) if t['type']=='video' and t.get('role')!='captions'),None)
    if not v1:raise ValueError('No main video track')
    source={c['id']:c for c in v1['clips']}
    timeline=[];pos=0
    for l in legacy['timeline']:
        original=l.get('originalId',l['id'])
        if original not in source:raise ValueError('Unknown clip in AI actions')
        c=deepcopy(source[original]);c['id']=l['id'];c.update({k:l[k] for k in ('start','end','volume','grade','fit')})
        c['position']=round(pos,3)
        if l.get('fade'):c['fadeIn']=c['fadeOut']=.25
        else:c['fadeIn']=c['fadeOut']=0
        timeline.append(c);pos+=clip_length(c)
    v1['clips']=[c for c in v1['clips'] if c['kind']=='title']+timeline
    previous={c['captionFor']:c for t in result['tracks'] for c in t['clips'] if c.get('captionFor') in source}
    for t in result['tracks']:
        t['clips']=[c for c in t['clips'] if c.get('captionFor') not in source]
    for l,c in zip(legacy['timeline'],timeline):
        if l.get('caption'):
            title=previous.get(c['id'],default_title())
            title.update(text=l['caption'],position=c['position'],end=clip_length(c),captionFor=c['id'])
            next(t for t in result['tracks'] if t['type']=='video' and t.get('role')!='captions')['clips'].append(title)
    if legacy.get('musicId'):
        a=next((t for t in result['tracks'] if t['type']=='audio' and t['clips']),None)
        if a:a['clips'][0]['volume']=legacy.get('musicVolume',.2)
    return result

def state_digest(s):
    contents={k:v for k,v in s.items() if k!='updated'}
    if not contents.get('markers'):contents.pop('markers',None)
    return hashlib.sha256(json.dumps(contents,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def edit_digest(s,p):
    return hashlib.sha256(json.dumps([state_digest(s),p],sort_keys=True).encode()).hexdigest()


def prepare_proposal(proposal,base):
    if not isinstance(proposal,dict):raise ValueError('Expected an edit proposal')
    if 'schema' in proposal:return timeline_proposal.apply(proposal,base,validate_state)
    edited,audit=ai_bridge.validate_and_apply(proposal,_legacy(base))
    checked=validate_state(_apply_legacy(base,edited),base)
    for old,new in zip(base['tracks'],checked['tracks']):
        if old.get('locked') and old!=new:raise ValueError('Proposal changes a locked track')
        clips={c['id']:c for c in new['clips']}
        for c in old['clips']:
            if c.get('locked') and clips.get(c['id'])!=c:raise ValueError('Proposal changes a locked clip')
    return checked,audit


def reference_frame(snap, frame):
    """Render a private project snapshot through the original-backed Reference route."""
    fps=timing.rate(snap['output']['fps'])
    if type(frame) is not int or frame<0:raise ValueError('Invalid sequence frame')
    total=timing.frame_at(engine.sequence_duration(snap),fps)
    if frame>=total:raise ValueError('Seek inside the sequence')
    out=snap['output'];scale=min(1,960/max(out['width'],out['height']))
    snap['_textCanvas'] = (out['width'], out['height'])
    out.update(width=max(2,round(out['width']*scale/2)*2),height=max(2,round(out['height']*scale/2)*2))
    with tempfile.TemporaryDirectory(prefix='monitor-',dir=worker_process.render_staging_parent(WORK)) as directory:
        jobdir=Path(directory);dest=jobdir/'program.png'
        cmd=engine.segment_command(snap,float(frame/fps),float((frame+1)/fps),dest,jobdir,'frame')
        engine._run(cmd,str(jobdir))
        import base64
        return {'frame':frame,'image':'data:image/png;base64,'+base64.b64encode(dest.read_bytes()).decode('ascii')}


def check_grade_context(data, *, required=False, check_revision=False):
    if (required or 'projectId' in data) and data.get('projectId')!=GRADE_PROJECT_ID:
        raise ValueError('This grading request belongs to a different project. Reopen Color grade.')
    if check_revision and (type(data.get('revision')) is not int or data['revision']<0):
        raise ValueError('Invalid grade edit revision')
    if DESKTOP_RECOVERY and ('epoch' in data or required):
        model=DESKTOP_RECOVERY.model
        epoch=data.get('epoch')
        if type(epoch) is not int:raise ValueError('Invalid grading view')
        with model.guard:
            model.check_epoch(epoch)
            if check_revision and data['revision']!=model.saved.get(epoch,0):
                raise ValueError('The project changed. Save the current edit and retry.')


def check_grade_targets(state, data, audition):
    raw=data.get('grade')
    if not isinstance(raw,dict):
        raise ValueError('Invalid creative grade')
    managed_operation=managed_grade.FIELD in raw
    managed_output=state['output'].get('color')
    if managed_operation:
        if set(raw)!={managed_grade.FIELD}:
            raise ValueError('Apply the managed luminance curve separately from the legacy creative grade.')
        values={managed_grade.FIELD:managed_grade.validate(raw[managed_grade.FIELD])}
    else:
        if set(raw)-{'grade','look','lutId','lutStrength'}:
            raise ValueError('Invalid creative grade')
        preset=raw.get('grade','neutral')
        if not isinstance(preset,str) or preset not in engine.GRADES:raise ValueError('Unknown creative preset')
        look=grading.validate(raw.get('look',{}))
        ident=raw.get('lutId')
        grading.validate_lut(ident,state.get('luts',{}))
        strength=grading.validate_strength(raw.get('lutStrength',1))
        if managed_output and (audition or preset!='neutral' or look or ident):
            raise ValueError('Creative grades require the legacy SDR pipeline. Clear the creative grade to use managed color.')
        values=dict(grade=preset,look=look,lutId=ident,lutStrength=strength)
    ids=[data.get('clipId')] if audition else data.get('clipIds')
    if not isinstance(ids,list) or not ids or not all(isinstance(cid,str) and cid for cid in ids) or len(set(ids))!=len(ids):
        raise ValueError('Choose distinct video or image clips to grade')
    wanted=set(ids)
    targets=[(t,c) for t in state['tracks'] for c in t['clips'] if c['id'] in wanted]
    if len(targets)!=len(ids) or any(t['type']!='video' or c['kind'] not in ('image','video') or
            t.get('locked') or c.get('locked') for t,c in targets):
        raise ValueError('Select only unlocked media video or image clips in this project.')
    if managed_operation:
        import color_management
        import hdr_render
        assets={a['id']:a for a in state['assets']}
        for _,clip in targets:
            candidate={**clip, **values}
            managed_grade.validate_dependencies(candidate,state.get('luts',{}))
            active=managed_grade.active(candidate)
            # A saved curve can always be bypassed or reset for recovery.
            if not (audition or active) and managed_grade.FIELD in clip:continue
            if not managed_output:
                raise ValueError('Select Managed SDR or HDR10 to use managed creative grading.')
            color_management.validate_output(managed_output)
            hdr_render.layer_contract(assets,candidate,state['output']['width'],state['output']['height'])
    elif any(managed_grade.active(clip) for _,clip in targets) and (audition or grading.creative_active(values)):
        raise ValueError('Bypass the managed creative grade before using legacy creative grades.')
    if audition:
        track,clip=targets[0]
        fps=timing.rate(state['output']['fps'])
        frame=data.get('frame')
        if type(frame) is not int or frame<0:raise ValueError('Invalid sequence frame')
        visible,_=engine.active_clips(state,float(frame/fps),float((frame+1)/fps))
        if not any(owner is track and layer is clip for owner,layer in visible):
            raise ValueError('The selected clip is hidden or outside this frame. Show its track and seek inside the clip.')
        clip.update(values)


class Handler(BaseHTTPRequestHandler):
    server_version='VlogCraftStudio/'+VERSION
    protocol_version='HTTP/1.1'
    def handle(self):
        try:super().handle()
        except (BrokenPipeError,ConnectionAbortedError,ConnectionResetError):pass
    def log_message(self,fmt,*args):
        if not any(x in str(args) for x in ('/media/','/thumb/','/api/jobs')):
            if getattr(__import__('sys'),'stdout',None):print('[VlogCraft]',fmt%args)
    def json_response(self,data,status=200):
        b=json.dumps(data,ensure_ascii=False,allow_nan=False).encode('utf8')
        self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Content-Length',str(len(b)));self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(b)
    def reject(self,e):
        self.json_response(e.response() if isinstance(e,mastering_dsp.AdmissionError) else {'error':str(e)},400)
    def check_origin(self):
        origin=self.headers.get('Origin')
        host=f'http://127.0.0.1:{self.server.server_address[1]}'
        return origin in (None,host)
    def read_json(self):
        n=int(self.headers.get('Content-Length','0'))
        limit=40*1024**2 if self.path=='/api/lut/import' else 16*1024**2
        if n<0 or n>limit:raise ValueError('JSON payload too large')
        return json.loads(self.rfile.read(n)) if n else {}
    def file_response(self,path,content_type=None):
        path=Path(path)
        if not path.is_file():return self.json_response({'error':'File missing'},404)
        total=path.stat().st_size
        start=0;end=max(0,total-1)
        rng=self.headers.get('Range')
        if rng:
            m=re.fullmatch(r'bytes=(\d*)-(\d*)',rng.strip())
            if not m or (not m.group(1) and not m.group(2)):
                self.send_response(416);self.send_header('Content-Range',f'bytes */{total}');self.send_header('Content-Length','0');self.end_headers();return
            if m.group(1):start=int(m.group(1))
            if m.group(2):
                if m.group(1):end=min(total-1,int(m.group(2)))
                else:start=max(0,total-int(m.group(2)))
            if start>=total or end<start:
                self.send_response(416);self.send_header('Content-Range',f'bytes */{total}');self.send_header('Content-Length','0');self.end_headers();return
        length=end-start+1
        self.send_response(206 if rng else 200)
        self.send_header('Content-Type',content_type or mimetypes.guess_type(path.name)[0] or 'application/octet-stream')
        self.send_header('Content-Length',str(length));self.send_header('Accept-Ranges','bytes')
        if rng:self.send_header('Content-Range',f'bytes {start}-{end}/{total}')
        self.send_header('Cache-Control','private, max-age=3600');self.send_header('X-Content-Type-Options','nosniff')
        self.end_headers()
        if self.command=='HEAD':return
        try:
            with path.open('rb') as f:
                f.seek(start)
                remaining=length
                while remaining:
                    data=f.read(min(1024*1024,remaining))
                    if not data:break
                    self.wfile.write(data);remaining-=len(data)
        except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):pass
    def do_HEAD(self):self.do_GET()
    def do_GET(self):
        parsed=urlparse(self.path);path=parsed.path
        try:
            if path=='/api/state':
                return self.json_response(client_state())
            if path=='/api/media/status':
                token=parse_qs(parsed.query).get('id',[None])[0]
                return self.json_response(MEDIA_JOBS.find(token).public())
            if path=='/api/camera/profiles':
                return self.json_response({'profiles':media_services.registry(sys.modules[__name__]).list()})
            if path=='/api/app-info':
                return self.json_response({'version':VERSION})
            if path=='/api/editor-preferences':
                return self.json_response(editor_preferences.read(EDITOR_PREFERENCES or WORK/'editor-preferences'))
            if path=='/api/performance/status':return self.json_response(PERFORMANCE_DIAGNOSTICS.status() if PERFORMANCE_DIAGNOSTICS else {'status':'unavailable'})
            if path=='/api/native/capabilities':return self.json_response(NATIVE_PLAYBACK.capabilities() if NATIVE_PLAYBACK else {'available':False,'experimental':True})
            if path=='/api/desktop/recovery':return self.json_response(DESKTOP_RECOVERY.model.status() if DESKTOP_RECOVERY else {'epoch':0,'phase':'browser','restore':None})
            if path=='/api/native/status':return self.json_response(NATIVE_PLAYBACK.status() if NATIVE_PLAYBACK else {'running':False})
            if path=='/api/native/audio':
                if not self.check_origin() or self.headers.get('Sec-Fetch-Site')=='cross-site':return self.json_response({'error':'Forbidden origin'},403)
                if not NATIVE_PLAYBACK:raise ValueError('Native preview is unavailable')
                args=parse_qs(parsed.query);token=args.get('token')
                samples,end,stream=NATIVE_PLAYBACK.audio(int(args['generation'][0]),int(args['frame'][0]),int(token[0]) if token else None)
                try:
                    self.send_response(200);self.send_header('Content-Type','application/octet-stream');self.send_header('Content-Length',str(samples*4));self.send_header('X-End-Frame',str(end));self.send_header('Cache-Control','no-store');self.end_headers()
                    for chunk in stream:self.wfile.write(chunk)
                except (BrokenPipeError,ConnectionError,ValueError):self.close_connection=True
                finally:stream.close()
                return
            if path=='/api/preview/status':
                args=parse_qs(parsed.query);ident=args.get('id',[''])[0]
                return self.json_response(PROGRAM_PREVIEW.status(ident,wait=args.get('wait')==['1']))
            if path.startswith('/preview/'):
                key=path.rsplit('/',1)[-1]
                if key.endswith('.stats'):
                    stats=PROGRAM_PREVIEW.path(key.removesuffix('.stats'))
                    if stats.suffix!='.stats':raise ValueError('Expected local shot statistics')
                    return self.file_response(stats,'application/json')
                if key.endswith('.png'):
                    image=PROGRAM_PREVIEW.path(key.removesuffix('.png'))
                    if image.suffix!='.png':raise ValueError('Expected a preview picture')
                    return self.file_response(image,'image/png')
                if key.endswith('.wav'):
                    return self.file_response(PROGRAM_PREVIEW.path(key.removesuffix('.wav'),pcm=True),'audio/wav')
                return self.file_response(PROGRAM_PREVIEW.path(key.removesuffix('.mp4')),'video/mp4')
            if path=='/api/source/status':
                return self.json_response(FRAME_INDEX.status(parse_qs(parsed.query).get('assetId',[''])[0]))
            if path=='/api/encoders':return self.json_response(encoders.available())
            if path=='/api/export/native-project':
                available=NATIVE_PROJECT_RUNTIME is not None
                if available:
                    from mixed_export import MAX_FRAMES, MAX_SPANS
                    return self.json_response({'available':True,'mixedMaxFrames':MAX_FRAMES,'mixedMaxSpans':MAX_SPANS})
                return self.json_response({'available':False})
            if path=='/api/storage':
                with LOCK:snapshot=deepcopy(STATE)
                return self.json_response({'bytes':storage_usage(snapshot)})
            if path=='/api/audio/mastering/job':
                query = parse_qs(parsed.query)
                ident = query.get('id', [''])[0]
                epoch = int(query.get('epoch', ['0'])[0])
                return self.json_response(MASTERING_ANALYSIS.find(ident, mastering_context(epoch)).snapshot())
            if path=='/api/jobs':
                with JOB_LOCK:jobs=deepcopy(JOBS);jobs['proxy']['queued']=len(PROXY_QUEUE)
                export = jobs['export']
                now = time.monotonic()
                started = export.get('_started')
                if started is not None:
                    export['elapsedSeconds'] = round(export.get('_finished',now)-started,1)
                    export['activityAge'] = round(now-export.get('_activity',started),1)
                for key in list(export):
                    if key.startswith('_'):
                        del export[key]
                with LOCK:
                    jobs['readyProxies']=[a['id'] for a in STATE['assets'] if proxy_path(a).is_file()]
                    jobs['readyAudio']=[a['id'] for a in STATE['assets'] if (THUMBS/(cache_id(a)+'.flac')).is_file()]
                    jobs['readyWaveforms']=[cache_id(a) for a in STATE['assets']
                                            if a.get('hasAudio') and (THUMBS/(cache_id(a)+'.wave.png')).is_file()]
                return self.json_response(jobs)
            if path.startswith('/audio/'):
                aid=path.rsplit('/',1)[-1]
                with LOCK:a=next((a for a in STATE['assets'] if a['id']==aid),None)
                if not a:return self.json_response({'error':'Missing audio'},404)
                cached=THUMBS/(cache_id(a)+'.flac')
                if not cached.is_file():return self.json_response({'error':'Audio cache is being prepared'},404)
                return self.file_response(cached,'audio/flac')
            if path=='/api/motion/frame':
                asset,clip=motion_source(parse_qs(parsed.query).get('clip',[''])[0])
                cmd=['ffmpeg','-nostdin','-v','error','-ss',str(clip['start']),'-i',asset['path'],
                     '-frames:v','1','-vf','scale=640:-2','-c:v','mjpeg','-f','image2pipe','pipe:1']
                frame=worker_process.run(cmd,capture_output=True,timeout=30,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                if frame.returncode or not frame.stdout:raise ValueError('Unable to decode source frame')
                self.send_response(200);self.send_header('Content-Type','image/jpeg')
                self.send_header('Content-Length',str(len(frame.stdout)));self.end_headers()
                self.wfile.write(frame.stdout)
                return
            if path=='/api/upload/status':
                uid=parse_qs(parsed.query).get('id',[''])[0]
                with UPLOAD_LOCK:
                    x=UPLOADS.get(uid)
                    if not x:return self.json_response({'error':'Unknown transfer'},404)
                    return self.json_response({'offset':x['offset'],'size':x['size']})
            if path.startswith('/media/'):
                parts=path.split('/');aid=parts[2] if len(parts)>2 else ''
                with LOCK:a=next((a for a in STATE['assets'] if a['id']==aid),None)
                if not a:return self.json_response({'error':'Unknown asset'},404)
                proxy=proxy_path(a)
                representation=parse_qs(parsed.query).get('proxy',['0'])[0]
                if representation in ('1','pending'):
                    if representation=='1' and proxy.is_file():
                        return self.file_response(proxy,'video/mp4')
                    key=cache_id(a)
                    if (PROXIES/(key+'.mp4')).is_file():
                        with JOB_LOCK:
                            rebuild=key not in LEGACY_PROXY_REQUESTS
                            LEGACY_PROXY_REQUESTS.add(key)
                        if rebuild:queue_proxy(a)
                return self.file_response(a['path'])
            if path.startswith(('/thumb/','/wave/')):
                aid=path.split('/')[2]
                if not re.fullmatch(r'[a-f0-9]{32}',aid):return self.json_response({'error':'Invalid ID'},404)
                with LOCK:asset=next((a for a in STATE['assets'] if a['id']==aid),None)
                if not asset:return self.json_response({'error':'Unknown asset'},404)
                if path.startswith('/wave/'):return self.file_response(THUMBS/(cache_id(asset)+'.wave.png'),'image/png')
                thumb=THUMBS/(cache_id(asset)+'.jpg')
                if not thumb.is_file() and parse_qs(parsed.query).get('restore')==['1']:
                    thumbnail_on_demand(asset)
                return self.file_response(thumb,'image/jpeg')
            if path.startswith('/download/'):
                name=Path(path).name
                if not re.fullmatch(r'[\w.\-]{1,130}',name):return self.json_response({'error':'Invalid filename'},404)
                target=REVIEWS/name
                if not target.exists():target=EXPORTS/name
                return self.file_response(target)
            if path=='/' or path=='/index.html':return self.file_response(WEB/'index.html','text/html; charset=utf-8')
            if path in ('/branding/vlogcraft-approved.ico',*(f'/branding/vlogcraft-{n}.png' for n in (16,24,32,48,64,128,256))):
                return self.file_response(WEB/path.lstrip('/'))
            if path in ('/maintenance.js','/maintenance.css'):
                return self.file_response(WEB/path.lstrip('/'))
            if path=='/selective_grade.js':
                return self.file_response(WEB/'selective_grade.js','text/javascript; charset=utf-8')
            if path in ('/media_library.js','/media_library.css'):
                return self.file_response(WEB/path.lstrip('/'))
            if path in ('/app.js','/captions.js','/color.js','/workspace.js','/shortcuts.js','/markers.js','/markers.css','/clip_clipboard.js','/workspace.css','/inspector.css','/project_switcher.js','/project_switcher.css','/studio.js','/animation.js','/transitions.js','/motion.js','/timeline.js','/timebase.js','/edit_ops.js','/edit_commands.js','/monitor.js','/programme_audio.js','/rendered_preview.js','/native_preview.js','/native_audio_worklet.js','/recovery.js','/performance.js','/playback_cache.js','/effects.js','/grade.js','/audio.js','/nesting.js','/source_frames.js','/style.css'):
                return self.file_response(WEB/path.lstrip('/'))
            return self.json_response({'error':'Not found'},404)
        except (BrokenPipeError,ConnectionAbortedError,ConnectionResetError):return
        except Exception as ex:return self.reject(ex)
    def do_PUT(self):
        if not self.check_origin():return self.json_response({'error':'Forbidden origin'},403)
        path=urlparse(self.path).path
        if path!='/api/upload/chunk':return self.json_response({'error':'Unknown route'},404)
        try:
            query=parse_qs(urlparse(self.path).query)
            uid=query.get('id',[''])[0];offset=int(query.get('offset',['-1'])[0])
            n=int(self.headers.get('Content-Length','-1'))
            if n<1 or n>MAX_CHUNK:return self.reject('Chunk must contain 1–16 MiB')
            with UPLOAD_LOCK:
                u=UPLOADS.get(uid)
                if not u:raise ValueError('Unknown transfer')
                if offset!=u['offset']:raise ValueError('Wrong chunk offset; resume using transfer status')
                if offset+n>u['size']:raise ValueError('Chunk exceeds declared file size')
                with Path(u['tmp']).open('r+b',buffering=0) as f:
                    f.seek(offset)
                    remaining=n
                    while remaining:
                        part=self.rfile.read(min(1024*1024,remaining))
                        if not part:raise ValueError('Interrupted chunk')
                        f.write(part);remaining-=len(part)
                u['offset']+=n;u['touched']=time.time()
                return self.json_response({'offset':u['offset'],'size':u['size']})
        except (BrokenPipeError,ConnectionAbortedError,ConnectionResetError):return
        except Exception as ex:return self.reject(ex)
    def do_POST(self):
        if not self.check_origin():return self.json_response({'error':'Forbidden origin'},403)
        path=urlparse(self.path).path
        try:
            data=self.read_json()
            if path=='/api/editor-preferences':
                return self.json_response(editor_preferences.write(EDITOR_PREFERENCES or WORK/'editor-preferences',data))
            if path=='/api/color/validate':
                import color_management
                return self.json_response({'color':color_management.validate_output(data.get('color'))})
            if path=='/api/storage/clear-removed-thumbnails':
                if data.get('confirmed') is not True:
                    raise ValueError('Confirm removal of the removed media thumbnails')
                with LOCK:count=clear_removed_thumbnails(STATE)
                return self.json_response({'count':count})
            if path=='/api/storage/clear-export-scratch':
                if data.get('confirmed') is not True:raise ValueError('Confirm abandoned export scratch cleanup')
                with LOCK:required=[PROJECT,*(a['path'] for a in STATE['assets'])]
                return self.json_response({'count':export_scratch.clear(WORK,required)})
            if path in ('/api/color/index/start','/api/color/index/status','/api/color/index/cancel'):
                aid = data.get('assetId')
                with LOCK:
                    asset = deepcopy(next((a for a in STATE['assets'] if a['id']==aid),None))
                if asset is None or asset['kind']!='video':
                    raise ValueError('Select an original video to index')
                if path.endswith('/start'):
                    return self.json_response(HDR10PLUS_INDEX.start(asset))
                if path.endswith('/cancel'):
                    HDR10PLUS_INDEX.cancel(asset)
                return self.json_response(HDR10PLUS_INDEX.status(asset))
            if path=='/api/upload/start':
                name=Path(str(data.get('name','')).replace('\\','/')).name
                size=int(data.get('size',0))
                if not name or len(name)>220 or any(ord(x)<32 for x in name):raise ValueError('Invalid file name')
                if size<=0:raise ValueError('Invalid file size')
                MEDIA.mkdir(parents=True,exist_ok=True)
                free=shutil.disk_usage(MEDIA).free
                if size>free-128*1024**2:
                    raise ValueError('Not enough space for local drag-and-drop copy. Use Link files instead (no copy).')
                uid=uuid.uuid4().hex
                tmp=MEDIA/(uid+'.part')
                with tmp.open('xb'):pass
                with UPLOAD_LOCK:UPLOADS[uid]={'tmp':str(tmp),'size':size,'offset':0,'name':name,'touched':time.time()}
                return self.json_response({'id':uid,'offset':0,'chunkBytes':MAX_CHUNK,'copiesToWorkspace':True})
            if path=='/api/upload/finish':
                uid=str(data.get('id',''))
                def finish_upload(task):
                    with UPLOAD_LOCK:
                        u=UPLOADS.get(uid)
                        if not u:raise ValueError('Unknown transfer')
                        if u['offset']!=u['size']:raise ValueError('Upload not complete')
                        tmp=Path(u['tmp'])
                        final=MEDIA/(uid+'_'+u['name'])
                        os.replace(tmp,final)
                        del UPLOADS[uid]
                    try:
                        task.assets.append(add_asset(final,auto_add=False,media_task=task,ingest_kind='copy'))
                    except BaseException:
                        final.unlink(missing_ok=True)
                        raise
                task=MEDIA_JOBS.start('Inspecting imported copy',finish_upload)
                task.thread.join()
                if not task.assets:raise ValueError(task.errors[0] if task.errors else 'Import cancelled')
                return self.json_response({'asset':task.assets[0]})
            if path=='/api/upload/cancel':
                uid=str(data.get('id',''))
                with UPLOAD_LOCK:u=UPLOADS.pop(uid,None)
                if u:Path(u['tmp']).unlink(missing_ok=True)
                return self.json_response({'cancelled':bool(u)})
            if path=='/api/performance/start':
                if not PERFORMANCE_DIAGNOSTICS:raise ValueError('Local diagnostics require the desktop app')
                return self.json_response(PERFORMANCE_DIAGNOSTICS.start(bool(data.get('storage',False))))
            if path.startswith('/api/native/'):
                if not NATIVE_PLAYBACK:raise ValueError('Native preview is unavailable')
                command=path.rsplit('/',1)[-1]
                if command=='start':
                    with LOCK:snap=deepcopy(STATE)
                    if mastering_settings.active(snap):
                        rate=timing.rate(snap['output']['fps'])
                        frame=timing.frame_at(timing.rational(data.get('microseconds',0))/1_000_000,rate)
                        last=timing.sample_at(frame+timing.nearest(8*rate),rate)
                        mastering_dsp.check_admission(snap,last)
                    return self.json_response(NATIVE_PLAYBACK.start(snap,data))
                if command=='clock':return self.json_response(NATIVE_PLAYBACK.clock(data.get('microseconds',0),data.get('playing',False),int(data.get('generation',-1))))
                if command=='seek':return self.json_response(NATIVE_PLAYBACK.seek(data['frame'],data.get('generation')))
                if command=='audio-cancel':return self.json_response({'cancelRequested':NATIVE_PLAYBACK.cancel_audio(data['generation'],data['token'])})
                if command=='bounds':NATIVE_PLAYBACK.bounds(data['rect'],data.get('visible',True));return self.json_response({'updated':True})
                if command=='stop':NATIVE_PLAYBACK.stop();return self.json_response({'stopped':True})
                raise ValueError('Unknown native command')
            if path=='/api/preview/cancel':
                if 'id' in data:
                    PROGRAM_PREVIEW.cancel(data['id'],preview_cache.request_owner(data.get('owner')))
                else:
                    PROGRAM_PREVIEW.cancel()
                return self.json_response({'cancelRequested':True})
            if path=='/api/preview':
                with LOCK:
                    if 'projectId' in data:check_grade_context(data,required=True,check_revision=True)
                    snap=deepcopy(STATE)
                    if data.get('mode')=='statistics':
                        import shot_statistics
                        check_grade_context(data,required=True,check_revision=True)
                        snap=shot_statistics.isolate(snap,data.get('clipId'),data.get('frame'))
                    if 'audition' in data:
                        if data.get('mode')!='picture' or not isinstance(data['audition'],dict):raise ValueError('Invalid draft picture request')
                        check_grade_context(data,required=True,check_revision=True)
                        spec=data['audition']
                        check_grade_targets(snap,{'clipId':spec.get('clipId'),'grade':spec.get('grade'),'frame':data.get('frame')},True)
                        if spec.get('selection') is True:snap['_selectionClip']=spec['clipId']
                proxies={a['id']:proxy_path(a) for a in snap['assets'] if proxy_path(a).is_file()} if data.get('proxies',True) else {}
                return self.json_response(PROGRAM_PREVIEW.prepare(snap,data.get('frame'),data.get('width',1280),proxies,
                                                               foreground=data.get('foreground') is True,
                                                               mode=data.get('mode','range'),
                                                               frames=data.get('frames'),
                                                               owner=preview_cache.request_owner(data.get('owner'))))
            if path=='/api/lut/import':
                with LOCK:check_grade_context(data)
                ident,entry=grading.import_cube(data['text'],str(data.get('name','LUT')))
                if 'interpretation' in data:
                    if data['interpretation'] != managed_grade.RGB_LUT_INTERPRETATION:
                        raise ValueError('Choose the supported linear Rec.2020 / 1000 cd/m² creative LUT interpretation.')
                    managed_grade.validate_lut(ident,{ident:entry})
                with LOCK:
                    check_grade_context(data)
                    new=deepcopy(STATE);new.setdefault('luts',{})[ident]=entry;save_state(new)
                return self.json_response({'id':ident,'name':entry['name'],'size':entry['size']})
            if path=='/api/grade/presets':
                import grade_presets
                folder=EDITOR_PREFERENCES or WORK/'editor-preferences'
                with LOCK:
                    check_grade_context(data,required=True)
                    op=data.get('operation');name=data.get('name')
                    if op=='save':grade_presets.save(folder,name,data.get('grade'),STATE.get('luts',{}))
                    elif op=='remove':grade_presets.remove(folder,name)
                    elif op=='load':
                        entry=grade_presets.read(folder,name)
                        if set(entry['luts'])-STATE.get('luts',{}).keys():
                            new=deepcopy(STATE);new.setdefault('luts',{}).update(entry['luts']);save_state(new)
                        return self.json_response({'grade':entry['grade'],'luts':{k:{'name':v['name'],'size':v['size']} for k,v in entry['luts'].items()}})
                    elif op!='list':raise ValueError('Unknown creative preset operation')
                    return self.json_response({'names':grade_presets.names(folder)})
            if path=='/api/grade/table':
                look=grading.validate(data.get('look',{}));ident=data.get('lutId')
                with LOCK:
                    check_grade_context(data)
                    library=STATE.get('luts',{})
                values=grading.table(look,ident,library,grading.validate_strength(data.get('lutStrength',1)))
                raw=(values*255+.5).astype('uint8').tobytes()
                self.send_response(200);self.send_header('Content-Type','application/octet-stream')
                self.send_header('X-Grid-Size',str(len(values)));self.send_header('Content-Length',str(len(raw)));self.end_headers()
                self.wfile.write(raw);return
            if path.startswith('/api/audio/mastering/'):
                epoch = data.get('epoch', 0)
                if type(epoch) is not int:
                    raise ValueError('Invalid mastering project revision')
                with LOCK:
                    context = mastering_context(epoch)
                    snap = deepcopy(STATE)
                if path.endswith('/start'):
                    return self.json_response(MASTERING_ANALYSIS.start(snap, data, context))
                if path.endswith('/cancel'):
                    job = MASTERING_ANALYSIS.find(data.get('id'), context)
                    job.cancel()
                    return self.json_response(job.snapshot())
                if path.endswith('/validate'):
                    return self.json_response(check_mastering_edit(snap, data, context))
                if path.endswith('/freshness'):
                    scope, target = data.get('scope'), data.get('target')
                    owner, _ = mastering_analysis.find(snap, scope, target, unlocked=False)
                    warnings = {effect: mastering_analysis.freshness(snap, scope, target, effect, recipe)
                                for effect, recipe in owner.get('mastering', {}).items()
                                if effect in ('normalization', 'duck')}
                    return self.json_response({'warnings': warnings})
            if path=='/api/audio/analyze':
                import audio_edit
                with LOCK:snap=deepcopy(STATE)
                return self.json_response(audio_edit.analysis(snap,data))
            if path=='/api/program/frame':
                with LOCK:snap=deepcopy(STATE)
                return self.json_response(reference_frame(snap,data.get('frame')))
            if path in ('/api/grade/frame','/api/grade/check'):
                audition=path.endswith('/frame')
                if audition and not GRADE_FRAME_LOCK.acquire(blocking=False):
                    raise ValueError('A grade frame is already rendering. Retry the preview.')
                try:
                    with LOCK:
                        check_grade_context(data, required=True, check_revision=True)
                        snap=deepcopy(STATE) if audition else STATE
                        check_grade_targets(snap,data,audition)
                    if not audition:return self.json_response({'ok':True})
                    result=reference_frame(snap,data.get('frame'))
                    with LOCK:check_grade_context(data, required=True, check_revision=True)
                    return self.json_response(dict(result,projectId=GRADE_PROJECT_ID,revision=data['revision']))
                finally:
                    if audition:GRADE_FRAME_LOCK.release()
            if path=='/api/transition/check':
                import timeline_transitions
                edits=data.get('edits')
                if not isinstance(edits,list) or not edits:raise ValueError('Choose at least one clip boundary')
                with LOCK:trial=deepcopy(STATE)
                by_id={t['id']:t for t in trial['tracks']}
                accepted,skipped=[],[]
                for edit in edits:
                    if not isinstance(edit,dict):raise ValueError('Invalid transition edit')
                    track=by_id.get(edit.get('track'))
                    clip=next((c for c in track['clips'] if c['id']==edit.get('clip')),None) if track else None
                    if not clip or track.get('locked') or clip.get('locked'):
                        skipped.append('Boundary is locked or missing')
                        continue
                    previous=clip.pop('transitionIn',None)
                    try:
                        if edit.get('transition'):
                            if track['type']=='video' and not trial['output'].get('color'):
                                raise ValueError('Apply managed color before adding video transitions')
                            clip['transitionIn']=timeline_transitions.spec(edit['transition'],track['type'])
                            left=next((c for c in track['clips'] if c['id']==clip['transitionIn']['from']),None)
                            if left and left.get('locked'):raise ValueError('The outgoing clip is locked')
                            timeline_transitions.plan(sequences.playback(trial))
                        accepted.append({'track':track['id'],'clip':clip['id'],'transition':clip.get('transitionIn')})
                    except ValueError as error:
                        clip.pop('transitionIn',None)
                        if previous:clip['transitionIn']=previous
                        skipped.append(str(error))
                return self.json_response({'accepted':accepted,'skipped':skipped})
            if path=='/api/source/cancel':
                FRAME_INDEX.cancel(str(data.get('assetId','')))
                return self.json_response({'cancelled':True})
            if path=='/api/source/frame':
                aid=data.get('assetId')
                with LOCK:asset=next((deepcopy(a) for a in STATE['assets'] if a['id']==aid),None)
                if not asset or asset['kind']!='video':raise ValueError('Choose a video source')
                if not asset.get('timeBase'):asset.update(probe(Path(asset['path'])))
                position=_number(data.get('seconds',0),'Source position',0,1e12)
                step=data.get('step',0)
                if type(step) is not int or step not in (-1,0,1):raise ValueError('Invalid frame step')
                frame=FRAME_INDEX.locate(asset,position,step)
                frame['image']=source_frames.preview(asset,frame)
                return self.json_response(frame)
            if path=='/api/motion':
                import motion
                asset,clip=motion_source(data.get('clipId'))
                with JOB_LOCK:
                    if JOBS['motion']['status']=='rendering':raise ValueError('Another analysis is active')
                    CANCEL['motion'].clear();job_status('motion',status='rendering',percent=0)
                try:
                    analysis=motion.analyze(asset,clip,data,CANCEL['motion'].is_set,
                                            lambda percent:job_status('motion',percent=percent))
                finally:
                    job_status('motion',status='idle')
                return self.json_response(analysis)
            if path=='/api/desktop/recovery/ready':
                if DESKTOP_RECOVERY:DESKTOP_RECOVERY.ready(int(data['epoch']))
                return self.json_response({'ready':True})
            if path=='/api/desktop':
                if DESKTOP_ACTION is None:raise ValueError('Open the desktop application')
                return self.json_response(DESKTOP_ACTION(data))
            if path=='/api/relink':
                aid=data.get('assetId')
                paths=choose_files()
                if not paths:return self.json_response({'cancelled':True})
                if len(paths)!=1:raise ValueError('Select one replacement file')
                task=media_services.start_relink(sys.modules[__name__],aid,paths[0])
                if data.get('async') is True:return self.json_response(task.public())
                task.thread.join()
                if not task.assets:raise ValueError(task.errors[0] if task.errors else 'Relink cancelled')
                return self.json_response({'asset':task.assets[0]})
            if path=='/api/import':
                paths=data.get('paths')
                if paths is None:paths=choose_files()
                if paths in ([], ()):return self.json_response({'assets':[],'errors':[]})
                task=media_services.start_ingest(sys.modules[__name__],{**data,'paths':paths,'mode':'linked'})
                task.thread.join()
                return self.json_response({'assets':task.assets,'errors':task.errors})
            if path.startswith(('/api/camera/','/api/media/')):
                return self.json_response(media_services.respond(sys.modules[__name__],path[5:],data))
            if path=='/api/state':
                with LOCK:
                    if DESKTOP_RECOVERY:DESKTOP_RECOVERY.model.check_epoch(data.get('_desktopEpoch',0))
                    s=validate_state(data)
                    save_state(s)
                    if DESKTOP_RECOVERY:DESKTOP_RECOVERY.model.note_saved(int(data.get('_desktopEpoch',0)),int(data.get('_editRevision',0)))
                    return self.json_response(client_state())
            if path=='/api/captions/check':
                with LOCK:
                    validate_state(data)
                return self.json_response({'ok': True})
            if path in ('/api/captions/import', '/api/captions/export'):
                with LOCK:
                    snap = deepcopy(STATE)
                fps = snap['output']['fps']
                if path.endswith('/import'):
                    choice = choose_subtitle(None)
                    if not choice:
                        return self.json_response({'cancelled': True})
                    source = Path(choice)
                    fmt = source.suffix.lower().lstrip('.')
                    with source.open('rb') as handle:
                        cues = captions.parse(handle.read(captions.MAX_BYTES + 1), fmt, fps)
                    return self.json_response({'cues': cues, 'format': fmt})
                fmt = data.get('format')
                clips = next((t['clips'] for t in snap['tracks'] if t.get('role')=='captions'), [])
                payload = captions.serialize(clips, fps, fmt)
                choice = choose_subtitle(fmt)
                if not choice:
                    return self.json_response({'cancelled': True})
                captions.publish(choice, fmt, payload, [PROJECT, *(asset['path'] for asset in snap['assets'])])
                return self.json_response({'count': len(clips), 'format': fmt})
            if path=='/api/title':return self.json_response({'clip':default_title()})
            if path=='/api/proxy':
                aid=str(data.get('assetId',''))
                with LOCK:a=next((x for x in STATE['assets'] if x['id']==aid),None)
                if not a or a['kind']!='video':raise ValueError('Select a video to create proxy')
                queue_proxy(a)
                return self.json_response({'started':True})
            if path in ('/api/export/browse','/api/export/destination'):
                with LOCK:assets=deepcopy(STATE['assets'])
                choice=data.get('path','')
                if path.endswith('/browse'):
                    choice=choose_save_path(choice)
                    if not choice:return self.json_response({'cancelled':True})
                dest=export_destination(choice,assets)
                return self.json_response({'path':str(dest),'exists':project_store.io_path(dest).exists()})
            if path=='/api/export/open-folder':
                with JOB_LOCK:
                    job=JOBS['export']
                    result=job.get('path') if job['status']=='done' else None
                if not result or os.name!='nt':
                    raise ValueError('No completed Windows export folder to open')
                os.startfile(Path(result).parent)
                return self.json_response({'opened':True})
            if path=='/api/export/comparison-master':
                chosen=CHOOSE_COMPARISON_MASTER() if NATIVE_PROJECT_RUNTIME is not None else None
                return self.json_response({'path':chosen,'cancelled':not chosen})
            if path=='/api/export/resume':
                import checkpoint_export

                record, snapshot = checkpoint_export.open_resume(WORK, data.get('jobId'))
                snapshot = validate_document(snapshot)
                destination = export_destination(record['destination'], snapshot['assets'])
                overwrite = data.get('overwrite') is True
                if destination.exists() and not overwrite:
                    raise ValueError('The destination already exists. Confirm replacement to resume.')
                options = record['options']
                job_id = start_checkpoint_job(snapshot, destination, overwrite, options['frame_range'], options['grid'],
                                              options.get('camera_mode','indexed'), options.get('x265_pool', 2),
                                              options.get('raster_overlap', False))
                return self.json_response({'started':True,'jobId':job_id})
            if path=='/api/export' or path=='/api/review/video':
                global EXPORT_THREAD
                with JOB_LOCK:
                    require_export_slot()
                with LOCK:snap=deepcopy(STATE)
                if engine.sequence_duration(snap)<=0:raise ValueError('Timeline empty')
                review=path=='/api/review/video'
                delivery=data.get('delivery','render')
                if (not isinstance(delivery,str) or
                    delivery not in {'render','hdr10plus-copy',*AUTHORED_DELIVERIES,*HDR_DELIVERY_PROFILES} or
                    (review and delivery!='render')):
                    raise ValueError('Unknown export delivery mode')
                restricted=any(key in data for key in ('checkpointExport','experimentalFirstExport',
                               'comparisonMaster','experimentalMixedExport','experimentalMixedFirstExport'))
                capture_tags=media_privacy.freeze(snap,review=review,restricted=restricted)
                if capture_tags:snap['_captureTags']=capture_tags
                from mastering_settings import active
                managed_grade_routes.check_delivery(snap, data, review)
                creative_transform = managed_grade_routes.implementation(snap['tracks'])
                mastered=active(snap)
                checkpoint_range=(data.get('frameRange') if delivery=='hdr10plus-master' and
                                  data.get('checkpointExport') is True else None)
                if mastered:
                    if delivery=='hdr10plus-copy' or any(key in data for key in ('experimentalFirstExport','comparisonMaster',
                                             'experimentalMixedExport','experimentalMixedFirstExport')):
                        raise mastering_dsp.AdmissionError('Choose managed or checkpoint delivery for mastered audio, '
                                                           'or bypass all active mastering effects in the Inspector.')
                    if checkpoint_range is None:
                        mastering_dsp.check_admission(snap)
                authored_frames=0
                if delivery in AUTHORED_DELIVERIES or delivery in HDR_DELIVERY_PROFILES:
                    import hdr10plus_master
                    settings=data.get('settings',{})
                    allowed={'width','height','fps','crf','preset','encoder','bitrate','color'}
                    if not isinstance(settings,dict) or set(settings)-allowed:
                        raise ValueError('Invalid HDR10+ export settings')
                    profile=HDR_DELIVERY_PROFILES.get(delivery,{})
                    export_rate=profile.get('fps',settings.get('fps',snap['output']['fps']))
                    if active(snap) and timing.rate(export_rate)!=timing.rate(snap['output']['fps']):
                        raise ValueError('Choose an export at the mastered sequence frame rate')
                    snap['output']=validate_state({'tracks':snap['tracks'],
                                                   'output':{**snap['output'],**settings,**profile}},snap)['output']
                    authored=delivery in AUTHORED_DELIVERIES
                    frame_count=hdr10plus_master.preflight(snap,require_mastering=authored)
                    if mastered and checkpoint_range is not None:
                        from checkpoint_export import output_range
                        _, last=output_range(frame_count,checkpoint_range)
                        mastering_dsp.check_admission(snap,timing.sample_at(last,timing.rate(export_rate)))
                    if 'libx265' not in encoders.available():
                        raise ValueError('The required HEVC CPU encoder is unavailable')
                    if authored:authored_frames=frame_count
                if review:
                    review_rate=snap['output']['fps'] if active(snap) else 24
                    snap['output'].update(width=1280,height=720,fps=review_rate,crf=27,preset='veryfast')
                    dest=REVIEWS/f'Kenya_Review_{uuid.uuid4().hex[:10]}.mp4'
                else:
                    save_to=data.get('path') or choose_save_path()
                    if not save_to:return self.json_response({'cancelled':True})
                    dest=export_destination(save_to,snap['assets'])
                overwrite=not review and (data.get('overwrite') is True or not data.get('path'))
                if project_store.io_path(dest).exists() and not overwrite:
                    raise ValueError('Output already exists. Confirm replacement to export.')
                if {'checkpointExport','frameRange','checkpointGrid','checkpointCamera','checkpointX265Pool',
                    'checkpointRasterOverlap'} & data.keys():
                    if (review or delivery != 'hdr10plus-master' or data.get('checkpointExport') is not True or
                            {'comparisonMaster','experimentalFirstExport','experimentalMixedExport',
                             'experimentalMixedFirstExport'} & data.keys()):
                        raise ValueError('Select checkpoint verification for an edited HDR10+ master')
                    raster_overlap = data.get('checkpointRasterOverlap',
                                              os.environ.get('VLOGCRAFT_CHECKPOINT_RASTER_OVERLAP') == '1')
                    job_id = start_checkpoint_job(snap, dest, overwrite, data.get('frameRange'),
                                                  data.get('checkpointGrid', 120), data.get('checkpointCamera','indexed'),
                                                  data.get('checkpointX265Pool', 2), raster_overlap)
                    remember_export_folder(dest)
                    return self.json_response({'started':True,'jobId':job_id})
                comparison=None
                first_time=data.get('experimentalFirstExport') is True
                mixed=data.get('experimentalMixedExport') is True
                mixed_first=data.get('experimentalMixedFirstExport') is True
                if 'experimentalFirstExport' in data and (
                    not first_time or delivery!='hdr10plus-master' or NATIVE_PROJECT_RUNTIME is None or
                    'comparisonMaster' in data or 'experimentalMixedFirstExport' in data
                ):
                    raise ValueError('Experimental first export requires an edited HDR10+ master and its own verification mode')
                if 'experimentalMixedExport' in data and (
                    not mixed or delivery!='hdr10plus-master' or NATIVE_PROJECT_RUNTIME is None or
                    'comparisonMaster' not in data or 'experimentalFirstExport' in data or
                    'experimentalMixedFirstExport' in data
                ):
                    raise ValueError('Mixed GPU export requires an edited HDR10+ delivery and its matching comparison master')
                if 'experimentalMixedFirstExport' in data and (
                    not mixed_first or delivery!='hdr10plus-master' or NATIVE_PROJECT_RUNTIME is None or
                    'comparisonMaster' in data or 'experimentalMixedExport' in data or 'experimentalFirstExport' in data
                ):
                    raise ValueError('Mixed first export requires an edited HDR10+ master and the optional GPU runtime')
                if 'comparisonMaster' in data:
                    if delivery!='hdr10plus-master' or NATIVE_PROJECT_RUNTIME is None:
                        raise ValueError('Experimental GPU project export is unavailable for this delivery')
                    location=data['comparisonMaster']
                    if not isinstance(location,str) or len(location)>32768:
                        raise ValueError('Choose a verified local comparison master')
                    comparison=Path(location)
                    if not comparison.is_absolute() or comparison.suffix.lower()!='.mp4' or not comparison.is_file():
                        raise ValueError('Choose a verified local MP4 comparison master')
                    comparison=comparison.resolve()
                    if comparison==dest.resolve() or (project_store.io_path(dest).exists() and project_store.io_path(comparison).samefile(project_store.io_path(dest))):
                        raise ValueError('Choose a destination different from the comparison master')
                project_store.io_path(dest).parent.mkdir(parents=True,exist_ok=True)
                with JOB_LOCK:
                    require_export_slot()
                    CANCEL['export'].clear()
                    status = dict(status='rendering',percent=0,path=None,error=None,message='Preparing export',
                                  stage='preparing',frames=0,encodedSeconds=0,delivery=delivery,
                                  capturePrivacy=('strip' if review else snap['output'].get('capturePrivacy',{}).get('policy','strip')),
                                  captureTagsWritten=len(capture_tags))
                    receipt = export_jobs.start(WORK,snap,dest,{
                        'review':review, 'overwrite':overwrite, 'experimental_first_export':first_time,
                        'comparison_master':str(comparison) if comparison is not None else None,
                        **({'managedCreativeTransform':creative_transform} if creative_transform else {}),
                        **({'experimental_mixed_export':True} if mixed else {}),
                        **({'experimental_mixed_first_export':True} if mixed_first else {}),
                    },status)
                    started = time.monotonic()
                    JOBS['export'] = dict(status,_started=started,_last_receipt=started,_receipt=receipt)
                    if delivery=='hdr10plus-copy':
                        target,args=run_hdr10plus_copy,(snap,str(dest),overwrite)
                    else:
                        target,args=run_export,(snap,str(dest),review,overwrite,delivery,authored_frames)
                    native=first_time or mixed_first or comparison is not None
                    if native:
                        args=(*args,comparison,first_time)
                    thread=threading.Thread(target=target,args=args,kwargs={'mixed':True} if mixed or mixed_first else {},daemon=True)
                    EXPORT_THREAD=thread
                    try:
                        thread.start()
                    except RuntimeError:
                        EXPORT_THREAD=None
                        job_status('export',status='error',message='Could not start the export worker',_finished=time.monotonic())
                        raise
                if not review:remember_export_folder(dest)
                return self.json_response({'started':True,'url':'/download/'+dest.name if review else None})
            if path=='/api/job/cancel':
                kind=data.get('job','export')
                if kind=='media':
                    MEDIA_JOBS.cancel_current()
                    return self.json_response({'cancelled':True})
                if kind not in ('export','proxy','motion'):raise ValueError('Invalid job')
                with JOB_LOCK:
                    if kind=='export' and JOBS[kind].get('_published'):
                        return self.json_response({'cancelRequested':False,'published':True})
                    CANCEL[kind].set()
                    if kind=='proxy':PROXY_QUEUE.clear()
                    p=CURRENT_PROCESS[kind]
                    if p and p.poll() is None:p.terminate()
                return self.json_response({'cancelRequested':True})
            if path=='/api/review':
                with LOCK:snap=deepcopy(STATE)
                name=f'Kenya_Review_{uuid.uuid4().hex[:12]}.zip';dest=REVIEWS/name
                import review_packet
                r=review_packet.create(snap,dest,ai_bridge.manifest(_legacy(snap)),data.get('frames'))
                return self.json_response({'url':'/download/'+name,**r})
            if path=='/api/ai/analyze':
                with LOCK:snap=deepcopy(STATE)
                return self.json_response(ai_bridge.analyze_with_openai(_legacy(snap),str(data.get('apiKey','')),str(data.get('goal',''))))
            if path=='/api/ai/preview':
                proposal=data.get('proposal')
                with LOCK:base=deepcopy(STATE)
                checked,audit=prepare_proposal(proposal,base)
                with LOCK:
                    AI_PREVIEW.update(token=uuid.uuid4().hex,digest=edit_digest(base,proposal),created=time.time(),checked=checked,changes=audit)
                return self.json_response({'changes':audit,'approvalToken':AI_PREVIEW['token'],
                                           'count':len(audit),'summary':str(proposal.get('summary',''))[:1000]})
            if path=='/api/ai/apply':
                proposal=data.get('proposal')
                with LOCK:
                    base=deepcopy(STATE)
                    if data.get('approvalToken')!=AI_PREVIEW['token'] or not AI_PREVIEW['token']:
                        raise ValueError('Preview exact edits before applying')
                    if time.time()-AI_PREVIEW['created']>900 or edit_digest(base,proposal)!=AI_PREVIEW['digest']:
                        raise ValueError('Project changed since AI preview')
                    checked,audit=AI_PREVIEW['checked'],AI_PREVIEW['changes']
                    undo_data=json.dumps({'before':base,'afterDigest':state_digest(checked)},ensure_ascii=False)
                    project_store.atomic_write(AI_UNDO,undo_data.encode('utf8'))
                    save_state(checked)
                    AI_PREVIEW.update(token=None,digest=None,created=0)
                    return self.json_response({'state':client_state(),'changes':audit})
            if path=='/api/ai/undo':
                with LOCK:
                    if not AI_UNDO.is_file():raise ValueError('No AI edit to undo')
                    undo=json.loads(AI_UNDO.read_text(encoding='utf8'))
                    if state_digest(STATE)!=undo.get('afterDigest'):
                        raise ValueError('Newer changes were made after the AI edit; undo blocked')
                    checked=validate_state(undo['before'])
                    save_state(checked);AI_UNDO.unlink()
                    return self.json_response({'state':client_state()})
            if path=='/api/migrate/v2':
                legacy=WORK/'previous_v2_project.json'
                if not legacy.exists():raise ValueError('No prior project imported')
                migrated=migrate_v2(json.loads(legacy.read_text('utf8')))
                with LOCK:
                    save_state(validate_document(migrated))
                    return self.json_response(client_state())
            return self.json_response({'error':'Unknown action'},404)
        except (BrokenPipeError,ConnectionAbortedError,ConnectionResetError):return
        except Exception as ex:return self.reject(ex)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=0)
    parser.add_argument('--no-browser',action='store_true');args=parser.parse_args()
    for app in ('ffmpeg','ffprobe'):
        if not shutil.which(app):raise SystemExit(f'{app} not in PATH. Windows: winget install Gyan.FFmpeg')
    for p in (MEDIA,THUMBS,PROXIES,REVIEWS,EXPORTS):p.mkdir(parents=True,exist_ok=True)
    media_ingest.recover(MEDIA_JOURNAL)
    reconcile_export_jobs()
    with ThreadingHTTPServer(('127.0.0.1',args.port),Handler) as http, ExitStack() as cleanup:
        http.daemon_threads=True
        cleanup.callback(HDR10PLUS_INDEX.close)
        cleanup.callback(PROGRAM_PREVIEW.close)
        cleanup.callback(stop_background_jobs)
        url='http://127.0.0.1:'+str(http.server_address[1])+'/'
        print('VLOGCRAFT STUDIO 3 • '+url,flush=True)
        print('All projects, sources and renders stay local. Close this terminal to stop.',flush=True)
        if not args.no_browser:
            browser=threading.Timer(.6,webbrowser.open,args=(url,))
            cleanup.callback(browser.cancel)
            browser.start()
        try:
            http.serve_forever(.25)
        except KeyboardInterrupt:
            pass
if __name__=='__main__':main()
