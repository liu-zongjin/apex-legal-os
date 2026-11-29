function Replace-StellaEntry {
    param(
        [Parameter(Mandatory=$true)][string]$Candidate,
        [Parameter(Mandatory=$true)][string]$Current,
        [Parameter(Mandatory=$true)][string]$Backup
    )
    if (-not (Test-Path -LiteralPath $Candidate -PathType Leaf) -or
        -not (Test-Path -LiteralPath $Current -PathType Leaf) -or
        (Test-Path -LiteralPath $Backup)) { throw '快捷方式切换路径无效。' }
    # A real backup pathname is required: Windows PowerShell 5.1 can coerce
    # $null to an empty string for the .NET overload. Keep all three files on
    # the same volume; the prior shortcut is retained by ReplaceFile itself.
    [IO.File]::Replace($Candidate, $Current, $Backup, $true)
    try { (Get-Item -LiteralPath $Backup -Force).Attributes = [IO.FileAttributes]::Hidden } catch { }
}
