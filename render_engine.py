"""Local FFmpeg multitrack rendering engine for VlogCraft Studio.

Segments are composed independently so long projects do not require a single
FFmpeg graph to hold hundreds of simultaneous decoders. No media is uploaded.
Source files are always read-only. Heavy operations run in a worker thread.
"""
from __future__ import annotations
import math
import animation
import audio_edit
import video_effects
import grading
import sequences
import timing
import timeline_transitions
import encoders
import managed_grade_routes
import os
import psutil
import shutil
import subprocess
import tempfile
import worker_process
from pathlib import Path

def encode_workers(encoder, width, height, fps):
    # Qualified UHD H.264 CPU case; keep other codecs/rates and constrained PCs unchanged.
    if encoder == 'libx264' and (width, height) == (3840, 2160) and timing.rate(fps) <= 60 and (os.cpu_count() or 1) >= 16:
        try:
            if psutil.virtual_memory().available >= 4 * 1024**3:
                return 8
        except OSError:
            pass
    return 4


GRADES = {
    'neutral': '',
    'warm': ',colorbalance=rs=.065:bs=-.06,eq=saturation=1.07',
    'cool': ',colorbalance=bs=.07:rs=-.045',
    'vivid': ',eq=contrast=1.09:saturation=1.18',
    'cinematic': ',eq=contrast=1.08:saturation=.86:brightness=-.012',
    'mono': ',hue=s=0',
}

LEGACY_HELD_PICTURE_RECIPE='legacy-sdr-opaque-held-picture-v1'

def clip_length(clip):
    return max(0.0, (float(clip['end'])-float(clip['start']))/float(clip.get('speed', 1)))

def clip_finish(clip):
    return float(clip['position'])+clip_length(clip)

def mastered_clock(state):
    from mastering_settings import active
    return state.get('_masteredClock', False) or active(state)

def clip_end_frame(clip, fps, exact):
    if exact or clip.get('textLayout') in ('title','caption'):
        return timeline_transitions.clip_frames(clip,fps)[1]
    return timing.frame_at(clip_finish(clip),fps)

def sequence_duration(state):
    if mastered_clock(state):
        fps=timing.rate(state['output']['fps'])
        end=max((clip_end_frame(c,fps,True) for track in state['tracks'] if not track.get('hidden')
                 for c in track['clips'] if c.get('assetId') or c.get('kind') in ('title','sequence')),default=0)
        return float(end/fps)
    return max((clip_finish(c) for t in state['tracks'] for c in t['clips']
                if not t.get('hidden') and (c.get('assetId') or c.get('kind') in ('title','sequence'))), default=0.0)

def active_clips(state, start, finish, *, include_unburned=False):
    """Bottom to top for image compositing. Muted tracks remain visible."""
    fps=timing.rate(state['output']['fps'])
    first,last=timing.frame_at(start,fps),timing.frame_at(finish,fps)
    exact=mastered_clock(state)
    burnin=include_unburned or state['output'].get('captionBurnIn',True)
    solo=any(t.get('solo') for t in state['tracks'])
    video, audio = [], []
    for t in reversed(state['tracks']):
        if t['type'] != 'video' or t.get('hidden'): continue
        for c in sorted(t['clips'], key=lambda z: z['position']):
            if clip_end_frame(c,fps,exact)>first and timing.frame_at(c['position'],fps)<last:
                if burnin or c.get('textLayout')!='caption':
                    video.append((t,c))
                if c.get('assetId') and not c.get('audioDetached') and not t.get('muted') and (not solo or t.get('solo')) and (c.get('volume',1)>0 or c.get('keys',{}).get('volume')):
                    audio.append((t,c))
    for t in state['tracks']:
        if t['type'] != 'audio' or t.get('muted') or (solo and not t.get('solo')): continue
        for c in t['clips']:
            if clip_end_frame(c,fps,exact)>first and timing.frame_at(c['position'],fps)<last:
                audio.append((t,c))
    return video, audio

def frame_spans(state, fps, *, authored_text_cuts=True):
    # Partition on integer frame boundaries, including fractional-second edits.
    exact=mastered_clock(state)
    marks={0}
    text_end=0
    for track in state['tracks']:
        if track.get('hidden'):continue
        for clip in track['clips']:
            if not authored_text_cuts and clip.get('textLayout') in ('title','caption'):
                text_end=max(text_end,clip_end_frame(clip,fps,exact))
                continue
            marks.add(timing.frame_at(clip['position'],fps))
            marks.add(clip_end_frame(clip,fps,exact))
    if timeline_transitions.present(state):
        pictures,sounds=timeline_transitions.plan(state)
        for pair in pictures+sounds:
            marks.update((pair.start,pair.end))
    if text_end>max(marks):
        marks.add(text_end)
    points=sorted(marks)
    return list(zip(points,points[1:]))


