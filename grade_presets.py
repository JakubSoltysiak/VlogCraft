"""Small per-user library. Each versioned entry owns its validated LUT payload."""
import hashlib
import json
from pathlib import Path
import threading
import managed_grade
import project_store

LOCK=threading.RLock()

def pathname(root,name):
    if not isinstance(name,str) or not 1<=len(name.strip())<=64 or not name.isprintable():
        raise ValueError('Enter a printable preset name of 1–64 characters')
    key=hashlib.sha256(name.strip().casefold().encode()).hexdigest()
    return Path(root)/'creative-presets'/(key+'.json')

def names(root):
    result=[]
    for f in (Path(root)/'creative-presets').glob('*.json'):
        if len(f.stem)!=64:continue
        row=json.loads(f.read_bytes())
        if row.get('version')!=1 or pathname(root,row.get('name'))!=f:raise ValueError('Invalid saved preset')
        result.append(row['name'])
    return sorted(result,key=str.casefold)

def save(root,name,grade,library):
    f=pathname(root,name)
    grade=managed_grade.validate(grade)
    managed_grade.validate_dependencies({'kind':'video','managedGrade':grade},library)
    lut=grade.get('lut')
    row={'version':1,'name':name.strip(),'grade':grade,'luts':{lut['id']:library[lut['id']]} if lut else {}}
    with LOCK:
        if f.exists():raise ValueError('Choose a new preset name or remove the previous preset')
        if len(names(root))>=64:raise ValueError('Remove a user preset before saving another')
        f.parent.mkdir(parents=True,exist_ok=True)
        project_store.atomic_write(f,json.dumps(row,ensure_ascii=False,allow_nan=False).encode())
    return row['name']

def read(root,name):
    f=pathname(root,name)
    with LOCK:row=json.loads(f.read_bytes())
    if row.get('version')!=1 or pathname(root,row.get('name'))!=f:raise ValueError('Unsupported creative preset')
    grade=managed_grade.validate(row['grade'])
    lib=row['luts']
    if set(lib)!=({grade['lut']['id']} if grade.get('lut') else set()):raise ValueError('Invalid preset dependencies')
    managed_grade.validate_dependencies({'kind':'video','managedGrade':grade},lib)
    return {'grade':grade,'luts':lib}

def remove(root,name):
    with LOCK:pathname(root,name).unlink()
