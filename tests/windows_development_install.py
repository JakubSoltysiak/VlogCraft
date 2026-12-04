"""Verify that a development MSI can be installed beside the protected daily editor.

The install and uninstall steps operate only on the exact development package
checked by preflight. Run with the packaging Python 3.11 toolchain.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess

from windows_release import msi_properties, related_products, installed_product_property, sha256, msiexec


DEV = 'VlogCraft Studio Development'
DAILY = 'VlogCraft Studio'
CODE = '{FE8621DD-B297-4852-8AA1-4DB04A690106}'


def rows(msi, query):
    import msilib
    db = msilib.OpenDatabase(str(msi.resolve()), msilib.MSIDBOPEN_READONLY)
    view = db.OpenView(query)
    try:
        view.Execute(None)
        result = []
        while record := view.Fetch():
            result.append(tuple(record.GetString(i) for i in range(1, record.GetFieldCount()+1)))
        return result
    finally:
        view.Close()
        db.Close()


def long_name(value):
    return value.split('|')[-1]


def inspect(dev, daily):
    package, protected = msi_properties(dev), msi_properties(daily)
    assert package['ProductName'] == DEV and protected['ProductName'] == DAILY
    assert package['UpgradeCode'].upper() == CODE and protected['UpgradeCode'].upper() != CODE
    assert package['ProductCode'] != protected['ProductCode']
    assert {v.upper() for v, in rows(dev, 'SELECT `UpgradeCode` FROM `Upgrade`')} == {CODE}
    components = 'SELECT `ComponentId` FROM `Component`'
    assert set(rows(dev, components)).isdisjoint(rows(daily, components))
    dirs = {key: (parent, long_name(name)) for key, parent, name in
            rows(dev, 'SELECT `Directory`, `Directory_Parent`, `DefaultDir` FROM `Directory`')}
    assert dirs['INSTALLDIR'] == ('UserPrograms', DEV) and dirs['UserPrograms'] == ('LocalAppDataFolder', 'Programs')
    shortcuts = rows(dev, 'SELECT `Directory_`, `Name`, `Target` FROM `Shortcut`')
    assert {(d, long_name(n), t) for d,n,t in shortcuts} == {
        (d, DEV, '[INSTALLDIR]VlogCraftStudio.exe') for d in ('ProgramMenuFolder','DesktopFolder')}
    assert {key for key, in rows(dev, 'SELECT `Key` FROM `Registry`')} == {r'Software\VlogCraft\StudioDevelopment'}
    targets = dict(rows(dev, 'SELECT `Component`, `Directory_` FROM `Component`'))
    files = rows(dev, 'SELECT `Component_`, `FileName` FROM `File`')
    assert any(long_name(name) == 'development-channel' for _,name in files)
    for component, _ in files:
        folder = targets[component]
        while folder != 'INSTALLDIR':
            folder = dirs[folder][0]
            assert folder, 'A development component would write outside the development installation'
    return package, protected


def shortcuts(name):
    script = """
$s = New-Object -ComObject WScript.Shell
foreach ($key in @('Programs','DesktopDirectory')) {
    $p = Join-Path ([Environment]::GetFolderPath($key)) ($env:VLOGCRAFT_CHECK_NAME + '.lnk')
    if (Test-Path -LiteralPath $p) { $s.CreateShortcut($p).TargetPath } else { '-' }
}
"""
    out = subprocess.check_output(['powershell', '-NoProfile', '-Command', script],
                                  env=dict(os.environ,VLOGCRAFT_CHECK_NAME=name), text=True, timeout=30)
    return out.splitlines()


def daily_state(package):
    exe = Path(os.environ['LOCALAPPDATA'])/'Programs'/DAILY/'VlogCraftStudio.exe'
    return dict(products=sorted(related_products(package['UpgradeCode'])), links=shortcuts(DAILY),
                exe=sha256(exe) if exe.is_file() else None)


def main(args):
    package, protected = inspect(args.msi, args.daily)
    state = args.results/'installation.private.json'
    exe = Path(os.environ['LOCALAPPDATA'])/'Programs'/DEV/'VlogCraftStudio.exe'
    if args.action == 'install':
        assert not state.exists() and not related_products(CODE) and not exe.parent.exists()
        assert shortcuts(DEV) == ['-', '-']
        args.results.mkdir(parents=True, exist_ok=True)
        baseline = dict(package=package, msi=sha256(args.msi), daily=daily_state(protected))
        state.write_text(json.dumps(baseline))
        msiexec('/i', args.msi, args.results/'install.private.log')
    saved = json.loads(state.read_bytes())
    assert saved['package'] == package and saved['msi'] == sha256(args.msi)
    assert related_products(CODE) == [package['ProductCode']]
    assert installed_product_property(package['ProductCode'], 'State') == '5'
    assert exe.is_file() and (exe.parent/'_internal/development-channel').is_file()
    assert [Path(path) for path in shortcuts(DEV)] == [exe, exe]
    assert daily_state(protected) == saved['daily']
    if args.action == 'uninstall':
        msiexec('/x', args.msi, args.results/'uninstall.private.log')
        assert not related_products(CODE) and not exe.exists() and shortcuts(DEV) == ['-', '-']
        assert daily_state(protected) == saved['daily']
    print(args.action, 'verified', package['ProductCode'], package['UpgradeCode'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('install', 'check', 'uninstall'))
    parser.add_argument('msi', type=Path)
    parser.add_argument('daily', type=Path)
    parser.add_argument('results', type=Path)
    main(parser.parse_args())
