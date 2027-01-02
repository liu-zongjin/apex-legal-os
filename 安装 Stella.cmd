@echo off
setlocal DisableDelayedExpansion
set "welcome=%~dp0scripts\windows\source-welcome.ps1"
set "shell=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
chcp 65001 >nul
cd /d "%SystemRoot%"
if not exist "%shell%" goto failed
if not exist "%welcome%" (
  "%shell%" -NoProfile -STA -Command "Add-Type -AssemblyName System.Windows.Forms; [void][Windows.Forms.MessageBox]::Show('请回到下载文件夹，右键单击 Stella 压缩包，选择「全部提取」或「全部解压缩」，再点「提取」。打开解压后的文件夹，双击「安装 Stella」。如果已经解压，请重新下载完整文件。','安装 Stella')"
  if errorlevel 1 goto failed
  exit /b 1
)
rem Respect explicit restrictions. Use a process-only policy for the trusted source entry.
"%shell%" -NoLogo -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; if ($ExecutionContext.SessionState.LanguageMode -ne 'FullLanguage') { exit 43 }; $current=Get-ExecutionPolicy; if ($current -eq 'Restricted' -and (Get-ExecutionPolicy -List).ExecutionPolicy -contains 'Restricted') { exit 43 }; if ($current -eq 'AllSigned') { exit 42 }; exit 0"
if "%errorlevel%"=="42" goto signed
if not "%errorlevel%"=="0" goto policy
"%shell%" -NoLogo -NoProfile -NonInteractive -STA -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File "%welcome%"
if "%errorlevel%"=="0" exit /b 0
goto policy
:signed
"%shell%" -NoLogo -NoProfile -NonInteractive -STA -WindowStyle Hidden -File "%welcome%"
if "%errorlevel%"=="0" exit /b 0
:policy
"%shell%" -NoProfile -STA -Command "$ErrorActionPreference='Stop'; Add-Type -AssemblyName System.Windows.Forms; $tip='Stella Windows 安装窗口未能打开。请管理员核对官方安装文件、Windows PowerShell 签名、发布者是否受信任及单位的软件运行策略。请保留安全防护。'; if ([Windows.Forms.MessageBox]::Show('请确认已完整解压官方文件。若首次安装时发布者未获信任或单位限制运行，请交给管理员核对。请勿自行添加发布者或关闭安全防护。是否复制求助说明？不含个人资料。','安装 Stella','YesNo','Information') -eq 'Yes') { try { [Windows.Forms.Clipboard]::SetText($tip); [void][Windows.Forms.MessageBox]::Show('说明已复制。粘贴给管理员即可。','安装 Stella') } catch { [void][Windows.Forms.MessageBox]::Show($tip,'安装 Stella') } }"
if not errorlevel 1 exit /b 1
:failed
echo 无法打开安装窗口。请先将压缩包全部解压，再双击「安装 Stella」。
echo 若仍无法打开，请管理员核对文件签名和软件运行策略，不要关闭安全防护。
pause
exit /b 1
