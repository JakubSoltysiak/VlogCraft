"""Cancellable mastering analysis of the shared, original-source programme mix."""
from collections import OrderedDict
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
import uuid

import numpy as np

import mastering_settings as settings
from programme_dependencies import audio_source_identity as file_identity
import timing
import timeline_transitions
import worker_process

RATE = settings.SAMPLE_RATE
BLOCK = RATE // 50
# The largest analysis can spool under 1.4 GB of stereo float audio.
MAX_LENGTH = 45 * 60 * RATE
MAX_RECEIPTS = 8
JOB_TIMEOUT_SECONDS = 20 * 60
FORMAT = 'mastering-analysis-v1'
MIN_SECONDS = .4
MIN_LUFS = -60
SCOPE_LABELS = {
    'clip': 'Edited clip trim and speed, before effects, faders, fades and crossfades',
    'track': 'Edited track mix and gaps, after clip processing and manual gain, before track normalization and ducking. Monitoring mute and solo are ignored.',
    'duck': 'Foreground track mix, including overlaps, track gain and clip edits, before track ducking and monitoring mute or solo',
    'mix': 'Final programme mix, before delivery encoding',
}


@dataclass(frozen=True)
class Analysis:
    mode: str
    scope: str
    target: str
    options: dict
    render: dict
    first: int
    last: int
    key: str
    inputs: tuple
    range_first: int
    range_last: int


def find(state, scope, target, *, unlocked=True):
    if scope == 'master' and target == 'output':
        return state['output'], None
    if scope == 'track':
        for track in state['tracks']:
            if track['id'] == target:
                if unlocked and track.get('locked'):
                    raise ValueError('Unlock the track before changing mastering')
                return track, track
    if scope == 'clip':
        for track in state['tracks']:
            for clip in track['clips']:
                if clip['id'] == target:
                    if unlocked and (track.get('locked') or clip.get('locked')):
                        raise ValueError('Unlock the clip and its track before changing mastering')
                    return clip, track
    raise ValueError('The selected mastering target is unavailable')


def samples(clip, fps):
    return tuple(timing.sample_at(frame, fps) for frame in timeline_transitions.clip_frames(clip, fps))


def span(clips, fps):
    ranges = [samples(clip, fps) for clip in clips]
    return min(first for first, _ in ranges), max(last for _, last in ranges)


def audio_clips(track, assets):
    return [clip for clip in track['clips'] if settings.source_asset(clip, assets)]


def dry_track(track, assets, *, duck=False):
    """The isolated tap retains pre-expanded, sample-aligned crossfades."""
    clips = audio_clips(track, assets)
    if not clips or track['type'] == 'video' and track.get('hidden'):
        raise ValueError('The selected track has no visible source audio contributors')
    projected = deepcopy(track)
    projected.update(clips=deepcopy(clips), solo=False, muted=False)
    if not duck:
        projected.pop('mastering', None)
    else:
        settings.set_recipe(projected, 'duck', None)
    for clip in projected['clips']:
        clip.pop('transitionIn', None)
    return projected


def acoustic_recipe(owner, effect):
    recipe = settings.get(owner, effect)
    if recipe is None:
        return None
    if effect == 'normalization':
        return recipe['gainDb']
    if effect == 'duck':
        return recipe['points']
    return recipe


def clip_key(clip):
    return {**{name: clip.get(name, default) for name, default in {
        'assetId': None, 'position': 0, 'start': 0, 'end': 0, 'speed': 1,
        'volume': 1, 'fadeIn': 0, 'fadeOut': 0, 'compress': 1, 'pan': 0, 'bass': 0, 'treble': 0,
        '_crossfades': (),
    }.items()}, 'volumeKeys': clip.get('keys', {}).get('volume', []),
        'normalization': acoustic_recipe(clip, 'normalization'),
        'compressor': acoustic_recipe(clip, 'compressor')}


def track_key(track):
    return [track['volume'], acoustic_recipe(track, 'normalization'), acoustic_recipe(track, 'duck'),
            [clip_key(clip) for clip in track['clips']]]


