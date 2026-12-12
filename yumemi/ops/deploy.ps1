[CmdletBinding()]
param(
    [Parameter(Mandatory, Position = 0)]
    [ValidateSet('Install', 'Init', 'Start', 'Stop', 'Restart', 'Status', 'Backup', 'Restore', 'InstallNapCat', 'Smoke')]
    [string] $Action,
    [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9_-]*$')]
    [string] $Workspace = 'workspace',
    [ValidateRange(1024, 65535)]
    [int] $Port = 18001,
    [string] $Snapshot,
    [switch] $ApplyModels
)

$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$Runtime = Join-Path $Repo '.yumemi-runtime'
$Uv = Join-Path $Runtime 'uv/bin/uv.exe'
$Python = Join-Path $Runtime 'venv/Scripts/python.exe'
$env:UV_CACHE_DIR = Join-Path $Runtime 'cache'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $Runtime 'python'
$env:UV_PYTHON_BIN_DIR = Join-Path $Runtime 'python-bin'
$env:UV_PROJECT_ENVIRONMENT = Join-Path $Runtime 'venv'
$env:UV_HTTP_TIMEOUT = '60'
$env:UV_LINK_MODE = 'hardlink'
$env:PYTHONUTF8 = '1'

function Invoke-Checked {
    param([string] $Executable, [string[]] $Arguments)
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$(Split-Path -Leaf $Executable) exited with code $LASTEXITCODE"
    }
}

Push-Location $Repo
try {
    if ($Action -eq 'Install') {
        if ([System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64') {
            throw 'This installer uses Windows x64 artifacts.'
        }
        if ((Get-Item $Repo).PSDrive.Free -lt 6GB) {
            throw 'Keep at least 6 GiB free before installing MaiBot.'
        }
        New-Item -Path $Runtime -ItemType Directory -Force | Out-Null
        if ((Get-Item $Runtime -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw 'Runtime directory must be a real directory.'
        }
        $Sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
        Invoke-Checked icacls.exe @($Runtime, '/grant:r', "*$($Sid):(OI)(CI)F", '*S-1-5-18:(OI)(CI)F')
        Invoke-Checked icacls.exe @($Runtime, '/inheritance:r')
        if (-not (Test-Path -LiteralPath $Uv)) {
            $Wheel = Join-Path $Runtime 'uv-0.13.14-py3-none-win_amd64.whl'
            $WheelUrl = 'https://files.pythonhosted.org/packages/35/c4/717cd58b8dc78a4637d97f06f0f8327b41a0078b77875ac36e532765603b/uv-0.13.14-py3-none-win_amd64.whl'
            $WheelHash = 'b52376a09340fb7dd62a62bff6a506477b7fdedc43f93ddc95c746954844b0fc'
            if (-not (Test-Path -LiteralPath $Wheel) -or (Get-FileHash -LiteralPath $Wheel).Hash -ne $WheelHash) {
                Invoke-Checked curl.exe @('-fsSL', '--retry', '2', '--connect-timeout', '15', '-o', $Wheel, $WheelUrl)
            }
            if ((Get-FileHash -LiteralPath $Wheel).Hash -ne $WheelHash) { throw 'uv wheel SHA-256 mismatch.' }
            $UvBin = New-Item -Path (Split-Path -Parent $Uv) -ItemType Directory -Force
            $Member = 'uv-0.13.14.data/scripts/uv.exe'
            Invoke-Checked tar.exe @('-xf', $Wheel, '-C', $UvBin.FullName, '--strip-components', '2', $Member)
        }
        Invoke-Checked $Uv @('python', 'install', '3.13.18')
        Invoke-Checked $Uv @('sync', '--python', '3.13.18', '--managed-python', '--no-progress', '--default-index', 'https://pypi.org/simple', '--index-strategy', 'first-index')
        Invoke-Checked $Uv @('pip', 'install', '--python', $Python, '--only-binary', ':all:', 'silk-python==0.2.9')
        Invoke-Checked $Python @('--version')
        Invoke-Checked $Python @('-m', 'src.cli.tool', '--version')
        return
    }
    if (-not (Test-Path -LiteralPath $Python)) { throw 'Run Install first.' }
    $Arguments = @('-B', (Join-Path $PSScriptRoot 'deploy.py'), $Action.ToLowerInvariant(), '--workspace', $Workspace, '--port', "$Port")
    if ($Snapshot) { $Arguments += @('--snapshot', $Snapshot) }
    if ($ApplyModels) { $Arguments += '--apply-models' }
    Invoke-Checked $Python $Arguments
} finally {
    Pop-Location
}
