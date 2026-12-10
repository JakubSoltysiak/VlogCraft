"""Loopback endpoints for offline media tools."""
from copy import deepcopy
from pathlib import Path
import json
import os
import subprocess

import camera_profiles
import media_ingest
import media_metadata
from project_store import atomic_write, io_path


def registry(host):
    return camera_profiles.Library(host.CAMERA_PREFERENCES or host.WORK / 'camera-profiles')


def pick(host, purpose, start_folder=None):
    if start_folder is not None and (not isinstance(start_folder, str) or not Path(start_folder).is_absolute()):
        raise ValueError('Choose an accessible starting folder')
    if purpose == 'files':
        return host.CHOOSE_MEDIA_FILES(start_folder) if host.CHOOSE_MEDIA_FILES else host.choose_files()
    if purpose in ('folder', 'destination'):
        if host.CHOOSE_MEDIA_FOLDER:
            return host.CHOOSE_MEDIA_FOLDER(start_folder)
        from tkinter import Tk, filedialog
        root = Tk()
        root.withdraw()
        root.attributes('-topmost', True)
        try:
            return filedialog.askdirectory(parent=root, title='Choose a local media folder')
        finally:
            root.destroy()
    raise ValueError('Unknown media chooser')


def start_ingest(host, data):
    mode, folder, paths = data.get('mode', 'linked'), data.get('folder'), data.get('paths')
    destination = data.get('destination')
    phone = data.get('phoneDestination')
    if mode not in ('linked', 'copy'):
        raise ValueError('Choose linked originals or local copies')
    if mode == 'copy' and (not isinstance(destination, str) or not Path(destination).is_absolute()):
        raise ValueError('Choose an explicit local copy destination')
    if phone is not None and (mode != 'linked' or not isinstance(phone, str) or
                              not Path(phone).is_absolute() or not io_path(phone).is_dir()):
        raise ValueError('Choose the local destination that contains the copied phone files')

    def ingest(task):
        task.stage = 'finding media'
        sources = media_ingest.source_paths(paths, folder, host.SUPPORTED, task)
        task.total = len(sources)
        if not sources:
            raise ValueError('The selected folder has no supported media')
        for item in sources:
            task.yield_to_foreground()
            source = Path(item)
            task.current = source.name
            task.bytes_done = task.bytes_total = 0

            def register(location):
                task.stage = 'reading media'
                return host.add_asset(location, auto_add=False, media_task=task,
                                      ingest_kind='copy' if mode == 'copy' else 'phone-copy' if phone else 'linked')
            try:
                if phone and not io_path(source).resolve().is_relative_to(io_path(phone).resolve()):
                    raise ValueError('Choose the local copies from the selected phone copy destination')
                if mode == 'copy':
                    task.stage = 'copying original'
                    asset = media_ingest.copy_original(source, destination, host.MEDIA_JOURNAL, task, register)
                else:
                    asset = register(source)
                task.assets.append(asset)
                if data.get('autoProxy') and host.needs_proxy(asset):
                    host.queue_proxy(asset)
            except media_ingest.Cancelled:
                raise
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                task.errors.append(f'{source.name}: {error}')
            task.done += 1
        task.check()

    return host.MEDIA_JOBS.start('Importing media', ingest)


