"""Use the installed editor's Export, Cancel and Resume controls on a disposable project."""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from unittest.mock import patch
import wave

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'benchmarks'), str(ROOT/'tests')]
from benchmarks.phase3a_checkpoint_job import verify
from project_store import save
from test_hdr_color import project
from windows_native_project_export import digest, wait_until_done
from windows_session import session
import server
import timing


def record_cancel_control(page, path, stage, segment):
    observation = page.evaluate("""() => {
        const dialog = document.getElementById('exportModal');
        const cancel = document.getElementById('cancelRender');
        const rect = cancel.getBoundingClientRect();
        return {dialogHidden: dialog.hidden, buttonHidden: cancel.hidden, disabled: cancel.disabled,
            width: rect.width, height: rect.height, display: getComputedStyle(cancel).display,
            visibility: document.visibilityState, focused: document.hasFocus()};
    }""")
    with path.open('a', encoding='utf8') as stream:
        stream.write(json.dumps(dict(stage=stage, segment=segment, control=observation)) + '\n')


def exercise(exe, results, camera_project=None, pool=2, raster_overlap=False):
    results = results.resolve()
    results.mkdir(parents=True, exist_ok=False)
    document = results/'qualification.vlogcraft'
    target = results/'bounded-master.mp4'
    if camera_project:
        original = camera_project.resolve(strict=True)
        assert digest(original).hex() == 'b5249d117fcfde6b3191fee7b9311c06769b814fb3fba34eb021b41cb5937c7e'
        shutil.copyfile(original, document)
        first, last = 57694, 57821
    else:
        original = results/'image.png'
        Image.new('RGB', (160,90), '#426788').save(original)
        asset = dict(id='still', kind='image', path=str(original), name='Still', **server.probe(original))
        state = project([asset], width=3840, height=2160)
        state['output'].update(fps=60, crf=20, bitrate=60, preset='slow')
        state['tracks'][0]['clips'][0].update(end=.2, contrast=1.15)
        save(document, timing.encode(state), server.validate_document)
        first, last = 0, 12
    original_sha = digest(original)
    with session(exe, results/'first', offline=True, project_path=document) as (page, _, _, errors):
        def admit_bounded(route):
            payload = route.request.post_data_json
            if (payload.get('frameRange') == [first,last] and payload.get('checkpointExport') is True
                    and payload.get('checkpointX265Pool') == pool and Path(payload['path']) == target
                    and payload.get('checkpointRasterOverlap', False) is raster_overlap):
                route.continue_()
            else:
                route.abort()
        page.route('**/api/export', admit_bounded)
        page.click('#exportBtn')
        page.wait_for_function("!$('startRender').disabled")
        page.select_option('#exportWorkflow', 'hdr10plus-master')
        page.check('#checkpointExport')
        assert page.input_value('#checkpointPool') == '2'
        page.select_option('#checkpointPool', str(pool))
        if page.locator('#checkpointRasterOverlap').count():
            assert not page.is_checked('#checkpointRasterOverlap')
        if raster_overlap:
            page.check('#checkpointRasterOverlap')
        page.check('#checkpointRange')
        page.fill('#checkpointFirst', str(first))
        page.fill('#checkpointLast', str(last-1))
        page.fill('#exportPath', str(target))
        with page.expect_response(lambda r:r.url.endswith('/api/export')) as reply:
            page.click('#startRender')
        assert reply.value.ok, reply.value.json()
        job = reply.value.json()['jobId']
        if camera_project:
            deadline = time.monotonic()+1800
            previous = None
            while time.monotonic() < deadline:
                status = page.evaluate("request('jobs')")['export']
                assert status['status'] == 'rendering', status.get('error')
                stage = (status.get('stage'), status.get('segment'))
                if stage != previous:
                    record_cancel_control(page, results/'cancel-control.jsonl', *stage)
                    previous = stage
                if status.get('segment') == 2 and status.get('stage') == 'checkpoint-repair':
                    break
                time.sleep(.3)
            else:
                raise TimeoutError('The second original camera repair never became active')
        with page.expect_response(lambda r:r.url.endswith('/api/job/cancel')) as cancel:
            page.click('#cancelRender')
        assert cancel.value.json()['cancelRequested']
        assert wait_until_done(page)['status'] == 'cancelled'
        assert not target.exists() and not errors
    with session(exe, results/'reopen', offline=True, project_path=document) as (page, _, _, errors):
        page.click('#exportBtn')
        page.wait_for_selector('#resumeRender', state='visible')
        with page.expect_response(lambda r:r.url.endswith('/api/export/resume')) as resumed:
            page.click('#resumeRender')
        response = resumed.value
        assert response.ok, (response.status, response.text())
        assert response.request.post_data_json['jobId'] == job
        resumed_job = response.json()['jobId']
        outcome = wait_until_done(page, timeout=360)
        assert outcome['jobId'] == resumed_job
        assert outcome['status'] == 'done', outcome.get('error')
        assert outcome['verifiedFrames'] == last-first and outcome['verifiedAudioSamples'] == (last-first)*800
        if camera_project:
            assert outcome['reusedCheckpoints'] == 1 and outcome['repairedCheckpoints'] == 2
        assert not errors
    proof = verify(document.with_name(document.name+'.data'), target)
    assert proof['checkpointX265Pool'] == pool
    assert proof.get('checkpointRasterOverlap', False) is raster_overlap
    if raster_overlap:
        overlapped = proof['rasterOverlapCheckpoints']
        assert (overlapped > 0) == bool(camera_project)
    assert proof['verifiedHdr10PlusFrames'] == last-first and digest(original) == original_sha
    row = {'function':'installed UI cancel, fresh-process resume and verified export',
           'range':[first,last], 'samples_per_channel':(last-first)*800, 'sha256':digest(target).hex(),
           'minimum_psnr_db':outcome['minimumRawPsnrDb'], 'reused':outcome['reusedCheckpoints'],
           'repaired':outcome['repairedCheckpoints'], 'original_unchanged':True, 'x265_pool':pool,
           **({'overlapped':proof['rasterOverlapCheckpoints'], 'sequential':proof['rasterOverlapSequentialCheckpoints']}
              if raster_overlap else {})}
    (results/'ui-export.json').write_text(json.dumps(row, indent=2)+'\n')
    print(json.dumps(row))


