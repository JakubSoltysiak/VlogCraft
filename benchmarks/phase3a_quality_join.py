"""Re-audit two repaired original camera slots and verify their standalone join."""
import argparse
from fractions import Fraction
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from time import perf_counter

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from benchmarks.phase3a_quality_context import (
    MAX_TRIAL_PICTURES, inspect_pictures, retained_binding, verify_original_clock, verify_original_pcm,
)
from benchmarks.phase3a_segment_resume import (
    ENCODE_TIMEOUT, Span, assemble, check_cancelled, content_identity, require, write_record,
)
from hdr10plus_bitstream import codec_configuration
import hdr10plus_export
from hdr10plus_fast import author_options
from main10_quality import decode_command, main10_errors, raw_stream
from mixed_export import camera_clip
from native_project_verification import source_snapshot
import sequences
import server


def joined_spans(scope, bounds):
    first, last = scope
    require(len(bounds) == 2 and bounds[0][0] == first and bounds[-1][1] == last and
            bounds[0][1] == bounds[1][0] and 0 <= first < last and
            all(0 < end - start <= MAX_TRIAL_PICTURES for start, end in bounds),
            'Supply two adjacent original checkpoint slots in presentation order')
    return [Span(start, end, first, Fraction(60)) for start, end in bounds]


