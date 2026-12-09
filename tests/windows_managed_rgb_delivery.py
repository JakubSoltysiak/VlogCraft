"""Installed managed RGB chart exports, camera smoke and matched short UHD controls.

Use the charts from windows_managed_color_delivery.py prepare. Qualify against
independent code values and decoded-pixel metadata statistics from that suite.
"""
import argparse
import ctypes
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from unittest.mock import patch
from xml.etree import ElementTree

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'benchmarks')]
import grading
import timing
from test_managed_grade_render import curve_reference, decoded_input, output_codes, pq_nits, source_asset
from windows_grade_editor import composited, decoded, image, ref
from windows_managed_color_delivery import (CURVE, SIDE_DATA, exports, read_json, session, start,
                                            timed, verify, wait_export, wait_for_startup)
from windows_managed_color_camera import measure

MASTER = [24, 125, 370]
COMPONENT = [16, 95, 420]
STRENGTH = .5
from managed_grade import RGB_IMPLEMENTATION as TRANSFORM


def grade_and_library():
    # The cyclic cross-channel transform preserves the neutral axis of the UHD
    # statistics chart. The asymmetric color sources exercise channel mixing.
    rows = []
    for b in (0, 1):
        for g in (0, 1):
            for r in (0, 1):
                point = np.array([r, g, b])
                result = .875 * point + .125 * np.roll(point, -1) + .015625
                rows.append(' '.join(str(v) for v in result))
    ident, entry = grading.import_cube('LUT_3D_SIZE 2\n'+'\n'.join(rows), 'Linear cyclic lift.cube')
    return {
        'version': 2, 'enabled': True, 'luminanceCurveNits': list(CURVE),
        'rgbCurves': {'master': MASTER, **{c:COMPONENT for c in ('red', 'green', 'blue')}},
        'lut': {'id': ident, 'enabled': True, 'strength': STRENGTH, 'interpretation':'linear-rec2020-1000-v1'},
    }, {ident:entry}


def expected_rgb(source):
    rgb = curve_reference(source, CURVE)
    for points in (MASTER, COMPONENT):
        nits = np.abs(rgb)*100
        out = np.interp(nits, [0,18,100,400,1000], [0,*points,1000])
        rgb = np.copysign(np.where(nits >= 1000, nits, out)/100, rgb)
    q = np.clip(rgb/10, 0, 1)
    # This fixture is affine; the interpolated result has a closed form.
    lut = .875*q + .125*np.roll(q, -1, axis=-1) + .015625
    return rgb + 10*STRENGTH*(lut-q)


def write_chart(root, document, mode, frames=None):
    state = timing.decode(read_json(root/'neutral.vlogcraft'))
    subject = next(c for t in state['tracks'] for c in t['clips'] if c['id']=='subject')
    if mode=='combined':
        subject['managedGrade'], state['luts'] = grade_and_library()
    elif mode=='sharp':
        # One component has a narrow high-gradient transition. Other channels
        # are exact identities at the stored nodes. This exercises the FP64 path.
        n=65
        axis=np.linspace(0,1,n)
        rows=(f'{r:.9g} {g:.9g} {(.05 if b < .25 else .9):.9g}' for b in axis for g in axis for r in axis)
        ident,entry=grading.import_cube('LUT_3D_SIZE 65\n'+'\n'.join(rows),'Linear blue split.cube')
        grade,_=grade_and_library()
        grade['lut']['id']=ident
        subject['managedGrade']=grade
        state['luts']={ident:entry}
    elif mode=='v1':
        subject['managedGrade']['enabled'] = True
    else:
        del subject['managedGrade']
    if frames:
        end = float(frames/timing.rate(state['output']['fps']))
        for track in state['tracks']:
            for clip in track['clips']:
                clip['end'] = min(clip['end'], end)
    document.write_text(json.dumps(timing.encode(state)), encoding='utf8')
    return state


def power_line():
    # SYSTEM_POWER_STATUS starts with the AC line byte (0 offline, 1 online).
    status = ctypes.create_string_buffer(12)
    if not ctypes.windll.kernel32.GetSystemPowerStatus(status):
        raise ctypes.WinError()
    return {0:'battery', 1:'AC'}.get(status.raw[0], 'unknown')


