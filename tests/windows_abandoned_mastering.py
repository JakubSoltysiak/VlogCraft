"""Verify installed Storage reclamation on one retained, owned dense export fixture."""
from hashlib import file_digest
import json
from pathlib import Path
import sys
from windows_audio_mastering import session


def digest(path):
    with path.open('rb') as f:return file_digest(f,'sha256').hexdigest()


def verify(exe, root, evidence):
    doc=root/'Boundary.vlogcraft'
    dest=root/'dense-edit.mp4'
    scratch,=root.glob('.vlogcraft_*')
    catalog=root/'Boundary.vlogcraft.data/export-ownership'
    entry,=catalog.glob('*.json')
    marker=scratch/'.vlogcraft-owner'
    assert entry.stem==marker.read_text('ascii') and scratch.name=='.vlogcraft_'+entry.stem
    assert (scratch/'programme-track-1-premix.f64').is_file()
    paths=[dest,doc,*{Path(a['path']) for a in json.loads(doc.read_bytes())['assets']}]
    before={p:digest(p) for p in paths}
    size=sum(p.stat().st_size for p in scratch.iterdir() if p.is_file())
    evidence.mkdir(parents=True,exist_ok=True)
    # The installed harness deliberately requires a document owned by the
    # parent of its session directory. Keep that isolation for old receipts.
    with session(exe,root/'reclaim-session',project_path=doc,offline=True) as (page,_,__,errors):
        result=page.evaluate("request('storage/clear-export-scratch','POST',{confirmed:true})")
        assert result=={'count':1} and not errors,result
    assert not list(catalog.iterdir()) and not scratch.exists()
    assert before=={p:digest(p) for p in paths}
    (evidence/'reclaimed.json').write_text(json.dumps(dict(bytes=size,protected_files=len(before),
                              published_mp4_sha256=before[dest],surviving_scratch=False),indent=2))


if __name__=='__main__':verify(*(Path(arg).resolve() for arg in sys.argv[1:]))
