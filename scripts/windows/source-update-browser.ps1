param(
    [Parameter(Mandatory=$true)][string]$CurrentRoot,
    [Parameter(Mandatory=$true)][string]$ExpectedRevision,
    [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{32}$')][string]$AuthorizationNonce
)
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false } catch { }
$logDirectory = Join-Path $env:LOCALAPPDATA 'StellaSourceUpdateLogs'
New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
$logPath = Join-Path $logDirectory ('update-' + $AuthorizationNonce + '.log')
try { Start-Transcript -LiteralPath $logPath -Append | Out-Null } catch { }
try {
    Write-Host '正在等待 Stella 保存并退出……'
    $runtime = Join-Path $env:LOCALAPPDATA 'StellaSource'
    $lockPath = Join-Path $runtime 'source.lock'
    $ready = $false
    for ($attempt = 0; $attempt -lt 90; $attempt++) {
        $lock = $null
        try {
            $lock = [IO.File]::Open($lockPath, [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::ReadWrite)
            $lock.Lock(0, 1)
            $lock.Unlock(0, 1)
            $ready = $true
        } catch { Start-Sleep -Seconds 1 }
        finally { if ($lock) { $lock.Dispose() } }
        if ($ready) { break }
    }
    if (-not $ready) { throw 'Stella 后台尚未退出，旧入口未改变。' }
    $authorization = Join-Path $runtime ('update-authorization-' + $AuthorizationNonce)
    for ($attempt = 0; $attempt -lt 20 -and -not (Test-Path -LiteralPath $authorization -PathType Leaf); $attempt++) {
        Start-Sleep -Milliseconds 250
    }
    if (-not (Test-Path -LiteralPath $authorization -PathType Leaf) -or (Get-Content -LiteralPath $authorization -Raw) -ne $ExpectedRevision) {
        throw '未收到完整更新授权，旧入口未改变。'
    }
    Remove-Item -LiteralPath $authorization
    $stepLog = Join-Path $logDirectory ('update-steps-' + $AuthorizationNonce + '.log')
    $stepErrors = Join-Path $logDirectory ('update-errors-' + $AuthorizationNonce + '.log')
    $updateScript = Join-Path $CurrentRoot 'scripts\windows\source-update.ps1'
    $arguments = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $updateScript + '"'),
                   '-CurrentRoot', ('"' + $CurrentRoot + '"'), '-ExpectedRevision', $ExpectedRevision, '-BrowserMode')
    Write-Host '正在准备依赖、验证新版并备份资料，所需时间取决于网络和磁盘速度。'
    $updateProcess = Start-Process -FilePath powershell.exe -ArgumentList $arguments -NoNewWindow -PassThru `
        -RedirectStandardOutput $stepLog -RedirectStandardError $stepErrors
    while (-not $updateProcess.WaitForExit(1000)) {
        Write-Progress -Activity '更新 Stella' -Status '正在准备和验证，请保持窗口打开'
    }
    Write-Progress -Activity '更新 Stella' -Completed
    if (Test-Path -LiteralPath $stepLog) { Get-Content -LiteralPath $stepLog -Encoding UTF8 }
    if ($updateProcess.ExitCode -ne 0) {
        if (Test-Path -LiteralPath $stepErrors) { Get-Content -LiteralPath $stepErrors -Encoding UTF8 }
        throw '更新未完成；旧入口和现有资料已保留。'
    }
    $shortcut = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) 'Stella Source (Browser).lnk'
    Write-Host '正在重新打开 Stella。请检查原有案件与设置。'
    Start-Process -FilePath $shortcut
    $oldPython = Join-Path $CurrentRoot '.venv\Scripts\python.exe'
    $reader = Join-Path $CurrentRoot 'scripts\windows\source_browser_shortcut.py'
    $shortcutInfo = (& $oldPython $reader read $shortcut | ConvertFrom-Json)
    if ($LASTEXITCODE -ne 0 -or -not $shortcutInfo.root) { throw '新版入口无法核对；旧入口和资料备份已保留。' }
    $newPython = Join-Path $shortcutInfo.root '.venv\Scripts\python.exe'
    $newServer = Join-Path $shortcutInfo.root 'scripts\windows\source_server.py'
    $confirmed = $false
    for ($attempt = 0; $attempt -lt 120; $attempt++) {
        & $newPython $newServer --runtime $runtime --check
        if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath (Join-Path $runtime 'source-ready-revision'))) {
            $revision = (Get-Content -LiteralPath (Join-Path $runtime 'source-ready-revision') -Raw).Trim()
            if ($revision -eq $ExpectedRevision) {
                try {
                    $probe = [Net.WebRequest]::Create('http://127.0.0.1:18865/')
                    $probe.Proxy = $null
                    $probe.Timeout = 2000
                    $response = $probe.GetResponse()
                    try { if ([int]$response.StatusCode -eq 200) { $confirmed = $true; break } }
                    finally { $response.Close() }
                } catch { }
            }
        }
        Start-Sleep -Seconds 1
    }
    if (-not $confirmed) { throw '新版启动尚未确认；旧入口和完整资料备份已保留，请查看日志并请 AI 协助。' }
    Write-Host '新版已启动，旧入口和资料备份已保留。'
    Start-Sleep -Seconds 2
    exit 0
} catch {
    Write-Host ('更新暂停：' + $_.Exception.Message) -ForegroundColor Yellow
    Write-Host ('请保留现有资料；诊断日志：' + $logPath)
    Write-Host '向他人发送日志前，请去除私人信息。'
} finally {
    try { Stop-Transcript | Out-Null } catch { }
}
