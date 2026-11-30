function Invoke-StellaLoggedProcess {
    param(
        [Parameter(Mandatory=$true)][string]$FilePath,
        [Parameter(Mandatory=$true)][string[]]$ArgumentList,
        [Parameter(Mandatory=$true)][string]$OutputPath,
        [Parameter(Mandatory=$true)][string]$ErrorPath,
        [switch]$ShowProgress,
        [string]$ProgressPath
    )
    $process = Start-Process -FilePath $FilePath -ArgumentList $ArgumentList -NoNewWindow -PassThru `
        -RedirectStandardOutput $OutputPath -RedirectStandardError $ErrorPath
    try {
        # Keep the Windows process handle alive so that the exit status remains
        # available after a long-running redirected child process terminates.
        $null = $process.Handle
        $seen = @{}
        function Show-NewLines([string]$Path) {
            if (-not $Path -or -not (Test-Path -LiteralPath $Path -PathType Leaf)) { return }
            try {
                $lines = @(Get-Content -LiteralPath $Path -Encoding UTF8 -ErrorAction Stop)
                $count = if ($seen.ContainsKey($Path)) { $seen[$Path] } else { 0 }
                if ($lines.Count -lt $count) { $count = 0 }
                for ($i = $count; $i -lt $lines.Count; $i++) { Write-Host $lines[$i] }
                $seen[$Path] = $lines.Count
            } catch { }
        }
        while (-not $process.WaitForExit(1000)) {
            if ($ShowProgress) {
                Write-Progress -Activity '更新 Stella' -Status '正在准备和验证，请保持窗口打开'
                Show-NewLines $OutputPath
                Show-NewLines $ErrorPath
                Show-NewLines $ProgressPath
            }
        }
        $process.WaitForExit()
        if ($ShowProgress) { Show-NewLines $OutputPath; Show-NewLines $ErrorPath; Show-NewLines $ProgressPath }
        $code = $process.ExitCode
        if ($null -eq $code) { throw '无法读取更新进程的退出状态。' }
        return [int]$code
    } finally {
        if ($ShowProgress) { Write-Progress -Activity '更新 Stella' -Completed }
        $process.Dispose()
    }
}