def measure_short(exe, charts, dest, modes):
    """Cold private project/cache per trial on the same six-picture UHD60 edit."""
    dest.mkdir(parents=True, exist_ok=False)
    results = []
    for trial, mode in enumerate(modes):
        folder = dest/f'{trial+1}-{mode}'
        folder.mkdir()
        doc = folder/'Short UHD.vlogcraft'
        power_before = power_line()
        begin = time.perf_counter()
        state=write_chart(charts/'hdr', doc, mode, frames=6)
        project_prep = time.perf_counter()-begin
        with patch.dict(os.environ, {'VLOGCRAFT_PREFERENCES_DIR':str(folder/'prefs')}):
            with session(exe,folder/'session',offline=True,project_path=doc) as (page,host,_,errors):
                wait_for_startup(page,host.pid)
                start=time.perf_counter()
                reference=image(ref(page,2))
                paused=time.perf_counter()-start
                start=time.perf_counter()
                first=composited(page,2,folder/'preview.mp4')
                preview_seconds=time.perf_counter()-start
                result=timed(page,host,folder,'short','render')
                assert not errors,errors
        assert not list(folder.glob('.vlogcraft_*')), 'Completed grade export left job scratch'
        width,height=reference.shape[1],reference.shape[0]
        preview=decoded(folder/'preview.mp4',2-first,(width,height))
        # The HDR output is PQ. Only the SDR Reference and Composited RGB are comparable.
        difference=np.abs(reference.astype(float)-preview)
        assert np.mean(difference)<7, float(np.mean(difference))
        pixels=subprocess.check_output(['ffmpeg','-v','error','-i',str(folder/'short.mp4'),'-map','0:v:0',
                          '-pix_fmt','yuv420p10le','-fps_mode','passthrough','-f','hash','-hash','sha256','-'])
        ownership=read_json(folder/'session/process-ownership.json')
        assert ownership['remaining_owned_processes']==ownership['job_members_at_cleanup']==0
        import hdr_render
        from tempfile import TemporaryDirectory
        with TemporaryDirectory(dir=folder) as temp:
            scratch=Path(temp)
            begin=time.perf_counter()
            hdr_render.command(state,0,1/60,scratch/'stage.mp4',scratch)
            graph_seconds=time.perf_counter()-begin
            graph=(scratch/'hdr_graph_stage.txt').read_text(encoding='utf8')
            precision='atlas' if 'movie=lut_' in graph else 'lut3d' if 'lut3d=' in graph else 'axis-linear' if 'st(1,clip(ld(0),0,10)' in graph else 'none'
            if mode=='sharp':
                assert precision=='axis-linear'
        row=dict(trial=trial+1,mode=mode,frames=6,paused_seconds=paused,preview_seconds=preview_seconds,
                 power_start=power_before,power_end=power_line(),fixture_prepare_seconds=project_prep,
                 source_graph_prepare_seconds=graph_seconds,lut_evaluator=precision,
                 preview_mae_rgb8=float(np.mean(difference)),reference_size=[width,height],
                 decoded_video_sha256=pixels.decode('ascii').strip().split('=')[-1],
                 reference_sha256=hashlib.sha256(reference.tobytes()).hexdigest(),**result)
        results.append(row)
        (dest/'timings.json').write_text(json.dumps(results,indent=2))
        print(json.dumps(row),flush=True)


def color_metadata(path):
    """Read each decoded picture and independently reduce its RGB samples per ST 2094-40."""
    stream = json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0',
                         '-show_streams','-of','json',path]))['streams'][0]
    width,height=stream['width'],stream['height']
    frames=ElementTree.fromstring(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0',
                                              '-show_frames','-of','xml',path])).findall('./frames/frame')
    matrix=('zscale=agamma=0:pin=2020:tin=smpte2084:min=2020_ncl:rin=limited:'
            'p=2020:t=smpte2084:m=gbr:r=full:filter=bilinear,format=gbrp16le')
    raw=subprocess.check_output(['ffmpeg','-v','error','-i',path,'-map','0:v:0','-vf',matrix,
                                 '-pix_fmt','gbrp16le','-fps_mode','passthrough','-f','rawvideo','-'])
    pictures=np.frombuffer(raw,'<u2').reshape(len(frames),3,height,width)
    maxima, errors, averages = [], [], []
    for i,(frame,picture) in enumerate(zip(frames,pictures,strict=True)):
        assert int(frame.get('pts'))*Fraction(stream['time_base'])==Fraction(i,24)
        records=[item for item in frame.findall('./side_data_list/side_data') if
                 item.get('side_data_type')==SIDE_DATA or item.get('type')==SIDE_DATA]
        record,=records
        items={}
        for d in record.findall('side_datum'):
            items.setdefault(d.get('key'),[]).append(d.get('value'))
        assert items['application version']==['1'] and items['num_windows']==['1']
        assert list(map(Fraction,items['targeted_system_display_maximum_luminance']))==[0]
        rgb=picture[[2,0,1]].astype(np.float64)/65535
        nits=pq_nits(rgb)*10
        ordered=np.sort(nits.max(axis=0),axis=None)
        peaks=np.rint(nits.reshape(3,-1).max(axis=1)).astype(int)
        reference=[*peaks,round(ordered.mean())]
        values=[*items['maxscl'],*items['average_maxrgb'],*items['distribution_maxrgb_percentile']]
        percentages=list(map(int,items['distribution_maxrgb_percentage']))
        assert percentages==[1,5,10,25,50,75,90,95,99]
        for p in percentages:
            rank=(len(ordered)*(9998 if p==99 else 100*p)+9999)//10000
            reference.append(0 if p==5 else 255 if p==10 else round(ordered[rank-1]))
        delta=np.abs([round(Fraction(v)*100000)-ref for v,ref in zip(values,reference,strict=True)])
        assert np.max(delta)<=2,(i,values,reference)
        maxima.append(peaks.tolist())
        averages.append(reference[3])
        errors.append(int(np.max(delta)))
    assert len(frames)==12 and len(set(averages[4:8]))==4
    return dict(records=len(frames),max_statistic_error=max(errors),rgb_maxscl=maxima,average_maxrgb=averages)