def boundaries(state,fps):
    rate=timing.rate(fps)
    return [(float(a/rate),float(b/rate)) for a,b in frame_spans(state,rate)]


def _num(v): return f'{float(v):.9f}'

def _atempo(speed):
    if speed==1:return 'anull'
    effects=[]
    while speed<.5:
        effects.append('atempo=.5'); speed*=2
    while speed>2:
        effects.append('atempo=2'); speed/=2
    effects.append('atempo='+_num(speed))
    return ','.join(effects)

def _gain(track,clip):
    return max(0,min(3,float(track.get('volume',1))*float(clip.get('volume',1))))

def _add_audio(filters, input_idx, track, clip, start, end, dur, label, fps):
    offset=max(0,start-float(clip['position']))
    fi,fo=clip.get('fadeIn',0),clip.get('fadeOut',0)
    afades=f',asetpts=PTS+{_num(offset)}/TB'
    if fi:afades+=f',afade=t=in:d={_num(fi)}'
    if fo:afades+=f',afade=t=out:st={_num(max(0,clip_length(clip)-fo))}:d={_num(fo)}'
    afades+=',asetpts=PTS-STARTPTS'
    if clip.get('_crossfades'):
        origin=timing.sample_at(timing.frame_at(start,fps),fps)
        afades+=f',asettb=1/48000,asetpts=PTS+{origin}'
        for direction,first,count,curve in clip['_crossfades']:
            afades+=f',afade=t={direction}:ss={first}:ns={count}:curve={curve}'
        afades+=',asetpts=PTS-STARTPTS'
    gain=animation.expression(clip,'volume',start)
    filters.append(f'[{input_idx}:a]atrim=start=0,aresample=48000:first_pts=0,aformat=channel_layouts=stereo,'
                   f'asetpts=PTS-STARTPTS,{_atempo(float(clip.get("speed",1)) )}{audio_edit.filters(clip)},'
                   f"volume='{_num(track.get('volume',1))}*{gain}':eval=frame{afades},apad,"
                   f'atrim=duration={_num(dur)},asetpts=PTS-STARTPTS[{label}]')

def _single_still(asset):
    return asset['kind'] == 'image' and Path(asset['path']).suffix.lower() in ('.png', '.jpg', '.jpeg')


def media_seek_microseconds(at):
    return math.ceil(at*1_000_000-1e-8)


def _media_input(cmd, path, kind, at, speed, dur, fps, media_type):
    if _single_still({'kind': kind, 'path': path}):
        cmd.extend(['-f', 'image2', '-pattern_type', 'none', '-framerate', str(fps), '-i', str(path)])
    elif kind=='image':
        cmd.extend(['-loop','1','-framerate',str(fps),'-i',str(path)])
    else:
        # Serial decoding avoids a reproduced multi-input FFmpeg drain stall.
        # Keep preroll intact so held VFR and fractional-frame cuts remain correct.
        cmd.extend(['-ss',_num(media_seek_microseconds(at)/1_000_000),'-noaccurate_seek',
                    '-threads','1','-an' if media_type=='video' else '-vn',*audio_edit.wave_format(path),'-i',str(path)])

def _fade_video(clip, start, dur):
    fi=float(clip.get('fadeIn',0)); fo=float(clip.get('fadeOut',0))
    off=max(0,start-float(clip['position']))
    fade=f',setpts=PTS+{_num(off)}/TB'
    if fi:fade+=f',fade=t=in:d={_num(fi)}:alpha=1'
    if fo:fade+=f',fade=t=out:st={_num(max(0,clip_length(clip)-fo))}:d={_num(fo)}:alpha=1'
    fade+=',setpts=PTS-STARTPTS'
    return fade