def run_media(command, cwd):
    result = subprocess.run(command, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                            timeout=120)
    if result.returncode:
        raise RuntimeError(result.stderr.decode('utf-8', 'replace'))


def mastering_fixture(results):
    """Generate two short UHD scenes and one uninterrupted stereo source."""
    original = results/'source.png'
    audio = results/'source.wav'
    Image.new('RGB', (160, 90), '#426788').save(original)
    run_media(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
               'aevalsrc=.82*sin(PI*n/2+PI/4)+.12*sin(2*PI*440*t)|.25*sin(2*PI*330*t):s=44100:d=0.4',
               '-c:a', 'pcm_f32le', str(audio)], results)
    still = dict(id='still', kind='image', path=str(original), name='Synthetic still', **server.probe(original))
    soundtrack = dict(id='soundtrack', kind='audio', path=str(audio), name='Synthetic tone', **server.probe(audio))
    state = project([still], width=3840, height=2160)
    state['name'] = 'Mastered HDR'
    state['assets'].append(soundtrack)
    state['output'].update(fps=60, crf=20, bitrate=60, preset='slow',
                           mastering={'version': 1, 'limiter': {'ceilingDbtp': -1}})
    video = state['tracks'][0]
    original_clip = video['clips'][0]
    original_clip.update(end=.2, contrast=1.15)
    next_clip = server.default_clip(still, position=.2)
    next_clip.update(end=.2, contrast=1.11)
    video['clips'].append(next_clip)
    clip = server.default_clip(soundtrack)
    clip.update(end=.4, fadeOut=.02, volume=.93,
                keys={'volume': [{'time': 0, 'value': .93, 'mode': 'linear'},
                                 {'time': .3, 'value': .85, 'mode': 'hold'}]},
                mastering={'version': 1, 'compressor': {'thresholdDb': -17, 'ratio': 2,
                           'attackMs': 10, 'releaseMs': 160, 'kneeDb': 6, 'makeupDb': 6}})
    track = next(item for item in server.default_state()['tracks'] if item['type'] == 'audio')
    track['clips'] = [clip]
    state['tracks'].append(track)
    return state, (original, audio)


