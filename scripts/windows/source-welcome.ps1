param([hashtable]$InstallState)
# A trusted source entry only. The installed workspace lives outside the
# download folder. Never run scripts from an unverified mirror or an old tree.
$ErrorActionPreference = 'Stop'
$entry = $PSCommandPath

function Test-StellaReleaseAdvertisement([string]$Refs) {
    if ($Refs -match 'service=git-upload-pack' -and $Refs -match '0{40} capabilities\^\{\}') { return $false }
    if ($Refs -match 'refs/heads/' -and $Refs.Length -lt 65536) {
        return $Refs -match ' refs/heads/stella-releases(?:\x00|\s|$)'
    }
    # A different Git protocol version may not list refs in this response.
    return $Refs -match 'service=git-upload-pack|version 2'
}

function Test-StellaReleaseAvailable {
    # A tiny negative preflight for empty release channels. A positive reply
    # is never an authorization. The signed Git record is checked separately.
    $url = 'https://gitee.com/liuzongjin/stella-releases.git/info/refs?service=git-upload-pack'
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $request = [Net.WebRequest]::Create($url)
    $request.AllowAutoRedirect = $false
    $request.Timeout = 8000
    $request.ReadWriteTimeout = 8000
    $request.Headers['Cache-Control'] = 'no-cache'
    $response = $request.GetResponse()
    try {
        if ([int]$response.StatusCode -ne 200) { throw 'release unavailable' }
        $reader = New-Object IO.StreamReader($response.GetResponseStream(), [Text.Encoding]::ASCII)
        try {
            $buffer = New-Object char[] 65536
            $count = 0
            $clock = [Diagnostics.Stopwatch]::StartNew()
            while ($count -lt $buffer.Length) {
                if ($clock.Elapsed.TotalSeconds -ge 8) { throw 'release check timed out' }
                $read = $reader.Read($buffer, $count, $buffer.Length - $count)
                if (-not $read) { break }
                $count += $read
            }
            return Test-StellaReleaseAdvertisement ([string]::new($buffer, 0, $count))
        } finally { $reader.Dispose() }
    } finally { $response.Close() }
}

function Get-StellaManagedLauncher($Shortcut) {
    # Never execute an arbitrary .lnk. Only accept the exact managed launch
    # layout created by source_browser_shortcut.py, under this user's versions.
    $versions = Join-Path $env:LOCALAPPDATA 'StellaSourceVersions'
    $name = [IO.Path]::GetFileName($Shortcut.WorkingDirectory)
    if ($name -notmatch '^candidate-[0-9a-f]{32}$') { return }
    $root = Join-Path $versions $name
    $target = Join-Path $root '.venv\Scripts\pythonw.exe'
    $server = Join-Path $root 'scripts\windows\source_server.py'
    $marker = Join-Path $root '.venv\.stella-source-managed'
    $runtime = Join-Path $env:LOCALAPPDATA 'StellaSource'
    $arguments = (@($server, '--runtime', $runtime, '--open-browser') | ForEach-Object {
        if ($_ -match '[ \t]') { '"' + $_ + '"' } else { $_ }
    }) -join ' '
    if ($Shortcut.WorkingDirectory -ne $root -or $Shortcut.TargetPath -ne $target -or
        $Shortcut.Arguments -ne $arguments) { return }
    foreach ($path in @($versions, $root, (Join-Path $root '.venv'), (Join-Path $root '.venv\Scripts'),
                        (Join-Path $root 'scripts'), (Join-Path $root 'scripts\windows'), $target, $server, $marker)) {
        if (-not (Test-Path -LiteralPath $path) -or
            ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) { return }
    }
    if (-not [IO.File]::Exists($target) -or -not [IO.File]::Exists($server) -or
        -not [IO.File]::Exists($marker) -or (Get-Item -LiteralPath $marker -Force).Length -gt 128 -or
        [IO.File]::ReadAllText($marker).Trim() -notin @('fresh-lock-v1','Stella source environment v1')) { return }
    return @{FilePath=$target;ArgumentList=$arguments;WorkingDirectory=$root}
}