def cadence(path, task, frame_count):
    count = 384
    result = task.run(['ffprobe', '-v', 'error', '-protocol_whitelist', 'file,pipe,crypto', '-select_streams', 'v:0',
                       '-read_intervals', f'%+#{count}', '-show_packets', '-show_entries', 'packet=pts',
                       '-of', 'json', str(path)], timeout=15,
                      creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        return 'unknown'
    packets = json.loads(result.stdout).get('packets', [])
    complete = frame_count == len(packets) and all('pts' in packet for packet in packets)
    return media_metadata.sampled_cadence(packets, complete)


def start_probe(host, data):
    ids = data.get('assetIds')
    if (not isinstance(ids, list) or not ids or len(ids) > 160 or not all(isinstance(a, str) for a in ids)):
        raise ValueError('Choose one or more assets to inspect')
    ids = set(ids)
    with host.LOCK:
        selected = [deepcopy(a) for a in host.STATE['assets'] if a['id'] in ids]
    if len(selected) != len(ids):
        raise ValueError('A selected asset is unavailable in this project')

    def fetch(task):
        task.total = len(selected)
        for asset in selected:
            task.yield_to_foreground()
            path = Path(asset['path'])
            task.stage = 'reading capture metadata'
            task.current = asset['name']
            try:
                location = io_path(path)
                before = media_ingest.stamp(location.stat())
                if asset.get('size', before[2]) != before[2] or asset.get('sourceModifiedNs', before[3]) != before[3]:
                    raise ValueError('The original changed. Relink it to review the replacement.')
                inspected = host.probe(location, media_task=task)
                capture = inspected['captureMetadata']
                if asset['kind'] == 'video' and data.get('checkCadence') is True:
                    capture['video']['cadence'] = cadence(location, task, capture['video'].get('frameCount'))
                if media_ingest.stamp(location.stat()) != before:
                    raise ValueError('The original changed during inspection')
                task.check()
                with host.LOCK:
                    replacement = deepcopy(host.STATE)
                    current = next((a for a in replacement['assets'] if a['id'] == asset['id']), None)
                    if not current or host.cache_id(current) != host.cache_id(asset):
                        raise ValueError('The source was replaced during inspection')
                    current['captureMetadata'] = capture
                    current['sourceModifiedNs'] = before[3]
                    host.save_state(replacement)
                task.assets.append(current)
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                task.errors.append(f'{asset["name"]}: {error}')
            task.done += 1
        task.check()

    return host.MEDIA_JOBS.start('Inspecting metadata', fetch)


def start_relink(host, aid, path):
    def replace(task):
        task.total = 1
        task.current = Path(path).name
        task.stage = 'checking replacement'
        task.assets.append(host.relink_asset(aid, Path(path), media_task=task))
        task.done = 1
    return host.MEDIA_JOBS.start('Relinking media', replace)


def respond(host, path, data):
    if path == 'media/pick':
        return {'selection': pick(host, data.get('purpose'), data.get('folder'))}
    if path == 'media/open-folder':
        folder = data.get('path')
        if os.name != 'nt' or not isinstance(folder, str) or not Path(folder).is_absolute() or not io_path(folder).is_dir():
            raise ValueError('Choose an accessible local destination')
        os.startfile(str(Path(folder)), 'explore')
        return {'opened': True}
    if path == 'media/destination':
        io_path(host.MEDIA).mkdir(parents=True, exist_ok=True)
        return {'path': str(host.MEDIA)}
    if path == 'media/start':
        return start_ingest(host, data).public()
    if path == 'media/probe':
        return start_probe(host, data).public()
    if path == 'media/cancel':
        return host.MEDIA_JOBS.cancel(data.get('id'))
    library = registry(host)
    if path == 'camera/create':
        value = camera_profiles.create(data.get('manufacturer'), data.get('model'), data.get('notes', ''))
        return {'profile': library.put(value)}
    if path == 'camera/import':
        return {'profile': library.put(data.get('profile'))}
    if path == 'camera/export':
        profile = library.get(data.get('id'), data.get('version'))
        if host.CHOOSE_CAMERA_EXPORT is None:
            return {'profile': profile}
        filename = f"{profile['id']}-v{profile['version']}.vlogcraft-camera.json"
        selected = host.CHOOSE_CAMERA_EXPORT(filename)
        if not selected:
            return {'cancelled': True}
        target = Path(selected)
        if target.suffix.casefold() != '.json':
            raise ValueError('Camera profiles export as JSON files')
        with host.LOCK:
            blocked = [Path(asset['path']) for asset in host.STATE['assets']] + [host.PROJECT]
        path = io_path(target).resolve()
        if path.is_relative_to(library.folder.resolve()) or any(path == io_path(item).resolve() for item in blocked):
            raise ValueError('Choose a destination outside the camera registry, project and source files')
        atomic_write(path,(json.dumps(profile,ensure_ascii=False,indent=2)+'\n').encode('utf-8'))
        return {'saved': True}
    if path == 'camera/read':
        return {'profile': library.get(data.get('id'), data.get('version'))}
    if path == 'camera/favorite':
        library.favorite(data.get('id'), data.get('favorite'))
        return {'saved': True}
    if path == 'camera/assignment':
        profile = library.get(data.get('id'), data.get('version'))
        return {'assignment': camera_profiles.assignment(profile, data.get('lens'), data.get('mode'))}
    if path == 'camera/recognition':
        profiles = library.list()
        with host.LOCK:
            assets = list(host.STATE['assets'])
        found = {}
        by_id = {profile['id']:profile for profile in profiles}
        for asset in assets:
            detection = camera_profiles.recognize(asset.get('captureMetadata', {}), profiles)
            profile_ref = detection['profile']
            candidates = camera_profiles.possible_modes(asset, by_id[profile_ref['id']]) if profile_ref else []
            found[asset['id']] = {**detection,'signalMode':media_metadata.mode_evidence(asset),
                                 'modeCandidates':candidates}
        return {'assets': found}
    raise ValueError('Unknown media command')