def checkpoint_control(page, target, first, last):
    def bounded(route):
        body = route.request.post_data_json
        if (body.get('checkpointExport') is True and body.get('frameRange') == [first, last]
                and Path(body['path']) == target):
            route.continue_()
        else:
            route.abort()

    page.route('**/api/export', bounded)
    page.click('#exportBtn')
    page.wait_for_function("!$('startRender').disabled")
    page.select_option('#exportWorkflow', 'hdr10plus-master')
    page.check('#checkpointExport')
    page.check('#checkpointRange')
    page.fill('#checkpointFirst', str(first))
    page.fill('#checkpointLast', str(last-1))
    page.fill('#exportPath', str(target))
    with page.expect_response(lambda response: response.url.endswith('/api/export')) as submitted:
        page.click('#startRender')
    assert submitted.value.ok, submitted.value.json()
    return submitted.value.json()['jobId']


def caption_delivery_pixels(path):
    """Each frame's uniform source provides its own luma reference across PQ and SDR."""
    import numpy as np
    raw = subprocess.check_output(['ffmpeg','-v','error','-i',str(path),'-map','0:v:0',
                                   '-vf','scale=320:180,format=gray','-f','rawvideo','-'])
    frames = np.frombuffer(raw, np.uint8).reshape(-1,180,320).astype(np.int16)
    masks = []
    for frame in frames:
        reference = np.median(frame[:, 12:28], axis=1)
        masks.append(abs(frame - reference[:,None]) > 12)
    visible = [int(mask.sum()) for mask in masks]
    assert len(visible)==24 and min(visible[:12])>80 and max(visible[12:])<8, visible
    y,x = np.nonzero(masks[4])
    return dict(pixels=visible, box=[int(x.min()),int(y.min()),int(x.max()),int(y.max())])


