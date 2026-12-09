"""Verify ordinary installed mixed-color delivery and recovery with generated originals."""
import argparse
from fractions import Fraction
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from unittest.mock import patch
from xml.etree import ElementTree

import numpy as np
import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'benchmarks')]
from color_management import HLG_REFERENCE, SAMSUNG_LOG
from export_scratch import read_entry
from hdr10plus_bitstream import probe_streams
import mastering_dsp
from original_timeline_audio import encode_aac, render_pcm, verify_aac
from project_history import ProjectHistory, project_key
from project_store import io_path, save
import server
from test_hdr_color import CONTRACT
import timing
from windows_checkpoint_editor import run_media
from windows_grade_editor import compare_picture, decoded, image, ref
from windows_inspector_key_draft import workspace
from windows_managed_color_delivery import SIDE_DATA, digest, metadata_error, read_json
from windows_managed_rgb_delivery import grade_and_library
from windows_project_switcher import close_child, wait_for, window
from windows_recovery import get
from windows_session import session


RATE = Fraction(30000, 1001)
SIZE = (640, 360)
SHOT = 18
PICTURES = 4*SHOT
INSPECT = (5, 23, 35, 40, 60)
PROFILES = {'rec709': 'rec709', 'pq': 'pq2020', 'hlg': HLG_REFERENCE, 'log': SAMSUNG_LOG}
COMPRESSOR = {'thresholdDb': -17, 'ratio': 2, 'attackMs': 10, 'releaseMs': 160,
              'kneeDb': 6, 'makeupDb': 3}


def seconds(frame):
    return float(frame/RATE)


