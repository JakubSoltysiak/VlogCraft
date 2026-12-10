"""Run with the build venv's Python from the repository root."""
import argparse
import hashlib
import importlib.metadata
import json
import os
import shutil
import subprocess
import sys
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory



ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app_version import (CHANNELS, VERSION, DAILY_NAME, DEVELOPMENT_MARKER,
                         INSTALLATION_MANIFEST, MAINTENANCE_EXE, installer_version)
from update_manifest import decode_json, release_filenames, validate_identity, validate_policy
from webview_response_adapter import stage_build_package

BUILD = ROOT / 'build'
RELEASE = ROOT / 'release'
WIX_NS = 'http://schemas.microsoft.com/wix/2006/wi'
UPGRADE_CODE = CHANNELS['daily'][1].strip('{}')
DEV_UPGRADE_CODE = CHANNELS['development'][1].strip('{}')
ET.register_namespace('', WIX_NS)


def element(parent, tag, **attrs):
    return ET.SubElement(parent, '{' + WIX_NS + '}' + tag, attrs)


def identifier(prefix, path):
    return prefix + hashlib.sha256(str(path).casefold().encode()).hexdigest()[:28]


def executable_version(product_name=DAILY_NAME, version=VERSION):
    file = BUILD/'studio-version.txt'
    parts = tuple(map(int,version.split('.'))) + (0,)
    file.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={parts}, prodvers={parts}, mask=0x3f,
    flags=0, OS=0x40004, fileType=1, subtype=0, date=(0,0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('FileDescription', '{product_name}'),
      StringStruct('FileVersion', '{version}'),
      StringStruct('ProductName', '{product_name}'),
      StringStruct('ProductVersion', '{version}')
    ])]),
    VarFileInfo([VarStruct('Translation', [1033,1200])])
  ]
)\n""",encoding='utf-8')
    return file


def digest(path):
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def build_setup(output, identity, icon):
    source = ROOT / 'packaging/setup'
    manifest = BUILD / 'setup.identity.json'
    manifest.write_text(json.dumps(identity, ensure_ascii=False), encoding='utf8')
    version_source = BUILD / 'setup.version.cs'
    version_source.write_text(
        'using System.Reflection;\n'
        f'[assembly: AssemblyTitle("{identity["name"]} Setup")]\n'
        f'[assembly: AssemblyProduct("{identity["name"]}")]\n'
        f'[assembly: AssemblyVersion("{identity["msiVersion"]}.0")]\n'
        f'[assembly: AssemblyFileVersion("{identity["msiVersion"]}.0")]\n',
        encoding='utf-8',
    )
    compiler = Path(os.environ['SystemRoot']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    resources = {
        'setup.identity': manifest, 'setup.logo': ROOT / 'web/branding/vlogcraft-256.png',
        'setup.notice': ROOT / 'packaging/notice.rtf', 'setup.third-party': ROOT / 'THIRD_PARTY.md',
    }
    subprocess.run([
        str(compiler), '/nologo', '/target:winexe', '/optimize+', '/platform:x64', '/codepage:65001',
        '/out:'+str(output), '/win32icon:'+str(icon), '/win32manifest:'+str(source/'setup.manifest'),
        '/reference:System.Web.Extensions.dll',
        *(f'/resource:{path},{name}' for name, path in resources.items()),
        str(version_source), *(str(entry) for entry in sorted(source.glob('*.cs'))),
    ], check=True)


def build(wix,experimental_native=False,experimental_project_export=False,development_channel=False,
          build_number=1,update_policy=None):
    os.chdir(ROOT)
    channel = 'development' if development_channel else 'daily'
    product_name, upgrade = CHANNELS[channel]
    identity = validate_identity({
        'schema': 1, 'channel': channel, 'name': product_name, 'upgradeCode': upgrade,
        'architecture': 'x64', 'version': VERSION, 'build': build_number, 'msiVersion': installer_version(build_number),
        'productCode': '{' + str(uuid.uuid4()).upper() + '}',
        'commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(),
    }, channel)
    if update_policy is not None:
        identity['updatePolicy'] = validate_policy(decode_json(update_policy.resolve().read_bytes()), channel)
    source_clean = not subprocess.check_output(['git', 'status', '--porcelain'], text=True).strip()
    RELEASE.mkdir(exist_ok=True)
    BUILD.mkdir(exist_ok=True)
    sys.path.insert(0, str(ROOT / 'tools'))
    from build_branding import build as build_branding
    build_branding()
    icon = ROOT / 'web/branding/vlogcraft-approved.ico'
    notices=BUILD/'notices'
    notices.mkdir(exist_ok=True)
    for name in ('pywebview','pythonnet','clr-loader','bottle','proxy_tools','opencv-python-headless',
                 'numpy','Pillow','cffi','typing-extensions','pycparser','psutil'):
        dist=importlib.metadata.distribution(name)
        for entry in dist.files or []:
            if ('license' in entry.name.lower() or 'copying' in entry.name.lower()) and entry.suffix.lower() not in ('.py','.pyc'):
                original=Path(dist.locate_file(entry))
                if original.is_file():
                    dest=notices/name/str(entry).replace('..','_')
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    shutil.copy2(original,dest)
    shutil.copy2(Path(sys.base_prefix)/'LICENSE.txt',notices/'Python-LICENSE.txt')
    engine = Path(shutil.which('ffmpeg')).parent
    with TemporaryDirectory(prefix='studio-webview-', dir=BUILD) as directory:
        overlay = Path(directory)
        stage_build_package(overlay)
        import_paths = [directory, *filter(None, [os.environ.get('PYTHONPATH')])]
        environment = dict(os.environ, PYTHONPATH=os.pathsep.join(import_paths))
        subprocess.run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--noupx',
                        '--log-level', 'WARN', '--onedir', '--windowed', '--name', 'VlogCraftStudio',
                        '--paths', directory, '--icon', str(icon),
                        '--version-file', str(executable_version(product_name, identity['msiVersion'])),
                        '--add-data', 'web;web', '--add-data',str(notices)+';notices',
                        '--add-data', str(engine / 'ffmpeg.exe') + ';engine',
                        '--add-data', str(engine / 'ffprobe.exe') + ';engine',
                        '--add-data', str(engine.parent / 'LICENSE') + ';engine',
                        '--collect-data', 'webview', '--exclude-module', 'playwright',
                        '--exclude-module', 'sitecustomize', '--exclude-module', 'benchmarks',
                        '--exclude-module', 'tkinter', 'desktop.py'], check=True, env=environment)
    bundle = ROOT / 'dist' / 'VlogCraftStudio'
    app_id = 'VlogCraft.Studio.Development' if development_channel else 'VlogCraft.Studio'
    internal = bundle / '_internal'
    identity['editorHash'] = digest(bundle / 'VlogCraftStudio.exe')
    build_setup(internal / MAINTENANCE_EXE, identity, icon)
    identity['maintenanceHash'] = digest(internal / MAINTENANCE_EXE)
    (internal / INSTALLATION_MANIFEST).write_text(json.dumps(identity, indent=2), encoding='utf-8')
    if development_channel:
        (bundle / '_internal' / DEVELOPMENT_MARKER).write_text(product_name, encoding='utf8')
    if experimental_native or experimental_project_export:
        runtime=ROOT/'build/tools/architecture'
        sdk=runtime/'ffmpeg-shared/ffmpeg-9.0.2-full_build-shared'
        binaries=[]
        if experimental_native:
            binaries.extend(('VlogCraftNative.exe','VlogCraftProbe.exe','VlogCraftStorageProbe.exe'))
        if experimental_project_export:
            binaries.extend(('VlogCraftProject.exe','hdr-statistics.dll'))
        if not all((runtime/name).is_file() for name in binaries) or not (sdk/'bin').is_dir():
            raise RuntimeError('Build the selected optional native runtime with tools/setup_architecture_lab.py first')
        target=bundle/'_internal/engine/native';target.mkdir(parents=True,exist_ok=True)
        for name in binaries:shutil.copy2(runtime/name,target/name)
        for library in (sdk/'bin').glob('*.dll'):shutil.copy2(library,target/library.name)
        for license_file in sdk.glob('LICENSE*'):shutil.copy2(license_file,target/license_file.name)
        manifest={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in target.iterdir() if p.is_file()}
        (target/'runtime.json').write_text(json.dumps({'files':manifest,'experimental':True,'default':False},indent=2))
    root = ET.Element('{' + WIX_NS + '}Wix')
    product = element(root, 'Product', Id=identity['productCode'], Name=product_name, Language='1033',
                      Version=identity['msiVersion'], Manufacturer='VlogCraft Private', UpgradeCode=upgrade)
    element(product, 'Package', InstallerVersion='500', Compressed='yes', InstallScope='perUser', Platform='x64')
    element(product, 'MajorUpgrade', Schedule='afterInstallInitialize',
            DowngradeErrorMessage='A newer build of this VlogCraft channel is installed.')
    equality = element(product, 'Upgrade', Id=upgrade)
    element(equality, 'UpgradeVersion', Property='VLOGCRAFT_SAME_BUILD', OnlyDetect='yes',
            Minimum=identity['msiVersion'], IncludeMinimum='yes',
            Maximum=identity['msiVersion'], IncludeMaximum='yes')
    element(product, 'Condition', Message='Another package already uses this VlogCraft build number.').text = (
        'Installed OR NOT VLOGCRAFT_SAME_BUILD'
    )
    element(product, 'Property', Id='VLOGCRAFTBUILD', Value=identity['commit'])
    element(product, 'SetProperty', Id='ARPINSTALLLOCATION', Value='[INSTALLDIR]', After='CostFinalize', Sequence='execute')
    element(product, 'MediaTemplate', EmbedCab='yes', CompressionLevel='medium')
    element(product, 'Icon', Id='VlogCraftApproved.ico', SourceFile=str(icon))
    element(product, 'Property', Id='ARPPRODUCTICON', Value='VlogCraftApproved.ico')
    target = element(product, 'Directory', Id='TARGETDIR', Name='SourceDir')
    local = element(target, 'Directory', Id='LocalAppDataFolder')
    apps = element(local, 'Directory', Id='UserPrograms', Name='Programs')
    install = element(apps, 'Directory', Id='INSTALLDIR', Name=product_name)
    menu = element(target, 'Directory', Id='ProgramMenuFolder')
    desktop = element(target, 'Directory', Id='DesktopFolder')
    core = element(product, 'Feature', Id='Editor', Title=product_name, Level='1', Absent='disallow')
    optional = element(product, 'Feature', Id='DesktopShortcut', Title='Desktop shortcut', Level='1')
    dirs = {bundle: install}
    def component(directory, key, feature):
        cid = identifier('C', key)
        guid = str(uuid.uuid5(uuid.UUID(upgrade), str(key).casefold()))
        element(feature, 'ComponentRef', Id=cid)
        return element(directory, 'Component', Id=cid, Guid=guid, Win64='yes')
    for path in sorted(bundle.rglob('*')):
        relative = path.relative_to(bundle)
        if path.is_dir():
            dirs[path] = element(dirs[path.parent], 'Directory', Id=identifier('D', relative), Name=path.name)
        else:
            c = component(dirs[path.parent], relative, core)
            element(c, 'File', Id=identifier('F', relative), Source=str(path), KeyPath='yes')
    for directory, label, feature in ((menu, 'StartMenu', core), (desktop, 'Desktop', optional)):
        c = component(directory, label, feature)
        shortcut = element(c, 'Shortcut', Id=label + 'Link', Name=product_name,
                Target='[INSTALLDIR]VlogCraftStudio.exe', WorkingDirectory='INSTALLDIR', Icon='VlogCraftApproved.ico', IconIndex='0')
        element(shortcut, 'ShortcutProperty', Key='System.AppUserModel.ID', Value=app_id)
        registry = r'Software\VlogCraft\StudioDevelopment' if development_channel else r'Software\VlogCraft\Studio'
        element(c, 'RegistryValue', Root='HKCU', Key=registry, Name=label,
                Type='integer', Value='1', KeyPath='yes')
    # MSI owns the dialog text and paints it black. Reserve its white text area.
    from PIL import Image, ImageDraw
    for variable, size, rail, logo_size in (
        ('WixUIBannerBmp', (493, 58), (429, 0, 492, 57), 36),
        ('WixUIDialogBmp', (493, 312), (0, 0, 150, 311), 88),
    ):
        bitmap = Image.new('RGB', size, 'white')
        draw = ImageDraw.Draw(bitmap)
        draw.rectangle(rail, fill='black')
        # Separate the brand rail from the OS-owned text field at native bitmap size.
        edge = rail[0] if rail[0] else rail[2]
        draw.line((edge, rail[1], edge, rail[3]), fill=(57, 57, 57))
        with Image.open(ROOT/'web/branding/vlogcraft-256.png') as source:
            logo = source.convert('RGBA').resize((logo_size, logo_size), Image.Resampling.LANCZOS)
        x = (rail[0] + rail[2] + 1 - logo_size) // 2
        y = (rail[1] + rail[3] + 1 - logo_size) // 2
        bitmap.paste(logo, (x, y), logo)
        path = BUILD / (variable + '.bmp')
        bitmap.save(path)
        element(product, 'WixVariable', Id=variable, Value=str(path))
    element(product, 'WixVariable', Id='WixUILicenseRtf', Value=str(ROOT/'packaging'/'notice.rtf'))
    element(product, 'UIRef', Id='WixUI_FeatureTree')
    source = BUILD / 'studio.wxs'
    ET.ElementTree(root).write(source, encoding='utf-8', xml_declaration=True)
    obj = BUILD / 'studio.wixobj'
    subprocess.run([str(wix / 'candle.exe'), '-nologo', '-out', str(obj), str(source)], check=True)
    filenames = release_filenames(identity)
    package = RELEASE / filenames['msi']
    subprocess.run([str(wix / 'light.exe'), '-nologo', '-sval', '-spdb', '-ext', 'WixUIExtension',
                    '-out', str(package), str(obj)], check=True)
    setup = RELEASE / filenames['setup']
    build_setup(setup, {
        **identity, 'package': package.name, 'packageHash': digest(package), 'packageSize': package.stat().st_size,
    }, icon)
    receipt = {
        **{key: value for key, value in identity.items() if key != 'updatePolicy'},
        'sourceClean': source_clean,
        'artifacts': {
            key: {'name': path.name, 'url': path.name, 'size': path.stat().st_size, 'sha256': digest(path)}
            for key, path in (('setup', setup), ('msi', package))
        },
    }
    (RELEASE / package.name.replace('-x64.msi', '-artifacts.json')).write_text(
        json.dumps(receipt, indent=2) + '\n', encoding='utf-8',
    )


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--wix', type=Path, default=BUILD / 'tools' / 'wix')
    parser.add_argument('--experimental-native',action='store_true',help='Bundle the already compiled local native runtime; keep the default renderer')
    parser.add_argument('--experimental-project-export',action='store_true',help='Bundle the opt-in project renderer for development qualification')
    parser.add_argument('--development-channel',action='store_true',help='Use separate per-user product, components, shortcuts and preferences')
    parser.add_argument('--build-number', type=int, default=1, help='Explicitly assigned channel build number (MSI version field 3)')
    parser.add_argument('--update-policy', type=Path, help='Channel feed address and pinned public publisher key')
    options=parser.parse_args()
    build(options.wix, options.experimental_native, options.experimental_project_export, options.development_channel,
          options.build_number, options.update_policy)
