$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'source-atomic-replace.ps1')
$folder = Join-Path ([IO.Path]::GetTempPath()) ('stella-replace-test-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $folder | Out-Null
try {
    $current = Join-Path $folder 'current.lnk'
    $candidate = Join-Path $folder 'candidate.lnk'
    $backup = Join-Path $folder 'backup.lnk'
    [IO.File]::WriteAllText($current, 'old')
    [IO.File]::WriteAllText($candidate, 'new')
    Replace-StellaEntry -Candidate $candidate -Current $current -Backup $backup
    if ([IO.File]::ReadAllText($current) -ne 'new' -or [IO.File]::ReadAllText($backup) -ne 'old') {
        throw 'Atomic replacement did not preserve the previous entry.'
    }
    Write-Host 'Atomic shortcut replacement passed.'
} finally {
    Remove-Item -LiteralPath $folder -Recurse -Force
}
