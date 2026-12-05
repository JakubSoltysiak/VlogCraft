"""Original-timeline inputs needed to reproduce a mastered window or delivery."""
from mastering_settings import require_flat


def recipe(state):
    require_flat(state)
    track_fields = ('id', 'type', 'volume', 'hidden', 'muted', 'solo', 'mastering')
    clip_fields = ('id', 'kind', 'assetId', 'linkId', 'transitionIn', 'position', 'start', 'end',
                   'speed', 'volume', 'fadeIn', 'fadeOut', 'audioDetached', 'bass', 'treble',
                   'pan', 'compress', 'mastering')
    asset_fields = ('id', 'kind', 'path', 'hasAudio', 'audioChannels', 'audioChannelLayout',
                    'audioSampleRate', 'duration', 'videoEnd')
    tracks = []
    used = set()
    for track in state['tracks']:
        clips = []
        for clip in track['clips']:
            item = {key:clip[key] for key in clip_fields if key in clip}
            if clip.get('keys', {}).get('volume'):
                item['keys'] = {'volume':clip['keys']['volume']}
            clips.append(item)
            used.add(clip.get('assetId'))
        tracks.append({**{key:track[key] for key in track_fields if key in track}, 'clips':clips})
    assets = [{key:asset[key] for key in asset_fields if key in asset} for asset in state['assets']
              if asset['id'] in used]
    output = {key:state['output'][key] for key in ('fps','mastering') if key in state['output']}
    return {'output':output, 'tracks':tracks, 'assets':assets}
