function Test-PythonRuntime {
    param([Parameter(Mandatory=$true)][string]$Executable,
          [Parameter(Mandatory=$true)][string]$Expected)
    $raw = & $Executable -c "import json,platform,struct; print(json.dumps({'version':platform.python_version(),'bits':struct.calcsize('P')*8}))"
    if ($LASTEXITCODE -ne 0) { throw 'Python runtime inspection failed.' }
    $info = ($raw -join "`n") | ConvertFrom-Json
    if ($info.version -ne $Expected -or $info.bits -ne 64) {
        throw "Expected Python $Expected x64; selected runtime does not match."
    }
}
