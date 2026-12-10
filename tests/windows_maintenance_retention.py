"""Verify that installed maintenance preserves completed disposable editor fixtures."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
from unittest.mock import patch

from windows_maintenance_lifecycle import EXE
from windows_release import sha256
from windows_session import session


def preference_folder(project):
    for name in ('preferences', 'prefs'):
        folder = project.parent/name
        if folder.is_dir():
            return folder
    raise ValueError('Expected the editor test fixture preferences beside its project.')


def snapshot(root, project_names):
    files = {}
    cases = {}

    def retain(path, role):
        path = path.resolve(strict=True)
        if not path.is_file() or not path.is_relative_to(root):
            raise ValueError(f'The {role} fixture must be a file inside the isolated QA directory.')
        files[path.relative_to(root).as_posix()] = {'role': role, 'sha256': sha256(path)}

    for selected in project_names:
        project = (root/selected).resolve(strict=True)
        retain(project, 'project')
        document = json.loads(project.read_bytes())
        library = document['output'].get('mediaLibrary') or {}
        clips = [clip for track in document['tracks'] for clip in track['clips']]
        cases[selected] = {
            'name': document['name'],
            'assets': len(document.get('assets', [])),
            'clips': len(clips),
            'graded': sum(bool(clip.get('managedGrade')) for clip in clips),
            'collections': len(library.get('bins', [])) + len(library.get('smart', [])),
            'embedded_luts': len(document.get('luts', {})),
        }
        backup = project.with_name(project.name+'.bak')
        if backup.is_file():
            retain(backup, 'project backup')
        data = project.with_name(project.name+'.data')
        checkpoint = data/'recovery-checkpoint.json'
        if checkpoint.is_file():
            retain(checkpoint, 'recovery checkpoint')
        for asset in document.get('assets', []):
            if not asset.get('path'):
                continue
            media = Path(asset['path'])
            if not media.is_absolute():
                media = project.parent/media
            retain(media, 'imported copy' if asset.get('ingest') in ('copy', 'phone-copy') else 'linked original')
        preferences = preference_folder(project)
        for file in preferences.rglob('*'):
            if not file.is_file() or file.suffix == '.lock':
                continue
            relative = file.relative_to(preferences)
            if 'webview-profiles' in relative.parts:
                continue
            role = 'camera profile or favorite' if 'camera-profiles' in relative.parts else (
                'grade preset' if 'creative-presets' in relative.parts else 'editor preference')
            retain(file, role)
    if not files:
        raise ValueError('No retention fixtures were supplied.')
    return {'projects': cases, 'files': files, 'counts': dict(Counter(file['role'] for file in files.values()))}


def reopen(root, captured):
    observations = []
    for index, (relative, expected) in enumerate(captured['projects'].items()):
        project = root/relative
        fresh = root/f'reopened-after-reinstall-{index+1}'
        with patch.dict(os.environ, {'VLOGCRAFT_PREFERENCES_DIR': str(preference_folder(project))}):
            with session(EXE, fresh, offline=True, project_path=project) as (page, _, _, errors):
                page._vlogcraft_intentional_detach = True
                observed = page.evaluate("""()=>{
                    const clips=state.tracks.flatMap(track=>track.clips);
                    const library=state.output.mediaLibrary||{};
                    return {name:state.name, assets:state.assets.length, clips:clips.length,
                      graded:clips.filter(clip=>!!clip.managedGrade).length,
                      collections:(library.bins?.length||0)+(library.smart?.length||0),
                      embedded_luts:Object.keys(state.luts||{}).length};
                }""")
                assert observed == expected, (observed, expected)
                assert not errors, errors
                observations.append({**observed, 'opened_in_installed_editor': True})
        ownership = json.loads((fresh/'process-ownership.json').read_bytes())
        assert ownership['remaining_owned_processes'] == 0 and ownership['job_members_at_cleanup'] == 0
        assert sha256(project) == captured['files'][relative]['sha256'], 'Reopening changed the saved project'
    return observations


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=('snapshot', 'verify', 'reopen'))
    parser.add_argument('root', type=Path)
    parser.add_argument('receipt', type=Path)
    parser.add_argument('--projects', nargs='+')
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    if args.stage == 'snapshot':
        assert args.projects
        report = snapshot(root, args.projects)
        args.receipt.write_text(json.dumps(report, indent=2), encoding='utf-8')
        print(json.dumps(report['counts'], indent=2))
    else:
        captured = json.loads(args.receipt.read_bytes())
        now = snapshot(root, captured['projects'])
        changed = [key for key, file in captured['files'].items() if now['files'].get(key) != file]
        assert not changed, f'Changed fixture files: {changed}'
        if args.stage == 'reopen':
            print(json.dumps(reopen(root, captured), indent=2))
        else:
            print(json.dumps({'unchanged': captured['counts']}, indent=2))
