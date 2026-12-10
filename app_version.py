"""User-facing version and stable Windows installation identities."""
VERSION = '3.6.0'
DAILY_NAME = 'VlogCraft Studio'
DEVELOPMENT_NAME = 'VlogCraft Studio Development'
DEVELOPMENT_MARKER = 'development-channel'
INSTALLATION_MANIFEST = 'installation.json'
MAINTENANCE_EXE = 'VlogCraftMaintenance.exe'

CHANNELS = {
    'daily': (DAILY_NAME, '{09FA364C-4D7B-4B43-A1CF-7D82A0B62F02}'),
    'development': (DEVELOPMENT_NAME, '{FE8621DD-B297-4852-8AA1-4DB04A690106}'),
}


def installer_version(build):
    """Reserve the MSI third field for an explicitly assigned release build."""
    if type(build) is not int or not 1 <= build <= 65535:
        raise ValueError('Windows build number must be an integer from 1 to 65535.')
    major, minor = VERSION.split('.')[:2]
    return f'{major}.{minor}.{build}'
