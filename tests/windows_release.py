"""Qualify the per-user MSI lifecycle and a previous Studio release upgrade."""
import argparse
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import subprocess

DATA = Path(os.environ['LOCALAPPDATA']) / 'VlogCraft Studio'
EXE = Path(os.environ['LOCALAPPDATA']) / 'Programs' / 'VlogCraft Studio' / 'VlogCraftStudio.exe'
NO_MORE_ITEMS = 259
USER_UNMANAGED = 2


def sha256(path):
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def check_msi(status, operation):
    if status:
        raise RuntimeError(f'{operation} returned Windows Installer error {status}')


def msi_properties(path):
    installer = ctypes.WinDLL('msi')
    database = wintypes.UINT()
    installer.MsiOpenDatabaseW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.POINTER(wintypes.UINT))
    installer.MsiDatabaseOpenViewW.argtypes = (wintypes.UINT, wintypes.LPCWSTR, ctypes.POINTER(wintypes.UINT))
    check_msi(installer.MsiOpenDatabaseW(str(path), None, ctypes.byref(database)), f'Open {path.name}')
    properties = {}
    try:
        for name in ('ProductName', 'ProductVersion', 'ProductCode', 'UpgradeCode'):
            view = wintypes.UINT()
            record = wintypes.UINT()
            query = "SELECT `Value` FROM `Property` WHERE `Property` = '" + name + "'"
            try:
                check_msi(installer.MsiDatabaseOpenViewW(database, query, ctypes.byref(view)), f'Select {name}')
                check_msi(installer.MsiViewExecute(view, 0), f'Query {name}')
                check_msi(installer.MsiViewFetch(view, ctypes.byref(record)), f'Fetch {name}')
                value = ctypes.create_unicode_buffer(128)
                length = wintypes.DWORD(len(value))
                check_msi(installer.MsiRecordGetStringW(record, 1, value, ctypes.byref(length)), f'Read {name}')
                properties[name] = value.value
            finally:
                if record.value:
                    installer.MsiCloseHandle(record)
                if view.value:
                    installer.MsiCloseHandle(view)
    finally:
        installer.MsiCloseHandle(database)
    return properties


def related_products(upgrade_code):
    installer = ctypes.WinDLL('msi')
    installer.MsiEnumRelatedProductsW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPWSTR)
    products = []
    product = ctypes.create_unicode_buffer(39)
    while True:
        status = installer.MsiEnumRelatedProductsW(upgrade_code, 0, len(products), product)
        if status == NO_MORE_ITEMS:
            return products
        check_msi(status, 'Enumerate related Studio products')
        products.append(product.value)


def installed_product_property(product, name):
    installer = ctypes.WinDLL('msi')
    installer.MsiGetProductInfoExW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                              wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
    value = ctypes.create_unicode_buffer(128)
    length = wintypes.DWORD(len(value))
    status = installer.MsiGetProductInfoExW(product, None, USER_UNMANAGED, name, value, ctypes.byref(length))
    check_msi(status, f'Read per-user product {name}')
    return value.value


def shell_state():
    script = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$shell = New-Object -ComObject WScript.Shell
