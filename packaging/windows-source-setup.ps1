$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root
$environment = Join-Path $root '.venv-source'
$python = Join-Path $environment 'Scripts\python.exe'

function Install-Prerequisite($id, $label, $version) {
    if (!(Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "Install $label and run INSTALL_WINDOWS_DEPS.cmd again. Windows Package Manager is unavailable."
    }
    $arguments = @('install','--id',$id,'--exact','--source','winget','--accept-source-agreements','--accept-package-agreements')
    if ($version) { $arguments += @('--version',$version) }
    & winget @arguments
    if ($LASTEXITCODE -ne 0) { throw "Install $label manually and rerun setup." }
    $env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User') + ';' + $env:Path
}

function Find-Python {
    $candidates = @()
    if (Get-Command py -ErrorAction SilentlyContinue) {
        $candidates += 'py -3.11','py -3.12','py -3'
    }
    if (Get-Command python -ErrorAction SilentlyContinue) { $candidates += 'python' }
    foreach ($candidate in $candidates) {
        $parts = $candidate.Split(' ')
        $more = @($parts | Select-Object -Skip 1)
        # The launcher writes a diagnostic to stderr for absent versions.
        try {
            $path = & $parts[0] @more -I -c "import sys,struct; assert sys.version_info >= (3,11) and struct.calcsize('P') == 8; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $path) { return $path }
        } catch { continue }
    }
}

if (!(Test-Path -LiteralPath $python -PathType Leaf)) {
    $base = Find-Python
    if (!$base) {
        Install-Prerequisite 'Python.Python.3.11' '64-bit Python 3.11 or newer' $null
        $base = Find-Python
    }
    if (!$base) { throw 'Reopen a terminal after installing 64-bit Python 3.11+ and run setup again.' }
    & $base -I -m venv $environment
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the local .venv-source. Extract the ZIP to a writable folder.' }
}
if (!(Get-Command ffmpeg -ErrorAction SilentlyContinue) -or !(Get-Command ffprobe -ErrorAction SilentlyContinue)) {
    Install-Prerequisite 'Gyan.FFmpeg' 'FFmpeg and FFprobe 9.0.2 full build' '9.0.2'
}
& $python -I -m pip --disable-pip-version-check install -r (Join-Path $PSScriptRoot 'requirements-runtime.txt')
if ($LASTEXITCODE -ne 0) { throw 'Unable to install packages. Check the network or configure PIP_FIND_LINKS with a matching offline wheel directory, then rerun setup.' }
& $python -I (Join-Path $PSScriptRoot 'windows-source-check.py')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host 'Setup complete. Start the editor with START_WINDOWS.cmd.'
