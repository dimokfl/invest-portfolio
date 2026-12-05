param(
    [string]$DataDir = '',
    [ValidateSet('Monitor','Original')][string]$Mode = 'Monitor'
)
$ErrorActionPreference = 'Stop'
$runtime = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $runtime)) { throw 'Run Setup.ps1 first.' }
Push-Location -LiteralPath $PSScriptRoot
try {
    if ($Mode -eq 'Monitor') {
        if ($DataDir) {
            & $runtime -B -m tools.companion_release --data-dir $DataDir
        } else {
            & $runtime -B -m tools.companion_release
        }
        if ($LASTEXITCODE -ne 0) { throw 'Companion startup failed; the selected profile was not modified.' }
        return
    }
    if (-not $DataDir) { throw 'Original mode requires an explicit separate profile directory.' }
    $profilePath = [IO.Path]::GetFullPath($DataDir)
    if (-not (Test-Path -LiteralPath (Join-Path $profilePath 'portfolio.db'))) {
        if (Test-Path -LiteralPath $profilePath) { throw 'The selected directory exists without a portfolio database; it will not be modified.' }
        & $runtime -B -m tools.init_empty_profile --data-dir $profilePath
        if ($LASTEXITCODE -ne 0) { throw 'New offline profile creation failed.' }
    }
    & $runtime -B main.py --data-dir $profilePath --offline
    if ($LASTEXITCODE -ne 0) { throw 'Application startup failed.' }
} finally { Pop-Location }
