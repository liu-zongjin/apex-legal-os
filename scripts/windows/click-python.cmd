@echo off
setlocal DisableDelayedExpansion
set "entry=%~dp0scripts\windows\source_first.py"
set "tools=%~dp0scripts\windows\source_first_tools.py"
set "sys=%SystemRoot%\System32"
set "ps=%sys%\WindowsPowerShell\v1.0\powershell.exe"
set "stella_original_path=%PATH%"
set "PATH=%sys%;%SystemRoot%;%sys%\Wbem;%sys%\WindowsPowerShell\v1.0"
cd /d "%sys%" || exit /b 1
chcp 65001 >nul
title 安装 Stella
set "tip=请右键点击下载的 Stella 压缩包，选择「全部提取」或「全部解压缩」，再从新文件夹双击「安装 Stella」。"
if not exist "%entry%" goto stop
if not exist "%tools%" goto stop
if not exist "%~dp0scripts\source-release.pub" goto stop
if not exist "%~dp0scripts\source_routes.py" goto stop
if not exist "%~dp0scripts\python_dependency_locks.py" goto stop
if not exist "%~dp0scripts\source_download.py" goto stop
set "tip=需要能运行 x64 软件的 Windows 10 1909 或更新版本。ARM 电脑请使用支持 x64 软件的 Windows 11。"
if /i not "%PROCESSOR_ARCHITECTURE%"=="AMD64" if /i not "%PROCESSOR_ARCHITECTURE%"=="ARM64" goto stop
"%ps%" -NoProfile -NonInteractive -Command "if ([Environment]::OSVersion.Version.Build -lt 18363 -or $ExecutionContext.SessionState.LanguageMode -ne 'FullLanguage') {exit 1}"
if errorlevel 1 goto stop
echo 正在检查电脑。请保留这个窗口，无需输入命令。
call :python
if defined python goto welcome
if not exist "%~dp0scripts\windows\source_upgrade.py" goto stop
if exist "%LOCALAPPDATA%\StellaSource\legal_kb.db" goto auto
if exist "%LOCALAPPDATA%\StellaSource-Restore\legal_kb.db" goto auto
set "tip=暂时连不上下载服务，或当前版本还未开放下载。请稍后再双击「安装 Stella」。"
set "tries=0"
:channel
"%sys%\curl.exe" -q -fsS --max-time 10 --max-filesize 65536 "https://gitee.com/liuzongjin/stella-releases.git/info/refs?service=git-upload-pack" | "%ps%" -NoProfile -NonInteractive -Command "if ([Console]::In.ReadToEnd() -notmatch ' refs/heads/stella-releases(?:\x00|\s|$)|version 2') {exit 1}"
if not errorlevel 1 goto channel_ready
set /a tries+=1 >nul
if %tries% GEQ 4 goto stop
echo 正在自动重连，请保留安装窗口。
"%ps%" -NoProfile -NonInteractive -Command "Start-Sleep -Seconds (2 * [int]$env:tries)"
goto channel
:channel_ready
set "tip=Windows 没有允许安装所需的工具。请保留系统防护，联系管理员核对权限。"
"%ps%" -NoProfile -NonInteractive -STA -Command "Add-Type -AssemblyName System.Windows.Forms; if ([Windows.Forms.MessageBox]::Show('先为当前用户安装官方 Python（约 27 MB）。如缺少 Git，会同时下载约 75 MB 的安装文件。点「确定」继续，等 Stella 窗口出现后再点「开始安装」。','安装 Stella','OKCancel','Information') -ne 'OK') {exit 2}"
if errorlevel 2 exit /b 0
if errorlevel 1 goto stop
:auto
set "hash=67b5635e80ea51072b87941312d00ec8927c4db9ba18938f7ad2d27b328b95fb"
set "cache=%LOCALAPPDATA%\StellaSourceDownloads"
set "setup=%cache%\%hash%.exe"
set "part=%setup%.part"
echo 正在准备官方 Python 工具。网速慢时会更换线路，请保留此窗口。
"%ps%" -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; [void][IO.Directory]::CreateDirectory($env:cache); foreach($p in @($env:cache,$env:setup,$env:part)) {if ((Test-Path -LiteralPath $p) -and ((Get-Item -LiteralPath $p -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {exit 1}}"
if errorlevel 1 goto stop
call :cached
if not errorlevel 1 goto check
set "tip=下载没有完成。请检查网络和磁盘空间，再双击「安装 Stella」。已下载的部分会保留。"
set "tries=0"
:download_python
for %%S in (cdn.npmmirror.com/binaries mirrors.huaweicloud.com mirrors.tuna.tsinghua.edu.cn) do (
  "%sys%\curl.exe" -q -f --progress-bar --connect-timeout 6 --speed-limit 131072 --speed-time 10 --max-time 120 --max-filesize 26964224 -C - -o "%part%" "https://%%S/python/3.12.10/python-3.12.10-amd64.exe"
  call :cached
  if not errorlevel 1 goto check
)
set /a tries+=1 >nul
if %tries% GEQ 3 goto stop
echo 连接中断，正在自动重试并续传运行工具。
"%ps%" -NoProfile -NonInteractive -Command "Start-Sleep -Seconds (3 * [int]$env:tries)"
goto download_python
:check
set "tip=官方工具没有通过安全检查，已停止。请检查系统日期，联系支持人员核对文件，请勿自行运行。"
echo 正在验证 Python 发布者，请留意任务栏中的系统提示。
"%ps%" -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; if (Get-Process -Name $env:hash -ErrorAction SilentlyContinue) {exit 3}; $file=[IO.File]::Open($env:setup,'Open','Read','Read'); try { $cert=Get-AuthenticodeSignature -LiteralPath $env:setup; if ($cert.Status -ne 'Valid' -or $cert.SignerCertificate.Subject -notlike '*Python Software Foundation*' -or (Get-FileHash -LiteralPath $env:setup -Algorithm SHA256).Hash -ne $env:hash) {exit 1}; $p=Start-Process -FilePath $env:setup -ArgumentList '/passive InstallAllUsers=0 Include_test=0 Include_launcher=1 InstallLauncherAllUsers=0 Include_tcltk=1 PrependPath=0' -PassThru; [void]$p.Handle; $pin='4666c08263a3d9e2b2631cc27a4b4b4fac67ce9815470b8fe10219dc09bd8b1f'; $target=Join-Path $env:cache $pin; $tmp=$target+'.'+[guid]::NewGuid().ToString('N')+'.tmp'; try { if (-not ((Test-Path -LiteralPath $target) -or (Test-Path -LiteralPath ($target+'.exe')) -or (Test-Path -LiteralPath ($target+'.part')) -or (Test-Path -LiteralPath (Join-Path $env:LOCALAPPDATA 'Programs\Git\cmd\git.exe')) -or (Test-Path -LiteralPath (Join-Path $env:ProgramFiles 'Git\cmd\git.exe')))) { & (Join-Path $env:sys 'curl.exe') -q -fs --proto '=https' --connect-timeout 5 --max-time 40 --speed-limit 131072 --speed-time 10 --max-filesize 75244576 -o $tmp 'https://cdn.npmmirror.com/binaries/git-for-windows/v2.56.1.windows.2/Git-2.56.1.2-64-bit.exe'; if ($LASTEXITCODE -eq 0 -and (Get-FileHash -Algorithm SHA256 -LiteralPath $tmp).Hash -eq $pin) { [IO.File]::Move($tmp,$target) } } } catch { Write-Output '稍后会自动选择其他下载线路。' } finally { if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -ErrorAction SilentlyContinue } }; if (-not $p.WaitForExit(600000) -or $p.ExitCode -ne 0) {exit 3} } finally { $file.Dispose() }"
if "%errorlevel%"=="1" goto stop
set "tip=运行工具还未准备好。如果任务栏中有安装窗口，请等它完成后再双击「安装 Stella」。"
if errorlevel 1 goto stop
call :python
if not defined python goto stop
:welcome
set "PATH=%stella_original_path%"
set "stella_original_path="
set "tip=安装窗口未能打开。请确认已完整解压。如仍无法打开，请保留系统防护，联系管理员核对软件运行权限。"
"%python%" -I -B -S -X utf8 "%entry%"
if errorlevel 1 goto stop
exit /b 0

:python
set "python="
set "candidate="
for %%P in ("%LOCALAPPDATA%\Programs\Python\Python312\python.exe" "%ProgramFiles%\Python312\python.exe") do (
  if exist "%%~P" (
    "%%~P" -I -B -S -c "import sys,sysconfig,tkinter;sys.exit(0 if sys.version_info[:2]==(3,12) and sys.maxsize>2**32 and sysconfig.get_platform()=='win-amd64' else 1)" >nul 2>&1
    if not errorlevel 1 (
      set "python=%%~P"
      exit /b 0
    )
  )
)
for /f "tokens=2,*" %%A in ('reg query "HKCU\SOFTWARE\Python\PythonCore\3.12\InstallPath" /v ExecutablePath 2^>nul') do (
  if /i "%%A"=="REG_SZ" set "candidate=%%B"
)
if not defined candidate exit /b 0
"%ps%" -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; $file=$env:candidate; if ($file -notmatch '^[a-z]:\\' -or [IO.Path]::GetFileName($file) -ne 'python.exe' -or $file -match '\\(Temp|Downloads)\\' -or $file.Contains([char]34)) {exit 1}; $cert=Get-AuthenticodeSignature -LiteralPath $file; if ($cert.Status -ne 'Valid' -or $cert.SignerCertificate.Subject -notlike '*Python Software Foundation*') {exit 1}"
if errorlevel 1 exit /b 0
"%candidate%" -I -B -S -c "import sys,sysconfig,tkinter;sys.exit(0 if sys.version_info[:2]==(3,12) and sys.maxsize>2**32 and sysconfig.get_platform()=='win-amd64' else 1)" >nul 2>&1
if not errorlevel 1 set "python=%candidate%"
exit /b 0
:cached
"%ps%" -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; foreach ($name in @($env:setup,$env:part)) {if (-not [IO.File]::Exists($name)) {continue}; $item=Get-Item -LiteralPath $name -Force; if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {exit 1}; if ($name -eq $env:part -and $item.Length -lt 26964224) {continue}; if ($item.Length -eq 26964224 -and (Get-FileHash -LiteralPath $name -Algorithm SHA256).Hash -eq $env:hash) {if ($name -ne $env:setup) {[IO.File]::Move($name,$env:setup)}; exit 0}; [IO.File]::Move($name,($name+'.invalid-'+[guid]::NewGuid().ToString('N'))) }; exit 1"
exit /b %errorlevel%
:stop
echo %tip%
"%ps%" -NoProfile -NonInteractive -STA -Command "Add-Type -AssemblyName System.Windows.Forms; [void][Windows.Forms.MessageBox]::Show($env:tip,'安装 Stella')"
if errorlevel 1 pause
exit /b 1