def _opaque_base(video,assets,start,end,fps,width,height):
    """Only bypass an alpha/background round trip when coverage is proven."""
    if len(video)!=1:return False
    _,clip=video[0]
    if clip.get('kind')!='video':return False
    asset=assets[clip['assetId']]
    if float(asset.get('rotation',0))%360:return False
    fmt=asset.get('pixelFormat','')
    if not (fmt.startswith(('yuv','gray')) and not fmt.startswith('yuva') or fmt in ('nv12','p010le','uyvy422','yuyv422','rgb24','bgr24')):return False
    if asset.get('sampleAspectRatio') not in ('1:1','1/1'):return False
    if clip.get('fit','contain')!='cover':
        if asset.get('width',0)*height!=asset.get('height',0)*width:return False
    if any(clip.get(k,d)!=d or clip.get('keys',{}).get(k) for k,d in [('opacity',1),('scale',1),('x',0),('y',0),('rotation',0)]):return False
    if clip.get('chroma') or clip.get('mask','none')!='none' or clip.get('wipe','none')!='none':return False
    if clip.get('fadeIn',0) or clip.get('fadeOut',0):return False
    return timing.frame_at(clip['position'],fps)<=timing.frame_at(start,fps) and timing.frame_at(clip_finish(clip),fps)>=timing.frame_at(end,fps)


def _opaque_video(video,assets,start,end,fps,width,height):
    return (all(c.get('textLayout') in ('title','caption') for _,c in video[1:]) and
            _opaque_base(video[:1],assets,start,end,fps,width,height))


def _source_at(clip,when):
    return float(clip['start'])+max(0,when-float(clip['position']))*float(clip.get('speed',1))


def _opaque_hold(clip,asset,start,end,fps):
    video_end=asset.get('videoEnd')
    first=_source_at(clip,start)
    last=_source_at(clip,float((timing.frame_at(end,fps)-1)/fps))
    if not isinstance(video_end,(int,float)) or not 0<video_end<=last+1e-9:
        return False,None
    if first<video_end-1e-9:
        return True,None
    if asset.get('timeBase'):
        try:
            tick=float(timing.base_for(asset))
        except (ArithmeticError,TypeError,ValueError):
            tick=0
        if 0<tick<=video_end:
            # Preserve the last decodable picture on a tail-only pull.
            inside=video_end-tick
            if media_seek_microseconds(inside)/1_000_000<video_end:
                return True,inside
    return False,None


def legacy_preview_recipe(state,first,last):
    if state['output'].get('color'):
        return None
    output=state['output']
    fps=timing.rate(output['fps'])
    start,end=float(first/fps),float(last/fps)
    video,_=active_clips(state,start,end)
    assets={asset['id']:asset for asset in state['assets']}
    if _opaque_video(video,assets,start,end,fps,output['width'],output['height']):
        clip=video[0][1]
        if _opaque_hold(clip,assets[clip['assetId']],start,end,fps)[0]:
            return LEGACY_HELD_PICTURE_RECIPE
    return None


