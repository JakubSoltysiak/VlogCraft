"""Run the predeclared PR #31 crossover using only the isolated development product."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
PARENT = 'parent'
CANDIDATE = 'candidate'
HASHES = {
    PARENT: ('867dfd54fe682afdb66f11db400f2a0123fe380ce290f0f1a92c531ec63244c6',
             '9dfcd95545e527e7813261bf4636ef1c849252a56de341b2f1eac3b3f758ad4c'),
    CANDIDATE: ('36302e09be143ad3274c8befa8ab17d02b624f06fd68056d38e8a94531ce9d21',
                '41e8dfca82f7c0a45a9a6ea2c88755cb3a5687c3848e969422e4caf5c43469ce')
}
FFMPEG = '589e50b766d251afdf181dd664d40bd94407e200b019989fd7468c7d118a28d0'
DAILY = '94e4410e642e59b351686fa9e190a4157bb64aeac49532a49827f60c1dcc185d'


def digest(path):
    with path.open('rb') as handle:
        return hashlib.file_digest(handle,'sha256').hexdigest()


def plan():
    for pair, first in enumerate((PARENT,CANDIDATE,CANDIDATE,PARENT,PARENT,CANDIDATE),1):
        for build in (first, CANDIDATE if first==PARENT else PARENT):
            for startup in (('immediate','settled') if pair%2 else ('settled','immediate')):
                observe = startup=='settled' and pair in (1,2,5,6)
                if observe and pair in (1,5):
                    yield pair, build, startup, 'neutral', True
                yield pair, build, startup, 'neutral', False
                if observe and pair in (2,6):
                    yield pair, build, startup, 'neutral', True
            if pair in (2,5):
                yield pair, build, 'settled', 'legacy', False


def command(folder, name, arguments):
    with (folder/(name+'.out')).open('xb') as out, (folder/(name+'.err')).open('xb') as err:
        proc=subprocess.Popen([sys.executable,'-u',*map(str,arguments)],cwd=ROOT,stdout=out,stderr=err)
        start=time.monotonic()
        print(name, 'pid',proc.pid,'started',flush=True)
        status=proc.wait()
        print(name,'pid',proc.pid,'exit',status,'seconds',round(time.monotonic()-start,3),flush=True)
        return status


def campaign(args):
    packages={PARENT:args.parent.resolve(), CANDIDATE:args.candidate.resolve()}
    for build, msi in packages.items():
        assert digest(msi)==HASHES[build][0], 'Unexpected comparison MSI'
    assert digest(args.daily)==DAILY
    exe=Path(os.environ['LOCALAPPDATA'])/'Programs/VlogCraft Studio Development/VlogCraftStudio.exe'
    assert not exe.parent.exists(), 'Development slot is already occupied'
    folder=args.results.resolve()
    folder.mkdir(parents=True,exist_ok=False)
    rows=list(plan())
    (folder/'plan.json').write_text(json.dumps(rows,indent=2))
    active=None
    receipt=None

    def lifecycle(action, label, build, record):
        rc=command(folder,label,('tests/windows_development_install.py',action,packages[build],args.daily,record))
        if rc:raise RuntimeError('Installer lifecycle failed: '+label)

    try:
        for index,(pair,build,startup,grade,observe) in enumerate(rows):
            name=f'{index+1:02}-pair{pair}-{build}-{startup}-{grade}'+('-observer' if observe else '')
            if active!=build:
                if active:
                    lifecycle('uninstall',name+'-remove',active,receipt)
                    active=None
                receipt=folder/(name+'-installation')
                lifecycle('install',name+'-install',build, receipt)
                active=build
                assert digest(exe)==HASHES[build][1]
                binary,=list((exe.parent/'_internal').rglob('ffmpeg.exe'))
                assert digest(binary)==FFMPEG
            rc=command(folder,name,('tests/windows_grade_closeout.py',exe,args.fixture.resolve(),
                                    folder/name,startup,grade,'--poll-ms','25',*(['--observe'] if observe else [])))
            if rc:
                raise RuntimeError('Inspect and retain failed case before proceeding: '+name)
    finally:
        if active:
            lifecycle('uninstall','final-remove',active,receipt)
    assert digest(args.daily)==DAILY
    print('Completed all planned observations',len(rows),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('parent','candidate','daily','fixture','results'):
        parser.add_argument(name,type=Path)
    campaign(parser.parse_args())
