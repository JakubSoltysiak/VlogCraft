"""Admission for the versioned per-video grade across program and delivery routes."""
import managed_grade

REMEDY = ('Choose managed Composited monitoring or ordinary managed SDR, HDR10 or HDR10+ '
          'Edited Master export, or bypass the managed luminance curve.')


def active_clips(tracks):
    for track in tracks:
        if track.get('hidden') or track['type'] != 'video':
            continue
        for clip in track['clips']:
            if managed_grade.FIELD in clip and managed_grade.active(clip):
                yield clip
            if clip.get('kind') == 'sequence':
                yield from active_clips(clip['children'])


def refuse(state, route, error=ValueError):
    if next(active_clips(state['tracks']), None) is not None:
        raise error(f'{route} cannot apply the managed luminance curve. {REMEDY}')


def check_delivery(state, request, review):
    """Check project and effective output before encoder discovery, receipts or media work."""
    clips = list(active_clips(state['tracks']))
    if not clips:
        return False
    if not state['output'].get('color'):
        raise ValueError(f'The managed luminance curve needs a managed project output. {REMEDY}')
    delivery = request.get('delivery', 'render')
    experiments = ('experimentalFirstExport', 'experimentalMixedExport', 'experimentalMixedFirstExport',
                   'comparisonMaster', 'frameRange', 'checkpointGrid', 'checkpointCamera',
                   'checkpointX265Pool', 'checkpointRasterOverlap')
    if (review or delivery not in ('render', 'hdr10plus-master') or request.get('checkpointExport')
            or any(key in request for key in experiments)):
        raise ValueError(f'This delivery cannot apply the managed luminance curve. {REMEDY}')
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
        raise ValueError(f'The managed luminance curve requires a supported CPU delivery. {REMEDY}')
    import hdr_render
    assets = {asset['id']: asset for asset in state['assets']}
    for clip in clips:
        hdr_render.layer_contract(assets, clip, output['width'], output['height'])
    return True
