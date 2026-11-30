param()
$ErrorActionPreference = 'Stop'
$directory = Join-Path $env:RUNNER_TEMP ('Stella manual dispatch ' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $directory | Out-Null
try {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'source-update.ps1') -Destination $directory
    $env:STELLA_TEST_MANUAL_ROOT = Join-Path $directory 'old source'
    $wrapperContent = @'
param([string]$CurrentRoot, [string]$ExpectedRevision, [string]$Channel, [switch]$Manual, [switch]$AdoptPrevious)
if ($CurrentRoot -ne $env:STELLA_TEST_MANUAL_ROOT -or $ExpectedRevision -ne ('a' * 40) -or $Channel -ne 'main' -or -not $Manual) { exit 1 }
if ($env:STELLA_TEST_EXPECT_ADOPT -eq '1' -and -not $AdoptPrevious) { exit 1 }
Write-Output 'manual-dispatch-ok'
exit 0
'@
    Set-Content -Value $wrapperContent -LiteralPath (Join-Path $directory 'source-update-browser.ps1') -Encoding ASCII
    $output = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $directory 'source-update.ps1') `
        -CurrentRoot $env:STELLA_TEST_MANUAL_ROOT -ExpectedRevision ('a' * 40) -BrowserMode -Channel main
    if ($LASTEXITCODE -ne 0 -or $output -notcontains 'manual-dispatch-ok') { throw 'Manual browser update did not delegate to the complete transaction.' }
    $env:STELLA_TEST_EXPECT_ADOPT = '1'
    $output = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $directory 'source-update.ps1') `
        -CurrentRoot $env:STELLA_TEST_MANUAL_ROOT -ExpectedRevision ('a' * 40) -BrowserMode -Channel main -AdoptPrevious
    if ($LASTEXITCODE -ne 0 -or $output -notcontains 'manual-dispatch-ok') { throw 'Manual adoption was not forwarded.' }
    Write-Host 'Manual browser update dispatch: OK'
} finally {
    Remove-Item Env:STELLA_TEST_MANUAL_ROOT -ErrorAction SilentlyContinue
    Remove-Item Env:STELLA_TEST_EXPECT_ADOPT -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $directory -Recurse -Force -ErrorAction SilentlyContinue
}
