"""Versioned project recipes for continuous mono/stereo mastering."""
import math
import re

VERSION = 1
SAMPLE_RATE = 48000
MAX_SAMPLE = 2**53 - 1
MAX_DUCK_POINTS = 60000

NORMALIZATION_LIMITS = {
    'targetLufs': (-36, -10),
    'peakLimitDbtp': (-12, -.1),
    'maxGainDb': (0, 18),
}
DUCK_LIMITS = {
    'depthDb': (1, 30),
    'thresholdDb': (-70, -6),
    'attackMs': (5, 1000),
    'holdMs': (0, 2000),
    'releaseMs': (20, 5000),
}
COMPRESSOR_LIMITS = {
    'thresholdDb': (-48, 0),
    'ratio': (1, 10),
    'attackMs': (.5, 200),
    'releaseMs': (10, 2000),
    'kneeDb': (0, 18),
    'makeupDb': (0, 12),
}
LIMITER_LIMITS = {'ceilingDbtp': (-12, 0)}
SCOPES = {'clip': {'normalization', 'compressor'}, 'track': {'normalization', 'duck'},
          'master': {'limiter'}}
CONSTRAINTS = {'gain', 'peak', 'gain-and-peak', 'attenuation'}


def get(owner, effect):
    """Return a recipe only when the stage can change audio."""
    settings = owner.get('mastering') or {}
    recipe = settings.get(effect)
    if not recipe or recipe.get('enabled', True) is False:
        return None
    if effect == 'normalization' and recipe['gainDb'] == 0:
        return None
    if effect == 'compressor' and recipe['ratio'] == 1 and recipe['makeupDb'] == 0:
        return None
    return recipe


def owners(tracks):
    for track in tracks:
        yield track, 'track'
        for clip in track['clips']:
            yield clip, 'clip'
            if clip.get('kind') == 'sequence':
                yield from owners(clip['children'])


def active(state):
    if get(state.get('output', {}), 'limiter'):
        return True
    return any(get(owner, effect) for owner, scope in owners(state.get('tracks', ()))
               for effect in SCOPES[scope])


def number(value, name, limits):
    low, high = limits
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f'{name} must be between {low} and {high}')
    return float(value)


def controls(raw, limits):
    return {name: number(raw.get(name), name, bounds) for name, bounds in limits.items()}


def identifier(value, message):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', value):
        raise ValueError(message)
    return value


def checked_range(recipe, raw):
    first, last = raw.get('rangeFirst'), raw.get('rangeLast')
    if type(first) is not int or type(last) is not int or not 0 <= first < last <= MAX_SAMPLE:
        raise ValueError('Invalid mastering sample range')
    key = raw.get('inputKey')
    if not isinstance(key, str) or not re.fullmatch('[a-f0-9]{64}', key):
        raise ValueError('Invalid analysis identity')
    recipe.update(rangeFirst=first, rangeLast=last, inputKey=key)


def recipe_for(effect, raw):
    if not isinstance(raw, dict):
        raise ValueError('Invalid mastering process')
    if effect == 'normalization':
        recipe = controls(raw, NORMALIZATION_LIMITS)
        recipe.update(controls(raw, {
            'gainDb': (-120, 18), 'lufs': (-70, 80), 'truePeakDbtp': (-150, 100),
            'achievedLufs': (-70, 80), 'achievedTruePeakDbtp': (-150, 100),
        }))
        constraint = raw.get('constraint')
        if constraint is not None and (not isinstance(constraint, str) or constraint not in CONSTRAINTS):
            raise ValueError('Invalid loudness constraint')
        if constraint is not None:
            recipe['constraint'] = constraint
        if recipe['gainDb'] > recipe['maxGainDb']:
            raise ValueError('Proposed gain exceeds the selected maximum')
        checked_range(recipe, raw)
    elif effect == 'duck':
        recipe = controls(raw, DUCK_LIMITS)
        recipe['sourceId'] = identifier(raw.get('sourceId'), 'Choose a foreground track')
        checked_range(recipe, raw)
        points = raw.get('points')
        regions = raw.get('regions')
        if (not isinstance(points, list) or not 2 <= len(points) <= MAX_DUCK_POINTS
                or type(regions) is not int or not 1 <= regions <= MAX_DUCK_POINTS):
            raise ValueError('Invalid ducking envelope')
        previous = -1
        checked = []
        last_possible = recipe['rangeLast'] + math.ceil(
            (recipe['holdMs'] + recipe['releaseMs']) * SAMPLE_RATE / 1000)
        for point in points:
            if not isinstance(point, list) or len(point) != 2:
                raise ValueError('Invalid ducking envelope point')
            sample, gain = point
            if type(sample) is not int or not previous < sample <= min(last_possible, MAX_SAMPLE):
                raise ValueError('Ducking envelope samples must be in sequence order')
            previous = sample
            checked.append([sample, number(gain, 'Ducking gain', (-recipe['depthDb'], 0))])
        if checked[0][1] != 0 or checked[-1][1] != 0 or all(point[1] == 0 for point in checked):
            raise ValueError('The ducking envelope must start and finish at unity gain')
        recipe.update(points=checked, regions=regions)
    elif effect == 'compressor':
        recipe = controls(raw, COMPRESSOR_LIMITS)
    elif effect == 'limiter':
        recipe = controls(raw, LIMITER_LIMITS)
    else:
        raise ValueError('Unknown mastering process')
    if 'enabled' in raw:
        if type(raw['enabled']) is not bool:
            raise ValueError('Invalid mastering bypass')
        if not raw['enabled']:
            recipe['enabled'] = False
    optional = {'enabled', 'constraint'} if effect == 'normalization' else {'enabled'}
    if set(raw) - set(recipe) - optional:
        raise ValueError('Unknown mastering recipe setting')
    return recipe


