"""First managed reference slice: full-canvas float32 linear blends -> HDR10 or SDR monitor."""
from fractions import Fraction
import os
from pathlib import Path
import animation,color_management as color,sequences,timing
import grading
from hdr10plus_bitstream import packet_records
import hdr_layers
import managed_grade
import managed_frame_lanes
import timeline_transitions


PQ_QUANTIZE = ('zscale=threads=1:agamma=0:pin=2020:tin=linear:min=gbr:rin=full:'
               'p=2020:t=smpte2084:m=2020_ncl:r=limited:npl=100:dither=error_diffusion,format=yuv420p10le')


def final_clock(files, fps, frames, cancelled):
 """Give the concatenated video a continuous decode clock across closed GOPs."""
 ticks=int(Fraction(120000)/fps)
 if ticks*fps!=120000:raise ValueError('Managed HDR frame rate does not fit the delivery clock')
 seen=bytearray(frames);offset=0
 with packet_records(files,'v:0',input_options=('-f','concat','-safe','0')) as packets:
  for index,packet in enumerate(packets):
   if cancelled():raise RuntimeError('Export cancelled')
   pts=int(packet[b'pts'])
   frame,remainder=divmod(pts,ticks)
   if remainder or not 0<=frame<frames or seen[frame]:
    raise ValueError('Managed HDR segment does not match the output frame clock')
   seen[frame]=1
   offset=max(offset,index*ticks-pts)
 if not all(seen):raise ValueError('Managed HDR segment is missing output pictures')
 return ['-bsf:v',f'setts=pts=PTS:dts=N*{ticks}-{offset}:duration={ticks}:time_base=1/120000']

def layer_contract(assets,c,w,h):
 managed_grade.for_clip(c)
 if grading.creative_active(c):
  raise ValueError(grading.MANAGED_ERROR)
 if c.get('chroma') or c.get('wipe','none')!='none':
  raise ValueError('Managed SDR and HDR do not support chroma key or clip wipes')
 if c.get('brightness',0)!=0 or set(c.get('keys',{}))-{'opacity','volume','scale','rotation','x','y','maskRadius','contrast','saturation'}:
  raise ValueError('Unsupported HDR creative adjustment; use linear exposure')
 if c.get('mask','none') not in ('none','ellipse','rectangle'):
  raise ValueError('Unsupported managed HDR mask')
 kind=c.get('kind')
 if kind=='title':
  return None,(w,h),'',hdr_layers.SRGB
 a=assets[c['assetId']]
 if kind=='image':
  if Path(a['path']).suffix.lower() not in hdr_layers.STILL_SUFFIXES:
   raise ValueError('Managed stills use PNG or JPEG')
  aw,ah,orientation,interpretation=hdr_layers.photo_contract(a['path'])
  if c.get('inputColor'):
   override=color.validate_input(c['inputColor'])
   if override['profile']!=color.STILL_SRGB_OVERRIDE:
    raise ValueError('Managed stills support an explicit sRGB interpretation override')
   interpretation=hdr_layers.SRGB
  return a,(aw,ah),orientation,interpretation
 if kind!='video':raise ValueError('Unsupported layer in managed HDR')
 angle=(-float(a.get('rotation',0)))%360
 if angle not in hdr_layers.VIDEO_ORIENTATION:raise ValueError('Only exact right-angle source orientation is qualified in managed HDR')
 aw,ah=a.get('width',0),a.get('height',0)
 if angle in (90,270):aw,ah=ah,aw
 square=a.get('sampleAspectRatio') in ('1:1','1/1') or c.get('inputColor',{}).get('pixelAspect')=='square'
 if min(aw,ah)<=0 or not square:raise ValueError('Managed HDR requires known square source pixels; an explicit pixel-aspect override is available')
 return a,(aw,ah),hdr_layers.VIDEO_ORIENTATION[angle],color.interpretation(a,c)

