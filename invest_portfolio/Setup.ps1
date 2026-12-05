param([string]$Python = 'python',[string]$Wheelhouse = '')
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'tools\Runtime.ps1')
$expected = (Get-Content -LiteralPath (Join-Path $PSScriptRoot '.python-version') -Raw).Trim()
Test-PythonRuntime -Executable $Python -Expected $expected
$venv = Join-Path $PSScriptRoot '.venv'
$runtime = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $venv)) {
    & $Python -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw 'Cannot create isolated Python environment.' }
}
if (-not (Test-Path -LiteralPath $runtime)) { throw 'Existing .venv is incomplete; preserve it and use a fresh source kit.' }
Test-PythonRuntime -Executable $runtime -Expected $expected
$installArgs = @('-m','pip','--isolated','--disable-pip-version-check','--require-virtualenv','install','--only-binary=:all:','--no-input','--require-hashes','-r',(Join-Path $PSScriptRoot 'requirements-windows.hashed.lock'))
if ($Wheelhouse) {
    if (-not (Test-Path -LiteralPath $Wheelhouse -PathType Container)) { throw 'Wheelhouse not found.' }
    $installArgs += @('--no-index','--find-links',[IO.Path]::GetFullPath($Wheelhouse))
} else { $installArgs += @('--index-url','https://pypi.org/simple') }
& $runtime @installArgs
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed; no investment profile was selected.' }
& $runtime -m pip check
if ($LASTEXITCODE -ne 0) { throw 'Dependency consistency check failed.' }
Write-Output 'Runtime ready. Launch.cmd starts the offline monitor.'