def require_duck_route(state, target, source):
    routes = {track['id']: recipe['sourceId'] for track in state['tracks']
              if (recipe := settings.get(track, 'duck'))}
    visited = {target}
    while source is not None:
        if source in visited:
            raise ValueError('Ducking routes form a cycle. Choose another foreground track.')
        visited.add(source)
        source = routes.get(source)


def prepare(state, data, *, require_sources=True, unlocked=True):
    import mastering_dsp

    if not isinstance(data, dict):
        raise ValueError('Invalid mastering analysis request')
    mode, scope, target = data.get('mode'), data.get('scope'), data.get('target')
    if (mode, scope) not in (('normalization', 'clip'), ('normalization', 'track'),
                            ('duck', 'track'), ('mix', 'master')):
        raise ValueError('Choose an audio analysis scope')
    settings.require_flat(state)
    owner, track = find(state, scope, target, unlocked=unlocked)
    fps = timing.rate(state['output']['fps'])
    assets = {asset['id']: asset for asset in state['assets']}
    raw = data.get('options', {})
    if not isinstance(raw, dict):
        raise ValueError('Invalid mastering analysis options')
    options = {}
    output = {'fps': state['output']['fps']}
    target_identity = None
    if mode == 'normalization':
        options = settings.controls(raw, settings.NORMALIZATION_LIMITS)
    if scope == 'clip':
        asset = settings.source_asset(owner, assets)
        if not asset:
            raise ValueError('The selected clip has no attached source audio')
        if track.get('hidden') and track['type'] == 'video':
            raise ValueError('Show the selected clip’s video track to measure its audible source')
        if unlocked and settings.get(track, 'normalization'):
            raise ValueError('Bypass normalization on this track before normalizing its clip')
        first, last = samples(owner, fps)
        # Keep the shot's timeline endpoints. Only the source conversion, trim and speed feed this tap.
        dry = {name: owner[name] for name in ('id', 'assetId', 'kind', 'position', 'start', 'end', 'speed')}
        rendered = [{**track, 'clips': [dry], 'volume': 1, 'muted': False, 'solo': False}]
        rendered[0].pop('mastering', None)
        identity_clock = [last - first]  # Equivalent clip copies can reuse the same receipt.
        recipe_keys = [dry[k] for k in ('assetId', 'start', 'end', 'speed')]
        range_first, range_last = first, last
    elif scope == 'track':
        expanded = timeline_transitions.audio_state(state, fps)
        full_tracks = {item['id']: item for item in expanded['tracks']}
        target_track = dry_track(full_tracks[target], assets)
        range_first, range_last = span(target_track['clips'], fps)
        first, last = range_first, range_last
        if mode == 'normalization':
            if unlocked and any(settings.get(clip, 'normalization') for clip in track['clips']):
                raise ValueError('Bypass clip normalization before measuring its track')
            rendered = [target_track]
        else:
            options = settings.controls(raw, settings.DUCK_LIMITS)
            source_id = settings.identifier(raw.get('sourceId'), 'Choose a foreground track')
            require_duck_route(state, target, source_id)
            source = full_tracks.get(source_id)
            if not source:
                raise ValueError('The foreground track was removed')
            rendered = [dry_track(source, assets, duck=True)]
            options['sourceId'] = source_id
            context = sum(options[name] for name in ('attackMs', 'holdMs', 'releaseMs'))
            first = (max(0, first - round(context * RATE / 1000)) // BLOCK) * BLOCK
            # A move, split or replacement can make a frozen target envelope unsuitable.
            target_identity = [[clip[k] for k in ('assetId', 'position', 'start', 'end', 'speed')]
                               for clip in target_track['clips']]
        identity_clock = [first, last, range_first, range_last]
        recipe_keys = [track_key(item) for item in rendered]
    else:
        if not settings.active(state):
            raise ValueError('Enable mastering to measure the processed final mix')
        first, last = 0, mastering_dsp.bounds(state)
        range_first, range_last = first, last
        expanded = timeline_transitions.audio_state(state, fps)
        output = state['output']
        solo = any(item.get('solo') for item in expanded['tracks'])
        rendered = []
        for source in expanded['tracks']:
            if source.get('muted') or solo and not source.get('solo'):
                continue
            if source.get('hidden') and source['type'] == 'video':
                continue
            clips = audio_clips(source, assets)
            item = {**source, 'clips': [{k: v for k, v in clip.items() if k != 'transitionIn'} for clip in clips],
                    'solo': False}
            rendered.append(item)
        identity_clock = [first, last]
        recipe_keys = [acoustic_recipe(output, 'limiter'), [track_key(item) for item in rendered]]
    if not 0 <= first < last <= settings.MAX_SAMPLE:
        raise ValueError('Choose an audio range of at least one sequence frame')
    if last - first > MAX_LENGTH:
        raise ValueError('Analyze up to 45 minutes at a time')
    used = {clip['assetId'] for item in rendered for clip in item['clips']}
    if mode == 'duck':
        used.update(clip['assetId'] for clip in target_track['clips'])
    media = [assets[aid] for aid in sorted(used)]
    inputs = tuple((asset['path'], file_identity(asset['path'])) for asset in media)
    for asset, (_, identity) in zip(media, inputs):
        settings.require_layout(asset)
        if require_sources and identity[1] is None:
            raise ValueError('Relink the missing audio source before analyzing')
    streams = [[asset['id'], asset.get('audioChannels'), asset.get('audioChannelLayout'),
                asset.get('audioSampleRate'), identity] for asset, (_, identity) in zip(media, inputs)]
    payload = [FORMAT, mastering_dsp.VERSION, 'stereo-48k', str(fps), mode, scope,
               identity_clock, options, streams, recipe_keys, target_identity]
    key = hashlib.sha256(json.dumps(payload, sort_keys=True, allow_nan=False).encode()).hexdigest()
    render = {'tracks': rendered, 'assets': media, 'output': output}
    return Analysis(mode, scope, target, options, render, first, last, key, inputs, range_first, range_last)


def freshness(state, scope, target, effect, recipe):
    if effect not in ('normalization', 'duck'):
        return None
    try:
        job = prepare(state, {'mode': effect, 'scope': scope, 'target': target, 'options': recipe},
                      unlocked=False)
        if job.key == recipe['inputKey']:
            return None
    except ValueError as error:
        return str(error)
    return ('The measured audio changed. Reanalyze to update the gain.' if effect == 'normalization'
            else 'The source or target audio changed. This envelope stays fixed to its original sequence positions until you reanalyze.')


def reply(job):
    return {'scope': SCOPE_LABELS[job.mode if job.mode in ('mix', 'duck') else job.scope],
            'rangeFirst': job.range_first, 'rangeLast': job.range_last, 'inputKey': job.key}


def frame_activity(stream, first, last, threshold, callback):
    """One causal 20 ms RMS block. Either stereo channel can trigger the detector."""
    regions = []
    opened = None
    cutoff = 10 ** (threshold / 10)
    for position in range(first, last, BLOCK):
        count = min(BLOCK, last - position)
        data = stream.read(count * 8)
        if len(data) != count * 8:
            raise ValueError('The audio stream ended before the analysis range')
        frames = np.frombuffer(data, dtype='<f4').reshape(-1, 2)
        if not np.isfinite(frames).all():
            raise ValueError('The foreground track contains invalid audio samples')
        high = np.max(np.mean(np.square(frames, dtype=np.float64), axis=0)) >= cutoff
        if high and opened is None:
            opened = position
        if not high and opened is not None:
            regions.append((opened, position))
            if len(regions) * 4 > settings.MAX_DUCK_POINTS:
                raise ValueError('This activity envelope is too dense. Analyze a shorter section.')
            opened = None
        callback(position + count)
    if opened is not None:
        regions.append((opened, last))
    return regions


def envelope(regions, options):
    """Generate an absolute-sample, dB-linear curve and preserve continuity through retriggers."""
    points = []
    depth = options['depthDb']
    attack, hold, release = (round(options[name] * RATE / 1000)
                             for name in ('attackMs', 'holdMs', 'releaseMs'))
    merged = []
    for first, last in regions:
        if merged and first <= merged[-1][1] + hold:
            merged[-1][1] = last
        else:
            merged.append([first, last])

    def add(sample, gain):
        if points and points[-1][0] == sample:
            points[-1][1] = gain
        else:
            points.append([sample, gain])

    for first, last in merged:
        gain = 0.
        if points and first < points[-1][0]:
            right = points.pop()
            left = points[-1]
            gain = left[1] + (right[1] - left[1]) * (first - left[0]) / (right[0] - left[0])
        add(first, gain)
        release_start = last + hold
        attack_end = first + round(attack * (depth + gain) / depth)
        if attack_end <= release_start:
            add(attack_end, -depth)
            gain = -depth
        else:
            gain = max(-depth, gain - depth * (release_start - first) / attack)
        add(release_start, gain)
        add(release_start + max(1, round(release * -gain / depth)), 0.)
    return points, len(merged)


class Cancelled(RuntimeError):
    pass


class Job:
    def __init__(self, ident, context, analysis, result=None):
        self.id = ident
        self.context = context
        self.analysis = analysis if result is None else None
        self.mode, self.scope, self.target = analysis.mode, analysis.scope, analysis.target
        self.state = {'status': 'complete' if result else 'queued', 'progress': 1 if result else 0,
                      'message': 'Cached analysis' if result else 'Preparing audio'}
        if result is not None:
            self.state['result'] = result
        self.lock = threading.Lock()
        self.process = None
        self.cancelled = None
        self.thread = None

    def snapshot(self):
        with self.lock:
            return deepcopy({'id': self.id, **self.state})

    def check(self):
        if self.cancelled:
            raise Cancelled(self.cancelled)

    def update(self, **fields):
        with self.lock:
            self.state.update(fields)

    def cancel(self, reason='Analysis cancelled'):
        with self.lock:
            if self.state['status'] in ('complete', 'cancelled', 'error'):
                return
            self.cancelled = reason
            self.state.update(status='cancelling', message=reason)
            if self.process is not None and self.process.poll() is None:
                try:
                    self.process.kill()
                except ProcessLookupError:
                    pass

    @contextmanager
    def owned_process(self, command):
        with tempfile.TemporaryFile() as log:
            with self.lock:
                self.check()
                executable = shutil.which(os.fspath(command[0]))
                process = worker_process.popen(command, executable=executable, stdin=subprocess.DEVNULL,
                                               stdout=subprocess.PIPE, stderr=log,
                                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                self.process = process
            try:
                yield process, log
                code = process.wait()
                self.check()
                if code:
                    log.seek(max(0, log.seek(0, 2) - 4096))
                    detail = log.read().decode('utf-8', 'replace').strip()
                    raise ValueError('Could not analyze the shared audio mix' + (': ' + detail if detail else ''))
            finally:
                with self.lock:
                    if process.poll() is None:
                        process.kill()
                    self.process = None
                with process:
                    pass

    def progress(self, command, first, last, start, end):
        with self.owned_process([command[0], '-progress', 'pipe:1', *command[1:]]) as (process, log):
            for line in process.stdout:
                self.check()
                if line.startswith(b'out_time_us='):
                    try:
                        seconds = int(line.partition(b'=')[2]) / 1e6
                    except ValueError:
                        continue
                    fraction = min(1., max(0., seconds * RATE / (last - first)))
                    self.update(progress=start + fraction * (end - start))
            process.wait()
            log.seek(max(0, log.seek(0, 2) - 16384))
            return log.read().decode('utf-8', 'replace')


def analyze(job):
    import mastering_dsp

    plan = job.analysis
    result = reply(plan)
    def cancelled():
        return job.cancelled is not None

    if plan.mode == 'duck':
        job.update(message='Measuring foreground activity')
        last_update = 0.

        def progress(sample):
            nonlocal last_update
            job.check()
            current = time.monotonic()
            if current - last_update > .2:
                job.update(progress=(sample - plan.first) / (plan.last - plan.first))
                last_update = current

        with tempfile.TemporaryDirectory(prefix='vlogcraft-mastering-') as scratch:
            command = mastering_dsp.command(plan.render, plan.first, plan.last, None, floating=True, pipe=True,
                                            graph_path=Path(scratch) / 'audio.graph',
                                            timeline_end=max(plan.last, mastering_dsp.bounds(plan.render)),
                                            cancelled=cancelled)
            with job.owned_process(command) as (proc, _):
                regions = frame_activity(proc.stdout, plan.first, plan.last, plan.options['thresholdDb'], progress)
        if not any(last + round((plan.options['holdMs'] + plan.options['releaseMs']) * RATE / 1000) >
                   plan.range_first for _, last in regions):
            return {**result, 'reason': 'No foreground activity exceeded the threshold in the target range'}
        points, count = envelope(regions, plan.options)
        recipe = settings.recipe_for('duck', {**plan.options, **{name: result[name] for name in (
            'rangeFirst', 'rangeLast', 'inputKey')}, 'points': points, 'regions': count})
        return {**result, 'recipe': recipe}

    with tempfile.TemporaryDirectory(prefix='vlogcraft-mastering-') as scratch:
        path = Path(scratch) / 'scope.wav'
        job.update(message='Rendering edited audio for the meter')
        needed = (plan.last - plan.first) * 8
        if shutil.disk_usage(scratch).free < needed + 32 * 1024**2:
            raise ValueError('The temporary audio drive has insufficient space for this analysis')
        command = mastering_dsp.command(plan.render, plan.first, plan.last, path, floating=True,
                                        graph_path=Path(scratch) / 'audio.graph',
                                        timeline_end=max(plan.last, mastering_dsp.bounds(plan.render)),
                                        cancelled=cancelled)
        job.progress(command, plan.first, plan.last, .02, .44)
        job.update(message='Measuring integrated loudness and true peak')
        measured = job.progress(mastering_dsp.measure_command(path), plan.first, plan.last, .45, .72)
        values = mastering_dsp.parse_measurement(measured)
        loudness, peak = values['lufs'], values['truePeakDbtp']
        result.update(lufs=loudness, truePeakDbtp=peak)
        if plan.last - plan.first < round(MIN_SECONDS * RATE):
            return {**result, 'lufs': None, 'reason': 'The selection needs at least 400 ms for integrated loudness'}
        if loudness is None or peak is None or not math.isfinite(loudness) or not math.isfinite(peak) or loudness <= MIN_LUFS:
            return {**result, 'lufs': None, 'reason': 'Silence or near-silence is below the reliable measurement threshold'}
        if plan.mode == 'mix':
            return result
        wanted = plan.options['targetLufs'] - loudness
        peak_gain = plan.options['peakLimitDbtp'] - .1 - peak  # Allow for EBU summary precision.
        gain_limit = plan.options['maxGainDb']
        gain = math.floor(min(wanted, gain_limit, peak_gain) * 1_000_000) / 1_000_000
        constraint = None
        if wanted > gain + .05:
            if abs(peak_gain - gain_limit) < .05:
                constraint = 'gain-and-peak'
            elif gain_limit < peak_gain:
                constraint = 'gain'
            else:
                constraint = 'peak'
        if abs(gain) < .005:
            gain = 0.
        achieved_lufs, achieved_peak = loudness, peak
        if gain:
            job.update(message='Verifying the proposed static gain')
            log = job.progress(mastering_dsp.measure_command(path, gain_db=gain), plan.first, plan.last, .73, .98)
            after = mastering_dsp.parse_measurement(log)
            achieved_lufs, achieved_peak = after['lufs'], after['truePeakDbtp']
        if (achieved_lufs is None or not math.isfinite(achieved_lufs) or achieved_lufs <= -70
                or achieved_peak is None or not math.isfinite(achieved_peak)):
            return {**result, 'reason': 'The adjusted audio fell below the reliable measurement threshold'}
        if not constraint and abs(achieved_lufs - plan.options['targetLufs']) > .5:
            constraint = 'attenuation'  # The absolute loudness gate admits a different set of blocks.
        recipe = settings.recipe_for('normalization', {**plan.options, **{name: result[name] for name in (
            'rangeFirst', 'rangeLast', 'inputKey')}, 'gainDb': gain, 'lufs': loudness, 'truePeakDbtp': peak,
            'achievedLufs': achieved_lufs, 'achievedTruePeakDbtp': achieved_peak, 'constraint': constraint})
        return {**result, 'recipe': recipe}


class Jobs:
    """One editor-owned analysis process at a time, with bounded receipt reuse."""
    def __init__(self):
        self.lock = threading.Lock()
        self.jobs = OrderedDict()
        self.cache = OrderedDict()
        self.current = None
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def start(self, state, data, context):
        plan = prepare(state, data)
        with self.lock:
            if self.closed:
                raise ValueError('This project window is closing')
            if self.current and self.current.is_alive():
                raise ValueError('Cancel or finish the current audio analysis first')
            ident = uuid.uuid4().hex
            cached = self.cache.get(plan.key)
            if cached is not None:
                self.cache.move_to_end(plan.key)
                cached = {**cached, **reply(plan)}
                if 'recipe' in cached:
                    cached['recipe'] = {**cached['recipe'], 'rangeFirst': plan.range_first,
                                        'rangeLast': plan.range_last}
            job = Job(ident, context, plan, cached)
            self.jobs[ident] = job
            if len(self.jobs) > MAX_RECEIPTS:
                self.jobs.popitem(last=False)
            if cached is None:
                thread = threading.Thread(target=self._run, args=(job,), daemon=True, name='mastering-analysis')
                self.current = thread
                job.thread = thread
                thread.start()
            return job.snapshot()

    def find(self, ident, context):
        with self.lock:
            job = self.jobs.get(ident) if isinstance(ident, str) else None
            if job is None or job.context != context:
                raise ValueError('This analysis has expired. Analyze the current selection again.')
            return job

    def _run(self, job):
        deadline = threading.Timer(JOB_TIMEOUT_SECONDS, job.cancel, args=('Audio analysis timed out',))
        deadline.daemon = True
        deadline.start()
        try:
            job.update(status='running')
            result = analyze(job)
            job.check()
            if any(file_identity(path) != identity for path, identity in job.analysis.inputs):
                raise ValueError('An original changed during analysis. Analyze the source again.')
            with self.lock, job.lock:
                job.check()
                self.cache[job.analysis.key] = result
                if len(self.cache) > MAX_RECEIPTS:
                    self.cache.popitem(last=False)
                job.state.update(status='complete', progress=1, message='Analysis complete', result=result)
        except Exception as error:
            status = 'cancelled' if job.cancelled == 'Analysis cancelled' else 'error'
            job.update(status=status, message=job.cancelled or str(error))
        finally:
            deadline.cancel()
            deadline.join()
            job.analysis = None

    def receipt(self, state, data, context):
        job = self.find(data.get('id'), context)
        snapshot = job.snapshot()
        result = snapshot.get('result', {})
        recipe = result.get('recipe')
        if snapshot['status'] != 'complete' or not recipe:
            raise ValueError('Finish a successful analysis before applying mastering')
        if (job.mode, job.scope, job.target) != (data.get('effect'), data.get('scope'), data.get('target')):
            raise ValueError('Select the same clip or track used for analysis')
        plan = prepare(state, {'mode': job.mode, 'scope': job.scope, 'target': job.target, 'options': recipe})
        if plan.key != result['inputKey']:
            raise ValueError('The selected audio changed after analysis. Analyze again before applying.')
        return {**recipe, 'rangeFirst': plan.range_first, 'rangeLast': plan.range_last}

    def close(self):
        with self.lock:
            self.closed = True
            jobs = list(self.jobs.values())
            thread = self.current
        for job in jobs:
            job.cancel()
        if thread:
            thread.join(timeout=10)
            if thread.is_alive():
                raise TimeoutError('The mastering analysis worker did not finish draining')