def camera(root, name, codes, metadata, sound=False):
    """Create limited neutral 10-bit patches and preserve the declared stream tags."""
    transfer, primaries, matrix = metadata
    raw = root/(name+'.yuv')
    width, height = 320, 180
    chroma = np.full((height//2, width//2), 512, dtype='<u2').tobytes()
    with raw.open('wb') as out:
        for frame in range(SHOT+8):
            luma = np.repeat(np.array(codes, dtype='<u2')+frame, [106, 108, 106])
            out.write(np.tile(luma, (height, 1)).tobytes()+chroma+chroma)
    path = root/(name+'.mkv')
    source_audio = ['-f', 'lavfi', '-i',
                    'aevalsrc=(.16+.05*sin(2*PI*3*t))*sin(2*PI*550*t)|.13*sin(2*PI*690*t):s=48000'] if sound else []
    tagged = transfer != 'unknown'
    attrs = ['-color_trc', transfer, '-color_primaries', primaries, '-colorspace', matrix] if tagged else []
    filters = 'setsar=1,setparams=range=limited'
    if tagged:
        filters += f':color_primaries={primaries}:color_trc={transfer}:colorspace={matrix}'
    run_media(['ffmpeg', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'yuv420p10le',
               '-s', f'{width}x{height}', '-framerate', str(RATE), '-i', raw, *source_audio,
               '-vf', filters, '-frames:v', str(SHOT+8), '-c:v', 'ffv1', '-level', '3', '-threads', '2',
               '-color_range', 'tv', *attrs, *(['-c:a','pcm_s16le','-t',str(seconds(SHOT+8))] if sound else []), path], root)
    raw.unlink()
    asset = dict(id=name, name=path.name, path=str(path), kind='video', **server.probe(path))
    if tagged:
        actual = (asset['colorTransfer'], asset['colorPrimaries'], asset['colorSpace'])
        assert actual == metadata, (name,actual,metadata)
    return asset


def deep_folder(root, leaf, minimum=216):
    parent = root
    while len(str(parent/leaf)) < minimum:
        needed = max(1,minimum-len(str(parent/leaf))-1)
        parent /= 'Program qualification – original media'[:needed].rstrip()
    parent.mkdir(parents=True, exist_ok=True)
    return parent


def fixture(root):
    rec709 = camera(root, 'rec709', (220,460,685), ('bt709','bt709','bt709'), sound=True)
    pq = camera(root, 'pq', (370,570,715), ('smpte2084','bt2020','bt2020nc'))
    hlg = camera(root, 'hlg', (210,410,580), ('arib-std-b67','bt2020','bt2020nc'))
    log = camera(root, 'log', (300,420,590), ('unknown','unknown','unknown'))
    music = root/'Music bed.wav'
    run_media(['ffmpeg','-v','error','-f','lavfi','-i',
               'aevalsrc=(.15+.04*sin(2*PI*2*t))*sin(2*PI*220*t)+.06*sin(2*PI*330*t)|'
               '.14*sin(2*PI*280*t)+.06*sin(2*PI*4*t)*sin(2*PI*470*t):s=44100:d=3',
               '-c:a','pcm_f32le',music], root)
    bed = dict(id='music', name=music.name, path=str(music), kind='audio', **server.probe(music))
    state = server.default_state()
    state['name'] = 'Mixed profile programme'
    state['assets'] = [rec709, pq, hlg, log, bed]
    grade, state['luts'] = grade_and_library()
    state['output'].update(width=SIZE[0], height=SIZE[1], fps=str(RATE), preset='ultrafast',
                           encoder='libx264', crf=15,
                           color={k:CONTRACT[k] for k in ('version','workingSpace','sdrWhiteNits')}|{'output':'sdr'},
                           mastering={'version':1, 'limiter':{'ceilingDbtp':-1}})
    _, picture, music_track, _ = state['tracks']
    for index, asset in enumerate((rec709, pq, hlg, log)):
        ident = asset['id']
        clip = server.default_clip(asset)
        clip.update(id=ident, position=seconds(index*SHOT), start=seconds(3), end=seconds(3+SHOT),
                    inputColor={'profile': PROFILES[ident], 'range': 'limited', 'pixelAspect': 'square'})
        if ident == 'rec709':
            clip.update(volume=.82, fadeIn=.04, mastering={'version':1, 'compressor':COMPRESSOR})
        if ident == 'hlg':
            clip.update(managedGrade=grade, transitionIn={'kind':'dissolve','from':'pq','frames':4})
        picture['clips'].append(clip)
    bed_clip = server.default_clip(bed)
    bed_clip.update(id='bed', end=seconds(PICTURES), volume=.6, fadeIn=.05, fadeOut=.12,
                    keys={'volume':[dict(time=0,value=.55,mode='linear'),
                                    dict(time=1.2,value=.8,mode='linear')]},
                    mastering={'version':1,'compressor':COMPRESSOR})
    music_track.update(clips=[bed_clip], volume=.8)
    caption = dict(server.default_title(seconds(3)), id='caption', textLayout='caption', text='Łódź 100%',
                   titleAlign='lower', end=seconds(8), fadeIn=0, fadeOut=0, captionBackground=True)
    state['tracks'].insert(0, dict(server.make_track('video',3), role='captions', clips=[caption]))
    doc = deep_folder(root/'project', 'Mixed profile programme.vlogcraft', minimum=241)/'Mixed profile programme.vlogcraft'
    doc.parent.mkdir(parents=True, exist_ok=True)
    other = root/'Other colour project.vlogcraft'
    save(doc, timing.encode(state), server.validate_document)
    empty = server.default_state()
    empty['name'] = other.stem
    save(other, timing.encode(empty), server.validate_document)
    return doc, other


def anchored_document(page):
    return page.evaluate('JSON.stringify([state.tracks,state.output,editingIds(),undoStack,redoStack])')


def technical_profile(page, clip_id):
    page.locator('[data-tab=clip]').click()
    page.evaluate("id=>select(id)",clip_id)
    field = page.locator('#inputColorProfile')
    field.evaluate("""e=>{
      for(let node=e.parentElement;node;node=node.parentElement)if(node.tagName==='DETAILS')node.open=true;
    }""")
    return field


def profile_authoring(page):
    lookup = """async expected=>{
      await flushSave();
      const saved=await request('state');
      const clip=saved.tracks.flatMap(track=>track.clips).find(clip=>clip.id==='hlg');
      return clip.inputColor.profile===expected && clip.inputColor.range==='limited';
    }"""
    field = technical_profile(page,'hlg')
    assert field.input_value()==HLG_REFERENCE
    field.select_option(SAMSUNG_LOG)
    assert page.evaluate(lookup,SAMSUNG_LOG)
    page.locator('#undoBtn').click()
    assert page.evaluate(lookup,HLG_REFERENCE)
    page.locator('#redoBtn').click()
    assert page.evaluate(lookup,SAMSUNG_LOG)
    field = technical_profile(page,'hlg')
    field.select_option(HLG_REFERENCE)
    assert page.evaluate(lookup,HLG_REFERENCE)
    assert technical_profile(page,'log').input_value()==SAMSUNG_LOG


def drafts(page):
    page.evaluate("()=>{seek(atFrame(5));select('caption');}")
    field = page.locator('#graphicText')
    saved = field.input_value()
    before = anchored_document(page)
    field.fill('Temporary caption draft')
    field.evaluate("e=>e.setSelectionRange(2,8,'backward')")
    for name in ('Audio','Color','Edit'):
        workspace(page,name)
    assert field.input_value() == 'Temporary caption draft'
    assert field.evaluate('e=>[e.selectionStart,e.selectionEnd,e.selectionDirection]') == [2,8,'backward']
    assert before == anchored_document(page)
    field.fill(saved)

    page.locator('[data-tab=project]').click()
    before = anchored_document(page)
    page.select_option('#sequenceAspect','custom')
    page.fill('#sequenceWidth','800')
    for name in ('Audio','Color','Edit'):
        workspace(page,name)
    assert page.input_value('#sequenceWidth') == '800' and before == anchored_document(page)
    page.fill('#sequenceWidth',str(SIZE[0]))

    page.locator('[data-tab=clip]').click()
    page.evaluate("()=>{seek(atFrame(40));select('hlg');}")
    before = anchored_document(page)
    page.locator('#gradeOpen').click()
    page.select_option('#managedCurveChannel','master')
    page.fill('#managedCurve100','147')
    page.click('#gradeReturn')
    page.locator('#colorGradeDialog').wait_for(state='detached')
    for name in ('Audio','Edit','Color'):
        workspace(page,name)
    page.click('#colorWorkspaceGrade')
    assert page.input_value('#managedCurve100') == '147'
    page.click('#gradeCancel')
    page.locator('#colorGradeDialog').wait_for(state='detached')
    assert before == anchored_document(page)
    workspace(page,'Edit')


def start(page, doc, target, delivery='render', color=None):
    page.click('#exportBtn')
    page.wait_for_function("!$('startRender').disabled")
    page.select_option('#exportWorkflow', delivery)
    if color:
        page.select_option('#colorOutput', color)
    if color=='hdr10':
        page.locator('#masteringGamut').evaluate("""e=>{
          for(let node=e.parentElement;node;node=node.parentElement)if(node.tagName==='DETAILS')node.open=true;
        }""")
        page.select_option('#masteringGamut','2020')
        page.fill('#maxCLL','1000')
        page.fill('#maxFALL','400')
    page.fill('#exportPath', str(target))
    with page.expect_response(lambda response: response.url.endswith('/api/export')) as submitted:
        page.click('#startRender')
    assert submitted.value.ok, submitted.value.json()
    page.click('#exportModal .dialog-actions [data-close=exportModal]')
    return job_id(doc,target)


def job_id(doc,target):
    catalog = io_path(doc.parent/(doc.name+'.data')/'export-jobs')
    ident, = [status.parent.name for status in catalog.glob('*/status.json')
              if io_path(read_json(status)['destination'])==io_path(target)]
    return ident


def job(page):
    return page.evaluate("request('jobs').then(j=>j.export)")


def terminal_job(page, timeout=180):
    deadline = time.monotonic()+timeout
    while time.monotonic()<deadline:
        status = job(page)
        if status['status']!='rendering':
            return status
        page.wait_for_timeout(80)
    raise TimeoutError('Integrated export failed to reach a terminal state')


def completed(page, target, ident):
    status = terminal_job(page)
    assert status['status']=='done' and io_path(status['path'])==io_path(target) and target.is_file(), (ident,status)
    assert not status.get('cleanupWarning'), status
    return status


def frozen(doc, ident, expected, target):
    receipt = io_path(doc.parent/(doc.name+'.data')/'export-jobs'/ident)
    frozen_path = receipt/'project.json'
    snapshot, status = read_json(frozen_path), read_json(receipt/'status.json')
    assert digest(frozen_path)==status['snapshot_sha256'] and io_path(status['destination'])==io_path(target)
    assert snapshot['assets']==expected['assets'] and snapshot['luts']==expected['luts']
    assert snapshot['output']['mastering']==expected['output']['mastering']
    assert snapshot['tracks']==expected['tracks']
    assert snapshot['output']['color']==expected['output']['color']
    return status['snapshot_sha256']


def live_edit(page):
    page.evaluate('seek(atFrame(40))')
    field = technical_profile(page,'hlg')
    assert field.input_value()==HLG_REFERENCE
    field.select_option('pq2020')
    page.click('#gradeOpen')
    page.select_option('#managedCurveChannel','master')
    page.fill('#managedCurve100','156')
    page.click('#gradeApply')
    page.locator('#colorGradeDialog').wait_for(state='detached')
    page.evaluate('flushSave()')
    assert page.evaluate("sel().clip.inputColor.profile==='pq2020' && sel().clip.managedGrade.rgbCurves.master[1]===156")


def recover_renderer(page, host, doc, errors):
    origin = page.url.rstrip('/')
    endpoint = page._vlogcraft_cdp_endpoint
    automation = page.context.browser.browser_type
    epoch = get(origin,'desktop/recovery')['epoch']
    page.evaluate("""() => {
      snapshot();state.name='Durable integrated recovery draft';save();
      clearTimeout(saveTimer);saveTimer=null;
      return recoverySettled();
    }""")
    assert read_json(io_path(doc))['name']!='Durable integrated recovery draft'
    owned = []
    for child in psutil.Process(host.pid).children(recursive=True):
        try:
            if child.name().lower()=='msedgewebview2.exe' and '--type=renderer' in child.cmdline():
                owned.append(child)
        except psutil.NoSuchProcess:
            continue
    assert len(owned)==1, owned
    page._vlogcraft_intentional_detach=True
    owned[0].terminate()

    def recovered():
        status = get(origin,'desktop/recovery')
        return status['epoch']>epoch and status['phase']=='ready'
    wait_for(recovered)
    observer = automation.connect_over_cdp(endpoint,no_defaults=True)
    restored = next(p for p in observer.contexts[0].pages if p.url.startswith(origin))
    restored.on('pageerror', lambda error: errors.append(str(error)))
    assert restored.evaluate("state.name==='Durable integrated recovery draft' && !isPlaying && undoStack.length>0")
    restored.evaluate('restoreHistory(undoStack,redoStack)')
    assert restored.evaluate("state.name==='Mixed profile programme'")
    restored.evaluate('restoreHistory(redoStack,undoStack)')
    assert restored.evaluate("state.name==='Durable integrated recovery draft'")
    restored.evaluate('flushSave()')
    return restored


def cancel(page, doc, dest):
    sentinel = b'pre-existing destination must survive cancelled replacement'
    dest.write_bytes(sentinel)
    response = page.evaluate("path=>request('export','POST',{path,overwrite:true})", str(dest))
    assert response['started']
    deadline = time.monotonic()+30
    while time.monotonic()<deadline:
        status = job(page)
        assert status['status']=='rendering', status
        if status.get('stage')=='video':
            break
        page.wait_for_timeout(20)
    else:
        raise TimeoutError('Cancellation fixture did not reach video rendering')
    assert page.evaluate("request('job/cancel','POST',{job:'export'})")['cancelRequested']
    terminal = terminal_job(page)
    assert terminal['status']=='cancelled' and not terminal.get('cleanupWarning'), terminal
    assert dest.read_bytes()==sentinel
    return job_id(doc,dest)


def fail_worker(page, host, doc, dest):
    response = page.evaluate("path=>request('export','POST',{path})", str(dest))
    assert response['started']
    deadline = time.monotonic()+30
    worker = None
    scratch = None
    catalog = io_path(doc.parent/(doc.name+'.data')/'export-ownership')
    while time.monotonic()<deadline and worker is None:
        status = job(page)
        assert status['status']=='rendering', status
        if status.get('stage')=='video':
            active = {io_path(folder) for entry in catalog.glob('*.json') if (folder := read_entry(entry))}
            for child in psutil.Process(host.pid).children(recursive=True):
                try:
                    if child.name().lower()!='ffmpeg.exe':
                        continue
                    command = child.cmdline()
                    output_dir = io_path(Path(command[-1]).parent)
                    if '-c:v' in command and output_dir in active:
                        worker = child
                        scratch = output_dir
                        break
                except psutil.NoSuchProcess:
                    continue
        if worker is None:
            page.wait_for_timeout(20)
    if worker is None:
        raise TimeoutError('No owned video encoder reached the failure fixture')
    worker.terminate()
    worker.wait(timeout=5)
    terminal = terminal_job(page)
    assert terminal['status']=='error' and not terminal.get('cleanupWarning'), terminal
    assert not dest.exists() and not io_path(scratch).exists()
    return job_id(doc,dest)


def delivery(path, mode, root, pcm):
    video, audio = probe_streams(path)['streams']
    hdr = mode!='sdr'
    expected = ('hevc','yuv420p10le','smpte2084','bt2020','bt2020nc','tv') if hdr else (
        'h264','yuv420p','bt709','bt709','bt709','tv')
    assert tuple(video[k] for k in ('codec_name','pix_fmt','color_transfer','color_primaries','color_space',
                                    'color_range'))==expected
    assert (video['width'],video['height'])==SIZE and Fraction(video['avg_frame_rate'])==RATE
    if hdr:
        assert (video['profile'],video['codec_tag_string'])==('Main 10','hvc1')
    xml = ElementTree.fromstring(subprocess.check_output(
        ['ffprobe','-v','error','-select_streams','v:0','-show_frames','-of','xml',path]))
    frames = xml.findall('./frames/frame')
    assert len(frames)==int(video['nb_frames'])==PICTURES
    assert [Fraction(f.get('pts'))*Fraction(video['time_base']) for f in frames]==[i/RATE for i in range(PICTURES)]
    assert all(Fraction(f.get('duration'))*Fraction(video['time_base'])==1/RATE for f in frames)
    side = lambda frame, kind: [node for node in frame.findall('./side_data_list/side_data') if
                               (node.get('type') or node.get('side_data_type'))==kind]
    if hdr:
        display, = side(frames[0], 'Mastering display metadata')
        expected_display = dict(max_luminance=1000,min_luminance=Fraction('.005'),
                                red_x=Fraction('.708'),red_y=Fraction('.292'),
                                green_x=Fraction('.170'),green_y=Fraction('.797'),
                                blue_x=Fraction('.131'),blue_y=Fraction('.046'),
                                white_point_x=Fraction('.3127'),white_point_y=Fraction('.329'))
        tags = {entry.get('key'):Fraction(entry.get('value')) for entry in display.findall('side_datum')
                if entry.get('key') in expected_display}
        assert tags==expected_display
        light, = side(frames[0], 'Content light level metadata')
        tags = {entry.get('key'):entry.get('value') for entry in light.findall('side_datum')}
        assert (tags['max_content'],tags['max_average'])==('1000','400')
    raw = subprocess.check_output(['ffmpeg','-v','error','-i',path,'-map','0:v:0','-pix_fmt',expected[1],
                                   '-fps_mode','passthrough','-f','rawvideo','-'])
    luma_size = SIZE[0]*SIZE[1]
    decoded_pictures = np.frombuffer(raw, '<u2' if hdr else 'u1').reshape(PICTURES, luma_size*3//2)
    records = [side(frame, SIDE_DATA) for frame in frames]
    assert all(len(row)==int(mode=='hdr10plus') for row in records)
    errors = []
    if mode=='hdr10plus':
        assert np.all(decoded_pictures[:,luma_size:]==512)
        for picture, (record,) in zip(decoded_pictures, records, strict=True):
            error, _ = metadata_error(record, np.bincount(picture[:luma_size],minlength=1024))
            errors.append(int(error))
    audio_receipt = verify_aac(path,audio,timing.sample_at(PICTURES,RATE),root/(mode+'.wav'),run_media,lambda:False)
    assert audio_receipt['decoded_pcm_sha256']==pcm['decoded_pcm_sha256']
    return dict(pictures=len(frames), rate=str(RATE), audio=audio_receipt, picture_sha256=sha256(raw).hexdigest(),
                output_sha256=digest(path), hdr10plus_records=len(errors), max_statistic_error=max(errors,default=None),
                true_peak=mastering_dsp.verify_peak(path,-1))


def run(exe, results):
    results = results.resolve()
    results.mkdir(parents=True, exist_ok=False)
    doc, other = fixture(results)
    original = server.validate_document(read_json(io_path(doc)))
    initial = {asset['path']: digest(Path(asset['path'])) for asset in original['assets']}
    targets = deep_folder(results/'delivery', 'Authored software master.mp4', minimum=245)
    sdr, hdr, authored = (targets/(label+'.mp4') for label in ('SDR', 'HDR10', 'Authored software master'))
    report = dict(generated_profiles=PROFILES, sequence_frames=PICTURES, rate=str(RATE),
                  project_path_length=len(str(doc)), destination_path_length=len(str(authored)))
    output = results/'programme.json'

    def record():
        output.write_text(json.dumps(report,indent=2)+'\n', encoding='utf8')

    prefs = results/'preferences'
    ProjectHistory(prefs).visit(other)
    webview_profile = prefs/'webview-profiles'/project_key(doc)
    with patch.dict(os.environ, {'VLOGCRAFT_PREFERENCES_DIR': str(prefs)}):
        with session(exe,results/'editing',project_path=doc,offline=True) as (page,host,_,errors):
            page.set_default_timeout(25000)
            page.wait_for_function("$('programPreviewStatus').dataset.state==='ready'",timeout=60000)
            assert (webview_profile/'EBWebView').is_dir()
            profile_created = webview_profile.stat().st_ctime_ns
            report['deep_webview_profile'] = 'Project-specific persistent profile in isolated editor preferences'
            profile_authoring(page)
            report['technical_color_controls'] = 'HLG and Samsung Log both committed; Undo and Redo preserved the explicit profiles'
            drafts(page)
            report['workspace_drafts'] = ['caption text and selection', 'canvas dimensions', 'managed master curve']
            references = {frame: image(ref(page, frame)) for frame in INSPECT}
            record()
            report['sdr_job'] = start(page,doc,sdr)
            completed(page,sdr,report['sdr_job'])
            record()
            report['hdr10_job'] = start(page,doc,hdr,color='hdr10')
            completed(page,hdr,report['hdr10_job'])
            frozen_state = server.validate_document(read_json(io_path(doc)))
            # Freeze a fresh HDR10+ job before changing both the source interpretation and the grade.
            report['hdr10plus_job'] = start(page,doc,authored,'hdr10plus-master')
            assert job(page)['status']=='rendering'
            live_edit(page)
            assert job(page)['status']=='rendering'
            page.click('#projectMenu')
            page.get_by_role('button',name='Open '+other.stem,exact=True).click()
            try:
                wait_for(lambda: window(other))
                report['switched_during_export'] = job(page)['status']=='rendering'
                assert report['switched_during_export']
            finally:
                close_child(other)
            report['observed_active_before_renderer_failure'] = job(page)['status']=='rendering'
            page = recover_renderer(page,host,doc,errors)
            completed(page,authored,report['hdr10plus_job'])
            report['frozen_sha256'] = frozen(doc,report['hdr10plus_job'],frozen_state,authored)
            report['renderer_recovery'] = 'durable paused draft with Undo and Redo'
            record()
            report['cancelled_job'] = cancel(page,doc,targets/'Cancelled replacement.mp4')
            report['worker_failure_job'] = fail_worker(page,host,doc,targets/'Terminated encoder.mp4')
            record()
            assert not errors, errors
        with session(exe,results/'reopen',project_path=doc,offline=True) as (page,_,__,errors):
            assert webview_profile.stat().st_ctime_ns==profile_created
            assert page.evaluate("""() => {
              const clips=state.tracks.flatMap(track=>track.clips);
              const pick=id=>clips.find(clip=>clip.id===id);
              return state.name==='Durable integrated recovery draft' &&
                pick('hlg').inputColor.profile==='pq2020' && pick('hlg').managedGrade.rgbCurves.master[1]===156 &&
                pick('log').inputColor.profile==='samsung-log-2025-v1' && pick('caption').text==='Łódź 100%' &&
                pick('hlg').transitionIn.from==='pq';
            }""")
            assert not errors, errors
    report['save_and_reopen'] = True
    assert not list(targets.glob('.vlogcraft_*'))
    assert not list(io_path(doc.parent/(doc.name+'.data')/'export-ownership').iterdir())
    assert {path: digest(Path(path)) for path in initial}==initial
    for folder in ('editing','reopen'):
        receipt = read_json(results/folder/'process-ownership.json')
        assert receipt['remaining_owned_processes']==receipt['job_members_at_cleanup']==0, receipt
    report['owned_job_and_output_cleanup'] = True
    record()
    report['sdr_preview_compare'] = {frame: compare_picture(decoded(sdr,frame,SIZE),reference)
                                     for frame,reference in references.items()}
    pcm = results/'original-programme.wav'
    report['original_audio'] = render_pcm(original,0,PICTURES,pcm,results,run_media,lambda:False)
    aac = results/'original-aac.mp4'
    encode_aac(pcm,aac,run_media,results)
    control, = probe_streams(aac)['streams']
    reported_pcm = verify_aac(aac,control,timing.sample_at(PICTURES,RATE),results/'original-decoded.wav',
                              run_media,lambda:False)
    report['deliveries'] = {}
    for mode, path in [('sdr',sdr),('hdr10',hdr),('hdr10plus',authored)]:
        report['deliveries'][mode] = delivery(path,mode,results,reported_pcm)
        record()
    assert report['deliveries']['hdr10']['picture_sha256']==report['deliveries']['hdr10plus']['picture_sha256']
    report['hdr10_and_frozen_hdr10plus_decode_identically'] = True
    record()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe', type=Path)
    parser.add_argument('results', type=Path)
    args = parser.parse_args()
    run(args.exe, args.results)