def validated_settings(raw, scope):
    if (not isinstance(raw, dict) or type(raw.get('version')) is not int
            or raw['version'] != VERSION or set(raw) - SCOPES[scope] - {'version'}):
        raise ValueError('Unsupported mastering settings')
    checked = {'version': VERSION}
    for effect in SCOPES[scope]:
        if effect in raw:
            checked[effect] = recipe_for(effect, raw[effect])
    return checked if len(checked) > 1 else None


def set_recipe(owner, effect, recipe):
    settings = {**owner.get('mastering', {}), 'version': VERSION}
    if recipe is None:
        settings.pop(effect, None)
    else:
        settings[effect] = recipe
    if len(settings) > 1:
        owner['mastering'] = settings
    else:
        owner.pop('mastering', None)


def source_asset(clip, assets):
    asset = assets.get(clip.get('assetId'))
    if asset and asset.get('hasAudio') and not clip.get('audioDetached'):
        return asset
    return None


def require_layout(asset):
    channels = asset.get('audioChannels')
    layout = asset.get('audioChannelLayout')
    if (channels not in (None, 1, 2) or layout not in (None, '', 'unknown', 'mono', 'stereo')
            or channels == 1 and layout == 'stereo' or channels == 2 and layout == 'mono'):
        raise ValueError('Mastering requires mono or stereo source audio. Bypass mastering for this project.')


def require_flat(state):
    if any(clip.get('kind') == 'sequence' for track in state['tracks'] for clip in track['clips']):
        raise ValueError('Expand nested sequences before enabling or analyzing mastering')


def validate_project(state, base):
    assets = {asset['id']: asset for asset in state['assets']}
    tracks = {track['id']: track for track in state['tracks']}
    previous = {track['id']: track for track in base.get('tracks', ())}
    mastering_active = active(state)
    if mastering_active:
        require_flat(state)
    routes = {}
    for tid, track in tracks.items():
        old_track = previous.get(tid, {})
        track_changed = track.get('mastering') != old_track.get('mastering')
        if track_changed and old_track and (old_track.get('locked') or track.get('locked')):
            raise ValueError('Unlock the track before changing mastering')
        track_normalization = get(track, 'normalization')
        duck = get(track, 'duck')
        if duck:
            source_id = duck['sourceId']
            if source_id == tid:
                raise ValueError('Choose a different foreground track')
            # Keep the existing frozen result when an original source track is deleted.
            if source_id not in tracks and duck != get(old_track, 'duck'):
                raise ValueError('The foreground track is unavailable')
            routes[tid] = source_id
        old_clips = {clip['id']: clip for clip in old_track.get('clips', ())}
        for clip in track['clips']:
            old_clip = old_clips.get(clip['id'], {})
            if old_clip and clip.get('mastering') != old_clip.get('mastering') and (
                    track.get('locked') or old_track.get('locked') or clip.get('locked') or old_clip.get('locked')):
                raise ValueError('Unlock the clip and its track before changing mastering')
            asset = source_asset(clip, assets)
            clip_normalization = get(clip, 'normalization')
            if track_normalization and clip_normalization:
                raise ValueError('Bypass clip normalization before enabling normalization on its track')
            if not asset and (clip_normalization or get(clip, 'compressor')):
                raise ValueError('Clip mastering requires active source audio')
            if asset and mastering_active:
                # Any track may be unmuted later. Disabled processing keeps legacy layouts available.
                require_layout(asset)
    checked = set()
    for track_id in routes:
        pending = set()
        while track_id in routes and track_id not in checked:
            if track_id in pending:
                raise ValueError('Ducking routes form a cycle. Choose another foreground track.')
            pending.add(track_id)
            track_id = routes[track_id]
        checked.update(pending)
