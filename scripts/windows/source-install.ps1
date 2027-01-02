param(
    [ValidateSet('check', 'provision', 'install', 'start', 'diagnose', 'client', 'quick', 'browser', 'install-browser')][string]$Action = 'check',
    [int]$Port = 18865,
    [switch]$BuildOnly,
    [switch]$BrowserMode,
    [switch]$NoLaunch,
    [string]$TakeoverFrom
)
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false } catch { }
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$runtime = Join-Path $env:LOCALAPPDATA 'StellaSource'
$venvDir = Join-Path $root '.venv'
$venvPython = Join-Path $venvDir 'Scripts\python.exe'
$pythonCheck = Join-Path $root 'scripts\python_dependency_locks.py'
$prerequisites = Join-Path $PSScriptRoot 'source-prerequisites.ps1'
function Confirm-StellaVenv {
    if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
        throw '未找到 .venv\Scripts\python.exe。请保留原目录，在完整源码目录安装 Stella 运行环境。'
    }
    $verified = & $venvPython -I -B -X utf8 $pythonCheck --check-venv
    if ($LASTEXITCODE -ne 0 -or -not $verified) {
        throw '项目 .venv 校验失败。请保留原目录，使用 64 位 CPython 3.12 为本次源码安装独立环境。'
    }
    Write-Host "已核实项目虚拟环境：$verified"
}
Set-Location $root
$stellaStarted = [Diagnostics.Stopwatch]::StartNew()
$componentScript = Join-Path $PSScriptRoot 'court_components.py'
if ($Action -in @('quick','install-browser') -or $BrowserMode) { $env:STELLA_DOWNLOAD_REGION = 'cn' }
try {
    if ($TakeoverFrom -and $Action -ne 'quick') { throw '-TakeoverFrom 只能与 -Action quick 一起使用。' }
    if (-not [Environment]::Is64BitOperatingSystem -or $env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { throw '仅支持 Intel/AMD 64 位 Windows。' }
    if ([Environment]::OSVersion.Version.Build -lt 17763) { throw '需要 Windows 10 1809 或更新版本。' }
    if ($Port -lt 1 -or $Port -gt 65535) { throw '端口必须在 1 到 65535 之间。' }
    Write-Host "源码目录: $root`n数据目录: $runtime`nWindows build: $([Environment]::OSVersion.Version.Build)"
    if ($Action -in @('install', 'quick') -and -not (Test-Path -LiteralPath (Join-Path $root '.git'))) {
        throw '源码目录缺少 Git 仓库信息（.git）。请保留原安装，在新目录完整克隆源码再安装。'
    }
    $existingEnvironment = Test-Path -LiteralPath $venvDir
    if ($Action -in @('start', 'browser', 'diagnose', 'install-browser') -or
            ($existingEnvironment -and $Action -in @('install', 'quick', 'check'))) {
        Confirm-StellaVenv
    }
    if ($Action -in @('start', 'browser')) {
        Write-Host "正在启动；成功后访问 http://127.0.0.1:$Port/ 。关闭此窗口会停止服务。"
        $launchArguments = @()
        if ($Action -eq 'browser') { $launchArguments += '--open-browser' }
        & $venvPython (Join-Path $PSScriptRoot 'source_server.py') --runtime $runtime --port $Port @launchArguments
        if ($LASTEXITCODE -ne 0) { throw "服务退出，代码 $LASTEXITCODE；请检查上方错误。" }
        return
    }
    if ($Action -in @('provision', 'quick')) {
        & $prerequisites -BrowserMode:($BrowserMode -or $Action -eq 'quick')
    }
    if ($Action -in @('install','check','quick')) {
        $python = & $prerequisites -FindPython
        if ($python) { Write-Host "Python 3.12: $python" } else { Write-Host '未找到 64 位 CPython 3.12。' }
    }
    if ($Action -in @('install', 'quick')) {
        Write-Host '阶段 1/3：准备 Python 虚拟环境。'
        if (-not $existingEnvironment -and -not $python) { throw '请从 python.org 安装 64 位 Python 3.12，或让 Agent 使用官方渠道安装后重试。' }
        $venvMarker = Join-Path $venvDir '.stella-source-managed'
        if ($Action -eq 'quick' -and $existingEnvironment -and -not (Test-Path -LiteralPath $venvMarker -PathType Leaf)) {
            throw '现有虚拟环境没有受管标记，已保留。请在新克隆的源码目录安装，避免生成无法更新的入口。'
        }
        $storage = Join-Path $PSScriptRoot 'source_storage.py'
        $checkPython = if ($python) { $python } else { $venvPython }
        $sourceRevision = & $checkPython -B $storage revision $root
        if ($LASTEXITCODE -ne 0 -or $sourceRevision -notmatch '^[0-9a-f]{40}$') { throw '无法确认本地 Git 源码版本，未继续安装。' }
        Write-Host "已核实本地 Git 提交：$sourceRevision"
        if (-not $existingEnvironment) {
            # Only touch a directory created by this invocation. NTFS compression
            # is transparent and optional; unsupported volumes still work normally.
            New-Item -ItemType Directory -Path $venvDir | Out-Null
            try {
                & compact.exe /C /Q $venvDir 2>&1 | Out-Null
                if ($LASTEXITCODE -ne 0) { Write-Host '文件系统压缩不可用，将继续普通安装。' }
            } catch { Write-Host '文件系统压缩不可用，将继续普通安装。' }
            & $python -I -B -X utf8 -m venv $venvDir
            if ($LASTEXITCODE -ne 0) { throw '创建虚拟环境失败。' }
            Confirm-StellaVenv
            $markerValue = if ($env:STELLA_SOURCE_PIP_LOCK) { 'Stella source environment v1' } else { 'fresh-lock-v1' }
            Set-Content -LiteralPath $venvMarker -Value $markerValue -Encoding ASCII
        }
        $pipPreparationArgs = @()
        $pipRequirements = @('-r', (Join-Path $PSScriptRoot 'requirements-runtime.txt'))
        if ($env:STELLA_SOURCE_PIP_LOCK) {
            $lockItem = Get-Item -LiteralPath $env:STELLA_SOURCE_PIP_LOCK -Force
            if ($lockItem.PSIsContainer -or ($lockItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw '依赖版本记录无效，未继续安装。' }
            $pipRequirements += @('-r', $lockItem.FullName)
        } elseif ((Test-Path -LiteralPath $venvMarker) -and ([string](Get-Content -LiteralPath $venvMarker -Raw)).Trim() -eq 'fresh-lock-v1') {
            $sourceLock = & $venvPython -I -B -X utf8 $pythonCheck
            if ($LASTEXITCODE -ne 0 -or -not $sourceLock) { throw '本机依赖锁不可用，未继续安装。' }
            $pipPreparationArgs = @('--prepare-resume')
            $pipRequirements = @('--require-hashes', '--only-binary=:all:', '--no-binary=jieba', '-r', $sourceLock)
        }
        Write-Host '阶段 2/3：下载并安装运行依赖，速度取决于网络，pip 会显示详细进度。'
        $pipInstallArgs = $pipPreparationArgs + @('--') + $pipRequirements
        & $venvPython -I -B -X utf8 (Join-Path $root 'scripts/source_pip_install.py') @pipInstallArgs
        if ($LASTEXITCODE -ne 0) { throw '依赖安装失败；请检查上方 pip 输出和网络连接后重试。不要删除资料目录。' }
        Write-Host '阶段 3/3：检查已安装的依赖。'
        & $venvPython -m pip check
        if ($LASTEXITCODE -ne 0) { throw '依赖检查失败。' }
        if ($Action -eq 'quick' -or $BrowserMode -or (Test-Path -LiteralPath $venvMarker)) {
            & $venvPython -I -B -X utf8 (Join-Path $PSScriptRoot 'source_recovery.py') $root $sourceRevision
            if ($LASTEXITCODE -ne 0) { throw '无法保存或验证本机离线修复清单，未切换入口。' }
        }
        Write-Host ('运行依赖已就绪，累计 {0:N1} 秒。' -f $stellaStarted.Elapsed.TotalSeconds)
        # Only a fresh interactive launch may finish preparation after opening
        # the workspace. Updates, takeover and unattended verification must wait.
        $deferComponents = $Action -eq 'quick' -and -not $NoLaunch -and -not $TakeoverFrom -and
            -not $BrowserMode -and -not $env:STELLA_SOURCE_PIP_LOCK -and
            -not (Test-Path -LiteralPath (Join-Path $runtime 'legal_kb.db'))
        if ($deferComponents) {
            & $venvPython -I -B -X utf8 $componentScript --queue
            if ($LASTEXITCODE -ne 0) { throw '无法记录首次安装进度，请重试。' }
            Write-Host '工作台可以打开了。法院服务和扫描件识别会在后台继续准备。'
        } elseif ($Action -eq 'quick' -or $BrowserMode) {
            Write-Host '正在检查一张网受控浏览器和本地识别，可能短暂打开空白测试窗口。'
            & $venvPython -I -B -X utf8 $componentScript --repair
            if ($LASTEXITCODE -ne 0) {
                if ($Action -ne 'quick' -or $TakeoverFrom) { throw '新版组件未就绪，保留原入口。' }
                Write-Warning '工作台可先使用。一张网尚未就绪，请在工作台点“修复一张网”。'
            }
            Write-Host ('组件检查结束，累计 {0:N1} 秒。' -f $stellaStarted.Elapsed.TotalSeconds)
        }
    }
    if ($Action -eq 'install-browser') {
        & $venvPython -I -B -X utf8 $componentScript --repair
        if ($LASTEXITCODE -ne 0) { throw '一张网组件自检未通过，请按上方提示修复。' }
    }
    if ($Action -eq 'quick') {
        $readyRevision = & $venvPython -B $storage revision $root
        if ($LASTEXITCODE -ne 0 -or $readyRevision -ne $sourceRevision) { throw '安装期间源码版本或 Git 仓库发生变化，未切换入口。' }
        $desktop = [Environment]::GetFolderPath('DesktopDirectory')
        if (-not $desktop) { throw '无法定位桌面目录。' }
        if (-not (Test-Path -LiteralPath $desktop)) { New-Item -ItemType Directory -Path $desktop -Force | Out-Null }
        $link = Join-Path $desktop 'Stella.lnk'
        $previous = if ($TakeoverFrom) { (Resolve-Path -LiteralPath $TakeoverFrom).Path } else { $root }
        Push-Location -LiteralPath $root
        try {
            & $venvPython -I -B -X utf8 (Join-Path $PSScriptRoot 'source_upgrade.py') --shortcut $previous
            if ($LASTEXITCODE -ne 0) { throw '无法安全创建 Stella 图标，已保留原入口。' }
        } finally { Pop-Location }
        Write-Host "桌面快捷方式：$link"
        if (-not $NoLaunch) { Invoke-Item -LiteralPath $link }
    }
    if ($Action -eq 'diagnose') {
        & $venvPython -I -B -X utf8 -m pip check
        if ($LASTEXITCODE -ne 0) { throw '依赖检查失败。' }
        & $venvPython -I -B -X utf8 -c 'import fastapi,uvicorn,fitz,docx,openpyxl'
        if ($LASTEXITCODE -ne 0) { throw '核心依赖导入失败。' }
        if ((Test-Path (Join-Path $venvDir '.stella-components.json')) -and -not $env:STELLA_PREVIOUS_COMPONENTS) {
            & $venvPython -I -B -X utf8 $componentScript
            if ($LASTEXITCODE -ne 0) { throw '一张网自检未通过。' }
        }
    }
    if ($Action -eq 'client') {
        if (-not (Test-Path $venvPython)) { throw '请先执行 install。' }
        if (-not (Get-Command cargo -ErrorAction SilentlyContinue)) { throw '需要先通过 rustup.rs 安装 Rust 和 Windows C++ 构建工具。' }
        $manifest = Join-Path $root 'windows-installer\src-tauri\Cargo.toml'
        $previousConfig = $env:TAURI_CONFIG
        try {
            $env:TAURI_CONFIG = '{"bundle":{"resources":[]}}'
            & cargo build --release --features custom-protocol --manifest-path $manifest
            $buildExit = $LASTEXITCODE
        } finally { $env:TAURI_CONFIG = $previousConfig }
        if ($buildExit -ne 0) { throw '客户端编译失败；请查看上方输出。' }
        $exe = Join-Path $root 'windows-installer\src-tauri\target\release\Stella.exe'
        if (-not (Test-Path $exe)) { throw '未找到编译后的客户端。' }
        # Keep Stella.exe at the existing shortcut path. Only Cargo-generated
        # intermediate directories are discarded; rebuilds remain possible.
        $releaseDir = Split-Path -Parent $exe
        $removedBytes = 0
        foreach ($name in @('build', 'deps', 'incremental', '.fingerprint', 'examples')) {
            $item = Get-Item -LiteralPath (Join-Path $releaseDir $name) -Force -ErrorAction SilentlyContinue
            if ($item -and $item.PSIsContainer -and -not ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                $bytes = (Get-ChildItem -LiteralPath $item.FullName -File -Recurse -Force -ErrorAction SilentlyContinue | Measure-Object -Property Length -Sum).Sum
                try { Remove-Item -LiteralPath $item.FullName -Recurse -Force -ErrorAction Stop; $removedBytes += $bytes }
                catch { Write-Warning "部分编译缓存未能清理：$name" }
            }
        }
        Write-Host ('编译中间文件已清理约 {0:N2} GiB。' -f ($removedBytes / 1GB))
        if ($BuildOnly) { Write-Host '客户端编译完成。'; exit 0 }
        $desktop = [Environment]::GetFolderPath('DesktopDirectory')
        if (-not $desktop) { throw '无法定位桌面目录。' }
        if (-not (Test-Path $desktop)) { New-Item -ItemType Directory -Path $desktop -Force | Out-Null }
        $link = Join-Path $desktop 'Stella Source.lnk'
        $shell = New-Object -ComObject WScript.Shell
        if (Test-Path $link) {
            $existing = $shell.CreateShortcut($link)
            if ($existing.TargetPath -ne $exe) { throw '桌面已有同名快捷方式，请先检查，未覆盖。' }
        }
        $shortcut = $shell.CreateShortcut($link)
        $shortcut.TargetPath = $exe
        $shortcut.IconLocation = $exe + ',0'
        $shortcut.Arguments = '--source-root "' + $root + '"'
        $shortcut.WorkingDirectory = $root
        $shortcut.Description = 'Stella 源码工作空间'
        $shortcut.Save()
        Write-Host "客户端已编译，桌面快捷方式：$link"
    }
} catch {
    Write-Error "Stella 源码部署失败：$_`n$($_.ScriptStackTrace)"
    exit 1
}
