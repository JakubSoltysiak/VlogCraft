"""Admission for the versioned per-video grade across program and delivery routes."""
import managed_grade
from color_management import CAMERA_PROFILES

REMEDY = ('Choose managed Composited monitoring or ordinary managed SDR, HDR10 or HDR10+ '
          'Edited Master export, or bypass the managed creative grade.')


def active_clips(tracks, library=None):
    for track in tracks:
        if track.get('hidden') or track['type'] != 'video':
            continue
        for clip in track['clips']:
            if managed_grade.FIELD in clip:
                if library is not None:
                    managed_grade.validate_dependencies(clip, library)
                if managed_grade.active(clip):
                    yield clip
            if clip.get('kind') == 'sequence':
                yield from active_clips(clip['children'], library)


def cameras(tracks):
    for track in tracks:
        # Checkpoint picture recipes already contain only picture tracks and
        # deliberately omit the track type to keep soundtrack edits independent.
        if track.get('hidden') or track.get('type', 'video') != 'video':
            continue
        for clip in track['clips']:
            if clip.get('inputColor', {}).get('profile') in CAMERA_PROFILES:
                yield clip
            if clip.get('kind') == 'sequence':
                yield from cameras(clip['children'])


def refuse(state, route, error=ValueError):
    if next(cameras(state['tracks']), None) is not None:
        raise error(f'{route} cannot apply the selected camera input interpretation. Choose managed Composited monitoring or ordinary managed delivery.')
    clip = next(active_clips(state['tracks'], state.get('luts', {})), None)
    if clip is not None:
        name = 'managed creative grade' if clip[managed_grade.FIELD]['version'] >= 2 else 'managed luminance curve'
        raise error(f'{route} cannot apply the {name}. {REMEDY}')


def implementation(tracks):
    from sequences import clips
    camera = bool(next(cameras(tracks), None))
    suffix = "+camera-input-v1" if camera else ""
    version_one_active = False
    if any(c.get(managed_grade.FIELD,{}).get('version')==3 for c in clips(tracks)):
        return managed_grade.RGB_IMPLEMENTATION+'+selective-v1'+suffix
    for clip in clips(tracks):
        grade = clip.get(managed_grade.FIELD)
        if grade is None:
            continue
        if grade['version'] == 2:
            return managed_grade.RGB_IMPLEMENTATION + suffix
        version_one_active |= managed_grade.active(clip)
    return managed_grade.IMPLEMENTATION + suffix if version_one_active else ("camera-input-v1" if camera else None)


def check_delivery(state, request, review):
    """Check project and effective output before encoder discovery, receipts or media work."""
    clips = list(active_clips(state['tracks'], state.get('luts', {})))
    camera = list(cameras(state['tracks']))
    if not clips and not camera:
        return False
    grade = 'managed creative grade' if any(c[managed_grade.FIELD]['version'] >= 2 for c in clips) else 'managed luminance curve'
    if camera:
        grade = 'managed camera input interpretation'
    if not state['output'].get('color'):
        raise ValueError(f'The {grade} needs a managed project output. {REMEDY}')
    delivery = request.get('delivery', 'render')
    experiments = ('experimentalFirstExport', 'experimentalMixedExport', 'experimentalMixedFirstExport',
                   'comparisonMaster', 'frameRange', 'checkpointGrid', 'checkpointCamera',
                   'checkpointX265Pool', 'checkpointRasterOverlap')
    if (review or delivery not in ('render', 'hdr10plus-master') or request.get('checkpointExport')
            or any(key in request for key in experiments)):
        raise ValueError(f'This delivery cannot apply the {grade}. {REMEDY}')
    settings = request.get('settings', {})
    if not isinstance(settings, dict):
        raise ValueError('Invalid managed export settings')
    output = dict(state['output'], **settings)
    if delivery == 'render' and output != state['output']:
        # Ordinary Render uses the saved output settings. The dedicated Edited
        # Master route validates and freezes its own explicit overrides.
        raise ValueError('Apply the managed output settings to the project before ordinary export.')
    color = output.get('color')
    if not isinstance(color, dict):
        raise ValueError(REMEDY)
    mode = color.get('output')
    encoder = output.get('encoder')
    if (mode == 'sdr' and encoder not in ('libx264', 'libx265') or
            mode == 'hdr10' and encoder != 'libx265' or mode not in ('sdr','hdr10') or
            delivery == 'hdr10plus-master' and mode != 'hdr10'):
        raise ValueError(f'The {grade} requires a supported CPU delivery. {REMEDY}')
    import hdr_render
    assets = {asset['id']: asset for asset in state['assets']}
    for clip in clips + camera:
        hdr_render.layer_contract(assets, clip, output['width'], output['height'])
    return True
