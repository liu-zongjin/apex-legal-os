param([switch]$BrowserMode, [switch]$FindPython)
$ErrorActionPreference = 'Stop'
$pythonCheck = Join-Path $PSScriptRoot '..\python_dependency_locks.py'
if (-not (Test-Path -LiteralPath $pythonCheck -PathType Leaf)) { throw '缺少 Python 版本检查脚本，请核对源码是否完整。' }

function Refresh-ToolPath {
    $parts = @([Environment]::GetEnvironmentVariable('Path', 'Machine'),
        [Environment]::GetEnvironmentVariable('Path', 'User'),
        (Join-Path $env:USERPROFILE '.cargo\bin'), $env:PATH)
    $env:PATH = ($parts | Where-Object { $_ }) -join ';'
}
function Invoke-Winget([string]$id, [string[]]$extra = @()) {
    if (-not (Get-Command winget.exe -ErrorAction SilentlyContinue)) {
        throw '未找到 Windows 包管理器 winget；请让 AI 按部署说明从官方来源安装缺失组件。'
    }
    Write-Host "正在安装 $id；系统可能要求用户确认权限。"
    & winget.exe install --id $id --exact --source winget --accept-source-agreements --accept-package-agreements --disable-interactivity @extra
    if ($LASTEXITCODE -ne 0) { throw "安装 $id 未完成（代码 $LASTEXITCODE），请根据上方提示处理后重试。" }
    Refresh-ToolPath
}
function Find-StellaPython {
    # Windows PowerShell can turn a launcher's stderr into a terminating
    # error. A missing launcher version should still allow the PATH probe.
    $ErrorActionPreference = 'Continue'
    $candidate = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($candidate -and $candidate.Source -notlike '*\Microsoft\WindowsApps\py.exe') {
        $path = & $candidate.Source -3.12-64 -I -B -X utf8 $pythonCheck --check-python 2>$null
        if ($LASTEXITCODE -eq 0 -and $path) { return $path }
    }
    $candidate = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($candidate -and $candidate.Source -notlike '*\Microsoft\WindowsApps\python.exe') {
        $path = & $candidate.Source -I -B -X utf8 $pythonCheck --check-python 2>$null
        if ($LASTEXITCODE -eq 0 -and $path) { return $path }
    }
}
function Has-CppTools {
    $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
    if (-not (Test-Path $vswhere)) { return $false }
    $result = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    return [bool]$result
}
function Has-WebView2 {
    $key = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'
    foreach ($path in @("HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\$key", "HKCU:\Software\Microsoft\EdgeUpdate\Clients\$key")) {
        $version = (Get-ItemProperty -Path $path -Name pv -ErrorAction SilentlyContinue).pv
        if ($version -and $version -ne '0.0.0.0') { return $true }
    }
    return $false
}

if ($FindPython) { Find-StellaPython; return }
Refresh-ToolPath
if ($BrowserMode -and $env:STELLA_DOWNLOAD_REGION -eq 'cn') {
    $missingGit = -not (Get-Command git.exe -ErrorAction SilentlyContinue)
    $missingPython = -not (Find-StellaPython)
    if ($missingGit -or $missingPython) {
        & (Join-Path $PSScriptRoot 'source-tools.ps1') -NeedGit:$missingGit -NeedPython:$missingPython
        Refresh-ToolPath
    }
    if (-not (Get-Command git.exe -ErrorAction SilentlyContinue) -or -not (Find-StellaPython)) {
        throw '尚未找到 Git 和 64 位 CPython 3.12。请重开终端后再试。'
    }
    Write-Host '国内在线安装工具已就绪。'
    return
}
if (-not (Get-Command git.exe -ErrorAction SilentlyContinue)) { Invoke-Winget 'Git.Git' @('--silent') }
if (-not (Get-Command git.exe -ErrorAction SilentlyContinue)) { throw '未检测到 Git；请检查安装结果并重启终端。' }
if (-not (Find-StellaPython)) {
    Invoke-Winget 'Python.Python.3.12' @('--silent')
    if (-not (Find-StellaPython)) { throw '未检测到 64 位 CPython 3.12，请重启终端后重试。' }
}
if ($BrowserMode) {
    Write-Host '浏览器模式所需的 Git 和 Python 已就绪。'
    return
}
if (-not (Has-CppTools)) {
    if ([Environment]::OSVersion.Version.Build -lt 18363) { throw '自动安装 VS 2022 C++ 工具需要 Windows 10 1909 或更新版本；请检查现有兼容工具或升级系统。' }
    Invoke-Winget 'Microsoft.VisualStudio.2022.BuildTools' @('--override', '--quiet --wait --norestart --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended')
}
if (-not (Has-CppTools)) { throw '未检测到 C++ 构建工具；请检查安装日志或重启后重试。' }
if (-not (Get-Command cargo.exe -ErrorAction SilentlyContinue)) { Invoke-Winget 'Rustlang.Rustup' @('--silent') }
if (-not (Get-Command cargo.exe -ErrorAction SilentlyContinue)) { throw '未检测到 Rust；请检查安装结果并重启终端。' }
if (Get-Command rustup.exe -ErrorAction SilentlyContinue) {
    & rustup.exe show active-toolchain 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) {
        & rustup.exe default stable
        if ($LASTEXITCODE -ne 0) { throw 'Rust 稳定工具链安装未完成，请检查网络后重试。' }
    }
}
if (-not (Has-WebView2)) { Invoke-Winget 'Microsoft.EdgeWebView2Runtime' @('--silent') }
if (-not (Has-WebView2)) { throw '未检测到 WebView2 Runtime；请检查安装结果后重试。' }
Write-Host '系统依赖检查通过。'