def join_repaired(project, folder, frames, slot, author_dll, original_pcm, original_pcm_sha256, *,
                  cancelled=lambda: False):
    """Audit the existing pre-author artifacts without invoking the x265 encoder."""
    project, author_dll, original_pcm = (path.resolve(strict=True) for path in (project, author_dll, original_pcm))
    inputs = [tuple(path.resolve(strict=True) for path in paths) for paths in slot]
    bound = [retained_binding(session, rejected, retained) for session, rejected, retained, _, _ in inputs]
    spans = joined_spans(frames, [item[1] for item in bound])
    document = project.read_bytes()
    parsed = json.loads(document)
    require(parsed.get('version') == 4, 'Use the exact original project with source ticks')
    state = sequences.playback(server.validate_document(parsed))
    output = state['output']
    require((output['width'], output['height'], output['encoder'], output['preset'], output['crf'],
             output['bitrate']) == (3840, 2160, 'libx265', 'slow', 20, 60),
            'Use the retained original UHD60 x265 Slow CRF 20 project')
    first, last = frames
    rate = spans[0].rate
    assets = {asset['id']: asset for asset in state['assets']}
    clip = camera_clip(state, assets, first, last, rate, [])
    require(clip is not None, 'The join must be within one eligible original camera scene')
    source = Path(assets[clip['assetId']]['path']).resolve(strict=True)
    sources = source_snapshot(state, include_hidden_audio=True)
    tools = [Path(shutil.which(name)).resolve(strict=True) for name in ('ffmpeg', 'ffprobe')]
    folder = folder.resolve()
    materials = (project, author_dll, *sources, *tools)
    private_inputs = (*[path for group in inputs for path in group], *[item[3] for item in bound], original_pcm)
    require(not any(path.is_relative_to(folder) for path in (*materials, *private_inputs)),
            'Use a new private trial folder outside the original and retained files')
    started = perf_counter()
    stop = lambda: cancelled() or perf_counter() - started > ENCODE_TIMEOUT
    pinned = {path: content_identity(path, stop) for path in materials}
    require(sha256(document).hexdigest() == pinned[project]['sha256'] and
            all(session['project'] == str(project) and session['output'] == output and
                all(identity == session['pins'].get(str(path)) for path, identity in pinned.items())
                for session, *_ in bound),
            'Original source, project or runtime identity differs from a retained session')
    for asset in state['assets']:
        path = Path(asset['path']).resolve()
        if path in pinned:
            asset['path'] = str(path)
    pinned.update({path: content_identity(path, stop) for path in private_inputs})
    folder.mkdir(parents=True, exist_ok=False)
    report = {'state': 'running', 'original_frame_range': [first, last],
              'project_sha256': pinned[project]['sha256'], 'source_sha256': pinned[source]['sha256'],
              'ordinary_checkpoint': False, 'slots': []}
    try:
        with tempfile.TemporaryDirectory(prefix='repair-join-', dir=folder) as temp:
            work = Path(temp)
            results = []
            configuration = None
            for (_, _, retained, oracle, repaired), (_, _, verification, _, hashes, chain), span in zip(
                    inputs, bound, spans, strict=True):
                clock_proof = verify_original_clock(source, verification['source_clock'], span, stop)
                staged = work / f'repaired-{span.first}.mp4'
                shutil.copyfile(repaired, staged)
                require(content_identity(staged, stop)['sha256'] == pinned[repaired]['sha256'],
                        'A repaired artifact changed while staging')
                repaired_video, = hdr10plus_export.media(staged)
                retained_video, = hdr10plus_export.media(retained)
                candidate_config = codec_configuration(repaired_video)
                require(candidate_config == codec_configuration(retained_video) and
                        (configuration is None or candidate_config == configuration),
                        'The complete repaired and retained HEVC codec configurations differ')
                configuration = candidate_config
                audit = inspect_pictures(staged, oracle, pinned[oracle]['sha256'], output, span, work, stop,
                                         input_hashes=hashes)
                require(audit['quality']['passed'], 'A repaired slot failed the unchanged per-picture floor')
                results.append((staged, audit, False))
                report['slots'].append({'range': [span.first, span.last], 'input_hash_chain': chain,
                                        'repaired_sha256': pinned[repaired]['sha256'],
                                        'oracle_sha256': pinned[oracle]['sha256'], **clock_proof, **audit})
            candidate = assemble(state, spans, results, work, work, author_options(author_dll), stop,
                                 report, lambda *_: None, original_audio=True)
            final_video, _ = hdr10plus_export.media(candidate)
            require(codec_configuration(final_video) == configuration and report['verified_hdr10plus_records'] == last - first,
                    'Final authoring changed the repaired configuration or HDR10+ coverage')
            with raw_stream(decode_command(candidate), work, stop) as decoded:
                for (_, _, _, oracle, _), (_, audit, _), span in zip(inputs, results, spans, strict=True):
                    with oracle.open('rb') as raw:
                        errors, hashes = main10_errors(raw, decoded, output['width'], output['height'], span.pictures,
                                                     pinned[oracle]['sha256'], cancelled=stop,
                                                     expect_decoded_end=span.last == last)
                    require(errors == audit['quality']['per_frame_squared_error'] and
                            [digest.hex() for digest in hashes] == audit['decoded_sha256'],
                            'Final joined and authored pictures differ from their independently audited slot')
            verify_original_pcm(original_pcm, original_pcm_sha256, report['original_audio'], stop)
            require(all(content_identity(path, stop) == identity for path, identity in pinned.items()),
                    'An original input or retained artifact changed during verification')
            with candidate.open('r+b') as file:
                os.fsync(file.fileno())
            report.update(complete_codec_configuration_preserved=True,
                          output_sha256=content_identity(candidate, stop)['sha256'],
                          final_picture_floor_passed=True)
            check_cancelled(stop)
            os.link(candidate, folder / 'standalone-verified.mp4')
            report['state'] = 'passed'
    except (OSError, ValueError, RuntimeError) as error:
        report.update(state='rejected', error=str(error))
        raise
    finally:
        report['total_seconds'] = perf_counter() - started
        write_record(folder / 'quality-join.json', report)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--frames', type=int, nargs=2, required=True, metavar=('FIRST', 'LAST'))
    parser.add_argument('--slot', type=Path, nargs=5, required=True, action='append',
                        metavar=('SESSION', 'REJECTION', 'RETAINED', 'ORACLE', 'REPAIRED'))
    parser.add_argument('--author-dll', type=Path, required=True)
    parser.add_argument('--original-pcm', type=Path, required=True)
    parser.add_argument('--original-pcm-sha256', required=True)
    print(json.dumps(join_repaired(**vars(parser.parse_args()))))