def command(state,start,end,target,jobdir,quality='final',*,camera_context=None,camera_seek=None,opaque_camera=False):
 import render_engine as engine
 state=sequences.playback(state);o=state['output'];contract=color.validate_output(o['color'])
 w,h=int(o['width']),int(o['height']);fps=timing.rate(o['fps']);first,last=timing.frame_at(start,fps),timing.frame_at(end,fps)
 video,_=engine.active_clips(state,start,end);assets={a['id']:a for a in state['assets']}
 library=state.get('luts',{})
 for _,clip in video:
  if managed_grade.FIELD in clip:managed_grade.validate_dependencies(clip,library)
 if camera_context is not None and (not 0<=camera_context<=first or len(video)!=1 or
                                     video[0][1]['kind']!='video'):
  raise ValueError('An original picture context requires one camera')
 if (opaque_camera or camera_context is not None or camera_seek is not None) and any(
     managed_grade.active(c) or c.get('inputColor',{}).get('profile') in color.CAMERA_PROFILES for _,c in video):
  raise ValueError('Managed creative grades require ordinary managed rendering; bypass the grade to use a camera shortcut')
 copy_opaque_camera=False
 if opaque_camera:
  from mixed_export import camera_clip
  pictures,_=timeline_transitions.plan(state)
  clip=camera_clip(state,assets,first,last,fps,pictures)
  if (contract['output']!='hdr10' or quality!='final' or clip is None or
      timing.frame_at(clip['position'],fps)>first or timing.frame_at(engine.clip_finish(clip),fps)<last):
   raise ValueError('The canonical camera raster requires one opaque neutral camera covering the complete range')
  _,source,orientation,_=layer_contract(assets,clip,w,h)
  copy_opaque_camera=not orientation and source[0]*h==source[1]*w
  opaque_camera=bool(orientation and source[0]*h!=source[1]*w)
 # Parallelize independent rows. Decode and zimg's resampling/dither
 # remain serial to preserve picture selection and the original raster.
 active_rgb=any(managed_grade.has_rgb_work(c,library) for _,c in video)
 filter_threads=min(8 if active_rgb else 4,os.cpu_count() or 1)
 cmd=['ffmpeg','-hide_banner','-nostdin','-loglevel','error','-noauto_conversion_filters',
      '-filter_complex_threads',str(filter_threads),'-y']
 filters=[];input_graphs=[];back='base0'
 input_count=-1
 if not opaque_camera:
  cmd+=['-f','lavfi','-i',f'color=black:s={w}x{h}:r={fps}:d={engine._num(end-start)}']
  linear='zscale=threads=1:agamma=0:pin=709:tin=709:min=709:rin=limited:p=2020:t=linear:m=gbr:r=full:npl=100,format=gbrpf32le'
  # The canvas is generated black at the sequence rate. Convert one frame,
  # then repeat its planes on the original integer PTS clock. Missing media
  # and gaps still render against the same finite-duration background.
  if active_rgb and last-first>1:
   filters.append(f'[0:v]trim=end_frame=1,{linear},loop=loop={last-first-1}:size=1:start=0,setpts=N[base0]')
  else:
   filters.append('[0:v]'+linear+'[base0]')
  input_count=0
 def append_layer(back,c):
  nonlocal input_count
  input_count+=1
  n=input_count
  a,source,orientation,(p,t,m,r,profile)=layer_contract(assets,c,w,h)
  at=max(start,float(timing.frame_at(c['position'],fps)/fps))
  until=min(end,float(engine.clip_end_frame(c,fps,hdr_layers.canvas_text(c))/fps))
  delay=at-start
  seek_at=at if camera_context is None else max(float(camera_context/fps),float(timing.frame_at(c['position'],fps)/fps))
  seek=float(c['start'])+max(0,seek_at-float(c['position']))*float(c.get('speed',1))
  if camera_seek is not None:
   seek=float(camera_seek)
  still=c.get('kind') in ('image','title')
  path=(hdr_layers.title_image(c,w,h,jobdir,canvas_size=state.get('_textCanvas'),font_pins=state.get('_textFonts'))
        if a is None else a['path'])
  cmd.append('-noautorotate');engine._media_input(cmd,path,'image' if still else 'video',seek,c.get('speed',1),end-start,fps,'video')
  transform=hdr_layers.uses_geometry(c)
  has_mask=c.get('mask','none')!='none'
  adjusted=any(c.get(key,1)!=1 or c.get('keys',{}).get(key) for key in ('contrast','saturation'))
  spatial=still or transform or has_mask or adjusted or source[0]*h!=source[1]*w
  local_first,local_last=timing.frame_at(at,fps),timing.frame_at(until,fps)
  count=local_last-local_first
  alpha_start=at if spatial else start
  alpha=hdr_layers.parameter(c,'opacity',1,alpha_start);off=alpha_start-c['position']
  if c.get('fadeIn',0):alpha+=f'*min(1,max(0,(T+{engine._num(off)})/{engine._num(c["fadeIn"])}))'
  if c.get('fadeOut',0):alpha+=f'*min(1,max(0,({engine._num(engine.clip_length(c)-off)}-T)/{engine._num(c["fadeOut"])}))'
  gain=2**color.number(c.get('hdrExposure',0),-8,8)*(contract['sdrWhiteNits']/100 if profile in ('rec709','srgb','display-p3') else 1)
  cadence=f'setpts=PTS/{engine._num(c.get("speed",1))},fps={fps}:start_time=0:round=up,'
  if camera_context is not None and (skip:=local_first-timing.frame_at(seek_at,fps))>0:
   cadence+=f'trim=start_frame={skip}:end_frame={skip+count},setpts=PTS-STARTPTS,'
  convert=(hdr_layers.camera_linear(profile,r,contract['sdrWhiteNits'],alpha=spatial)
           if profile in color.CAMERA_PROFILES else hdr_layers.luma_linear(p,t,m,r))
  oriented=(orientation+',' if orientation else '')+'setsar=1'
  if opaque_camera:
   # Each covered pixel is the neutral camera on a black canvas. Skip the
   # alpha and matte passes while retaining the independent source decode,
   # original cadence, linear-light geometry and PQ quantization.
   chain=f'[{n}:v]{cadence}{convert},format=gbrpf32le,{oriented}'
   chain=hdr_layers.canvas_fit(filters,chain,f'fit{n}',source=source,canvas=(w,h),fit='contain',fps=fps,
                               opaque_camera=True)
   # Match maskedmerge's repeat-last behavior when the source ends before the canvas.
   filters.append(f'{chain},trim=end_frame={count},setpts=PTS-STARTPTS,'
                  f'tpad=stop={count}:stop_mode=clone[base{n}]')
  elif spatial:
   # Work on the nontransparent pixels of generated text. Position, sizing,
   # antialiasing and font resolve on the original canvas before taking the ROI.
   patch=(hdr_layers.creative_region(c,path,(w,h),source,transform,has_mask,adjusted)
          if active_rgb else None)
   region_title=patch if still else None
   layer_canvas=(patch[2],patch[3]) if patch else (w,h)
   assemble=None
   if patch:
    back,assemble=hdr_layers.patch_canvas(filters,back,f'patch{n}',(w,h),patch)
   # An untouched contained YUV camera has unit coverage throughout this
   # rectangle. Resample its linear colour at precisely the old dimensions.
   # The transparent borders and the finite clip interval are still explicit.
   opaque_rect=(patch and not still and not adjusted and gain==1 and alpha=='1' and
                a.get('pixelFormat') in ('yuv420p','yuv420p10le','yuv422p10le','yuv444p10le','p010le','nv12'))
   if opaque_rect:
    straight=(hdr_layers.camera_linear(profile,r,contract['sdrWhiteNits'])
              if profile in color.CAMERA_PROFILES else convert)
    operations=f'{straight},format=gbrpf32le,{oriented}'
    if source!=layer_canvas:
     operations+=f',zscale=threads=1:w={layer_canvas[0]}:h={layer_canvas[1]}:filter=bilinear,format=gbrpf32le'
    if (not input_graphs and quality!='frame' and r=='limited' and 0<=seek<float(a.get('duration') or 0) and
        not timeline_transitions.present(state) and
        managed_frame_lanes.admitted(a,profile,source,layer_canvas,count)):
     chain=managed_frame_lanes.graph(input_graphs,n,cadence,operations,count,fps,f'colorLane{n}')
    else:
     chain=f'[{n}:v]{cadence}{operations}'
    chain,_=managed_grade.append_filters(filters,chain,f'grade{n}',c,library,jobdir,canvas=layer_canvas)
    filters.append(chain+f',trim=end_frame={count},setpts=PTS-STARTPTS,'+
                   f'tpad=start={local_first-first}:stop={last-local_last}:start_mode=clone:stop_mode=clone[lay{n}]')
    filters.append(f"[{back}][lay{n}]blend=all_mode=normal:all_opacity=0:enable='gte(n,{local_first-first})*lt(n,{local_last-first})'[base{n}]")
    filters.append(assemble(f'[base{n}]')+f'null[patched{n}]')
    return f'patched{n}'
   input_chain=(hdr_layers.linear_still(filters,n,convert,crop=region_title) if still else
                f'[{n}:v]{cadence}{convert},format=gbrapf32le')
   chain=input_chain+f',{oriented},premultiply=inplace=1'
   if patch and not still and source!=layer_canvas:
    chain+=f',zscale=threads=1:w={layer_canvas[0]}:h={layer_canvas[1]}:filter=bilinear,format=gbrapf32le'
   if not patch:chain=hdr_layers.canvas_fit(filters,chain,f'fit{n}',source=source,canvas=(w,h),fit=c.get('fit','contain'),fps=fps,reuse_padding=active_rgb)
   hold=f',loop=loop={max(0,count-1)}:size=1:start=0,setpts=N/({fps}*TB)' if still else ''
   animated_still=still and hdr_layers.still_needs_frame_clock(c)
   opacity_only=animated_still and not hdr_layers.still_needs_frame_clock(c,include_opacity=False)
   if animated_still and not opacity_only:chain+=hold
   if has_mask:chain+=','+hdr_layers.soft_mask(c,at)
   if transform:chain+=','+hdr_layers.transform(c,at)
   chain+=',unpremultiply=inplace=1'
   # Integer YUV input without a coverage plane plus transparent letterbox
   # pads has alpha exactly zero or one. With unit gain/opacity, matte is
   # just a four-plane copy. Keep the general pass for transformed coverage.
   basic_matte=(not still and not transform and not has_mask and not adjusted and
                gain==1 and alpha=='1' and a.get('pixelFormat','') in
                ('yuv420p','yuv420p10le','yuv422p10le','yuv444p10le','p010le','nv12') and
                managed_grade.has_rgb_work(c,library))
   if not basic_matte:
    chain+=','+hdr_layers.matte_expression(c,at,None if opacity_only else alpha,gain)
   chain,_=managed_grade.append_filters(filters,chain,f'grade{n}',c,library,jobdir,canvas=layer_canvas,alpha=True)
   tail=f',trim=end_frame={count},setpts=PTS-STARTPTS'
   if local_first>first or local_last<last:
    tail+=f',tpad=start={local_first-first}:start_mode=clone:stop={last-local_last}:stop_mode=clone'
   # Fades and opacity keys can reuse prepared RGB while varying only coverage.
   if opacity_only:
    hdr_layers.picture_alpha(filters,chain+f'[raw{n}];[raw{n}]',f'lay{n}',n,hold=hold,tail=tail,opacity=alpha)
   else:
    if not animated_still:chain+=hold
    hdr_layers.picture_alpha(filters,chain+tail+f'[raw{n}];[raw{n}]',f'lay{n}',n)
   filters.append(f"[{back}][lay{n}][lay{n}mask]maskedmerge=enable='gte(n,{local_first-first})*lt(n,{local_last-first})'[base{n}]")
   if assemble:
    filters.append(assemble(f'[base{n}]')+f'null[patched{n}]')
    return f'patched{n}'
  else:
   chain=(f'[{n}:v]{cadence}{convert},format=gbrpf32le,'
          f'{oriented},zscale=threads=1:agamma=0:w={w}:h={h}:filter=bilinear,format=gbrpf32le')
   chain,graded=managed_grade.append_filters(filters,chain,f'grade{n}',c,library,jobdir,canvas=(w,h),exposure=gain)
   if graded:gain=1
   filters.append(f'{chain},trim=end_frame={count},setpts=PTS+{engine._num(delay)}/TB[lay{n}]')
   # A neutral upright camera covers the whole canvas. Let blend copy the
   # camera plane while preserving its existing cadence and black EOF behavior.
   mix=("all_mode=normal:all_opacity=0" if copy_opaque_camera or (active_rgb and alpha=='1' and gain==1) else
        f"all_expr='A*(1-({alpha}))+B*{gain:.12g}*({alpha})'")
   filters.append(f"[{back}][lay{n}]blend={mix}:eof_action=pass:repeatlast=0:enable='gte(t,{engine._num(delay)})*lt(t,{engine._num(until-start)})'[base{n}]")
  return f'base{n}'
 pictures=timeline_transitions.plan(state)[0] if timeline_transitions.present(state) else []
 pairs={}
 for pair in pictures:
  if pair.end<=first or pair.start>=last:continue
  if first<pair.start or last>pair.end:
   raise ValueError('Managed transition ranges must stop on boundary frames')
  pairs[id(pair.track)]=pair
 for track in reversed(state['tracks']):
  pair=pairs.get(id(track))
  if pair:
   left,right=pair.virtual(fps)
   tag='transition'+str(input_count)
   filters.append(f'[{back}]split=2[{tag}left][{tag}right]')
   a=append_layer(tag+'left',left)
   b=append_layer(tag+'right',right)
   seconds=float((pair.end-pair.start-1)/fps)
   elapsed=float((first-pair.start)/fps)
   weight=f'clip((T+{elapsed:.12g})/{seconds:.12g},0,1)'
   if pair.ease=='smooth':weight=f'({weight})^2*(3-2*({weight}))'
   if pair.kind=='dissolve':
    expression=f'A*(1-({weight}))+B*({weight})'
   else:
    level=contract['sdrWhiteNits']/100 if pair.kind=='dip-white' else 0
    expression=f'if(lt(({weight}),.5),A*(1-2*({weight}))+{level:.12g}*2*({weight}),B*(2*({weight})-1)+{level:.12g}*(2-2*({weight})))'
   filters.append(f"[{a}][{b}]blend=all_expr='{expression}'[{tag}]")
   back=tag
  else:
   for t,clip in video:
    if t is track:back=append_layer(back,clip)
 # Picture-dependent/source-master metadata is deliberately removed before fresh signalling.
 tail=',sidedata=mode=delete'
 hdr=contract['output']=='hdr10' and quality=='final'
 if hdr:
  tail+=','+PQ_QUANTIZE
 else:
  tail+=',zscale=threads=1:agamma=0:pin=2020:tin=linear:min=gbr:rin=full:p=709:t=linear:m=gbr:r=full,format=gbrpf32le,tonemap=hable:desat=0:peak=100,zscale=threads=1:agamma=0:pin=709:tin=linear:min=gbr:rin=full:p=709:t=709:m=709:r=limited:npl=100:dither=error_diffusion,format=yuv420p'
 filters.append(f'[{back}]trim=end_frame={last-first}{tail}[finished]')
 script=Path(jobdir)/('hdr_graph_'+Path(target).stem+'.txt');script.write_text(';\n'.join(filters)+'\n',encoding='utf8')
 for g in input_graphs:cmd+=['-filter_complex',g]
 cmd+=['-/filter_complex',str(script),'-map','[finished]','-an','-frames:v',str(1 if quality=='frame' else last-first),'-r',str(fps)]
 if quality=='frame':
  # PNG requires explicit conversion, never an implicit conversion inside HDR composition.
  cmd.remove('-noauto_conversion_filters');return cmd+['-c:v','png','-threads','1',str(target)]
 if hdr:
  cmd+=['-c:v','libx265','-preset',o.get('preset','medium'),'-crf',str(o.get('crf',20)),'-profile:v','main10','-pix_fmt','yuv420p10le',
        '-x265-params',color.x265_metadata(contract),'-color_primaries','bt2020','-color_trc','smpte2084','-colorspace','bt2020nc','-color_range','tv','-tag:v','hvc1']
  if o.get('bitrate'):cmd+=['-b:v',str(round(o['bitrate']*1000000))]
 else:
  import encoders
  encoder=o.get('encoder','libx264') if quality=='final' else 'libx264'
  cmd+=encoders.options(encoder,'ultrafast' if quality=='preview' else o.get('preset','medium'),26 if quality=='preview' else o.get('crf',20),o.get('bitrate',0) if quality=='final' else 0)
  cmd+=['-pix_fmt','yuv420p','-color_primaries','bt709','-color_trc','bt709','-colorspace','bt709','-color_range','tv']
 return cmd+['-threads','4','-movie_timescale','120000','-video_track_timescale','120000','-movflags','+faststart',str(target)]