def segment_command(state, start, end, target, jobdir, quality='final', stream=None):
    if quality=='review' and stream!='audio':
        managed_grade_routes.refuse(state, 'Review Video')
    if not state['output'].get('color') and stream!='audio':
        managed_grade_routes.refuse(state, 'Legacy SDR rendering')
    if not state['output'].get('color') and stream!='audio' and any(c.get('inputColor') or c.get('hdrExposure',0) for c in sequences.clips(state['tracks'])):
        raise ValueError('Technical input overrides/linear exposure require an explicit managed color setup')
    if state['output'].get('color') and stream!='audio':
        if stream is None and quality!='frame':raise ValueError('Managed color requires independently drained video/audio rendering')
        import hdr_render
        return hdr_render.command(state,start,end,target,jobdir,quality)
    state=sequences.playback(state)
    fps=timing.rate(state['output']['fps'])
    if timeline_transitions.present(state):
        if stream!='audio' and timeline_transitions.plan(state)[0]:
            raise ValueError('Clip-boundary video transitions require managed color')
        if stream!='video' and quality!='frame':
            state=timeline_transitions.audio_state(state,fps)
    assets={a['id']:a for a in state['assets']}
    w=int(state['output']['width']); h=int(state['output']['height'])
    duration=end-start
    nframes=timing.frame_at(end,fps)-timing.frame_at(start,fps)
    samples=timing.sample_at(timing.frame_at(end,fps),fps)-timing.sample_at(timing.frame_at(start,fps),fps)
    video,audio=active_clips(state,start,end)
    if stream=='video':audio=[]
    if stream=='audio':video=[]
    opaque=_opaque_video(video,assets,start,end,fps,w,h)
    background_size='16x16' if stream=='audio' or opaque else f'{w}x{h}'
    cmd=['ffmpeg','-hide_banner','-nostdin','-loglevel','error','-filter_complex_threads','1','-y',
         '-f','lavfi','-i',f'color=c=0x10131a:s={background_size}:r={fps}:d={_num(duration)}',
         '-f','lavfi','-i',f'anullsrc=channel_layout=stereo:sample_rate=48000:d={_num((samples+2)/48000)}']
    filters=['[0:v]format=yuv420p[back0]']; last='back0'; audio_labels=['1:a']; count=0
    # Demux audio and video separately to avoid cross-stream drain deadlocks.
    # Reuse each stream's source/seek/speed across matching clips.
    inputs={}; source_index=2
    continuous=quality=='preview'
    exact=mastered_clock(state)
    def first_time(c):
        return max(start,float(timing.frame_at(c['position'],fps)/fps)) if continuous else start
    def last_time(c):
        return min(end,float(clip_end_frame(c,fps,exact)/fps)) if continuous else end
    hold_opaque=False
    held_seek=None
    if opaque and (quality=='frame' or stream=='video' and quality in ('preview','final')):
        base_clip=video[0][1]
        hold_opaque,held_seek=_opaque_hold(base_clip,assets[base_clip['assetId']],first_time(base_clip),end,fps)

    def get_input(c,media_type):
        nonlocal source_index
        a=assets[c['assetId']]
        seek=_source_at(c,first_time(c))
        if held_seek is not None and media_type=='video' and c is video[0][1]:
            seek=held_seek
        key=(c['assetId'],0,1,media_type) if _single_still(a) else (c['assetId'],seek,c.get('speed',1),media_type)
        if key not in inputs:
            _media_input(cmd,a['path'],a['kind'],seek,float(c.get('speed',1)),duration,fps,media_type)
            inputs[key]=source_index;source_index+=1
        return inputs[key]

    for t,c in video:
        opaque_layer=opaque and c is video[0][1]
        clip_start=first_time(c);clip_end=last_time(c)
        delay=max(0,clip_start-start)
        enabled=f"gte(t,{_num(delay)})*lt(t,{_num(clip_end-start)})"
        modern_text=c.get('textLayout') in ('title','caption')
        if c.get('kind')=='title' and not modern_text:
            if not c.get('text'):continue
            count+=1
            f=jobdir/f'title_{count}.txt';f.write_text(c['text'],encoding='utf-8')
            text_y='(h-text_h)/2' if c.get('titleAlign','center')=='center' else 'h*0.78'
            tx=animation.expression(c,'x',start)
            ty=animation.expression(c,'y',start)
            fontsize=max(15,int(w*float(c.get('fontScale',0.048))))
            color=c.get('color','white')
            alpha=animation.expression(c,'opacity',start)
            # drawtext evaluates alpha each frame; fade timing remains correct
            # across split render segments, unlike a fade applied to the whole canvas.
            local_offset=start-float(c['position']) if continuous else max(0,start-float(c['position']))
            left=clip_length(c)-local_offset
            alpha_terms=[]
            if c.get('fadeIn',0)>0:
                alpha_terms.append(f'min(1\\,max(0\\,(t+{_num(local_offset)})/{_num(c["fadeIn"])}))')
            if c.get('fadeOut',0)>0:
                alpha_terms.append(f'min(1\\,max(0\\,({_num(left)}-t)/{_num(c["fadeOut"])}))')
            alpha_expr='*'.join([alpha,*alpha_terms])
            font_option=''
            if os.name=='nt':
                from hdr_layers import TITLE_FONTS
                font_name=TITLE_FONTS[c.get('titleFont','segoe')]
                font=jobdir/font_name
                if not font.exists():shutil.copyfile(Path(os.environ['WINDIR'])/'Fonts'/font_name,font)
                font_option=f'fontfile={font_name}:'
            first=timing.frame_at(start,fps)
            title_enabled=f'gte(n,{timing.frame_at(clip_start,fps)-first})*lt(n,{timing.frame_at(clip_end,fps)-first})'
            filters.append(f'[{last}]drawtext={font_option}textfile={f.name}:fontcolor={color}:'
                           f"expansion=none:fontsize={fontsize}:x='(w-text_w)/2+w*({tx})':y='{text_y}+h*({ty})':" 
                           f"alpha='{alpha_expr}':box=1:boxcolor=black@0.35:boxborderw=14"+(f":enable='{title_enabled}'" if continuous else '')+
                           f'[back{count}]')
            last=f'back{count}'
            continue
        if modern_text:
            if not c.get('text'):continue
            from hdr_layers import title_image
            path=title_image(c,w,h,jobdir,canvas_size=state.get('_textCanvas'),font_pins=state.get('_textFonts'))
            a={'kind':'image','path':path}
            inp=source_index;source_index+=1
            _media_input(cmd,path,'image',0,1,duration,fps,'video')
        else:
            a=assets[c['assetId']]
            inp=get_input(c,'video')
        count+=1
        zoom=1 if c.get('keys',{}).get('scale') else float(c.get('scale',1)); targetw=max(2,round(w*zoom)//2*2);targeth=max(2,round(h*zoom)//2*2)
        scalemode='increase' if c.get('fit')=='cover' else 'decrease'
        # HDR10/HDR10+ / HLG -> SDR BT.709 tone mapping for normal TVs and web.
        # Export is SDR H.264; original 10-bit/HDR source is not modified.
        hdr=(a.get('hdr') is True or a.get('colorTransfer') in ('smpte2084','arib-std-b67'))
        hdr_filters=('zscale=t=linear:npl=100,format=gbrpf32le,'
                     'tonemap=hable:desat=0,zscale=t=bt709:m=bt709:p=bt709:r=tv,format=yuv420p,') if hdr else ''
        still = _single_still(a)
        timing_filters = '' if still else f'setpts=PTS/{_num(c.get("speed",1))},fps={fps}:start_time=0:round=up,'
        if opaque_layer and hold_opaque:
            # Feed the actual last source picture through the cadence filter
            # even if a faster clip skipped it on the preceding sequence tick.
            timing_filters='tpad=stop=2:stop_mode=clone,'+timing_filters+f'tpad=stop={nframes}:stop_mode=clone,'
        expr=(f'[{inp}:v]'+timing_filters+hdr_filters+
              f'scale={targetw}:{targeth}:force_original_aspect_ratio={scalemode}')
        if c.get('fit')=='cover':
            expr+=f',crop={targetw}:{targeth}'
        if still:
            # Decode and resize once. Animate the held frame at sequence rate downstream.
            expr+=f',loop=loop={max(0,nframes-1)}:size=1:start=0,setpts=N/({fps}*TB)'
        expr+=(GRADES.get(c.get('grade','neutral'), '')+
               grading.filter_for(c,state,jobdir)+video_effects.filters(c,clip_start,count,jobdir,alpha=not opaque_layer)
               +_fade_video(c,clip_start,clip_end-clip_start))
        if modern_text:
            first=timing.frame_at(start,fps)
            clip_first=max(first,timing.frame_at(c['position'],fps))
            clip_last=min(first+nframes,clip_end_frame(c,fps,exact))
            expr+=f',trim=end_frame={clip_last-clip_first},setpts=PTS+{clip_first-first}/({fps}*TB)'
            enabled=f'gte(n,{clip_first-first})*lt(n,{clip_last-first})'
        elif continuous:
            local_frames=timing.frame_at(clip_end,fps)-timing.frame_at(clip_start,fps)
            expr+=f',trim=end_frame={local_frames},setpts=PTS+{_num(delay)}/TB'
        expr+=f'[lay{count}]'
        filters.append(expr)
        # Expressions are evaluated per frame; positions are in relative canvas units.
        if opaque_layer:
            filters.append('[back0]nullsink')
            filters.append(f'[lay{count}]setsar=1[base{count}]');last=f'base{count}'
            continue
        x=animation.expression(c,'x',start);y=animation.expression(c,'y',start)
        overlay_format='yuv420' if modern_text else 'auto'
        filters.append(f'[{last}][lay{count}]overlay='
                       f"x='(W-w)/2+({x})*W':y='(H-h)/2+({y})*H':"
                       f'eof_action=pass:shortest=0:format={overlay_format}'+(f":enable='{enabled}'" if continuous or modern_text else '')+f'[back{count}]')
        last=f'back{count}'

    audio_seen=set()
    for t,c in audio:
        if c.get('kind')=='title' or not c.get('assetId') or (_gain(t,c)<=0 and not c.get('keys',{}).get('volume')):continue
        if c['id'] in audio_seen:continue
        a=assets[c['assetId']]
        if a['kind']=='image' or not a.get('hasAudio'):continue
        inp=get_input(c,'audio')
        label=f'a{len(audio_labels)}'
        if continuous:
            clip_start=first_time(c);clip_end=last_time(c)
            raw=label+'_source'
            _add_audio(filters,inp,t,c,clip_start,clip_end,clip_end-clip_start,raw,fps)
            delay_samples=timing.sample_at(timing.frame_at(clip_start,fps),fps)-timing.sample_at(timing.frame_at(start,fps),fps)
            filters.append(f'[{raw}]adelay={delay_samples}S:all=1,apad,atrim=end_sample={samples}[{label}]')
        else:_add_audio(filters,inp,t,c,start,end,duration,label,fps)
        audio_labels.append(label);audio_seen.add(c['id'])

    if len(audio_labels)>1:
        flabels=''.join('['+x+']' for x in audio_labels)
        filters.append(f'{flabels}amix=inputs={len(audio_labels)}:duration=first:normalize=0,'
                       f'atrim=end_sample={samples}[mixed]')
    else:
        filters.append(f'[1:a]atrim=end_sample={samples}[mixed]')

    filters.append(f'[{last}]trim=end_frame={nframes},format=yuv420p[finished]')
    if quality=='frame' or stream=='video':filters.append('[mixed]anullsink')
    if stream=='audio':filters.append('[finished]nullsink')
    script=jobdir/f'graph_{target.stem}.txt'
    script.write_text(';\n'.join(filters)+'\n',encoding='utf-8')
    if stream=='audio':
        return cmd+['-/filter_complex',str(script),'-map','[mixed]','-vn','-t',_num(duration),
                    '-c:a','pcm_s16le','-ac','2','-ar','48000',str(target)]
    if quality=='frame':
        return cmd+['-/filter_complex',str(script),'-map','[finished]','-frames:v','1','-threads','1','-c:v','png',str(target)]
    crf='26' if quality in ('review','preview') else str(state['output'].get('crf',20))
    preset='ultrafast' if continuous else 'veryfast' if quality=='review' else str(state['output'].get('preset','medium'))
    encoder='libx264' if quality in ('review','preview') else state['output'].get('encoder','libx264')
    bitrate=0 if quality in ('review','preview') else state['output'].get('bitrate',0)
    video_options=encoders.options(encoder,preset,crf,bitrate)
    workers=encode_workers(encoder,w,h,fps)
    if stream=='video':
        return cmd+['-/filter_complex',str(script),'-map','[finished]','-an','-t',_num(duration),
                    '-r',str(fps),*video_options,'-pix_fmt','yuv420p','-threads',str(workers),
                    '-movie_timescale','120000','-video_track_timescale','120000','-movflags','+faststart',str(target)]
    cmd+=['-/filter_complex',str(script),'-map','[finished]','-map','[mixed]',
          '-t',_num(duration),'-r',str(fps),*video_options,'-pix_fmt','yuv420p','-c:a','aac' if continuous else 'pcm_s16le',
          '-threads',str(workers),'-ac','2','-ar','48000','-movie_timescale','120000','-video_track_timescale','120000','-movflags','+faststart',str(target)]
    return cmd

def render_range(state,start,end,target,jobdir,quality='final',runner=None,stage=None,*,
                 picture_runner=None,picture_only=False,programme=None,programme_pcm=None,cancelled=lambda:False,
                 premix_cache=None,programme_audio=None):
    """Drain video and audio independently before muxing complete streams."""
    runner=runner or _run
    video=target if picture_only else jobdir/(target.stem+'_video'+target.suffix)
    audio=programme_pcm if programme_pcm is not None else jobdir/(target.stem+'_audio.wav')
    if programme is not None and not picture_only:
        import mastering_dsp
        fps=timing.rate(programme['output']['fps'])
        first_sample,last_sample=(timing.sample_at(timing.frame_at(at,fps),fps) for at in (start,end))
        mastering_dsp.admit(programme,last_sample=last_sample,cancelled=cancelled)
    if stage:stage('video')
    spans=[]
    if quality=='preview' and state['output'].get('color'):
        flat=sequences.playback(state)
        fps=timing.rate(state['output']['fps'])
        first,last=timing.frame_at(start,fps),timing.frame_at(end,fps)
        spans=timeline_transitions.intervals(flat,first,last)
    if spans:
        entries=[]
        points=[first,*spans,last]
        for index,(a,b) in enumerate(zip(points,points[1:])):
            part=jobdir/f'{target.stem}_preview_{index:04d}.mp4'
            runner(segment_command(flat,float(a/fps),float(b/fps),part,jobdir,quality,'video'),str(jobdir))
            elapsed=round(float(b/fps)*1e6)-round(float(a/fps)*1e6)
            entries.append(f"file '{part.name}'\nduration {elapsed/1e6:.6f}\n")
        playlist=jobdir/(target.stem+'_preview.txt')
        playlist.write_text(''.join(entries),encoding='utf-8')
        runner(['ffmpeg','-nostdin','-v','error','-y','-f','concat','-safe','0','-i',str(playlist),
                '-map','0:v','-c','copy','-video_track_timescale','120000',str(video)],str(jobdir))
    else:
        command=segment_command(state,start,end,video,jobdir,quality,'video')
        if picture_runner is None:
            runner(command,str(jobdir))
        else:
            fps=timing.rate(state['output']['fps'])
            picture_runner(command,str(jobdir),timing.frame_at(start,fps),timing.frame_at(end,fps))
    if picture_only:
        return
    if stage:stage('audio')
    if programme is not None:
        try:
            if programme_audio is not None:
                programme_audio(first_sample,last_sample,audio,jobdir,runner)
            else:
                audio_command=mastering_dsp.command(programme,first_sample,last_sample,audio,
                                               graph_path=jobdir/'monitor-audio.ffgraph',
                                               runner=runner,cancelled=cancelled,premix_cache=premix_cache)
                runner(audio_command,str(jobdir))
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            if cancelled():
                raise
            raise mastering_dsp.AdmissionError('Could not render the mastered audio for this range. '
                                               'Check the original audio sources and available workspace space.') from error
    else:
        runner(segment_command(state,start,end,audio,jobdir,quality,'audio'),str(jobdir))
    codec=['-c:a','aac','-b:a','192k'] if quality=='preview' else ['-c:a','copy']
    if programme is not None:
        codec=['-c:a','flac','-strict','experimental']
    if stage:stage('segment-mux')
    runner(['ffmpeg','-hide_banner','-nostdin','-loglevel','error','-y','-i',str(video),'-f','wav','-i',str(audio),
            '-map','0:v:0','-map','1:a:0','-c:v','copy',*codec,'-movie_timescale','120000',
            '-video_track_timescale','120000','-movflags','+faststart',str(target)],str(jobdir))
    video.unlink(missing_ok=True)
    if programme_pcm is None:audio.unlink(missing_ok=True)


def render(state, output, work, *, review=False, on_progress=None, on_stage=None,
           cancelled=lambda:False, popen=None, publish=os.replace, audio_bitrate='192k',
           picture_runner=None,on_audio_measurement=None):
    """Export a sequence using a bounded-memory segment renderer.

    popen is callback(command, cwd) that runs FFmpeg and handles cancellation.
    picture_runner may override final picture commands at their original integer frame ranges.
    """
    import mastering_settings
    mastered=mastering_settings.active(state)
    if mastered:
        import mastering_dsp
        mastering_dsp.check_admission(state)
    state=sequences.playback(state)
    duration=sequence_duration(state)
    if duration<=0:raise ValueError('Add at least one clip to the timeline')
    jobdir=Path(work);jobdir.mkdir(parents=True,exist_ok=True)
    fps=timing.rate(state['output']['fps'])
    spans=frame_spans(state,fps)
    segments=[(float(first/fps),float(last/fps)) for first,last in spans]
    if any(Path(a['path']).resolve() == Path(output).resolve() for a in state['assets']):
        raise ValueError('Choose a destination different from source media')
    if not segments:raise ValueError('No usable frames in the timeline')
    runner=popen or _run
    # Keep resampler, automation and source seek history at original audio cuts.
    separate_pcm=not mastered and frame_spans(state,fps,authored_text_cuts=False)!=spans
    if mastered:
        mastering_dsp.admit(state,cancelled=cancelled)
    parts=[]
    for idx,(start,end) in enumerate(segments):
        if cancelled():raise RuntimeError('Export cancelled')
        suffix='mp4' if ('av1' in state['output'].get('encoder','') and not review) else 'mov'
        target=jobdir/f'segment_{idx:05d}.{suffix}'
        if on_progress:on_progress(round(3+start/duration*91),f'Rendering scene {idx+1} / {len(segments)}')
        def report(stage):
            on_stage(stage,idx+1,len(segments),start,end,fps)
        render_range(state,start,end,target,jobdir,'review' if review else 'final',runner,
                     report if on_stage else None,picture_runner=picture_runner,picture_only=mastered or separate_pcm)
        parts.append(target)
    if separate_pcm:
        from original_timeline_audio import render_pcm
        if on_stage:on_stage('audio',len(segments),len(segments),0,segments[-1][1],fps)
        pcm=jobdir/'programme.wav'
        pcm.unlink(missing_ok=True)
        render_pcm(state,0,timing.frame_at(segments[-1][1],fps),pcm,jobdir,runner,cancelled)
    return finish_segments(state,output,jobdir,segments,parts,review=review,on_progress=on_progress,
                           on_stage=on_stage,cancelled=cancelled,runner=runner,publish=publish,
                           audio_bitrate=audio_bitrate,on_audio_measurement=on_audio_measurement,
                           separate_pcm=separate_pcm)


def finish_segments(state, output, jobdir, segments, parts, *, review=False, on_progress=None,
                    on_stage=None, cancelled=lambda:False, runner=None, publish=os.replace,
                    audio_bitrate='192k',on_audio_measurement=None,separate_pcm=False):
    """Assemble complete segments on the original sequence and audio clocks."""
    runner=runner or _run
    fps=timing.rate(state['output']['fps'])
    files=jobdir/'concat.txt'
    entries=[]
    for part,(start,end) in zip(parts,segments,strict=True):
        us=round(end*1_000_000)-round(start*1_000_000)
        entries.append(f"file '{part.name}'\nduration {us/1e6:.6f}\n")
    files.write_text(''.join(entries),encoding='utf8')
    if on_progress:on_progress(96,'Joining rendered scenesâ€¦')
    target=Path(output)
    target.parent.mkdir(parents=True,exist_ok=True)
    part=jobdir/'delivery.partial.mp4'
    if part.exists():part.unlink()
    try:
        color_timescale=['-movie_timescale','120000','-video_track_timescale','120000'] if state['output'].get('color') else []
        clocks=[]
        if not review and (state['output'].get('color') or {}).get('output')=='hdr10':
            import hdr_render
            clocks=hdr_render.final_clock(files,fps,timing.frame_at(segments[-1][1],fps),cancelled)
        from mastering_settings import active, get
        programme_input=[]
        limiter=get(state['output'],'limiter')
        if active(state):
            import mastering_dsp
            pcm=jobdir/'programme.wav'
            if on_stage:on_stage('audio',len(segments),len(segments),0,segments[-1][1],fps)
            runner(mastering_dsp.command(state,0,mastering_dsp.bounds(state),pcm,
                   graph_path=jobdir/'programme.ffgraph',runner=runner,cancelled=cancelled),str(jobdir))
            if limiter:
                mastering_dsp.verify_peak(pcm,limiter['ceilingDbtp'],cancelled=cancelled)
        if active(state) or separate_pcm:
            programme_input=['-f','wav','-i',str(jobdir/'programme.wav'),'-map','0:v:0','-map','1:a:0']
            color_timescale=['-movie_timescale','120000','-video_track_timescale','120000']
        if on_stage:on_stage('final-mux',len(segments),len(segments),0,segments[-1][1],fps)
        from media_privacy import mux_args
        runner(['ffmpeg','-hide_banner','-nostdin','-loglevel','error','-y',
               '-f','concat','-safe','0','-i',str(files),*programme_input,'-c:v','copy',*clocks,'-c:a','aac','-b:a',audio_bitrate,
               *color_timescale,*mux_args(None if review else state.get('_captureTags')),str(part)],str(jobdir))
        if cancelled():raise RuntimeError('Export cancelled')
        if limiter:
            result=mastering_dsp.verify_peak(part,limiter['ceilingDbtp'],cancelled=cancelled)
            if on_audio_measurement:
                on_audio_measurement({**result,'ceilingDbtp':limiter['ceilingDbtp']})
        publish(part,target)
    finally:
        if part.exists():part.unlink()
    if on_progress:on_progress(100,'Export complete')
    return str(target)

def _run(cmd,cwd):
    r=worker_process.run(cmd,cwd=cwd,capture_output=True,text=True,timeout=120*60,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if r.returncode:
        raise RuntimeError(r.stderr[-1500:])