function Open-StellaManagedWorkspace {
    $desktop = [Environment]::GetFolderPath('DesktopDirectory')
    $link = Join-Path $desktop 'Stella.lnk'
    if (-not (Test-Path -LiteralPath $link)) { $link = Join-Path $desktop 'Stella Source (Browser).lnk' }
    if (-not (Test-Path -LiteralPath $link -PathType Leaf) -or
        ((Get-Item -LiteralPath $link -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'missing link' }
    $reader = New-Object -ComObject WScript.Shell
    $launch = Get-StellaManagedLauncher ($reader.CreateShortcut($link))
    if (-not $launch) { throw 'unknown link' }
    Start-Process @launch
}

function Get-StellaDownloadBytes {
    try {
        $path = Join-Path $env:LOCALAPPDATA 'StellaSourceDownloads'
        if (-not (Test-Path -LiteralPath $path -PathType Container)) { return 0 }
        if ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) { return 0 }
        $bytes = 0L
        foreach ($file in ([IO.DirectoryInfo]$path).EnumerateFiles()) {
            if ($file.Name -match '^[0-9a-f]{64}(?:\.exe)?(?:\.part)?$') { $bytes += $file.Length }
        }
        return $bytes
    } catch { return 0 }
}

function Test-StellaWorkspacePort {
    # Match the server's bind. Never connect to, open, or stop an unknown service.
    $socket = [Net.Sockets.Socket]::new('InterNetwork','Stream','Tcp')
    try {
        $socket.ExclusiveAddressUse = $true
        $socket.Bind([Net.IPEndPoint]::new([Net.IPAddress]::Loopback, 18865))
        return $true
    } catch [Net.Sockets.SocketException] {
        return $false
    } finally { $socket.Dispose() }
}

function Test-StellaSpaceLow {
    # Advisory only. Existing tools and verified downloads change the space needed.
    try {
        $drive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($env:LOCALAPPDATA))
        return $drive.AvailableFreeSpace -lt 2GB
    } catch { return $false }
}

function Get-StellaSupportNote([string]$Issue) {
    # Never include logs, paths, machine names, exception text or clipboard contents.
    $reason = switch ($Issue) {
        'desktop' { '无法访问桌面。请核对桌面位置和创建快捷方式的权限。' }
        'profile' { '检测到已有资料，但原入口未能确认。请帮助恢复原有入口，保留资料。' }
        'package' { '引导文件不完整。请帮助核对官网下载的压缩包与解压结果。' }
        'network' { '国内发布服务暂时无法连接。请检查 Gitee 访问和网络限制。' }
        'channel' { '未找到可安装的稳定版本。请确认国内发布服务是否已开放。' }
        'port' { '工作台在本机无法使用 127.0.0.1 的 18865 端口。请检查端口占用和访问权限。' }
        'space' { '本地安装位置的可用空间较少。请帮助确认可用空间。' }
        'tools' { '所需工具未能准备完成。请检查 Git 和 Python 3.12 x64 的下载及安装权限。' }
        'pending' { '系统安装程序仍在运行。请检查任务栏中的待确认窗口。' }
        'policy' { '请核对 Windows PowerShell 脚本签名、发布者是否受信任、软件运行策略和安装权限。' }
        'signature' { '所需工具没有通过完整性或签名核验。请核对来源及系统证书。' }
        'version' { '稳定版本获取或验证未通过。请核对 Gitee 连接、系统时间和正式发布清单。' }
        'install' { '工作台安装未完成。请检查下载线路及本地应用目录的写入权限。' }
        'open' { '工作台没有正常打开。请检查原有桌面入口和本机服务，保留资料。' }
        default { '安装窗口未能正常工作。请帮助检查官方引导文件及系统运行策略。' }
    }
    return "Stella Windows 安装求助。$reason 请保留系统安全防护。"
}

