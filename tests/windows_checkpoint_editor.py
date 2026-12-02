"""Use the installed editor's Export, Cancel and Resume controls on a disposable project."""
import argparse
import json
from pathlib import Path
import sys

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


def exercise(exe, results):
    results = results.resolve()
    results.mkdir(parents=True, exist_ok=False)
    original, document = results/'image.png', results/'qualification.vlogcraft'
    target = results/'bounded-master.mp4'
    Image.new('RGB', (160,90), '#426788').save(original)
    asset = dict(id='still', kind='image', path=str(original), name='Still', **server.probe(original))
    state = project([asset], width=3840, height=2160)
    state['output'].update(fps=60, crf=20, bitrate=60, preset='slow')
    state['tracks'][0]['clips'][0].update(end=.2, contrast=1.15)
    save(document, timing.encode(state), server.validate_document)
    original_sha = digest(original)
    with session(exe, results/'first', offline=True, project_path=document) as (page, _, _, errors):
        page.click('#exportBtn')
        page.wait_for_function("!$('startRender').disabled")
        page.select_option('#exportWorkflow', 'hdr10plus-master')
        page.check('#checkpointExport')
        page.fill('#exportPath', str(target))
        with page.expect_response(lambda r:r.url.endswith('/api/export')) as reply:
            page.click('#startRender')
        assert reply.value.ok, reply.value.json()
        job = reply.value.json()['jobId']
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
        assert resumed.value.ok and resumed.value.request.post_data_json['jobId'] == job
        outcome = wait_until_done(page, timeout=360)
        assert outcome['status'] == 'done', outcome.get('error')
        assert outcome['verifiedFrames'] == 12 and outcome['verifiedAudioSamples'] == 9600
        assert not errors
    proof = verify(document.with_name(document.name+'.data'), target)
    assert proof['verifiedHdr10PlusFrames'] == 12 and digest(original) == original_sha
    print(json.dumps({'function': 'installed UI cancel, fresh-process resume and verified export',
                      'pictures':12, 'samples_per_channel':9600, 'sha256':digest(target).hex(),
                      'minimum_psnr_db':outcome['minimumRawPsnrDb'], 'original_unchanged':True}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe', type=Path)
    parser.add_argument('results', type=Path)
    args = parser.parse_args()
    exercise(args.exe, args.results)
