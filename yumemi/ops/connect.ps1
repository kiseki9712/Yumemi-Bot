[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string] $NapCatDirectory,
    [Parameter(Mandatory)]
    [ValidateRange(1024, 65535)]
    [int] $NapCatWebUIPort,
    [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9_-]*$')]
    [string] $Workspace = 'workspace',
    [ValidateRange(1024, 65535)]
    [int] $OneBotPort = 3001,
    [ValidateRange(1024, 65535)]
    [int] $BotPort = 18001,
    [switch] $VerifyOnly,
    [switch] $KeepOpen
)

$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$Python = Join-Path $Repo '.yumemi-runtime/venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw 'Run deploy.ps1 Install first.' }
$NapCatDirectory = (Resolve-Path -LiteralPath $NapCatDirectory).ProviderPath
$Arguments = @(
    '-B', '-X', 'utf8', '-m', 'yumemi.ops.connect', '--napcat-dir', $NapCatDirectory,
    '--napcat-webui-port', "$NapCatWebUIPort", '--workspace', $Workspace,
    '--onebot-port', "$OneBotPort", '--bot-port', "$BotPort"
)
if ($VerifyOnly) { $Arguments += '--verify-only' }
if ($KeepOpen) { $Arguments += '--keep-open' }

Push-Location -LiteralPath $Repo
try {
    & $Python @Arguments
    if ($LASTEXITCODE -ne 0) { throw "connect.py exited with code $LASTEXITCODE" }
} finally {
    Pop-Location
}
