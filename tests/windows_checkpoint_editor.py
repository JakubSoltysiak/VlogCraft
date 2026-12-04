"""Use the installed editor's Export, Cancel and Resume controls on a disposable project."""
import argparse
import json
from pathlib import Path
import shutil
import sys
import time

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


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe', type=Path)
    parser.add_argument('results', type=Path)
    parser.add_argument('--camera-repair-project', type=Path, help='Pinned original edit for the bounded 127-picture test')
    parser.add_argument('--x265-pool', type=int, choices=(2, 8), default=2)
    parser.add_argument('--raster-overlap', action='store_true')
    args = parser.parse_args()
    exercise(args.exe, args.results, args.camera_repair_project, args.x265_pool, args.raster_overlap)
