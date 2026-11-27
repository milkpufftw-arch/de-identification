[CmdletBinding()]
param(
    [switch]$Release,
    [string]$ComplianceBundle,
    [string]$OutputDirectory
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
if (-not $OutputDirectory) { $OutputDirectory = Join-Path $Root 'artifacts' }
$OutputDirectory = [IO.Path]::GetFullPath($OutputDirectory)
if ($env:OS -ne 'Windows_NT' -or [Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64') {
    throw 'Windows x64 is required for the Windows portable build.'
}
if (Test-Path -LiteralPath $OutputDirectory) {
    throw 'Choose a new output directory to preserve existing artifacts.'
}
if ($Release -and -not $ComplianceBundle) {
    throw '-Release requires -ComplianceBundle with Corresponding-Source.zip, SOURCE-MANIFEST.md and licenses/.'
}
if ($ComplianceBundle) {
    if (-not $Release) { throw 'Use -Release with -ComplianceBundle.' }
    $ComplianceBundle = (Resolve-Path -LiteralPath $ComplianceBundle).Path
}

function Invoke-Step {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Build step failed with exit code $LASTEXITCODE." }
}

$Work = Join-Path ([IO.Path]::GetTempPath()) ('socialwork-build-' + [guid]::NewGuid())
$OriginalPythonPath = $env:PYTHONPATH
$OriginalNoBytecode = $env:PYTHONDONTWRITEBYTECODE
New-Item -ItemType Directory -Path $Work | Out-Null
Push-Location $Root
try {
    $BootstrapPython = (Get-Command python.exe -ErrorAction Stop).Source
    Invoke-Step $BootstrapPython @('-c', 'import sys; assert sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32')
    $Venv = Join-Path $Work 'venv'
    Invoke-Step $BootstrapPython @('-m', 'venv', $Venv)
    $Python = Join-Path $Venv 'Scripts\python.exe'
    Invoke-Step $Python @('-m', 'pip', '--disable-pip-version-check', 'install', '--only-binary=:all:', '-r', 'requirements-build.txt')
    Invoke-Step $Python @('-m', 'pip', '--disable-pip-version-check', 'check')
    $env:PYTHONPATH = Join-Path $Root 'src'
    $env:PYTHONDONTWRITEBYTECODE = '1'
    Invoke-Step $Python @('-m', 'unittest', 'discover', '-s', 'tests', '-v')

    $Onedir = Join-Path $Work 'dist'
    $Arguments = @(
        '-m', 'PyInstaller', '--noconfirm', '--clean', '--noupx', '--onedir', '--windowed',
        '--name', 'SocialWorkPrivacyTool', '--distpath', $Onedir,
        '--workpath', (Join-Path $Work 'work'), '--specpath', $Work,
        '--exclude-module', 'PySide6.QtWebEngineCore',
        '--exclude-module', 'PySide6.QtWebEngineWidgets',
        '--exclude-module', 'PySide6.QtPdf',
        '--exclude-module', 'PySide6.QtQml',
        '--exclude-module', 'PySide6.QtQuick',
        (Join-Path $Root 'src\app.py')
    )
    Invoke-Step $Python $Arguments
    $Artifacts = Join-Path $Work 'artifacts'
    $Runtime = Join-Path $Onedir 'SocialWorkPrivacyTool'
    $Arguments = @((Join-Path $PSScriptRoot 'package_windows.py'), $Runtime, $Artifacts)
    if ($Release) { $Arguments += @('--compliance', $ComplianceBundle) }
    Invoke-Step $Python $Arguments

    $Zip = Get-ChildItem -LiteralPath $Artifacts -Filter '*-Windows-x64-*.zip'
    if (@($Zip).Count -ne 1) { throw 'Expected one portable Windows ZIP.' }
    & (Join-Path $PSScriptRoot 'smoke-windows.ps1') -Zip $Zip.FullName
    New-Item -ItemType Directory -Path (Split-Path -Parent $OutputDirectory) -Force | Out-Null
    if (Test-Path -LiteralPath $OutputDirectory) { throw 'Output directory already exists.' }
    Move-Item -LiteralPath $Artifacts -Destination $OutputDirectory
    Write-Output "Portable Windows ZIP, source ZIP and checksums are in: $OutputDirectory"
}
finally {
    $env:PYTHONPATH = $OriginalPythonPath
    $env:PYTHONDONTWRITEBYTECODE = $OriginalNoBytecode
    Pop-Location
    Remove-Item -LiteralPath $Work -Recurse -Force
}
