param(
    [Parameter(Mandatory=$true)][string]$CurrentRoot,
    [Parameter(Mandatory=$true)][string]$ExpectedRevision,
    [switch]$BrowserMode,
    [ValidateSet('stable', 'main')][string]$Channel = 'stable',
    [string]$TransactionPath,
    [switch]$AdoptPrevious
)
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false } catch { }
if ($AdoptPrevious -and -not $BrowserMode) { throw '接管旧源码仅支持手工浏览器模式更新。' }
if ($BrowserMode -and -not $TransactionPath) {
    # A direct manual invocation must run the same restart, real-profile
    # verification and cleanup transaction as the in-app update window.
    $wrapper = Join-Path $PSScriptRoot 'source-update-browser.ps1'
    if (-not (Test-Path -LiteralPath $wrapper -PathType Leaf)) { throw '缺少完整更新流程，未切换旧入口。' }
    $manualOptions = @()
    if ($AdoptPrevious) { $manualOptions += '-AdoptPrevious' }
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $wrapper -CurrentRoot $CurrentRoot `
        -ExpectedRevision $ExpectedRevision -Channel $Channel -Manual @manualOptions
    exit $LASTEXITCODE
}
. (Join-Path $PSScriptRoot 'source-atomic-replace.ps1')
$root = (Resolve-Path -LiteralPath $CurrentRoot).Path
$runtime = Join-Path $env:LOCALAPPDATA 'StellaSource'
$versions = Join-Path $env:LOCALAPPDATA 'StellaSourceVersions'
$desktop = [Environment]::GetFolderPath('DesktopDirectory')
$link = Join-Path $desktop 'Stella Source.lnk'
$shell = New-Object -ComObject WScript.Shell
$currentExe = Join-Path $root 'windows-installer\src-tauri\target\release\Stella.exe'
$currentArgs = '--source-root "' + $root + '"'
$installOptions = @()
$currentPython = Join-Path $root '.venv\Scripts\python.exe'
$browserShortcut = Join-Path $PSScriptRoot 'source_browser_shortcut.py'
if ($BrowserMode) {
    $link = Join-Path $desktop 'Stella Source (Browser).lnk'
    $installOptions += '-BrowserMode'
}
if (-not (Get-Command git.exe -ErrorAction SilentlyContinue)) { throw '缺少 Git，请先安装官方 Git for Windows。' }
if ($ExpectedRevision -notmatch '^[0-9a-f]{40}$') { throw '目标源码版本无效。' }
if (-not (Test-Path -LiteralPath $currentPython)) { throw '找不到当前源码环境，已保留原入口。' }
$env:GIT_TERMINAL_PROMPT = '0'
$currentRevision = (& git.exe -C $root rev-parse --verify HEAD).Trim()
if ($LASTEXITCODE -ne 0 -or $currentRevision -notmatch '^[0-9a-f]{40}$') { throw '无法读取当前源码版本。' }
$currentChanges = @(& git.exe -C $root status --porcelain --untracked-files=normal)
if ($LASTEXITCODE -ne 0 -or $currentChanges.Count -gt 0) { throw '本地源码存在修改或无法检查；未自动切换。' }
if (-not (Test-Path -LiteralPath $link)) { throw '未找到源码版桌面快捷方式，请先检查现有安装。' }
if ($BrowserMode) {
    & $currentPython $browserShortcut verify $link --root $root
    if ($LASTEXITCODE -ne 0) { throw '未能验证当前浏览器快捷方式，未作修改。' }
    $stopLink = Join-Path $desktop '退出 Stella.lnk'
    if (Test-Path -LiteralPath $stopLink) {
        & $currentPython $browserShortcut verify $stopLink --root $root --stop
        if ($LASTEXITCODE -ne 0) { throw '退出快捷方式属于其他安装，未作修改。' }
    }
} else {
    $oldShortcut = $shell.CreateShortcut($link)
    if ($oldShortcut.TargetPath -ne $currentExe -or $oldShortcut.Arguments -ne $currentArgs) {
        throw '桌面快捷方式不属于当前源码安装，未作修改。'
    }
}
New-Item -ItemType Directory -Path $runtime -Force | Out-Null
New-Item -ItemType Directory -Path $versions -Force | Out-Null
$lock = [System.IO.File]::Open((Join-Path $runtime 'source.lock'), [System.IO.FileMode]::OpenOrCreate,
    [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::ReadWrite)
$folder = $null
try {
    try { $lock.Lock(0, 1) } catch { throw '请先关闭 Stella，等待后台完成保存后再更新。' }
    Write-Host "正在准备官方 $Channel 通道源码；旧版本和用户资料会保留。"
    $checkout = Join-Path (Split-Path -Parent $PSScriptRoot) 'source_checkout.py'
    if (-not (Test-Path -LiteralPath $checkout)) { throw '缺少受管源码更新组件；旧版本未变。' }
    $folderOutput = @(& $currentPython $checkout --versions $versions --root $root --current $currentRevision --expected $ExpectedRevision --channel $Channel --independent)
    if ($LASTEXITCODE -ne 0 -or $folderOutput.Count -ne 1) { throw '源码准备失败；旧版本未变。' }
    $folderInfo = $folderOutput[0] | ConvertFrom-Json
    if (-not $folderInfo.candidate) { throw '候选目录无效，旧版本未变。' }
    $folder = (Resolve-Path -LiteralPath $folderInfo.candidate).Path
    Write-Host "本次候选源码：$folder"
    if ((Split-Path -Parent $folder) -ne (Resolve-Path -LiteralPath $versions).Path -or (Split-Path -Leaf $folder) -notlike 'candidate-*') { throw '候选目录无效，旧版本未变。' }
    $downloadedRevision = (& git.exe -C $folder rev-parse HEAD).Trim()
    if ($LASTEXITCODE -ne 0 -or $downloadedRevision -ne $ExpectedRevision) { throw '下载期间源码版本发生变化，请重新检查更新。旧版本未变。' }
    $installer = Join-Path $folder 'scripts\windows\source-install.ps1'
    if (-not (Test-Path $installer)) { throw '新源码不包含兼容的源码安装脚本，旧版本未变。' }
    $pipCache = Join-Path $versions 'pip-cache'
    if (Test-Path -LiteralPath $pipCache) {
        $cacheItem = Get-Item -LiteralPath $pipCache -Force
        if (-not $cacheItem.PSIsContainer -or ($cacheItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw '依赖缓存路径无效，旧版本未变。' }
    } else { New-Item -ItemType Directory -Path $pipCache | Out-Null }
    $env:STELLA_SOURCE_PIP_CACHE = $pipCache
    Remove-Item Env:STELLA_SOURCE_PIP_LOCK -ErrorAction SilentlyContinue
    $pipLock = Join-Path $versions ('pip-lock-' + [guid]::NewGuid().ToString('N') + '.txt')
    $constraintTool = Join-Path (Split-Path -Parent $PSScriptRoot) 'source_constraints.py'
    if (-not (Test-Path -LiteralPath $constraintTool)) { throw '缺少依赖核对组件，旧版本未变。' }
    $constraintResult = @(& $currentPython $constraintTool --current $root --candidate $folder --python $currentPython --platform windows --output $pipLock)
    if ($LASTEXITCODE -ne 0 -or $constraintResult.Count -ne 1 -or $constraintResult[0] -notin @('locked', 'changed')) { throw '无法核对依赖版本，旧版本未变。' }
    if ($constraintResult[0] -eq 'locked') { $env:STELLA_SOURCE_PIP_LOCK = $pipLock }
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installer -Action install @installOptions
    if ($LASTEXITCODE -ne 0) { throw '新版本依赖准备失败，旧版本未变。' }
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installer -Action diagnose
    if ($LASTEXITCODE -ne 0) { throw '新版本依赖检查失败，旧版本未变。' }
    $newExe = Join-Path $folder 'windows-installer\src-tauri\target\release\Stella.exe'
    if (-not $BrowserMode) {
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installer -Action client -BuildOnly
        if ($LASTEXITCODE -ne 0) { throw '新版本编译失败，旧版本未变。' }
        if (-not (Test-Path $newExe)) { throw '新客户端不存在，旧版本未变。' }
    }
    & $currentPython (Join-Path $PSScriptRoot 'source-update-smoke.py') $folder
    if ($LASTEXITCODE -ne 0) { throw '新版本启动检查失败，旧版本未变。' }
    $candidateChanges = @(& git.exe -C $folder status --porcelain --untracked-files=normal)
    if ($LASTEXITCODE -ne 0 -or $candidateChanges.Count -gt 0 -or (& git.exe -C $folder rev-parse --verify HEAD).Trim() -ne $ExpectedRevision) { throw '候选源码发生变化，旧版本未变。' }
    Write-Host '正在完整备份现有案件、附件和设置。'
    $backupOutput = @(& $currentPython (Join-Path $PSScriptRoot 'source_profile_backup.py') --runtime $runtime --destination (Join-Path $env:LOCALAPPDATA 'StellaSourceBackups') --json)
    if ($LASTEXITCODE -ne 0 -or $backupOutput.Count -ne 1) { throw '资料备份失败，旧版本未变。' }
    $profileBackup = ($backupOutput[0] | ConvertFrom-Json).backup
    if (-not $profileBackup) { throw '无法读取资料备份位置，旧版本未变。' }
    Write-Host "资料备份：$profileBackup"
    $currentChanges = @(& git.exe -C $root status --porcelain --untracked-files=normal)
    if ($LASTEXITCODE -ne 0 -or $currentChanges.Count -gt 0 -or (& git.exe -C $root rev-parse --verify HEAD).Trim() -ne $currentRevision) { throw '原源码发生变化，旧版本未变。' }
    $storage = Join-Path $PSScriptRoot 'source_storage.py'
    try {
        & (Join-Path $root '.venv\Scripts\python.exe') $storage record --versions $versions --runtime $runtime --current (Split-Path -Leaf $folder)
        if ($LASTEXITCODE -ne 0) { Write-Warning '无法记录新环境，后续将保留该环境。' }
    } catch { Write-Warning '无法记录新环境，后续将保留该环境。' }
    $backup = Join-Path $runtime ('shortcut-before-update-' + [guid]::NewGuid().ToString('N') + '.lnk')
    Copy-Item -LiteralPath $link -Destination $backup
    $tempLink = Join-Path $desktop ('.Stella-update-' + [guid]::NewGuid().ToString('N') + '.lnk')
    if ($BrowserMode) {
        & $currentPython (Join-Path $folder 'scripts\windows\source_browser_shortcut.py') create $tempLink --root $folder
        if ($LASTEXITCODE -ne 0) { throw '未能创建候选浏览器快捷方式，旧版本未变。' }
        $tempStopLink = Join-Path $desktop ('.Stella-stop-' + [guid]::NewGuid().ToString('N') + '.lnk')
        & $currentPython (Join-Path $folder 'scripts\windows\source_browser_shortcut.py') create $tempStopLink --root $folder --stop
        if ($LASTEXITCODE -ne 0) { throw '未能创建退出快捷方式，旧版本未变。' }
    } else {
        $next = $shell.CreateShortcut($tempLink)
        $next.TargetPath = $newExe
        $next.IconLocation = $newExe + ',0'
        $next.Arguments = '--source-root "' + $folder + '"'
        $next.WorkingDirectory = $folder
        $next.Description = 'Stella 源码工作空间'
        $next.Save()
    }
    $previousStop = $null
    $stopSwapBackup = $null
    $swapBackup = Join-Path $desktop ('.Stella-swap-' + [guid]::NewGuid().ToString('N') + '.lnk')
    if ($BrowserMode) {
        & $currentPython $browserShortcut verify $link --root $root
        if ($LASTEXITCODE -ne 0) { throw '原快捷方式发生变化，未切换。' }
        if (Test-Path -LiteralPath $stopLink) {
            & $currentPython $browserShortcut verify $stopLink --root $root --stop
            if ($LASTEXITCODE -ne 0) { throw '退出快捷方式发生变化，未切换。' }
            $previousStop = Join-Path $runtime ('stop-shortcut-before-update-' + [guid]::NewGuid().ToString('N') + '.lnk')
            Copy-Item -LiteralPath $stopLink -Destination $previousStop
            $stopSwapBackup = Join-Path $desktop ('.Stella-stop-swap-' + [guid]::NewGuid().ToString('N') + '.lnk')
            Replace-StellaEntry -Candidate $tempStopLink -Current $stopLink -Backup $stopSwapBackup
        } else {
            [IO.File]::Move($tempStopLink, $stopLink)
            Write-Host '原来没有退出快捷方式，已创建“退出 Stella”。'
        }
    }
    if ($TransactionPath -and $BrowserMode) {
        $transaction = @{
            runtime = $runtime; versions = $versions; desktop = $desktop; root = $root; candidate = $folder
            expected = $ExpectedRevision; previous_revision = $currentRevision; channel = $Channel; backup = $profileBackup
            bootstrap = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
            adopt_previous = [bool]$AdoptPrevious
            shortcut_backups = @(@($backup, $previousStop, $swapBackup, $stopSwapBackup) | Where-Object { $_ })
        }
        try { $transaction | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $TransactionPath -Encoding UTF8 }
        catch {
            if ($BrowserMode) {
                if ($previousStop) { Copy-Item -LiteralPath $previousStop -Destination $stopLink -Force }
                else { Remove-Item -LiteralPath $stopLink -Force -ErrorAction SilentlyContinue }
            }
            throw '无法记录更新事务，原入口和备份已保留。'
        }
    }
    try { Replace-StellaEntry -Candidate $tempLink -Current $link -Backup $swapBackup }
    catch {
        $detail = $_.Exception.Message
        if ($BrowserMode) {
            & $currentPython (Join-Path $folder 'scripts\windows\source_browser_shortcut.py') verify $stopLink --root $folder --stop
            if ($LASTEXITCODE -eq 0) {
                if ($previousStop) { Copy-Item -LiteralPath $previousStop -Destination $stopLink -Force }
                else { Remove-Item -LiteralPath $stopLink -Force }
            }
        }
        throw ('切换快捷方式失败，原入口和备份已保留：' + $detail)
    }
    Write-Host "更新已准备完成。请打开桌面快捷方式：$link。旧入口备份：$backup"
    Write-Host '首次启动会在迁移前备份数据库；只有完成真实资料验证和退出重启后才能清理备份。'
} catch {
    if ($folder) { Write-Warning "本次候选源码保留在：$folder；失败时旧源码和资料备份不会自动删除。" }
    throw
} finally {
    try { $lock.Unlock(0, 1) } catch {}
    $lock.Dispose()
}
