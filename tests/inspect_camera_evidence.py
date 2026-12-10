"""Read authorized local sources without publishing their names, tags, paths or hashes."""
import argparse
import hashlib
import json
from pathlib import Path
import camera_profiles
import server


def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').digest()


def inspect(folder):
    profile=camera_profiles.bundled()
    files=sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in {'.mp4','.mov','.mkv'})
    if not files:raise ValueError('No supported camera recordings were found')
    before={p:digest(p) for p in files}
    counts={};formats=[]
    for p in files:
        a=server.probe(p);observed=a['captureMetadata']
        match=camera_profiles.recognize(observed,[profile])['status']
        counts[match]=counts.get(match,0)+1
        formats.append({'raster':[a.get('width'),a.get('height')],'transfer':a.get('colorTransfer'),
            'nominal_rate':observed['video'].get('nominalRate'),'recognition':match,
            'embedded_model_present':bool(observed['tags'].get('model'))})
    assert before=={p:digest(p) for p in files}
    return {'sources':len(files),'hashes_unchanged':True,'recognition_counts':counts,'technical_observations':formats}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('folder',type=Path)
    p.add_argument('out',type=Path);a=p.parse_args()
    if a.out.resolve().is_relative_to(a.folder.resolve()):raise ValueError('Keep evidence outside original media')
    a.out.write_text(json.dumps(inspect(a.folder),indent=2)+'\n',encoding='utf8')