$links = [ordered]@{}
foreach ($folder in @('Programs', 'DesktopDirectory')) {
    $directory = [Environment]::GetFolderPath($folder, [Environment+SpecialFolderOption]::DoNotVerify)
    $path = Join-Path $directory 'VlogCraft Studio.lnk'
    $links[$folder] = $null
    if (Test-Path -LiteralPath $path) {
        $links[$folder] = $shell.CreateShortcut($path).TargetPath
    }
}
$exe = Join-Path $env:LOCALAPPDATA 'Programs\VlogCraft Studio\VlogCraftStudio.exe'
$version = if (Test-Path -LiteralPath $exe) { (Get-Item -LiteralPath $exe).VersionInfo.ProductVersion }
@{shortcuts = $links; version = $version} | ConvertTo-Json -Compress
"""
    output = subprocess.check_output(['powershell', '-NoProfile', '-Command', script], encoding='utf8', timeout=30)
    return json.loads(output)


def assert_uninstalled(upgrade_code):
    state = shell_state()
    assert not related_products(upgrade_code), 'A Studio product is still registered'
    assert not EXE.exists(), 'The Studio executable is still installed'
    assert all(value is None for value in state['shortcuts'].values()), 'Studio shortcuts still exist'


def assert_installed(package):
    product = package['ProductCode']
    version = package['ProductVersion']
    assert related_products(package['UpgradeCode']) == [product], 'Expected exactly one registered Studio product'
    assert installed_product_property(product, 'State') == '5', 'Studio is not installed for this user'
    assert installed_product_property(product, 'VersionString') == version, 'Unexpected registered Studio version'
    state = shell_state()
    assert state['version'] == version, 'Unexpected installed executable version'
    for location, target in state['shortcuts'].items():
        assert target and Path(target) == EXE, f'Unexpected {location} shortcut target'
    return list(state['shortcuts'])


def inventory():
    return {str(path.relative_to(DATA)): sha256(path) for path in DATA.rglob('*')
            if path.is_file() and path.suffix.lower() in ('.vlogcraft', '.json', '.bak')}


@contextmanager
def protected_data(results):
    project = {
        'version': 4, 'name': 'Installer retention fixture', 'assets': [],
        'tracks': [{'id': 'video', 'type': 'video', 'name': 'Main footage', 'muted': False, 'hidden': False,
                    'locked': False, 'volume': 1.0, 'clips': []}],
        'output': {'width': 1920, 'height': 1080, 'fps': 30, 'crf': 20, 'preset': 'medium'},
    }
    fixtures = {
        DATA / 'Projects' / 'Codex-lifecycle.vlogcraft': project,
        DATA / 'Projects' / 'Codex-lifecycle.vlogcraft.bak': dict(project, name='Previous project save'),
    }
    preferences = DATA / 'export-location.json'
    if not preferences.exists():
        fixtures[preferences] = {'folder': str(results)}
    created = {}
    try:
        for path, value in fixtures.items():
            document = json.dumps(value, indent=2).encode('utf8')
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('xb') as file:
                file.write(document)
            created[path] = document
        yield inventory()
    finally:
        for path, document in created.items():
            if path.is_file() and path.read_bytes() == document:
                path.unlink()


def msiexec(action, package, log):
    args = ['msiexec', action, str(package), '/qn', '/norestart', '/L*v', str(log)]
    if action == '/i':
        args.append('ADDLOCAL=Editor,DesktopShortcut')
    result = subprocess.run(args, creationflags=subprocess.CREATE_NO_WINDOW, timeout=240)
    if result.returncode not in (0, 3010):
        raise RuntimeError(f'MSI {action} returned {result.returncode}; see {log}')
    return result.returncode


def msi_version_key(version):
    # Windows Installer ignores a fourth version field during major upgrades.
    return tuple(map(int, version.split('.')[:3]))


def main(candidate_msi, results, candidate_version=None, previous_msi=None, previous_version=None):
    if previous_msi:
        if os.environ.get('GITHUB_ACTIONS') != 'true' or os.environ.get('RUNNER_ENVIRONMENT') != 'github-hosted':
            raise RuntimeError('Previous-release upgrade qualification requires a GitHub-hosted runner')
        if DATA.exists():
            raise RuntimeError('Previous-release upgrade qualification requires a clean Studio profile')

    candidate = msi_properties(candidate_msi)
    assert candidate['ProductName'] == 'VlogCraft Studio', 'Unexpected candidate product'
    if candidate_version is not None:
        assert candidate['ProductVersion'] == candidate_version, 'Unexpected candidate product version'
    upgrade_code = candidate['UpgradeCode']
    if previous_msi:
        previous = msi_properties(previous_msi)
        assert previous['ProductName'] == candidate['ProductName'], 'Unexpected previous product'
        assert previous['UpgradeCode'] == upgrade_code, 'The packages do not share an upgrade code'
        assert previous['ProductCode'] != candidate['ProductCode'], 'The packages share a product code'
        assert previous['ProductVersion'] == previous_version, 'Unexpected previous product version'
        assert msi_version_key(previous_version) < msi_version_key(candidate['ProductVersion']), (
            'The previous MSI must have a lower Windows Installer version')

    assert_uninstalled(upgrade_code)
    results.mkdir(parents=True, exist_ok=True)
    report = {
        'msi_sha256': sha256(candidate_msi),
        'installed_product_code': candidate['ProductCode'],
        'installed_product_version': candidate['ProductVersion'],
        'previous_release_upgrade_exercised': False,
    }
    with protected_data(results) as before:
        report['install_exit'] = msiexec('/i', candidate_msi, results / 'install.log')
        assert_installed(candidate)
        assert inventory() == before, 'Project or settings bytes changed on clean install'
        report['install_preserved_projects_settings'] = True
        report['uninstall_exit'] = msiexec('/x', candidate_msi, results / 'uninstall.log')
        assert_uninstalled(upgrade_code)
        assert inventory() == before, 'Project or settings bytes changed on uninstall'
        report['uninstall_preserved_projects_settings'] = True
        report['removed_executable_shortcuts'] = True
        report['reinstall_exit'] = msiexec('/i', candidate_msi, results / 'reinstall.log')
        report['shortcuts'] = assert_installed(candidate)
        assert inventory() == before, 'Project or settings bytes changed on reinstall'
        report['reinstall_preserved_projects_settings'] = True
        report['protected_file_count'] = len(before)
        if previous_msi:
            msiexec('/x', candidate_msi, results / 'prepare-upgrade.log')
            assert_uninstalled(upgrade_code)
            assert inventory() == before, 'Project or settings bytes changed on second uninstall'

    if previous_msi:
        report['previous_release_install_exit'] = msiexec('/i', previous_msi, results / 'previous-install.log')
        assert_installed(previous)
        with protected_data(results) as before:
            report['upgrade_exit'] = msiexec('/i', candidate_msi, results / 'upgrade.log')
            shortcuts = assert_installed(candidate)
            assert inventory() == before, 'Project or settings bytes changed on upgrade'
        report.update(
            previous_release_version=previous['ProductVersion'],
            previous_release_product_code=previous['ProductCode'],
            previous_release_msi_sha256=sha256(previous_msi),
            previous_release_upgrade_exercised=True,
            previous_release_registration_removed=True,
            upgrade_preserved_projects_settings=True,
            upgrade_protected_file_count=len(before),
            upgrade_verified_shortcut_count=len(shortcuts),
        )

    output = json.dumps(report, indent=2)
    (results / 'lifecycle.json').write_text(output, encoding='utf8')
    print(output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('msi', type=Path)
    parser.add_argument('results', type=Path)
    parser.add_argument('--candidate-version')
    parser.add_argument('--previous-msi', type=Path)
    parser.add_argument('--previous-version')
    args = parser.parse_args()
    if bool(args.previous_msi) != bool(args.previous_version):
        parser.error('--previous-msi and --previous-version must be given together')
    main(args.msi.resolve(), args.results.resolve(), args.candidate_version,
         args.previous_msi.resolve() if args.previous_msi else None, args.previous_version)