def transition(exe, root):
    """Check all four dissolve endpoints/mixes at the installed software export boundary."""
    from project_store import save
    from test_hdr_color import project
    import server
    root.mkdir(parents=True,exist_ok=False)
    left_codes, right_codes = (500,459,512), (641,512,578)
    left = source_asset(root,'outgoing',left_codes)
    right = source_asset(root,'incoming',right_codes)
    state = project([left],128,72)
    rate=24
    state['output'].update(fps=str(rate),preset='ultrafast',crf=15,encoder='libx265')
    grade, state['luts'] = grade_and_library()
    state['assets'].append(right)
    outgoing=state['tracks'][0]['clips'][0]
    outgoing.update(id='left',end=6/rate,managedGrade=grade)
    incoming=server.default_clip(right,6/rate)
    incoming.update(id='right',start=4/rate,end=10/rate,
                    transitionIn={'kind':'dissolve','from':'left','frames':4})
    state['tracks'][0]['clips'].append(incoming)
    document=root/'Dissolve.vlogcraft'
    save(document,timing.encode(state),server.validate_document)
    with patch.dict(os.environ,{'VLOGCRAFT_PREFERENCES_DIR':str(root/'prefs')}):
        with session(exe,root/'session',offline=True,project_path=document) as (page,host,_,errors):
            wait_for_startup(page,host.pid)
            measured=timed(page,host,root,'dissolve','render')
            authored=root/'dissolve-authored.mp4'
            start(page,authored,'hdr10plus-master')
            status=wait_export(page,authored)
            assert status['status']=='done',status
            assert not errors,errors
    assert not list(root.glob('.vlogcraft_*')), 'Completed graded dissolve left job scratch'
    result=root/'dissolve.mp4'
    probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries',
                      'stream=width,height,time_base,avg_frame_rate:frame=pts','-of','json',result]))
    stream,=probe['streams']
    assert Fraction(stream['avg_frame_rate'])==rate and [int(f['pts'])*Fraction(stream['time_base'])
                   for f in probe['frames']]==[Fraction(i,rate) for i in range(12)]
    a=expected_rgb(decoded_input(left_codes,hdr=True))
    b=decoded_input(right_codes,hdr=True)
    pixels=np.frombuffer(subprocess.check_output(['ffmpeg','-v','error','-i',result,'-map','0:v:0',
                         '-pix_fmt','yuv420p10le','-fps_mode','passthrough','-f','rawvideo','-']),dtype='<u2')
    h,w=stream['height'],stream['width']
    differences=[]
    for i,frame in enumerate(pixels.reshape(12,-1)):
        ratio=np.clip((i-4)/3,0,1)
        expected=output_codes((1-ratio)*a+ratio*b,hdr=True)
        sampled=[frame[h//2*w+w//2],frame[w*h+h//4*(w//2)+w//4],frame[w*h*5//4+h//4*(w//2)+w//4]]
        error=float(np.abs(np.array(sampled)-expected).max())
        assert error<=4,(i,sampled,expected)
        differences.append(error)
    assert read_json(root/'session/process-ownership.json')['remaining_owned_processes']==0
    (root/'verified.json').write_text(json.dumps(dict(**measured,pictures=12,rate=24,transition=[4,8],
                                                       max_code_error=max(differences),per_frame=differences,
                                                       hdr10plus=color_metadata(authored)),indent=2))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['prepare','neutral','combined','verify','short','camera','transition'])
    parser.add_argument('folder',type=Path)
    parser.add_argument('--exe',type=Path)
    parser.add_argument('--results',type=Path)
    parser.add_argument('--original',type=Path)
    parser.add_argument('--modes',nargs='+',choices=['neutral','v1','combined','sharp'])
    args=parser.parse_args()
    folder=args.folder.resolve()
    grade,library=grade_and_library()
    if args.action=='prepare':
        for name in ('sdr','hdr'):
            write_chart(folder/name,folder/name/'active.vlogcraft','combined')
    elif args.action=='verify':
        verify(folder,reference_grade=expected_rgb)
    elif args.action=='transition':
        transition(args.exe.resolve(),folder)
    elif args.action=='camera':
        measure(args.exe.resolve(),args.original.resolve(),folder,grade=grade,library=library)
    elif args.action=='short':
        measure_short(args.exe.resolve(),folder,args.results.resolve(),args.modes)
    else:
        exports(args.exe.resolve(),folder,args.action=='combined',expected_grade=grade,transform=TRANSFORM)


if __name__=='__main__':
    main()
