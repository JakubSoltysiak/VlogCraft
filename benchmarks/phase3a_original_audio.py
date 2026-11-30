"""Qualify an original saved edit's exact PCM and AAC clocks without rendering pictures."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import os
import shutil
import sys
import tempfile
import time
import wave

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from benchmarks.phase3a_segment_resume import content_identity, write_record
from hdr10plus_bitstream import probe_streams
from native_project_plan import run_capture
from native_project_verification import source_snapshot
from original_timeline_audio import encode_aac, render_pcm, samples, verify_aac
import render_engine
import sequences
import server
import timing


def qualify(project, folder, ranges, *, cancelled=lambda: False):
    project = project.resolve(strict=True)
    folder = folder.resolve()
    original = project.read_bytes()
    document = json.loads(original)
    if document.get('version') != 4:
        raise ValueError('Use the original pinned v4 document for exact source ticks')
    state = sequences.playback(server.validate_document(document))
    fps = timing.rate(state['output']['fps'])
    spans = render_engine.frame_spans(state, fps)
    if not spans:
        raise ValueError('The original timeline contains no audio interval')
    last = spans[-1][1]
    if any(not 0 <= first < end <= last for first, end in ranges):
        raise ValueError('Audio rechecks must be on the absolute original timeline')
    sources = source_snapshot(state, include_hidden_audio=True)
    tools = [Path(shutil.which(name)).resolve(strict=True) for name in ('ffmpeg', 'ffprobe')]
    if any(path.is_relative_to(folder) for path in (project, *sources, *tools)):
        raise ValueError('Keep the original project, media and tools outside the new trial directory')
    folder.mkdir(parents=True, exist_ok=False)
    report = {'state': 'running', 'frames': last, 'fps': str(fps), 'source_count': len(sources),
              'project_sha256': sha256(original).hexdigest(), 'authored_audio_intervals': len(spans)}
    started = time.perf_counter()

    def runner(command, cwd):
        return run_capture(command, timeout=600, cwd=cwd, cancelled=cancelled)

    def build(work):
        pcm = work / 'original.wav'
        stage = time.perf_counter()
        report['full_pcm'] = render_pcm(state, 0, last, pcm, work, runner, cancelled)
        report['pcm_seconds'] = time.perf_counter() - stage
        report['original_range_rechecks'] = []
        with wave.open(str(pcm), 'rb') as source:
            for first, end in ranges:
                piece = work / f'check-{first}-{end}.wav'
                receipt = render_pcm(state, first, end, piece, work, runner, cancelled)
                a, b = receipt['original_sample_range']
                with wave.open(str(piece), 'rb') as check:
                    if not all(x == y for x, y in zip(samples(source, a, b), samples(check, 0, b-a), strict=True)):
                        raise ValueError('An excerpt differs from the complete original timeline PCM')
                piece.unlink()
                report['original_range_rechecks'].append({'frames': [first, end], **receipt})
        stage = time.perf_counter()
        audio = work / 'original.m4a'
        encode_aac(pcm, audio, runner, work)
        report['aac_encode_seconds'] = time.perf_counter() - stage
        stage = time.perf_counter()
        stream, = probe_streams(audio)['streams']
        report['aac'] = verify_aac(audio, stream, report['full_pcm']['samples_per_channel'],
                                   work / 'decoded.wav', runner, cancelled)
        report['aac_verify_seconds'] = time.perf_counter() - stage
        if (content_identity(project, cancelled)['sha256'] != report['project_sha256'] or
                any(content_identity(path, cancelled) != value for path, value in identities.items())):
            raise ValueError('A pinned original source, project or tool changed during the audio trial')
        report['originals_unchanged'] = True
        for artifact in (pcm, audio):
            with artifact.open('r+b') as stream:
                os.fsync(stream.fileno())
            os.link(artifact, folder / artifact.name)

    write_record(folder / 'audio.json', report)
    try:
        identities = {path: content_identity(path, cancelled) for path in (*sources, *tools)}
        with tempfile.TemporaryDirectory(prefix='audio-', dir=folder) as directory:
            build(Path(directory))
        report['state'] = 'passed'
    except (OSError, ValueError, RuntimeError) as error:
        report.update(state='rejected', error=str(error))
        raise
    finally:
        report['seconds'] = time.perf_counter() - started
        write_record(folder / 'audio.json', report)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--check', dest='ranges', type=int, nargs=2, default=[], action='append',
                        metavar=('FIRST', 'LAST'))
    print(json.dumps(qualify(**vars(parser.parse_args()))))
