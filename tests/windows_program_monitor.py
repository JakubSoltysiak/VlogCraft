"""Reproduce and qualify Program Monitor states in an isolated installed WebView2."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import sys

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'benchmarks')]
from color_management import WORKING
from project_store import save
import server
import timing
from windows_session import session


def fixtures(root):
    photo = root/'Program swatch.png'
    Image.new('RGB', (320, 180), (60, 110, 162)).save(photo)
    asset = dict(server.probe(photo), id='swatch', path=str(photo), name=photo.name, kind='image')
    project = server.default_state()
    project['assets'] = [asset]
    project['output'].update(width=640, height=360, fps='30', preset='ultrafast', encoder='libx264')
    first = dict(server.default_clip(asset), id='first', end=1)
    second = dict(first, id='second', position=2)
    track = next(track for track in project['tracks'] if track['type'] == 'video')
    track['clips'] = [first, second]
    managed = deepcopy(project)
    managed['output']['color'] = dict(version=1, workingSpace=WORKING, output='sdr', sdrWhiteNits=100)
    paths = {}
    for name, document in [('Legacy', project), ('Managed', managed)]:
        paths[name] = root/(name+'.vlogcraft')
        document['name'] = name
        save(paths[name], timing.encode(document), server.validate_document)
    return paths


def presentation(page):
    return page.evaluate("""() => {
      const status=$('programPreviewStatus');
      const videos=[...$('previewStage').querySelectorAll('video.rendered-program')];
      return {engine:$('playbackEngine').value, empty:!$('emptyPreview').hidden,
        statusVisible:!status.hidden, status:status.textContent, phase:status.dataset.state||null,
        buffers:videos.length, visibleBuffers:videos.filter(v=>!v.hidden).length+
          (document.querySelector('#pausedProgramImage:not([hidden])')?1:0),
        hasPicture:getActiveClips().length>0, seconds:duration()};
    }""")


def ready(page):
    page.wait_for_function(
        "renderedCurrent?.media?.readyState >= 2 && !renderedCurrent.media.hidden && !renderedLoading || "
        "document.querySelector('#pausedProgramImage:not([hidden])')?.naturalWidth>0",
        timeout=45000)
    return presentation(page)


def run(exe, results, expectation, entrypoint=None):
    results = results.resolve()
    results.mkdir(parents=True, exist_ok=False)
    projects = fixtures(results)
    observations = []

    def record(name, row, healthy):
        observations.append(dict(case=name, correct=healthy, **row))
        (results/'results.json').write_text(json.dumps(observations, indent=2)+'\n', encoding='utf8')

    with session(exe, results/'managed', project_path=projects['Managed'], offline=True,
                 entrypoint=entrypoint) as (page, _, _, errors):
        row = ready(page)
        record('managed_startup', row, not row['empty'] and row['phase'] in ('ready','picture') and row['visibleBuffers']==1)
        if row['empty']:
            page.screenshot(path=str(results/'managed-startup.png'))
        assert not errors, errors

    with session(exe, results/'legacy', project_path=projects['Legacy'], offline=True,
                 entrypoint=entrypoint) as (page, _, _, errors):
        page.evaluate("""() => {
          const track=state.tracks.find(t=>t.clips.some(c=>c.id==='first'));
          window.fixtureTrackId=track.id;window.originalClips=track.clips;
          track.clips=[];redraw();save();
          $('playbackEngine').value='rendered';$('playbackEngine').dispatchEvent(new Event('change'));
        }""")
        page.evaluate("()=>{trackById(fixtureTrackId).clips=window.originalClips;redraw();save();}")
        row = ready(page)
        record('populate_while_composited', row, not row['empty'] and row['phase'] in ('ready','picture') and row['visibleBuffers']==1)

        page.evaluate("""() => {
          const engine=$('playbackEngine');
          for(const mode of ['interactive','rendered']){
            engine.value=mode;engine.dispatchEvent(new Event('change'));
          }
        }""")
        ready(page)
        page.evaluate('seek(1.5)')
        row = presentation(page)
        record('gap_in_populated_sequence', row, not row['empty'] and not row['hasPicture'])
        page.evaluate('seek(0)')

        # Hold a real local media response after the real compositor/cache has supplied it.
        # The old HTML video can only report loadeddata after this test releases the route.
        held = []
        derivative='**/preview/*.png' if page.locator('#pausedProgramImage').count() else '**/preview/*.mp4'
        page.route(derivative, lambda route: held.append(route))
        page.evaluate('()=>{invalidateRendered();syncPreview(true);}')
        deadline = 100
        while not held and deadline:
            page.wait_for_timeout(50)
            deadline -= 1
        assert held, 'No replacement media request reached Chromium'
        row = presentation(page)
        record('replacement_pending', row, row['phase'] == 'preparing' and row['visibleBuffers'] == 0
               and not row['status'].startswith('Composited ·'))
        page.evaluate("()=>{snapshot();trackById(fixtureTrackId).clips=[];redraw();save();}")
        row = presentation(page)
        record('empty_and_decode_released', row, row['empty'] and not row['statusVisible'] and row['buffers'] == 0)
        while held:
            held.pop(0).continue_()
        page.wait_for_timeout(500)
        row = presentation(page)
        record('obsolete_media_completion', row, row['empty'] and not row['statusVisible'] and row['buffers'] == 0)
        page.unroute(derivative)
        page.evaluate("()=>{trackById(fixtureTrackId).clips=window.originalClips;redraw();save();}")
        ready(page)

        # Inject a failure at the already-admitted transport boundary to verify the UI.
        page.route('**/api/preview', lambda r: r.fulfill(
            status=500, json={'error': 'Program Monitor test decoder failure'}))
        page.evaluate('()=>{invalidateRendered();syncPreview(true);}')
        page.wait_for_function("$('programPreviewStatus').textContent.includes('test decoder failure')")
        row = presentation(page)
        record('failed', row, row['phase'] == 'failed' and row['statusVisible']
               and not row['empty'] and row['visibleBuffers'] == 0)
        page.unroute('**/api/preview')

        page.evaluate("""() => {
          snapshot();trackById(fixtureTrackId).clips[0].managedGrade={
            version:1,enabled:true,luminanceCurveNits:[38,165,440]};
          redraw();save();
        }""")
        page.wait_for_function("$('programPreviewStatus').textContent.includes('requires a managed monitor')")
        row = presentation(page)
        record('unsupported', row, row['phase'] == 'unsupported' and row['statusVisible']
               and not row['empty'] and row['visibleBuffers'] == 0)
        # The refused test state belongs only to this owned session.
        page.evaluate('restoreHistory(undoStack,redoStack)')
        assert not errors, errors

    for name in ('managed', 'legacy'):
        ownership = json.loads((results/name/'process-ownership.json').read_bytes())
        assert not ownership['remaining_owned_processes'], ownership

    evidence = {row['case']: row for row in observations}
    if expectation == 'baseline':
        assert evidence['managed_startup']['empty'], evidence
        assert evidence['populate_while_composited']['empty'], evidence
        assert evidence['replacement_pending']['status'].startswith('Composited ·'), evidence
        assert not evidence['empty_and_decode_released']['empty'], evidence
        assert evidence['empty_and_decode_released']['buffers'] > 0, evidence
        assert evidence['obsolete_media_completion']['statusVisible'], evidence
    elif expectation == 'corrected':
        assert all(row['correct'] for row in observations), evidence


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe', type=Path)
    parser.add_argument('results', type=Path)
    parser.add_argument('--expect', choices=['baseline', 'corrected', 'record'], default='corrected')
    parser.add_argument('--entrypoint', type=Path)
    args = parser.parse_args()
    run(args.exe, args.results, args.expect, args.entrypoint)