if ($null -ne $InstallState) {
    $runtime = Join-Path $env:LOCALAPPDATA 'StellaSource'
    $versions = Join-Path $env:LOCALAPPDATA 'StellaSourceVersions'
    $desktop = [Environment]::GetFolderPath('DesktopDirectory')
    $failure = '暂时无法安装。请检查磁盘空间和网络后重试。'
    $InstallState.step = 1
    $InstallState.done = $InstallState.ready = $InstallState.existing = $InstallState.stopWaiting = $false
    $InstallState.closeOnly = $false
    $InstallState.issue = 'desktop'
    try {
        $failure = '无法找到或读取桌面。请确认桌面文件夹可以打开，再点「重试」。'
        if (-not $desktop) { throw 'missing desktop' }
        if ((Test-Path -LiteralPath (Join-Path $desktop 'Stella.lnk') -PathType Leaf) -or
            (Test-Path -LiteralPath (Join-Path $desktop 'Stella Source (Browser).lnk') -PathType Leaf)) {
            $InstallState.issue = ''
            $InstallState.message = '这台电脑已有 Stella。点击「打开已有 Stella」，进入工作台后点「检查更新」即可。原有资料和桌面图标会保留。'
            $InstallState.existing = $true
            $InstallState.done = $true
            return
        }
        if ((Test-Path -LiteralPath (Join-Path $desktop '退出 Stella.lnk')) -or
            (Test-Path -LiteralPath (Join-Path $runtime 'legal_kb.db'))) {
            $InstallState.issue = 'profile'
            $InstallState.message = '发现已有 Stella，已保留原资料和入口。请从原来的图标打开。若找不到图标，请联系支持人员恢复入口，不要删除原资料。'
            $InstallState.done = $true
            return
        }
        $prerequisites = Join-Path $PSScriptRoot 'source-prerequisites.ps1'
        $routes = Join-Path $PSScriptRoot '..\source_routes.py'
        $InstallState.issue = 'package'
        $failure = '请先完整解压。右键单击 Stella 压缩包，选择「全部提取」或「全部解压缩」，点「提取」，再从新文件夹双击「安装 Stella」。'
        foreach ($name in @('source-tools.ps1','source-prerequisites.ps1','..\source_routes.py',
                            '..\source-release.pub','..\python_dependency_locks.py')) {
            if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot $name) -PathType Leaf)) {
                $InstallState.closeOnly = $true
                throw 'incomplete'
            }
        }
        $InstallState.issue = 'network'
        $InstallState.message = '正在确认国内下载服务是否就绪。'
        $failure = '暂时连不上下载服务。请检查网络后点“重试”。'
        if (-not (Test-StellaReleaseAvailable)) {
            $InstallState.issue = 'channel'
            $InstallState.message = '国内下载服务还没有提供可安装的版本。请等待官网更新，电脑上的原有资料和程序未改变。'
            $InstallState.closeOnly = $true
            return
        }
        $InstallState.step = 2
        $InstallState.issue = 'port'
        $failure = '工作台需要的本机连接暂时不可用。请保存工作，重启电脑后再安装。若仍有提示，请点「复制求助说明」交给管理员。'
        if (-not (Test-StellaWorkspacePort)) { throw 'port unavailable' }
        if (-not $InstallState.spaceConfirmed -and (Test-StellaSpaceLow)) {
            $InstallState.issue = 'space'
            $InstallState.message = '安装位置剩余空间不足 2 GB，解压时可能不够用。可点「查看存储」先整理空间，或点「继续安装」。Stella 不会自动清理文件。'
            return
        }
        $InstallState.issue = 'tools'
        $InstallState.message = '正在准备电脑所需的工具。若任务栏有闪烁的安装窗口，请点开查看。已有的工具会直接使用。'
        $failure = '电脑所需的工具尚未准备好。请检查网络和系统提示，再点“重试”。'
        $env:STELLA_DOWNLOAD_REGION = 'cn'
        $env:PYTHONUTF8 = '1'
        try {
            & $prerequisites -BrowserMode | ForEach-Object {
                if ($_ -eq 'STELLA_TOOL_SETUP') {
                    $InstallState.message = '正在等待 Windows 完成安装。请点开屏幕下方任务栏里闪烁的窗口，核对发布者后按提示操作。没有提示时可继续等候。'
                }
            }
        }
        catch [TimeoutException] {
            $InstallState.issue = 'pending'
            $failure = '电脑仍在安装所需的工具。请查看任务栏中是否有等待确认的窗口，等安装结束后再点「重试」。无需重新下载。'
            throw
        }
        catch [IO.InvalidDataException] {
            $InstallState.issue = 'signature'
            $failure = '所需工具未通过安全检查，已停止安装。请勿手动运行下载的文件。可重试一次，若仍有提示，请点「复制求助说明」交给管理员。'
            throw
        }
        $python = & $prerequisites -FindPython
        if (-not $python) { throw 'missing python' }
        $InstallState.step = 3
        $InstallState.issue = 'version'
        $InstallState.message = '正在核对版本并下载 Stella。网速较慢时可能需要几分钟。'
        $failure = '未能确认 Stella 的版本或下载来源。请稍后重试。若仍有提示，请等待官网更新。'
        [void][IO.Directory]::CreateDirectory($versions)
        if ((Get-Item -LiteralPath $versions -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'link' }
        $extra = @()
        $name = 'candidate-' + [guid]::NewGuid().ToString('N')
        if ($InstallState.candidate -match '^candidate-[a-f0-9]{32}$' -and
            $InstallState.revision -match '^[a-f0-9]{40}$' -and
            (Test-Path -LiteralPath (Join-Path $versions ($InstallState.candidate + '\.venv\.stella-source-managed')) -PathType Leaf)) {
            $name = $InstallState.candidate
            $extra = @('--resume-revision', $InstallState.revision)
            $InstallState.message = '正在核对刚才下载的文件，核对通过后会接着安装。'
            $InstallState.candidate = $null
        }
        $target = Join-Path $versions $name
        $verified = @(& $python -I -B -S -X utf8 $routes --bootstrap $target @extra)
        if ($LASTEXITCODE -ne 0 -or $verified.Count -ne 1 -or $verified[0] -notmatch '^[0-9a-f]{40}$') { throw 'not verified' }
        $revision = $verified[0]
        $InstallState.candidate = $name
        $InstallState.revision = $revision
        $InstallState.step = 4
        $InstallState.issue = 'install'
        $InstallState.message = '正在安装工作台。下载中断时会自动换线路。'
        $failure = '工作台还没有装好。已保留下载缓存，请检查网络和可用空间后点“重试”。'
        & (Join-Path $target 'scripts\windows\source-install.ps1') -Action quick *>&1 | ForEach-Object {
            $line = [string]$_
            if ($line -match '阶段 2/3|^下载 .+ 起始位置') { $InstallState.message = '正在下载工作台所需的文件。速度慢时会自动换线路。' }
            if ($line -match '下载未完成') { $InstallState.message = '线路较慢，正在尝试其他下载线路。' }
            if ($line -match '依赖取件和校验完成') { $InstallState.message = '下载完成，正在安装工作台。' }
            if ($line -match '阶段 3/3') { $InstallState.message = '正在核对文件并创建桌面图标。' }
        }
        if ($LASTEXITCODE -ne 0) { throw 'incomplete' }
        $InstallState.step = 5
        $InstallState.issue = 'open'
        $InstallState.message = '正在打开工作台。法院服务和扫描件识别会在后台继续准备。'
        $failure = '桌面图标已创建。若工作台没有自动打开，请点「打开已有 Stella」，无需再次安装。'
        $InstallState.existing = $true
        $InstallState.done = $true
        $marker = Join-Path $runtime 'source-ready-revision'
        $deadline = [DateTime]::UtcNow.AddSeconds(90)
        while ([DateTime]::UtcNow -lt $deadline) {
            if ($InstallState.stopWaiting) { break }
            if ((Test-Path -LiteralPath $marker) -and (Get-Content -LiteralPath $marker -Raw).Trim() -eq $revision) {
                try {
                    $request = [Net.WebRequest]::Create('http://127.0.0.1:18865/')
                    $request.Proxy = $null
                    $request.Timeout = 2000
                    $request.AllowAutoRedirect = $false
                    $response = $request.GetResponse()
                    try {
                        if ([int]$response.StatusCode -eq 200) {
                            $InstallState.message = '工作台已就绪，以后双击桌面上的「Stella」即可。'
                            $InstallState.issue = ''
                            $InstallState.ready = $true
                            return
                        }
                    } finally { $response.Close() }
                } catch { }
            }
            Start-Sleep -Seconds 1
        }
        $InstallState.message = $failure
    } catch [Management.Automation.PSSecurityException], [UnauthorizedAccessException], [Security.SecurityException] {
        $InstallState.issue = 'policy'
        $InstallState.message = 'Windows 未允许完成这一步。请点「复制求助说明」，粘贴给电脑管理员。请勿自行添加发布者或关闭安全防护。'
    } catch {
        if ($InstallState.issue -in @('tools','version','install') -and (Test-StellaSpaceLow)) {
            $InstallState.issue = 'space'
            $failure = '安装未完成，当前可用空间较少。请点「查看存储」确认剩余空间，整理后再点「继续安装」。'
        }
        $InstallState.message = $failure
    }
    return
}