def exercise_mastering(exe, results, *, cancel_during_audio=False, with_captions=False):
    """Use installed controls, a new process and independent audio/picture meters."""
    from hdr10plus_export import probe_streams
    import mastering_dsp
    from original_timeline_audio import verify_aac
    from project_history import ProjectHistory
    from windows_project_switcher import close_child, wait_for, window

    results = results.resolve()
    results.mkdir(parents=True, exist_ok=False)
    document = results/'Mastered HDR.vlogcraft'
    other = results/'Matched SDR.vlogcraft'
    hdr, sdr = results/'hdr10plus.mp4', results/'sdr.mp4'
    first, last = 0, 24
    count = timing.sample_at(last, timing.rate(60))
    state, sources = mastering_fixture(results)
    if with_captions:
        cue=dict(server.default_title(), textLayout='caption', text='Łódź 100%', titleAlign='lower',
                 captionBackground=True, fontScale=.05, end=.2, fadeIn=0, fadeOut=0)
        state['tracks'].insert(0,dict(server.make_track('video',3),role='captions',clips=[cue]))
    source_hashes = {path: digest(path) for path in sources}
    save(document, timing.encode(state), server.validate_document)
    sdr_state = deepcopy(state)
    sdr_state['name'] = 'Matched SDR'
    sdr_state['output'].pop('color')
    sdr_state['output'].update(width=160, height=90, encoder='libx264', preset='ultrafast', bitrate=0)
    if with_captions:
        sdr_state['output'].update(width=640,height=360)
    save(other, timing.encode(sdr_state), server.validate_document)
    preferences = results/'preferences'
    history = ProjectHistory(preferences)
    history.visit(other)

    with patch.dict(os.environ, {'VLOGCRAFT_PREFERENCES_DIR': str(preferences)}):
        with session(exe, results/'first', offline=True, project_path=document) as (page, _, _, errors):
            job = checkpoint_control(page, hdr, first, last)
            if with_captions:
                page.click('#exportModal .dialog-actions [data-close=exportModal]')
                cue_id = state['tracks'][0]['clips'][0]['id']
                page.locator(f'[data-clip="{cue_id}"]').first.click()
                page.fill('#graphicText','Live draft')
                page.locator('#graphicEditForm [name=titleAlign]').select_option('center')
                page.click('#graphicEditForm button[type=submit]')
                page.wait_for_function("captionLane().clips[0].text==='Live draft'")
                page.evaluate('flushSave()')
                assert page.evaluate("request('jobs').then(j=>j.export.status)") == 'rendering'
                page.click('#exportBtn')
            deadline=time.monotonic()+240
            while time.monotonic()<deadline:
                progress=page.evaluate("request('jobs').then(j=>j.export)")
                assert progress['status']=='rendering', progress
                ready = (progress.get('stage') == 'checkpoint-audio' if cancel_during_audio
                         else progress.get('segment') == 2)
                if ready:
                    break
                time.sleep(.02 if cancel_during_audio else .1)
            else:
                raise TimeoutError('The selected cancellation stage was never observed')
            record_cancel_control(page, results/'cancel-control.jsonl', progress['stage'], progress['segment'])
            with page.expect_response(lambda response: response.url.endswith('/api/job/cancel')) as requested:
                page.click('#cancelRender')
            assert requested.value.ok and requested.value.json()['cancelRequested']
            assert wait_until_done(page)['status'] == 'cancelled'
            assert not hdr.exists() and not errors

        updated_state = deepcopy(state)
        updated_state['output']['mastering']['limiter']['ceilingDbtp'] = -10
        if with_captions:
            updated_state['tracks'][0]['clips'][0].update(text='Revised',titleAlign='center')
            updated_state['output']['captionBurnIn'] = False
        save(document, timing.encode(updated_state), server.validate_document)
        with session(exe, results/'reopen', offline=True, project_path=document) as (page, _, _, errors):
            assert page.evaluate('state.output.mastering.limiter.ceilingDbtp') == -10
            page.click('#exportBtn')
            page.wait_for_selector('#resumeRender', state='visible')
            with page.expect_response(lambda response: response.url.endswith('/api/export/resume')) as resumed:
                page.click('#resumeRender')
            assert resumed.value.ok, resumed.value.json()
            assert resumed.value.request.post_data_json['jobId'] == job
            resumed_job = resumed.value.json()['jobId']
            assert page.evaluate("request('jobs').then(j=>j.export.status)") == 'rendering'
            page.click('#exportModal .dialog-actions [data-close=exportModal]')
            try:
                page.click('#projectMenu')
                page.get_by_role('button', name='Open Matched SDR', exact=True).click()
                wait_for(lambda: window(other))
                outcome = wait_until_done(page, timeout=360)
                assert outcome['status'] == 'done' and outcome['jobId'] == resumed_job, outcome
                assert outcome['reusedCheckpoints'] >= (2 if cancel_during_audio else 1), outcome
                assert outcome['verifiedFrames'] == last and outcome['verifiedAudioSamples'] == count, outcome
                assert outcome['masteringMeasurement']['ceilingDbtp'] == -1, outcome
                assert not errors, errors
            finally:
                close_child(other)
        with session(exe, results/'sdr', offline=True, project_path=other) as (page, _, _, errors):
            page.click('#exportBtn')
            page.wait_for_function("!$('startRender').disabled")
            assert page.input_value('#exportWorkflow') == 'render'
            assert page.input_value('#exportFps') == '60'
            page.fill('#exportPath', str(sdr))
            with page.expect_response(lambda response: response.url.endswith('/api/export')) as submitted:
                page.click('#startRender')
            assert submitted.value.ok, submitted.value.json()
            sdr_result = wait_until_done(page)
            assert sdr_result['status'] == 'done' and not errors, (sdr_result, errors)
            assert sdr_result['masteringMeasurement']['ceilingDbtp'] == -1, sdr_result

    canonical = results/'canonical.wav'
    run_media(mastering_dsp.command(state, 0, count, canonical, graph_path=results/'programme.ffgraph'), results)
    recipe_digest = sha256()
    with wave.open(str(canonical), 'rb') as wave_file:
        assert wave_file.getnframes() == count
        recipe_digest.update(wave_file.readframes(count))
    picture = verify(document.with_name(document.name+'.data'), hdr, canonical, recipe_digest.hexdigest())
    assert picture['verifiedHdr10PlusFrames'] == picture['hdr10plus_metadata_matches_decoded'] == last
    decoded = {}
    for kind, file in (('hdr10plus', hdr), ('sdr', sdr)):
        video, audio = probe_streams(file)['streams']
        assert int(video['nb_frames']) == last, video
        decoded[kind] = verify_aac(file, audio, count, results/f'decoded-{kind}.wav', run_media, lambda: False)
    assert decoded['hdr10plus']['decoded_pcm_sha256'] == decoded['sdr']['decoded_pcm_sha256'], decoded
    assert all(digest(path) == expected for path, expected in source_hashes.items())
    for name in ('first', 'reopen', 'sdr'):
        owned = json.loads((results/name/'process-ownership.json').read_text(encoding='utf-8'))
        assert owned['job_members_at_cleanup'] == owned['remaining_owned_processes'] == 0, owned
    row = {'function': 'installed mastered HDR10+ and SDR export',
           'picture_range': [first, last], 'samples_per_channel': count,
           'canonical_pcm_sha256': recipe_digest.hexdigest(),
           'canonical_measurement': mastering_dsp.verify_peak(canonical, -1),
           'decoded_hdr10plus_measurement': mastering_dsp.verify_peak(hdr, -1),
           'decoded_sdr_measurement': mastering_dsp.verify_peak(sdr, -1),
           'independent_hdr10plus_metadata_count': picture['hdr10plus_metadata_matches_decoded'],
           'matched_decoded_pcm_sha256': decoded['hdr10plus']['decoded_pcm_sha256'],
           'reused_picture_checkpoints': outcome['reusedCheckpoints'], 'frozen_after_edit_and_switch': True,
           'cancelled_before_publication': True, 'cancel_requested_stage': progress['stage'],
           'owned_survivors': 0, 'original_sources_unchanged': True,
           'hdr10plus_sha256': digest(hdr).hex(), 'sdr_sha256': digest(sdr).hex()}
    if with_captions:
        row['caption_coverage'] = {name:caption_delivery_pixels(path) for name,path in [('pq',hdr),('sdr',sdr)]}
        # Different project resolutions and transfers allow a small difference at thin edges.
        boxes = [entry['box'] for entry in row['caption_coverage'].values()]
        assert max(abs(a-b) for a,b in zip(*boxes)) <= 6, boxes
    (results/'audio-delivery.json').write_text(json.dumps(row, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(row))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe', type=Path)
    parser.add_argument('results', type=Path)
    parser.add_argument('--camera-repair-project', type=Path, help='Pinned original edit for the bounded 127-picture test')
    parser.add_argument('--x265-pool', type=int, choices=(2, 8), default=2)
    parser.add_argument('--raster-overlap', action='store_true')
    parser.add_argument('--audio-mastering', action='store_true',
                        help='Generate matched mastered HDR10+ and SDR deliveries, including cancel and resume')
    parser.add_argument('--cancel-during-audio', action='store_true',
                        help='Cancel while the continuous original-timeline audio is being prepared')
    parser.add_argument('--captions',action='store_true',help='Include a frozen caption on the first 12 pictures')
    args = parser.parse_args()
    if args.captions and not args.audio_mastering:
        parser.error('--captions requires --audio-mastering')
    if args.cancel_during_audio and not args.audio_mastering:
        parser.error('--cancel-during-audio requires --audio-mastering')
    if args.audio_mastering:
        if args.camera_repair_project or args.raster_overlap or args.x265_pool != 2:
            parser.error('Choose the generated audio-mastering fixture or the existing checkpoint options')
        exercise_mastering(args.exe, args.results, cancel_during_audio=args.cancel_during_audio, with_captions=args.captions)
    else:
        exercise(args.exe, args.results, args.camera_repair_project, args.x265_pool, args.raster_overlap)
