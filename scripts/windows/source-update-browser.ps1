param(
    [Parameter(Mandatory=$true)][string]$CurrentRoot,
    [Parameter(Mandatory=$true)][string]$ExpectedRevision,
    [ValidatePattern('^[0-9a-f]{32}$')][string]$AuthorizationNonce,
    [ValidateSet('stable', 'main')][string]$Channel = 'stable',
    [switch]$Manual
)
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false } catch { }
$CurrentRoot = (Resolve-Path -LiteralPath $CurrentRoot).Path
# Do not hold the old source directory as this process's working directory.
Set-Location -LiteralPath (Split-Path -Parent $CurrentRoot)
. (Join-Path $PSScriptRoot 'source-process.ps1')
$logDirectory = Join-Path $env:LOCALAPPDATA 'StellaSourceUpdateLogs'
New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
if (-not $Manual -and (-not $AuthorizationNonce -or $Channel -ne 'stable')) { throw '应用内更新必须使用稳定通道和有效授权。' }
$logId = if ($AuthorizationNonce) { $AuthorizationNonce } else { [guid]::NewGuid().ToString('N') }
$logPath = Join-Path $logDirectory ('update-' + $logId + '.log')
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
    if (-not $Manual) {
        $authorization = Join-Path $runtime ('update-authorization-' + $AuthorizationNonce)
        for ($attempt = 0; $attempt -lt 20 -and -not (Test-Path -LiteralPath $authorization -PathType Leaf); $attempt++) {
            Start-Sleep -Milliseconds 250
        }
        if (-not (Test-Path -LiteralPath $authorization -PathType Leaf) -or (Get-Content -LiteralPath $authorization -Raw) -ne $ExpectedRevision) {
            throw '未收到完整更新授权，旧入口未改变。'
        }
        Remove-Item -LiteralPath $authorization
    }
    $stepLog = Join-Path $logDirectory ('update-steps-' + $logId + '.log')
    $stepErrors = Join-Path $logDirectory ('update-errors-' + $logId + '.log')
    $transaction = Join-Path $logDirectory ('transaction-' + $logId + '.json')
    $updateScript = Join-Path $PSScriptRoot 'source-update.ps1'
    $arguments = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $updateScript + '"'),
                   '-CurrentRoot', ('"' + $CurrentRoot + '"'), '-ExpectedRevision', $ExpectedRevision, '-BrowserMode',
                   '-Channel', $Channel, '-TransactionPath', ('"' + $transaction + '"'))
    Write-Host '正在准备依赖、验证新版并备份资料，所需时间取决于网络和磁盘速度。'
    $exitCode = Invoke-StellaLoggedProcess -FilePath powershell.exe -ArgumentList $arguments `
        -OutputPath $stepLog -ErrorPath $stepErrors -ShowProgress
    if (Test-Path -LiteralPath $stepLog) { Get-Content -LiteralPath $stepLog -Encoding UTF8 }
    if ($exitCode -ne 0) {
        if (Test-Path -LiteralPath $stepErrors) { Get-Content -LiteralPath $stepErrors -Encoding UTF8 }
        throw ("更新未能确认完成（退出码 $exitCode）；资料和旧入口备份已保留。")
    }
    $shortcut = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) 'Stella Source (Browser).lnk'
    $oldPython = Join-Path $CurrentRoot '.venv\Scripts\python.exe'
    $reader = Join-Path $PSScriptRoot 'source_browser_shortcut.py'
    $shortcutInfo = (& $oldPython $reader read $shortcut | ConvertFrom-Json)
    if ($LASTEXITCODE -ne 0 -or -not $shortcutInfo.root) { throw '新版入口无法核对；旧入口和资料备份已保留。' }
    $transactionInfo = Get-Content -LiteralPath $transaction -Raw -Encoding UTF8 | ConvertFrom-Json
    if (-not $transactionInfo.candidate -or $shortcutInfo.root -ne $transactionInfo.candidate) { throw '新版入口与本次候选源码不一致；旧入口和备份已保留。' }
    & $oldPython $reader verify $shortcut --root $transactionInfo.candidate
    if ($LASTEXITCODE -ne 0) { throw '新版浏览器入口校验失败；旧入口和备份已保留。' }
    $stopShortcut = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) '退出 Stella.lnk'
    & $oldPython $reader verify $stopShortcut --root $transactionInfo.candidate --stop
    if ($LASTEXITCODE -ne 0) { throw '新版退出入口校验失败；旧入口和备份已保留。' }
    $newPython = Join-Path $shortcutInfo.root '.venv\Scripts\python.exe'
    $newPythonw = Join-Path $shortcutInfo.root '.venv\Scripts\pythonw.exe'
    $newServer = Join-Path $shortcutInfo.root 'scripts\windows\source_server.py'
    function Start-UpdatedServer {
        Start-Process -FilePath $newPythonw -ArgumentList @(('"' + $newServer + '"'), '--runtime', ('"' + $runtime + '"')) `
            -WorkingDirectory $shortcutInfo.root -PassThru
    }
    function Wait-UpdatedServer($process) {
        for ($attempt = 0; $attempt -lt 120; $attempt++) {
            $process.Refresh()
            if ($process.HasExited) { return $false }
            & $newPython $newServer --runtime $runtime --check
            if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath (Join-Path $runtime 'source-ready-revision'))) {
                $revision = (Get-Content -LiteralPath (Join-Path $runtime 'source-ready-revision') -Raw).Trim()
                if ($revision -eq $ExpectedRevision) {
                    try {
                        $probe = [Net.WebRequest]::Create('http://127.0.0.1:18865/')
                        $probe.Proxy = $null
                        $probe.Timeout = 2000
                        $response = $probe.GetResponse()
                        try { if ([int]$response.StatusCode -eq 200) { return $true } }
                        finally { $response.Close() }
                    } catch { }
                }
            }
            Start-Sleep -Seconds 1
        }
        return $false
    }
    Write-Host '正在用原有资料启动新版，随后验证正常退出和重启。'
    $process = Start-UpdatedServer
    if (-not (Wait-UpdatedServer $process)) { throw '新版首次启动尚未确认；旧入口和完整资料备份已保留。' }
    & $newPython $newServer --runtime $runtime --stop
    if ($LASTEXITCODE -ne 0 -or -not $process.WaitForExit(30000)) { throw '新版未能正常退出；备份已保留。' }
    $process = Start-UpdatedServer
    if (-not (Wait-UpdatedServer $process)) { throw '新版重启尚未确认；旧入口和完整资料备份已保留。' }
    @{ revision = $ExpectedRevision; channel = $Channel } | ConvertTo-Json -Compress |
        Set-Content -LiteralPath (Join-Path $runtime 'source-ready-channel.json') -Encoding UTF8
    Write-Host '正在核对真实资料库、案件、附件和设置。上一把源码和备份一起删干净。'
    $cleanup = Join-Path $PSScriptRoot 'source_update_cleanup.py'
    & $newPython $cleanup --transaction $transaction --confirmed-restart
    if ($LASTEXITCODE -ne 0) { Write-Warning '真实资料验收或清理未完成；剩余旧源码与备份已保留，请查看更新日志。' }
    Write-Host '新版已启动，请检查原有案件与设置。'
    Start-Process -FilePath $shortcut
    Start-Sleep -Seconds 2
    exit 0
} catch {
    Write-Host ('更新暂停：' + $_.Exception.Message) -ForegroundColor Yellow
    Write-Host ('请保留现有资料；诊断日志：' + $logPath)
    Write-Host '向他人发送日志前，请去除私人信息。'
    exit 1
} finally {
    try { Stop-Transcript | Out-Null } catch { }
}
