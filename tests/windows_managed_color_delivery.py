"""Installed, original-backed synthetic managed-picture and HDR10+ qualification."""
import argparse
from bisect import bisect_right
from collections import defaultdict
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch
from xml.etree import ElementTree

import numpy as np
import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT),str(ROOT/'tests'),str(ROOT/'benchmarks')]
from hdr10plus_bitstream import probe_streams
from hdr10plus_index import SIDE_DATA
from original_timeline_audio import render_pcm, verify_aac
from project_history import ProjectHistory
from project_store import save
import server
import timing
from test_hdr_color import project
from test_managed_grade_render import curve_reference, output_codes, pq_nits, pq_signal, settings
from windows_checkpoint_editor import run_media
from windows_grade_workload import sample_memory, wait_for_startup
from windows_project_switcher import close_child, wait_for, window
from windows_session import session

CURVE = [32, 180, 300]


def read_json(path):
    return json.loads(path.read_bytes())


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def source_codes(frame):
    # Three broad, neutral patches. Neutral caption white differs from each patch.
    return np.rint(64+876*pq_signal(np.array([12+frame, 240+2*frame, 600-4*frame]))).astype(int)


def chart(root,name,size,rate,frames,background=False):
    path=root/(name+'.mkv')
    w,h=(96,54) if background else (96,48)
    uv=np.full((h//2,w//2),512,dtype='<u2').tobytes()
    media=[]
    for frame in range(frames):
        levels=[round(64+876*float(pq_signal(40)))]*3 if background else source_codes(frame)
        y=np.repeat(np.asarray(levels,dtype='<u2'),w//3)
        media.append(np.tile(y,(h,1)).tobytes()+uv+uv)
    subprocess.run(['ffmpeg','-v','error','-f','rawvideo','-pix_fmt','yuv420p10le','-s',f'{w}x{h}',
        '-framerate',str(rate),'-i','pipe:0','-vf',(f'scale={size[0]}:{size[1]}:flags=neighbor,setsar=1,'
         'setparams=range=limited:color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc'),
        '-c:v','ffv1','-level','3','-threads','4','-color_range','tv','-colorspace','bt2020nc',
        '-color_primaries','bt2020','-color_trc','smpte2084',str(path)],input=b''.join(media),check=True)
    asset=dict(id=name,kind='video',name=name,path=str(path),**server.probe(path))
    assert (asset['colorPrimaries'],asset['colorTransfer'],asset['colorSpace'])==('bt2020','smpte2084','bt2020nc')
    return asset


def fixture(root, hdr):
    width,height=(3840,2160) if hdr else (640,360)
    rate=Fraction(60) if hdr else Fraction(30000,1001)
    count=24 if hdr else 12
    duration=float(count/rate)
    # A 2:1 foreground fitted into the 16:9 canvas leaves visible grey background.
    fg=chart(root,'foreground',(width,width//2),rate,count+2)
    bg=chart(root,'background',(160,90),rate,count+2,True)
    state=project([fg,bg],width,height)
    state['name']='Graded patch chart'
    for track in state['tracks']:
        track['clips'][0].update(end=duration,opacity=1)
    state['tracks'][0]['clips'][0].update(id='subject',managedGrade=settings(CURVE))
    cue=dict(server.default_title(),id='glyph',textLayout='caption',text='H',titleAlign='center',
             captionBackground=False,fontScale=.10,end=duration/2,fadeIn=0,fadeOut=0,color='white')
    state['tracks'].insert(0,dict(server.make_track('video',2),role='captions',clips=[cue]))
    audio_path=root/'manual-stereo.wav'
    run_media(['ffmpeg','-v','error','-f','lavfi','-i','aevalsrc=0.1*sin(2*PI*330*t)|0.04*sin(2*PI*555*t):s=48000:d=0.6',
               '-c:a','pcm_f32le',str(audio_path)],root)
    sound=dict(id='sound',kind='audio',name='Manual tone',path=str(audio_path),**server.probe(audio_path))
    state['assets'].append(sound)
    audio=server.default_clip(sound)
    audio.update(end=duration,volume=.83,fadeIn=.02,keys={'volume':[{'time':0,'value':.83,'mode':'linear'},
        {'time':.3,'value':.61,'mode':'hold'}]})
    state['tracks'].append(dict(server.make_track('audio',2),clips=[audio]))
    state['output'].update(fps=str(rate),crf=15,preset='ultrafast',encoder='libx265' if hdr else 'libx264',bitrate=0)
    state['output']['color']['output']='hdr10' if hdr else 'sdr'
    if hdr:
        state['output']['mastering']={'version':1,'limiter':{'ceilingDbtp':-1}}
    return state


def start(page, path, delivery):
    reply=page.evaluate("options=>request('export','POST',options)",{'path':str(path),'delivery':delivery})
    assert reply['started'],reply


def wait_export(page,target,static_copy=None):
    until=time.monotonic()+1200
    while time.monotonic()<until:
        status=page.evaluate("request('jobs').then(j=>j.export)")
        if static_copy is not None and not static_copy.exists() and status.get('stage')=='hdr10plus-authoring':
            candidates=list(target.parent.glob('.vlogcraft_*/delivery.partial.mp4'))
            if len(candidates)==1:
                shutil.copyfile(candidates[0],static_copy)
        if status['status']!='rendering':
            return status
        time.sleep(.025)
    raise TimeoutError('Installed bounded export exceeded 20 minutes')


def timed(page,host,root,label,delivery,switch=None):
    output=root/(label+'.mp4')
    captured=root/(label+'-before-author.mp4') if delivery=='hdr10plus-master' else None
    stop,peaks=threading.Event(),[]
    worker=threading.Thread(target=sample_memory,args=(host.pid,stop,peaks))
    worker.start()
    try:
        submitted=time.perf_counter()
        start(page,output,delivery)
        if switch:
            # Mutate the live project through its normal edit/history path while
            # the submitted job owns its previous snapshot.
            page.evaluate("""async()=>{const clip=state.tracks.flatMap(t=>t.clips).find(c=>c.id==='subject');
                snapshot(); clip.managedGrade.enabled=false; save(); await flushSave();
                const saved=await request('state'); if(saved.tracks.flatMap(t=>t.clips).find(c=>c.id==='subject').managedGrade.enabled) throw Error('Bypass was not saved')}""")
            page.click('#projectMenu')
            page.get_by_role('button',name='Open Other chart',exact=True).click()
            try:
                wait_for(lambda:window(switch))
                assert page.evaluate("request('jobs').then(j=>j.export.status)")=='rendering'
                status=wait_export(page,output,captured)
            finally:
                close_child(switch)
        else:
            status=wait_export(page,output,captured)
        elapsed=time.perf_counter()-submitted
        assert status['status']=='done',status
    finally:
        stop.set()
        worker.join()
    assert captured is None or captured.is_file(),'Pre-authoring static capture is missing'
    print(label,'client s',round(elapsed,3),'peak MiB',round(max(peaks)/2**20),flush=True)
    return {'client_seconds':elapsed,'peak_private_mib':max(peaks)/2**20}


def prep(folder):
    folder.mkdir(parents=True,exist_ok=False)
    for hdr in [True,False]:
        root=folder/('hdr' if hdr else 'sdr')
        root.mkdir()
        state=fixture(root,hdr)
        for enabled in (False,True):
            state['tracks'][1]['clips'][0]['managedGrade']['enabled']=enabled
            save(root/(('active' if enabled else 'neutral')+'.vlogcraft'),timing.encode(state),server.validate_document)
        state['name']='Other chart'
        save(root/'Other chart.vlogcraft',timing.encode(state),server.validate_document)
        (root/'sources.json').write_text(json.dumps({Path(a['path']).name:digest(Path(a['path'])) for a in state['assets']}))


def cancel_rendering(page,host,root):
    output=root/'cancelled.mp4'
    start(page,output,'hdr10plus-master')
    workers=[]
    def owns_encoder():
        status=page.evaluate("request('jobs').then(j=>j.export)")
        if status['status']!='rendering':
            raise AssertionError(status)
        if status.get('stage')=='video':
            for process in psutil.Process(host.pid).children(recursive=True):
                try:
                    if process.name().lower()=='ffmpeg.exe':
                        command=process.cmdline()
                        destination=Path(command[-1])
                        if ('-c:v' in command and destination.parent.parent==root
                                and destination.parent.name.startswith('.vlogcraft_')):
                            workers.append(process)
                except (psutil.NoSuchProcess,psutil.AccessDenied):
                    continue
        return bool(workers)
    wait_for(owns_encoder)
    response=page.evaluate("request('job/cancel','POST',{job:'export'})")
    assert response['cancelRequested'] and wait_export(page,output)['status']=='cancelled'
    wait_for(lambda:all(not p.is_running() for p in workers))
    assert not output.exists(), 'Cancellation published a destination'
    leftovers=[p.name for p in root.glob('.vlogcraft_*/*')]
    assert not list(root.glob('.vlogcraft_*')),leftovers
    return len(workers)


def cancel_only(exe,root):
    # Use the submitted active document even if the owner subsequently bypassed its curve.
    records=[p for p in root.glob('active.vlogcraft.data/export-jobs/*/status.json')
             if read_json(p)['status']['status']=='done' and read_json(p)['status']['delivery']=='render']
    record,=records
    with tempfile.TemporaryDirectory(dir=root) as scratch:
        path=Path(scratch)
        doc=path/'Cancel active.vlogcraft'
        state=read_json(record.with_name('project.json'))
        state.pop('_textFonts',None)
        save(doc,timing.encode(state),server.validate_document)
        with session(exe,path/'session',offline=True,project_path=doc) as (page,host,_,errors):
            wait_for_startup(page,host.pid)
            count=cancel_rendering(page,host,path)
            assert not errors,errors
        owner=read_json(path/'session/process-ownership.json')
        assert owner['remaining_owned_processes']==owner['job_members_at_cleanup']==0
    print(json.dumps({'observed_encoding_processes_exited':count,'destination_published':False,
                      'scratch_remaining':0,'owned_survivors':0}))


def exports(exe,root,active,*,expected_grade=None,transform='managed-luminance-v1'):
    mode='active' if active else 'neutral'
    hdr=root.name=='hdr'
    prefs=root/(mode+'-preferences')
    other=root/'Other chart.vlogcraft'
    ProjectHistory(prefs).visit(other)
    doc=root/(mode+'.vlogcraft')
    with patch.dict(os.environ,{'VLOGCRAFT_PREFERENCES_DIR':str(prefs)}):
        with session(exe,root/(mode+'-session'),offline=True,project_path=doc) as (page,host,_,errors):
            wait_for_startup(page,host.pid)
            rows={}
            if active and hdr:
                cancel_rendering(page,host,root)
            rows['static']=timed(page,host,root,mode+'-static','render')
            if hdr:
                rows['authored']=timed(page,host,root,mode+'-authored','hdr10plus-master',switch=other if active else None)
            assert not errors,errors
    assert not list(root.glob('.vlogcraft_*')), 'Completed export left job scratch'
    owned=read_json(root/(mode+'-session')/'process-ownership.json')
    assert owned['job_members_at_cleanup']==owned['remaining_owned_processes']==0
    receipts=[]
    from datetime import datetime
    for status in sorted(root.glob(doc.name+'.data/export-jobs/*/status.json')):
        r=read_json(status)
        a,b=[datetime.fromisoformat(r[k]) for k in ('started_utc','updated_utc')]
        receipts.append({'job':r['job_id'],'delivery':r['status'].get('delivery'),'status':r['status']['status'],
                         'seconds':(b-a).total_seconds(),'transform':r['options'].get('managedCreativeTransform')})
        if active:
            assert r['options']['managedCreativeTransform']==transform
            frozen=read_json(status.with_name('project.json'))
            subject=next(c for t in frozen['tracks'] for c in t['clips'] if c['id']=='subject')
            assert subject['managedGrade']==(expected_grade or settings(CURVE))
            selected_lut = subject['managedGrade'].get('lut')
            if selected_lut:
                import grading
                assert grading.validate_lut(selected_lut['id'], frozen['luts']) is not None
    assert len(receipts)==(3 if active and hdr else 2 if hdr else 1),receipts
    (root/(mode+'-timings.json')).write_text(json.dumps({'measurements':rows,'receipts':receipts},indent=2))
    assert all(digest(root/name)==sha for name,sha in read_json(root/'sources.json').items())



def metadata_error(node, histogram):
    """Compute independent ST 2094-40 statistics on decoded neutral-chroma pixels."""
    kinds=defaultdict(list)
    for entry in node.findall('side_datum'):
        kinds[entry.get('key')].append(entry.get('value'))
    assert kinds['application version']==['1'] and kinds['num_windows']==['1']
    assert [Fraction(v) for v in kinds['targeted_system_display_maximum_luminance']]==[0]
    average,=kinds['average_maxrgb']
    counts=np.cumsum(histogram)
    size=counts[-1]
    codes=np.arange(len(histogram))
    quantized=np.rint(np.clip((codes-64)/876,0,1)*65535)/65535
    decoded=pq_nits(quantized)*10
    last=np.nonzero(histogram)[0][-1]
    def integer(value):
        return round(Fraction(value)*100000)
    errors=[abs(integer(average)-round(float(histogram@decoded)/size))]
    assert len(kinds['maxscl'])==3
    errors.extend(abs(integer(v)-round(decoded[last])) for v in kinds['maxscl'])
    pairs=dict(zip(map(int,kinds['distribution_maxrgb_percentage']),kinds['distribution_maxrgb_percentile'],strict=True))
    assert list(pairs)==[1,5,10,25,50,75,90,95,99]
    for percentile,value in pairs.items():
        rank=(size*(9998 if percentile==99 else 100*percentile)+9999)//10000
        expected=0 if percentile==5 else 255 if percentile==10 else round(decoded[np.searchsorted(counts,rank)])
        errors.append(abs(integer(value)-expected))
    assert max(errors)<=2,errors
    return max(errors),integer(average)


def inspect_delivery(path, hdr, active, needs_dynamic, root, *, reference_grade=None):
    video,audio=probe_streams(path)['streams']
    count=int(video['nb_frames'])
    rate=Fraction(60) if hdr else Fraction(30000,1001)
    w,h=(3840,2160) if hdr else (640,360)
    assert (count,Fraction(video['avg_frame_rate']),video['width'],video['height'])==((24 if hdr else 12),rate,w,h)
    expected=('hevc','Main 10','yuv420p10le','smpte2084','bt2020','bt2020nc','tv') if hdr else (
        'h264',video['profile'],'yuv420p','bt709','bt709','bt709','tv')
    assert tuple(video[k] for k in ('codec_name','profile','pix_fmt','color_transfer','color_primaries','color_space','color_range'))==expected
    xml=ElementTree.fromstring(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0',
                              '-show_frames','-of','xml',str(path)]))
    frames=xml.findall('./frames/frame')
    presented=[Fraction(f.get('pts'))*Fraction(video['time_base']) for f in frames]
    assert presented==[i/rate for i in range(count)]
    assert all(Fraction(f.get('duration'))*Fraction(video['time_base'])==1/rate for f in frames)
    if hdr:
        tags=frames[0].findall('./side_data_list/side_data')
        master,=[t for t in tags if t.get('side_data_type')=='Mastering display metadata' or t.get('type')=='Mastering display metadata']
        mastering={entry.get('key'):Fraction(entry.get('value')) for entry in master.findall('side_datum')
                   if entry.get('key') in ('max_luminance','min_luminance','red_x','red_y','green_x','green_y','blue_x','blue_y','white_point_x','white_point_y')}
        assert mastering==dict(max_luminance=1000,min_luminance=Fraction('.005'),red_x=Fraction('.708'),red_y=Fraction('.292'),
                              green_x=Fraction('.170'),green_y=Fraction('.797'),blue_x=Fraction('.131'),blue_y=Fraction('.046'),
                              white_point_x=Fraction('.3127'),white_point_y=Fraction('.329'))
        light,=[t for t in tags if t.get('type')=='Content light level metadata']
        values={e.get('key'):e.get('value') for e in light.findall('side_datum')}
        assert (values['max_content'],values['max_average'])==('1000','400')
    with tempfile.TemporaryDirectory(dir=root) as scratch:
        aac=verify_aac(path,audio,timing.sample_at(count,rate),Path(scratch)/'checked.wav',run_media,lambda:False)
    # Matroska stores the generated chart on a millisecond clock. Use measured
    # source PTS and sample-and-hold at the output instant, including when a
    # nominal 60 Hz source picture starts at 17 ms instead of 1/60 s.
    input_info=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0',
                          '-show_entries','stream=time_base:packet=pts','-of','json',root/'foreground.mkv']))
    source_timebase=Fraction(input_info['streams'][0]['time_base'])
    source_pts=[int(packet['pts'])*source_timebase for packet in input_info['packets']]
    assert source_pts==sorted(set(source_pts)) and source_pts[0]==0
    bits=2 if hdr else 1
    nbytes=w*h*3//2*bits
    sha=hashlib.sha256()
    per_frame=[]
    averages=[]
    glyph=None
    glyph_sample=None
    bg_samples=[]
    metadata_errors=[]
    glyph_code=float(output_codes(np.ones(3),hdr=hdr)[0])
    bg_code=round(64+876*float(pq_signal(40)))
    expected_bg=float(output_codes(np.repeat(pq_nits((bg_code-64)/876)/100,3),hdr=hdr)[0])
    with subprocess.Popen(['ffmpeg','-nostdin','-v','error','-i',str(path),'-map','0:v:0','-pix_fmt',expected[2],
                           '-fps_mode','passthrough','-f','rawvideo','-'],stdout=subprocess.PIPE) as decode:
        for i,frame in enumerate(frames):
            payload=decode.stdout.read(nbytes)
            assert len(payload)==nbytes
            sha.update(payload)
            picture=np.frombuffer(payload,dtype='<u2' if hdr else 'u1')
            luma=picture[:w*h].reshape(h,w)
            samples=[float(np.median(luma[h//3-2:h//3+3,x-2:x+3])) for x in (w//6,w//2,5*w//6)]
            source_index=bisect_right(source_pts,i/rate)-1
            rgb=np.repeat((pq_nits((source_codes(source_index)-64)/876)/100)[:,None],3,axis=1)
            if active:rgb=reference_grade(rgb) if reference_grade else curve_reference(rgb,CURVE)
            expected_y=output_codes(rgb,hdr=hdr)[:,0]
            errors=np.abs(samples-expected_y)
            background=float(np.median(luma[h//48-2:h//48+3,w//2-2:w//2+3]))
            bg_samples.append(background)
            assert abs(background-expected_bg)<=4,(i,background,expected_bg)
            assert max(errors)<=4,(i,samples,expected_y.tolist(),errors.tolist())
            per_frame.append({'frame':i,'source_picture':source_index,'max_code_error':float(max(errors)),'mean_code_error':float(np.mean(errors))})
            if i==4:
                # Locate an interior 5x5 flat near caption white surrounded by the
                # middle patch, whose uncaptioned output is independently known.
                cy,cx=h//2,w//2
                patch=luma[cy-h//8:cy+h//8,cx-w//9:cx+w//9]
                import cv2
                full=cv2.erode((np.abs(patch.astype(float)-glyph_code)<=2).astype('uint8'),np.ones((5,5),'uint8'))
                ys,xs=np.where(full)
                assert len(xs)>2,(glyph_code,samples,len(xs))
                glyph=(int(ys[len(ys)//2]+cy-h//8),int(xs[len(xs)//2]+cx-w//9))
                glyph_sample=int(luma[glyph])
            if i==count//2:
                assert glyph and abs(luma[glyph]-expected_y[1])<=4,(i,glyph,int(luma[glyph]),expected_y[1])
                assert abs(luma[glyph]-glyph_code)>4,'Cue did not clear on its endpoint'
            tags=frame.findall('./side_data_list/side_data')
            records=[node for node in tags if node.get('type')==SIDE_DATA or node.get('side_data_type')==SIDE_DATA]
            assert len(records)==int(needs_dynamic),(i,len(records))
            if needs_dynamic:
                assert np.all(picture[w*h:]==512),'Statistics oracle requires neutral chroma'
                error,average=metadata_error(records[0],np.bincount(luma.ravel(),minlength=1024))
                metadata_errors.append(int(error))
                averages.append(int(average))
        assert not decode.stdout.read(1) and decode.wait(timeout=30)==0
    return {'video_sha256':sha.hexdigest(),'encoded_fps':str(rate),'pictures':count,'audio':aac,
            'maximum_code_error':max(f['max_code_error'] for f in per_frame),
            'weakest_frame':max(per_frame,key=lambda f:f['max_code_error'])['frame'],
            'mean_code_error':float(np.mean([f['mean_code_error'] for f in per_frame])),
            'per_frame':per_frame,'background':bg_samples,'glyph_y_x':glyph,'glyph_luma':glyph_sample,
            'metadata_count':len(averages),'average_maxrgb_codes':averages,'max_metadata_error':max(metadata_errors,default=None)}


def verify(root, *, reference_grade=None):
    hdr=root.name=='hdr'
    reports={}
    for mode in ('neutral','active'):
        active=mode=='active'
        for suffix in (('static','authored-before-author','authored') if hdr else ('static',)):
            name=mode+'-'+suffix
            reports[name]=inspect_delivery(root/(name+'.mp4'),hdr,active,suffix=='authored',root,reference_grade=reference_grade)
        if hdr:
            actual_static=reports[mode+'-static']
            captured=reports[mode+'-authored-before-author']
            authored=reports[mode+'-authored']
            for field in ('video_sha256','encoded_fps','pictures','audio'):
                assert actual_static[field]==captured[field]==authored[field],field
        print('verified',mode,flush=True)
    ref,edit=reports['neutral-static'],reports['active-static']
    assert ref['video_sha256']!=edit['video_sha256']
    assert all(row['audio']==ref['audio'] for row in reports.values())
    assert max(abs(a-b) for a,b in zip(ref['background'],edit['background']))<=4
    assert abs(ref['glyph_luma']-edit['glyph_luma'])<=4
    if hdr:
        assert all(a!=b for a,b in zip(reports['neutral-authored']['average_maxrgb_codes'],
                                      reports['active-authored']['average_maxrgb_codes']))
    pcms=[]
    for mode in ('neutral','active'):
        records=[p for p in root.glob(mode+'.vlogcraft.data/export-jobs/*/status.json')
                 if read_json(p)['status']['status']=='done' and read_json(p)['status']['delivery']=='render']
        record,=records
        state=read_json(record.with_name('project.json'))
        with tempfile.TemporaryDirectory(dir=root) as scratch:
            folder=Path(scratch)
            pcms.append(render_pcm(state,0,ref['pictures'],folder/'programme.wav',folder,run_media,lambda:False))
    assert pcms[0]==pcms[1] and pcms[0]['samples_per_channel']==ref['audio']['audio_endpoint_samples']
    reports['original_pcm']=pcms[0]
    (root/'verified.json').write_text(json.dumps(reports,indent=2),encoding='utf8')
    return reports


def confirm_edited_master(exe,root,earlier):
    """Repeat the affected cancellation and success lifecycles on a corrected MSI."""
    root.mkdir(parents=True,exist_ok=False)
    reference=read_json(earlier/'verified.json')
    source_hashes=read_json(earlier/'sources.json')
    for name in source_hashes:
        os.link(earlier/name,root/name)
    state=server.validate_document(read_json(earlier/'neutral.vlogcraft'))
    clip=next(c for t in state['tracks'] for c in t['clips'] if c['id']=='subject')
    clip['managedGrade']=settings(CURVE)
    doc=root/'Confirmation.vlogcraft'
    save(doc,timing.encode(state),server.validate_document)
    state['name']='Other chart'
    other=root/'Other chart.vlogcraft'
    save(other,timing.encode(state),server.validate_document)
    prefs=root/'preferences'
    ProjectHistory(prefs).visit(other)
    with patch.dict(os.environ,{'VLOGCRAFT_PREFERENCES_DIR':str(prefs)}):
        with session(exe,root/'session',offline=True,project_path=doc) as (page,host,_,errors):
            wait_for_startup(page,host.pid)
            count=cancel_rendering(page,host,root)
            measured=timed(page,host,root,'active-authored','hdr10plus-master',switch=other)
            assert not list(root.glob('.vlogcraft_*')) and not errors
    owned=read_json(root/'session/process-ownership.json')
    assert owned['remaining_owned_processes']==owned['job_members_at_cleanup']==0
    for label,authored in [('active-authored-before-author',False),('active-authored',True)]:
        received=inspect_delivery(root/(label+'.mp4'),True,True,authored,root)
        for key in ('video_sha256','encoded_fps','pictures','audio','per_frame','average_maxrgb_codes','max_metadata_error'):
            assert received[key]==reference[label][key],key
    receipts=[]
    for path in root.glob(doc.name+'.data/export-jobs/*/status.json'):
        receipt=read_json(path)
        assert receipt['options']['managedCreativeTransform']=='managed-luminance-v1'
        frozen=read_json(path.with_name('project.json'))
        assert next(c for t in frozen['tracks'] for c in t['clips'] if c['id']=='subject')['managedGrade']==settings(CURVE)
        receipts.append({'job':receipt['job_id'],'status':receipt['status']['status']})
    assert sorted(row['status'] for row in receipts)==['cancelled','done']
    assert all(digest(root/name)==sha for name,sha in source_hashes.items())
    result=dict(receipts=receipts,live_encoders_reaped=count,owned_survivors=0,remaining_scratch=0,
                authored=measured,decoded_match=True,originals_unchanged=True)
    (root/'confirmation.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result),flush=True)


def compare_parent_sdr(root,checkout):
    """Render the identical frozen chart on the clean PR #31 renderer without the new field."""
    parent='a2a7a4387fb3e9968ec3033aa7de2b979017edc6'
    assert subprocess.check_output(['git','rev-parse','HEAD'],cwd=checkout,text=True).strip()==parent
    subprocess.run(['git','diff','--quiet',parent,'--','*.py','web'],check=True,cwd=checkout)
    snapshot,=root.glob('neutral.vlogcraft.data/export-jobs/*/project.json')
    frozen=read_json(snapshot)
    for track in frozen['tracks']:
        for clip in track['clips']:
            clip.pop('managedGrade',None)
    program=("import json,sys; from pathlib import Path; import render_engine; p=Path(sys.argv[1]); "
             "render_engine.render(json.loads((p/'state.json').read_bytes()),p/'parent.mp4',p/'private')")
    with tempfile.TemporaryDirectory(dir=root) as scratch:
        temp=Path(scratch)
        (temp/'state.json').write_text(json.dumps(frozen),encoding='utf-8')
        subprocess.run([sys.executable,'-c',program,temp],cwd=checkout,check=True)
        reference=inspect_delivery(temp/'parent.mp4',False,False,False,root)
    candidate=read_json(root/'verified.json')['neutral-static']
    for key in ('video_sha256','encoded_fps','pictures','audio'):
        assert reference[key]==candidate[key],key
    (root/'parent-parity.json').write_text(json.dumps({key:reference[key] for key in ('video_sha256','pictures','audio')},indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['prepare','neutral','active','verify','cancel','parent-sdr','confirm-hdr'])
    parser.add_argument('folder',type=Path)
    parser.add_argument('--exe',type=Path)
    parser.add_argument('--parent-checkout',type=Path)
    parser.add_argument('--reference',type=Path)
    args=parser.parse_args()
    folder=args.folder.resolve()
    if args.action=='prepare':
        prep(folder)
    elif args.action=='parent-sdr':
        compare_parent_sdr(folder,args.parent_checkout.resolve())
    elif args.action=='confirm-hdr':
        confirm_edited_master(args.exe.resolve(),folder,args.reference.resolve())
    elif args.action=='cancel':
        cancel_only(args.exe.resolve(),folder)
    elif args.action=='verify':
        verify(folder)
    else:
        exports(args.exe.resolve(),folder,args.action=='active')