Add-Type -AssemblyName System.Windows.Forms
[Windows.Forms.Application]::EnableVisualStyles()
$mutex = New-Object Threading.Mutex($false, 'Local\StellaSourceWelcome')
$activate = [Threading.EventWaitHandle]::new($false, [Threading.EventResetMode]::AutoReset, 'Local\StellaSourceWelcomeActivate')
try { $owned = $mutex.WaitOne(0) } catch [Threading.AbandonedMutexException] { $owned = $true }
if (-not $owned) {
    [void]$activate.Set()
    $activate.Dispose()
    $mutex.Dispose()
    return
}
try {
    if (-not [Environment]::Is64BitOperatingSystem -or [Environment]::OSVersion.Version.Build -lt 18363 -or
        $env:PROCESSOR_ARCHITECTURE -eq 'ARM64' -or $env:PROCESSOR_ARCHITEW6432 -eq 'ARM64') {
        [void][Windows.Forms.MessageBox]::Show('需要 Intel 或 AMD 的 64 位电脑，系统为 Windows 10 1909 或更新版本。','Stella')
        return
    }
    $form = New-Object Windows.Forms.Form
    $form.Text = '安装 Stella'
    $form.Font = New-Object Drawing.Font('Microsoft YaHei UI', 10)
    $form.AutoScaleMode = 'Font'
    $form.StartPosition = 'CenterScreen'
    $form.FormBorderStyle = 'FixedDialog'
    $form.MaximizeBox = $false
    $form.ClientSize = New-Object Drawing.Size(540,286)
    $form.BackColor = [Drawing.Color]::White
    $title = New-Object Windows.Forms.Label
    $title.Font = New-Object Drawing.Font('Microsoft YaHei UI', 16, [Drawing.FontStyle]::Bold)
    $title.Text = '安装 Stella'
    $title.SetBounds(26,22,492,42)
    $message = New-Object Windows.Forms.Label
    $message.SetBounds(28,76,486,76)
    $message.Text = '请保持联网。点「开始安装」后，Stella 会自动下载所需文件，创建桌面图标并打开工作台。已有资料和入口会保留。'
    $progress = New-Object Windows.Forms.ProgressBar
    $progress.SetBounds(28,153,484,8)
    $progress.Maximum = 5
    $progress.Visible = $false
    $status = New-Object Windows.Forms.Label
    $status.SetBounds(28,172,484,42)
    $status.ForeColor = [Drawing.Color]::DimGray
    $status.Text = '缺少的工具会自动安装（Git 和 Python），不需要自行下载。'
    $primary = New-Object Windows.Forms.Button
    $primary.Text = '开始安装'
    $primary.SetBounds(346,220,164,42)
    $primary.BackColor = [Drawing.Color]::FromArgb(28,85,164)
    $primary.ForeColor = [Drawing.Color]::White
    $primary.FlatStyle = 'Flat'
    $secondary = New-Object Windows.Forms.Button
    $secondary.SetBounds(28,220,148,42)
    $secondary.Text = '关闭'
    $support = New-Object Windows.Forms.Button
    $support.SetBounds(188,220,146,42)
    $support.Text = '复制求助说明'
    $support.Visible = $false
    $form.Controls.AddRange(@($title,$message,$progress,$status,$primary,$secondary,$support))
    $form.AcceptButton = $primary
    $timer = New-Object Windows.Forms.Timer
    $timer.Interval = 500
    $session = @{state=[hashtable]::Synchronized(@{})}
    $steps = @('检查下载服务','准备电脑','下载 Stella','安装工作台','打开工作台')
    $support.Add_Click({
        $note = Get-StellaSupportNote $session.state.issue
        try {
            [Windows.Forms.Clipboard]::SetText($note)
            $status.Text = '已复制不含个人资料的说明。请粘贴给管理员或支持人员。'
        } catch {
            [void][Windows.Forms.MessageBox]::Show($form, $note, '无法复制，可以拍下这段说明')
        }
    })
    $secondary.Add_Click({
        if (-not $session.task -and $session.state.issue -eq 'space') {
            try { Start-Process 'ms-settings:storagesense' }
            catch { $status.Text = '请点 Windows「开始」→「设置」→「系统」→「存储」。' }
            return
        }
        if (-not $session.task) { $form.Close(); return }
        if ($session.state.step -eq 5) { $session.state.stopWaiting = $true; return }
        $form.WindowState = 'Minimized'
    })
    $primary.Add_Click({
        if ($session.task) { return }
        if ($primary.Text -eq '关闭') { $form.Close(); return }
        if ($session.state.done) {
            try {
                if ($session.state.ready) { Start-Process 'http://127.0.0.1:18865/' }
                else { Open-StellaManagedWorkspace }
                $form.Close()
            } catch {
                $title.Text = '暂时无法打开 Stella'
                $message.Text = '请从你平常使用的桌面图标打开 Stella。如果仍打不开，请联系支持人员恢复入口。原有资料已保留。'
                $session.state.issue = 'open'
                $support.Visible = $true
                $status.Text = '可点「复制求助说明」，不含个人资料。'
                $primary.Text = '关闭'
                $secondary.Visible = $false
            }
            return
        }
        if ($session.state.issue -eq 'space') { $session.state.spaceConfirmed = $true }
        $support.Visible = $false
        $primary.Enabled = $false
        $title.Text = '正在检查电脑'
        $message.Text = $session.state.message = '正在检查电脑。'
        $session.state.step = 1
        $status.Text = ''
        $progress.Value = 0
        $progress.Visible = $true
        $secondary.Text = '转到后台'
        $primary.Text = '安装中'
        $session.initialBytes = Get-StellaDownloadBytes
        $session.megabytes = 0
        $session.sampleAt = 0
        $session.watch = [Diagnostics.Stopwatch]::StartNew()
        try {
            $session.worker = [PowerShell]::Create()
            [void]$session.worker.AddCommand($entry).AddParameter('InstallState', $session.state)
            $session.task = $session.worker.BeginInvoke()
        } catch {
            if ($session.worker) { $session.worker.Dispose() }
            $title.Text = '安装未开始'
            $message.Text = '请确认安装文件已经全部解压，再点「重试」。'
            $session.state.issue = 'policy'
            $support.Visible = $true
            $progress.Visible = $false
            $secondary.Text = '关闭'
            $primary.Text = '重试'
            $primary.Enabled = $true
        }
    })
    $timer.Add_Tick({
        if ($activate.WaitOne(0)) {
            $form.WindowState = 'Normal'
            $form.Activate()
        }
        if (-not $session.task) { return }
        $step = $session.state.step
        $title.Text = '第 ' + $step + ' / 5 步    ' + $steps[$step-1]
        $progress.Value = $step-1
        $secondary.Text = if ($step -eq 5) { '结束等待' } else { '转到后台' }
        $message.Text = $session.state.message
        if ($session.watch.Elapsed.TotalSeconds -ge $session.sampleAt) {
            $session.sampleAt += 2
            $session.megabytes = [Math]::Max([double]$session.megabytes, ((Get-StellaDownloadBytes) - $session.initialBytes) / 1000000.0)
        }
        $status.Text = '已用 ' + $session.watch.Elapsed.ToString('hh\:mm\:ss')
        if ($session.megabytes -gt 0.1) { $status.Text += ('    已缓存约 {0:N1} MB' -f $session.megabytes) }
        if ($step -ne 5) { $status.Text += '    转到后台后会继续安装。' }
        if (-not $session.task.IsCompleted) { return }
        try {
            [void]$session.worker.EndInvoke($session.task)
            if ($session.worker.HadErrors -and -not $session.state.issue -and -not $session.state.done) {
                $session.state.issue = 'policy'
                $session.state.message = '安装窗口没有正常启动。请点「复制求助说明」，粘贴给电脑管理员。'
            }
        } catch {
            $session.state.issue = 'policy'
            $session.state.message = '安装未完成，请稍后重试。若仍有提示，请点「复制求助说明」。'
        }
        finally { $session.worker.Dispose(); $session.task = $null }
        $message.Text = $session.state.message
        $status.Text = ''
        $progress.Visible = $false
        $title.Text = if ($session.state.ready) { '工作台已就绪' } elseif ($session.state.done) { '已有 Stella' } else { '安装未完成' }
        $primary.Text = if ($session.state.ready) { '打开工作台' } elseif ($session.state.existing) { '打开已有 Stella' } elseif ($session.state.done -or $session.state.closeOnly) { '关闭' } else { '重试' }
        $secondary.Visible = $primary.Text -ne '关闭'
        $secondary.Text = '关闭'
        $support.Visible = [bool]$session.state.issue
        if ($support.Visible) { $status.Text = '可将求助说明粘贴给管理员或支持人员，内容不含个人资料。' }
        if ($session.state.issue -eq 'space') {
            $title.Text = '请留意磁盘空间'
            $secondary.Text = '查看存储'
            $primary.Text = '继续安装'
        }
        $primary.Enabled = $true
        $primary.Focus()
        if ($form.WindowState -eq 'Minimized' -and -not $session.state.ready) { $form.WindowState = 'Normal' }
    })
    $form.Add_FormClosing({
        param($sender,$eventArgs)
        if (-not $session.task -or $eventArgs.CloseReason -ne 'UserClosing') { return }
        $eventArgs.Cancel = $true
        if ($session.state.step -eq 5) { $session.state.stopWaiting = $true; return }
        $choice = [Windows.Forms.MessageBox]::Show($form, '安装还在进行。要转到后台继续安装吗？再次双击「安装 Stella」可以回到这个窗口。', '安装 Stella', 'YesNo', 'Question')
        if ($choice -eq 'Yes' -and $session.task) { $form.WindowState = 'Minimized' }
    })
    $timer.Start()
    [void]$form.ShowDialog()
    $timer.Dispose()
    $form.Dispose()
} finally { $mutex.ReleaseMutex(); $mutex.Dispose(); $activate.Dispose() }
