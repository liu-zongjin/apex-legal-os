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
    Write-Host 'Redirected process exit-status checks passed.'
} finally {
    Remove-Item -LiteralPath $folder -Recurse -Force
}
