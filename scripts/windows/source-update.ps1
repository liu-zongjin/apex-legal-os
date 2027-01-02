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
    $link = Join-Path $desktop 'Stella.lnk'
    if (-not (Test-Path -LiteralPath $link)) { $link = Join-Path $desktop 'Stella Source (Browser).lnk' }
    $installOptions += '-BrowserMode'
}
if (-not (Get-Command git.exe -ErrorAction SilentlyContinue)) { throw '缺少 Git，请先安装官方 Git for Windows。' }
if ($ExpectedRevision -notmatch '^[0-9a-f]{40}$') { throw '目标源码版本无效。' }
if (-not (Test-Path -LiteralPath $currentPython)) { throw '找不到当前源码环境，已保留原入口。' }
$env:GIT_TERMINAL_PROMPT = '0'
$storage = Join-Path $PSScriptRoot 'source_storage.py'
function Get-StellaSourceRevision([string]$directory) {
    $revision = & $currentPython -B $storage revision $directory
    if ($LASTEXITCODE -ne 0 -or $revision -notmatch '^[0-9a-f]{40}$') { throw '无法确认本地 Git 源码版本，旧入口未变。' }
    return $revision
}
$currentRevision = Get-StellaSourceRevision $root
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
    if ((Get-StellaSourceRevision $folder) -ne $ExpectedRevision) { throw '下载期间源码版本发生变化，请重新检查更新。旧版本未变。' }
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
    if ($BrowserMode) { $env:STELLA_PREVIOUS_COMPONENTS = Join-Path $root '.venv\.stella-components.json' }
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installer -Action install @installOptions
    if ($LASTEXITCODE -ne 0) { throw '新版本依赖准备失败，旧版本未变。' }
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installer -Action diagnose
    if ($LASTEXITCODE -ne 0) { throw '新版本依赖检查失败，旧版本未变。' }
    Remove-Item Env:STELLA_PREVIOUS_COMPONENTS -ErrorAction SilentlyContinue
    $newExe = Join-Path $folder 'windows-installer\src-tauri\target\release\Stella.exe'
    if (-not $BrowserMode) {
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installer -Action client -BuildOnly
        if ($LASTEXITCODE -ne 0) { throw '新版本编译失败，旧版本未变。' }
        if (-not (Test-Path $newExe)) { throw '新客户端不存在，旧版本未变。' }
    }
    & $currentPython (Join-Path $PSScriptRoot 'source-update-smoke.py') $folder
    if ($LASTEXITCODE -ne 0) { throw '新版本启动检查失败，旧版本未变。' }
    if ((Get-StellaSourceRevision $folder) -ne $ExpectedRevision) { throw '候选源码发生变化，旧版本未变。' }
    Write-Host '正在完整备份现有案件、附件和设置。'
    $backupOutput = @(& $currentPython (Join-Path $PSScriptRoot 'source_profile_backup.py') --runtime $runtime --destination (Join-Path $env:LOCALAPPDATA 'StellaSourceBackups') --json)
    if ($LASTEXITCODE -ne 0 -or $backupOutput.Count -ne 1) { throw '资料备份失败，旧版本未变。' }
    $profileBackup = ($backupOutput[0] | ConvertFrom-Json).backup
    if (-not $profileBackup) { throw '无法读取资料备份位置，旧版本未变。' }
    Write-Host "资料备份：$profileBackup"
    try {
        & (Join-Path $root '.venv\Scripts\python.exe') $storage record --versions $versions --runtime $runtime --current (Split-Path -Leaf $folder)
        if ($LASTEXITCODE -ne 0) { Write-Warning '无法记录新环境，后续将保留该环境。' }
    } catch { Write-Warning '无法记录新环境，后续将保留该环境。' }
    $backup = Join-Path $runtime ('shortcut-before-update-' + [guid]::NewGuid().ToString('N') + '.lnk')
    Copy-Item -LiteralPath $link -Destination $backup
    if ((Get-StellaSourceRevision $root) -ne $currentRevision -or (Get-StellaSourceRevision $folder) -ne $ExpectedRevision) {
        throw '原源码或候选源码发生变化，未切换入口。'
    }
    if ($BrowserMode) {
        & $currentPython $browserShortcut verify $link --root $root
        if ($LASTEXITCODE -ne 0) { throw '原快捷方式发生变化，未切换。' }
        $transaction = @{
            runtime = $runtime; versions = $versions; desktop = $desktop; root = $root; candidate = $folder
            expected = $ExpectedRevision; previous_revision = $currentRevision; channel = $Channel; backup = $profileBackup
            bootstrap = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
            adopt_previous = [bool]$AdoptPrevious
            shortcut_backups = @($backup)
        }
        $single = (Split-Path -Leaf $link) -eq 'Stella.lnk' -and
            -not (Test-Path -LiteralPath $stopLink) -and
            -not (Test-Path -LiteralPath (Join-Path $desktop 'Stella Source (Browser).lnk'))
        if ($single) {
            # A normal update already has a verified target and a complete backup.
            # Keep the same-volume replacement inside the cleanup transaction.
            $swapBackup = Join-Path $desktop ('.Stella-swap-' + [guid]::NewGuid().ToString('N') + '.lnk')
            $transaction.shortcut_backups += $swapBackup
        }
        $transaction | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $TransactionPath -Encoding UTF8
        if ($single) {
            $stage = Join-Path $desktop ('.Stella-update-' + [guid]::NewGuid().ToString('N'))
            $pending = New-Item -ItemType Directory -Path $stage -ErrorAction Stop
            $pending.Attributes = $pending.Attributes -bor [IO.FileAttributes]::Hidden
            $nextLink = Join-Path $stage 'Stella.lnk'
            try {
                & $currentPython $browserShortcut create $nextLink --root $folder
                if ($LASTEXITCODE -ne 0) { throw '无法创建新版入口，原图标已保留。' }
                & $currentPython $browserShortcut verify $nextLink --root $folder
                if ($LASTEXITCODE -ne 0) { throw '无法核对新版入口，原图标已保留。' }
                if ((Get-FileHash -Algorithm SHA256 -LiteralPath $link).Hash -ne
                    (Get-FileHash -Algorithm SHA256 -LiteralPath $backup).Hash) {
                    throw '原快捷方式发生变化，未切换。'
                }
                Replace-StellaEntry -Candidate $nextLink -Current $link -Backup $swapBackup
            } finally {
                if (Test-Path -LiteralPath $nextLink) { [IO.File]::Delete($nextLink) }
                [IO.Directory]::Delete($stage)
            }
        } else {
            Push-Location -LiteralPath $folder
            try {
                & (Join-Path $folder '.venv\Scripts\python.exe') -I -B -X utf8 (Join-Path $folder 'scripts\windows\source_upgrade.py') --shortcut $root
                if ($LASTEXITCODE -ne 0) { throw '无法安全迁移旧图标，已保留原入口。' }
            } finally { Pop-Location }
        }
        $link = Join-Path $desktop 'Stella.lnk'
    } else {
        $tempLink = Join-Path $desktop ('.Stella-update-' + [guid]::NewGuid().ToString('N') + '.lnk')
        $swapBackup = Join-Path $desktop ('.Stella-swap-' + [guid]::NewGuid().ToString('N') + '.lnk')
        $next = $shell.CreateShortcut($tempLink)
        $next.TargetPath = $newExe
        $next.IconLocation = $newExe + ',0'
        $next.Arguments = '--source-root "' + $folder + '"'
        $next.WorkingDirectory = $folder
        $next.Description = 'Stella 源码工作空间'
        $next.Save()
        Replace-StellaEntry -Candidate $tempLink -Current $link -Backup $swapBackup
    }
    Write-Host "更新已准备完成。桌面入口：$link。原入口备份：$backup"
    Write-Host '首次启动会在迁移前备份数据库；只有完成真实资料验证和退出重启后才能清理备份。'
} catch {
    if ($folder) { Write-Warning "本次候选源码保留在：$folder；失败时旧源码和资料备份不会自动删除。" }
    throw
} finally {
    try { $lock.Unlock(0, 1) } catch {}
    $lock.Dispose()
}
