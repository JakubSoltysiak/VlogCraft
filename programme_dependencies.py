"""Original-timeline inputs needed to reproduce a mastered window or delivery."""
import hashlib
import os
from pathlib import Path

from mastering_settings import require_flat

if os.name == 'nt':
    import ctypes
    from ctypes import wintypes
    import msvcrt

    class _FileBasicInfo(ctypes.Structure):
        _fields_ = [('creation', ctypes.c_int64), ('access', ctypes.c_int64),
                    ('write', ctypes.c_int64), ('change', ctypes.c_int64),
                    ('attributes', wintypes.DWORD)]

    _basic_info = ctypes.WinDLL('kernel32', use_last_error=True).GetFileInformationByHandleEx
    _basic_info.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    _basic_info.restype = wintypes.BOOL


def audio_source_identity(path, *, cancelled=lambda:False):
    """Identify in-place rewrites even when an application restores the file's mtime."""
    path = Path(path).resolve()
    try:
        with path.open('rb') as source:
            stat = os.fstat(source.fileno())
            change = stat.st_ctime_ns
            if os.name == 'nt':
                # Python 3.11 st_ctime on Windows is creation time. NTFS also
                # maintains a separate change time for data and attribute writes.
                info = _FileBasicInfo()
                handle = msvcrt.get_osfhandle(source.fileno())
                if _basic_info(handle, 0, ctypes.byref(info), ctypes.sizeof(info)) and info.change:
                    change = info.change
                else:
                    # Some filesystem providers omit change time. Use content
                    # on those volumes instead of trusting restorable dates.
                    digest = hashlib.sha256()
                    while block := source.read(1024*1024):
                        if cancelled():
                            raise RuntimeError('Audio source inspection cancelled')
                        digest.update(block)
                    change = digest.hexdigest()
            return [str(path),stat.st_size,stat.st_mtime_ns,change,stat.st_dev,stat.st_ino]
    except FileNotFoundError:
        return [str(path),None]


def recipe(state):
    from mastering_dsp import bounds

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
        if track.get('role') == 'captions':
            continue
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
    result = {'output':output, 'tracks':tracks, 'assets':assets}
    if any(track.get('role') == 'captions' for track in state['tracks']):
        endpoint = bounds(state)
        if endpoint > bounds(result):
            result['_programmeEndSample'] = endpoint
    return result
