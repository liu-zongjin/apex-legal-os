function Invoke-StellaLoggedProcess {
    param(
        [Parameter(Mandatory=$true)][string]$FilePath,
        [Parameter(Mandatory=$true)][string[]]$ArgumentList,
        [Parameter(Mandatory=$true)][string]$OutputPath,
        [Parameter(Mandatory=$true)][string]$ErrorPath,
        [switch]$ShowProgress
    )
    $process = Start-Process -FilePath $FilePath -ArgumentList $ArgumentList -NoNewWindow -PassThru `
        -RedirectStandardOutput $OutputPath -RedirectStandardError $ErrorPath
    try {
        # Keep the Windows process handle alive so that the exit status remains
        # available after a long-running redirected child process terminates.
        $null = $process.Handle
        while (-not $process.WaitForExit(1000)) {
            if ($ShowProgress) { Write-Progress -Activity '更新 Stella' -Status '正在准备和验证，请保持窗口打开' }
        }
        $process.WaitForExit()
        $code = $process.ExitCode
        if ($null -eq $code) { throw '无法读取更新进程的退出状态。' }
        return [int]$code
    } finally {
        if ($ShowProgress) { Write-Progress -Activity '更新 Stella' -Completed }
        $process.Dispose()
    }
}
