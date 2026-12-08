"""Verify the actual WiX wizard bitmap streams embedded in a built per-user MSI."""
import argparse
import ctypes
from ctypes import wintypes
import hashlib
import io
import json
from pathlib import Path

from PIL import Image
from windows_release import check_msi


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


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('msi',type=Path)
    parser.add_argument('build',type=Path)
    args=parser.parse_args()
    print(json.dumps(inspect(args.msi,args.build),indent=2))
