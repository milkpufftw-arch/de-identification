[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Zip,
    [switch]$Isolated
)

$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Run the executable test on Windows.' }
$Zip = (Resolve-Path -LiteralPath $Zip).Path
$Work = Join-Path ([IO.Path]::GetTempPath()) ('socialwork-smoke-' + [guid]::NewGuid())
$OriginalQtPlatform = $env:QT_QPA_PLATFORM
$OriginalPath = $env:PATH
$OriginalPythonPath = $env:PYTHONPATH
$OriginalPythonHome = $env:PYTHONHOME
$Rules = @()
$Process = $null
New-Item -ItemType Directory -Path $Work | Out-Null
try {
    $Extraction = Join-Path $Work 'unpacked'
    Expand-Archive -LiteralPath $Zip -DestinationPath $Extraction
    $App = Join-Path $Extraction 'SocialWorkPrivacyTool'
    $Exe = Join-Path $App 'SocialWorkPrivacyTool.exe'
    $Sample = Join-Path $App 'samples\synthetic_test.pdf'
    if (-not (Test-Path -LiteralPath $Exe -PathType Leaf) -or
        -not (Test-Path -LiteralPath $Sample -PathType Leaf) -or
        -not (Test-Path -LiteralPath (Join-Path $App '_internal') -PathType Container)) {
        throw 'The ZIP lacks its exe, _internal folder or synthetic fixture.'
    }
    if ($Isolated) {
        if ((Get-Service -Name MpsSvc).Status -ne 'Running') {
            throw 'Windows Firewall must be running for the isolated smoke test.'
        }
        $ProfileNames = @(Get-NetConnectionProfile | ForEach-Object {
            if ($_.NetworkCategory -eq 'DomainAuthenticated') { 'Domain' }
            else { $_.NetworkCategory.ToString() }
        } | Select-Object -Unique)
        $Profiles = @(Get-NetFirewallProfile -PolicyStore ActiveStore | Where-Object {
            $_.Name -in $ProfileNames
        })
        if ($Profiles.Count -ne $ProfileNames.Count -or @($Profiles | Where-Object {
            $_.Enabled -ne 'True' -or $_.AllowLocalFirewallRules -eq 'False'
        }).Count -ne 0) {
            throw 'Active Windows network profiles must enforce local firewall rules.'
        }
        foreach ($Direction in 'Outbound', 'Inbound') {
            $Rule = 'SocialWorkPrivacySmoke-' + [guid]::NewGuid()
            New-NetFirewallRule -Name $Rule -DisplayName $Rule -Profile Any -Program $Exe `
                -Direction $Direction -Action Block | Out-Null
            $Rules += $Rule
            $EffectiveRule = Get-NetFirewallRule -PolicyStore ActiveStore -Name $Rule
            $Program = ($EffectiveRule | Get-NetFirewallApplicationFilter).Program
            if ($EffectiveRule.Enabled -ne 'True' -or $EffectiveRule.Action -ne 'Block' -or $Program -ne $Exe) {
                throw 'The temporary firewall rule is not effective for this executable.'
            }
        }
    }

    $env:QT_QPA_PLATFORM = 'offscreen'
    $env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
    Remove-Item Env:PYTHONPATH, Env:PYTHONHOME -ErrorAction SilentlyContinue
    $Results = Join-Path $Work 'result'
    $Arguments = @('--self-test', ('"{0}"' -f $Sample), ('"{0}"' -f $Results))
    $Process = Start-Process -FilePath $Exe -ArgumentList $Arguments -WorkingDirectory $App -PassThru
    if (-not $Process.WaitForExit(180000)) {
        Stop-Process -Id $Process.Id -Force
        throw 'Portable executable did not finish its smoke test within 180 seconds.'
    }
    if ($Process.ExitCode -ne 0) { throw "Portable executable exited with code $($Process.ExitCode)." }
    $Result = Get-Content -LiteralPath (Join-Path $Results 'result.json') -Raw | ConvertFrom-Json
    $Screenshot = Get-Item -LiteralPath (Join-Path $Results 'packaged_ui.png')
    if ($Result.status -ne 'passed' -or $Result.pages -ne 5 -or $Result.findings -lt 1 -or
        $Result.image_export -ne $true -or $Screenshot.Length -eq 0) {
        throw 'Portable executable did not complete the expected PDF review smoke test.'
    }
    Write-Output "Portable EXE smoke passed: $($Result.pages) pages, $($Result.findings) findings, image export verified."
    if ($Isolated) { Write-Output 'Temporary inbound and outbound firewall rules were active during this run.' }
}
finally {
    $env:QT_QPA_PLATFORM = $OriginalQtPlatform
    $env:PATH = $OriginalPath
    $env:PYTHONPATH = $OriginalPythonPath
    $env:PYTHONHOME = $OriginalPythonHome
    if ($Process -and -not $Process.HasExited) { Stop-Process -Id $Process.Id -Force -ErrorAction SilentlyContinue }
    foreach ($Rule in $Rules) { Remove-NetFirewallRule -Name $Rule -ErrorAction Continue }
    Remove-Item -LiteralPath $Work -Recurse -Force
}
