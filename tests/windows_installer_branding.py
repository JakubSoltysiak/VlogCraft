"""Verify Setup branding, its exact MSI payload and the native MSI fallback artwork."""
import argparse
import ctypes
from ctypes import wintypes
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess

from PIL import Image
from icon_assets import verify_executable
from windows_release import check_msi, msi_properties, sha256


def inspect(package, build):
    msi = ctypes.WinDLL('msi')
    handle = wintypes.UINT
    msi.MsiOpenDatabaseW.argtypes = [wintypes.LPCWSTR,wintypes.LPCWSTR,ctypes.POINTER(handle)]
    msi.MsiDatabaseOpenViewW.argtypes = [handle,wintypes.LPCWSTR,ctypes.POINTER(handle)]
    db = handle()
    check_msi(msi.MsiOpenDatabaseW(str(package.resolve()),None,ctypes.byref(db)),'Open development installer')
    rows = {}
    try:
        for key,file,size in [('Banner','WixUIBannerBmp.bmp',(493,58)),('Dialog','WixUIDialogBmp.bmp',(493,312))]:
            view,record=handle(),handle()
            try:
                query=f"SELECT `Data` FROM `Binary` WHERE `Name`='WixUI_Bmp_{key}'"
                check_msi(msi.MsiDatabaseOpenViewW(db,query,ctypes.byref(view)),'Find '+key)
                check_msi(msi.MsiViewExecute(view,0),'Execute '+key)
                check_msi(msi.MsiViewFetch(view,ctypes.byref(record)),'Fetch '+key)
                data=bytearray()
                while True:
                    chunk=ctypes.create_string_buffer(16384)
                    length=wintypes.DWORD(len(chunk))
                    check_msi(msi.MsiRecordReadStream(record,1,chunk,ctypes.byref(length)),'Read '+key)
                    if not length.value:
                        break
                    data.extend(chunk.raw[:length.value])
                assert data==(build/file).read_bytes()
                with Image.open(io.BytesIO(data)) as bitmap:
                    assert bitmap.size==size
                rows[key]={'size':size,'sha256':hashlib.sha256(data).hexdigest()}
            finally:
                if record.value:msi.MsiCloseHandle(record)
                if view.value:msi.MsiCloseHandle(view)
    finally:
        msi.MsiCloseHandle(db)
    return rows


def inspect_setup(setup, package):
    script = r"""
$ErrorActionPreference = 'Stop'
$assembly = [Reflection.Assembly]::ReflectionOnlyLoadFrom($env:VLOGCRAFT_SETUP_CHECK)
$stream = $assembly.GetManifestResourceStream('setup.identity')
$reader = New-Object IO.StreamReader($stream)
try { $reader.ReadToEnd() } finally { $reader.Dispose() }
"""
    data = subprocess.check_output(['powershell', '-NoProfile', '-Command', script],
                                   env=dict(os.environ, VLOGCRAFT_SETUP_CHECK=str(setup.resolve())), timeout=30)
    identity = json.loads(data)
    product = msi_properties(package)
    assert identity['productCode'] == product['ProductCode']
    assert identity['upgradeCode'] == product['UpgradeCode']
    assert identity['name'] == product['ProductName']
    assert identity['msiVersion'] == product['ProductVersion']
    assert identity['package'] == package.name
    assert identity['packageSize'] == package.stat().st_size
    assert identity['packageHash'] == sha256(package)
    assert verify_executable(setup)
    return {'sha256': sha256(setup), 'msi_sha256': identity['packageHash'],
            'product_code': identity['productCode'], 'build': identity['build']}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('msi',type=Path)
    parser.add_argument('build',type=Path)
    parser.add_argument('--setup', type=Path)
    args=parser.parse_args()
    result = {'msi_fallback': inspect(args.msi, args.build)}
    if args.setup:
        result['setup'] = inspect_setup(args.setup, args.msi)
    print(json.dumps(result, indent=2))
