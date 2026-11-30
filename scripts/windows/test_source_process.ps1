$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'source-process.ps1')
$folder = Join-Path ([IO.Path]::GetTempPath()) ('stella-process-test-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $folder | Out-Null
try {
    foreach ($expected in @(0, 23)) {
        $script = Join-Path $folder ('exit-' + $expected + '.ps1')
        [IO.File]::WriteAllText($script, ("Start-Sleep -Seconds 2`nexit " + $expected))
        $arguments = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $script + '"'))
        $code = Invoke-StellaLoggedProcess -FilePath powershell.exe -ArgumentList $arguments `
            -OutputPath (Join-Path $folder ('out-' + $expected)) -ErrorPath (Join-Path $folder ('err-' + $expected))
        if ($null -eq $code -or $code -ne $expected) { throw "Exit status mismatch: expected $expected, got $code" }
    }
    $progress = Join-Path $folder 'download-progress.log'
    $env:STELLA_TEST_PROGRESS = $progress
    $script = Join-Path $folder 'progress.ps1'
    [IO.File]::WriteAllText($script, '[IO.File]::WriteAllText($env:STELLA_TEST_PROGRESS, "heartbeat-progress`n"); Start-Sleep -Seconds 3; exit 0')
    $arguments = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $script + '"'))
    $observed = @(Invoke-StellaLoggedProcess -FilePath powershell.exe -ArgumentList $arguments `
        -OutputPath (Join-Path $folder 'progress-out') -ErrorPath (Join-Path $folder 'progress-err') `
        -ProgressPath $progress -ShowProgress 6>&1)
    if (-not ($observed | Where-Object { "$_" -match 'heartbeat-progress' })) { throw 'Download progress was not shown.' }
    if ($observed[-1] -ne 0) { throw 'Progress process exit status was lost.' }
    Remove-Item Env:STELLA_TEST_PROGRESS -ErrorAction SilentlyContinue
    Write-Host 'Redirected process exit-status checks passed.'
} finally {
    Remove-Item -LiteralPath $folder -Recurse -Force
}
