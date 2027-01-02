param([switch]$NeedGit, [switch]$NeedPython)
# Standalone first step for a PC without Git. Its own hash must be checked
# against a trusted release channel BEFORE running this script.
$ErrorActionPreference = 'Stop'
$cache = Join-Path $env:LOCALAPPDATA 'StellaSourceDownloads'
[void][IO.Directory]::CreateDirectory($cache)
if ((Get-Item -LiteralPath $cache -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw '请检查缓存目录。' }
$packages = @()
if ($NeedGit) {
    $packages += [PSCustomObject]@{
        Name='Git 2.56.1.2'; Size=75244576; Hash='4666c08263a3d9e2b2631cc27a4b4b4fac67ce9815470b8fe10219dc09bd8b1f'
        Urls=@('https://cdn.npmmirror.com/binaries/git-for-windows/v2.56.1.windows.2/Git-2.56.1.2-64-bit.exe',
               'https://mirrors.tuna.tsinghua.edu.cn/github-release/git-for-windows/git/LatestRelease/Git-2.56.1.2-64-bit.exe')
        Arguments='/CURRENTUSER /VERYSILENT /NORESTART /NOCANCEL /SP-'
    }
}
if ($NeedPython) {
    $packages += [PSCustomObject]@{
        Name='Python 3.12.10 x64'; Size=26964224; Hash='67b5635e80ea51072b87941312d00ec8927c4db9ba18938f7ad2d27b328b95fb'
        Urls=@('https://cdn.npmmirror.com/binaries/python/3.12.10/python-3.12.10-amd64.exe',
               'https://mirrors.huaweicloud.com/python/3.12.10/python-3.12.10-amd64.exe',
               'https://mirrors.tuna.tsinghua.edu.cn/python/3.12.10/python-3.12.10-amd64.exe')
        Arguments='/quiet InstallAllUsers=0 Include_test=0 Include_launcher=1 InstallLauncherAllUsers=0 PrependPath=1'
    }
}
if (-not $packages) { return }
function Invoke-StellaToolSetup($Package, [string]$File) {
    # The cache names each executable by its complete pinned hash. A retry
    # must leave the earlier setup process alone even after closing the UI.
    if (Get-Process -Name $Package.Hash -ErrorAction SilentlyContinue) {
        throw [TimeoutException]::new('上次的安装程序仍在运行。')
    }
    $process = Start-Process -FilePath $File -ArgumentList $Package.Arguments -PassThru
    try {
        # Keep the handle until ExitCode is read on Windows PowerShell 5.1.
        [void]$process.Handle
        if (-not $process.WaitForExit(600000)) {
            throw [TimeoutException]::new('系统安装程序仍在运行。')
        }
        if ($process.ExitCode -ne 0) { throw "$($Package.Name) 安装未完成，请检查系统提示。" }
    } finally {
        # Dispose only the local handle. Do not kill a system installer.
        $process.Dispose()
    }
}
$download = {
    param($pkg,$folder)
    $ErrorActionPreference='Stop'
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $file=Join-Path $folder ($pkg.Hash+'.exe')
    $part=$file+'.part'
    foreach ($item in @($file,$part)) {
        if ((Test-Path -LiteralPath $item) -and ((Get-Item -LiteralPath $item -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw '缓存路径异常。' }
    }
    if ((Test-Path -LiteralPath $file) -and (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -eq $pkg.Hash) { return }
    function Open-StellaRange([string]$Url,[int]$First,[int]$Last,[int]$Timeout) {
        $req=[Net.HttpWebRequest]::Create($Url)
        $req.AllowAutoRedirect=$false
        $req.Timeout=$Timeout
        $req.ReadWriteTimeout=$Timeout
        $req.AddRange($First,$Last)
        $resp=$req.GetResponse()
        if ([int]$resp.StatusCode -ne 206 -or $resp.Headers['Content-Range'] -ne "bytes $First-$Last/$($pkg.Size)") {
            $resp.Close()
            throw '镜像分段不匹配。'
        }
        return $resp
    }
    $buffer=New-Object byte[] 65536
    $scores=foreach ($url in $pkg.Urls) {
        $rate=0
        $clock=[Diagnostics.Stopwatch]::StartNew()
        try {
            $resp=Open-StellaRange $url 0 65535 5000
            try {
                $read=0
                while (($count=$resp.GetResponseStream().Read($buffer,0,$buffer.Length)) -gt 0) { $read+=$count }
                if ($read -eq 65536) { $rate=$read/[Math]::Max(0.001,$clock.Elapsed.TotalSeconds) }
            } finally { $resp.Close() }
        } catch { $rate=0 }
        [PSCustomObject]@{Url=$url; Rate=$rate}
    }
    $routes=@($scores | Sort-Object Rate -Descending)
    $attempt=0
    foreach ($route in ($routes+$routes)) {
        $attempt++
        try {
            $start=if (Test-Path -LiteralPath $part) { (Get-Item -LiteralPath $part).Length } else { 0 }
            if ($start -ge $pkg.Size) {
                if ((Get-FileHash -LiteralPath $part -Algorithm SHA256).Hash -eq $pkg.Hash) {
                    Move-Item -LiteralPath $part -Destination $file -Force
                    return
                }
                Move-Item -LiteralPath $part -Destination ($file+'.invalid') -Force
                $start=0
            }
            $minimumRate=0
            if ($attempt -le $routes.Count -and $routes.Count -gt 1) {
                $other=($routes | Where-Object Url -ne $route.Url | Select-Object -First 1).Rate
                $minimumRate=[Math]::Max(131072.0,[double]$other/2)
            }
            $resp=Open-StellaRange $route.Url $start ($pkg.Size-1) 15000
            try {
                $output=[IO.File]::Open($part,[IO.FileMode]::Append,[IO.FileAccess]::Write,[IO.FileShare]::None)
                try {
                    $watch=[Diagnostics.Stopwatch]::StartNew()
                    $last=$start
                    $slow=0
                    while (($count=$resp.GetResponseStream().Read($buffer,0,$buffer.Length)) -gt 0) {
                        if ($output.Length+$count -gt $pkg.Size) { throw '下载超过目标大小。' }
                        $output.Write($buffer,0,$count)
                        if ($watch.Elapsed.TotalSeconds -ge 5) {
                            $rate=($output.Length-$last)/$watch.Elapsed.TotalSeconds
                            $last=$output.Length
                            $watch.Restart()
                            if ($rate -lt $minimumRate) { $slow++ } else { $slow=0 }
                            if ($slow -ge 2 -and $pkg.Size-$last -gt $rate*5) { throw '持续低速。' }
                        }
                    }
                } finally { $output.Dispose() }
            } finally { $resp.Close() }
            if ((Get-FileHash -LiteralPath $part -Algorithm SHA256).Hash -eq $pkg.Hash) {
                Move-Item -LiteralPath $part -Destination $file -Force
                Write-Output "$($pkg.Name) $(([uri]$route.Url).Host) $($pkg.Size-$start) bytes"
                return
            }
        } catch { Write-Warning "正在为 $($pkg.Name) 切换国内下载线路。" }
    }
    throw "未能核验 $($pkg.Name)，已保留可续传的分段。"
}
$jobs=@()
try {
    foreach ($pkg in $packages) { $jobs+=Start-Job -ScriptBlock $download -ArgumentList $pkg,$cache }
    $jobs | Wait-Job -Timeout 900 | Receive-Job -ErrorAction Stop
    if ($jobs | Where-Object State -ne 'Completed') { throw '下载等待时间过长。请检查网络后重试，已保留下载进度。' }
    foreach ($pkg in $packages) {
        $file=Join-Path $cache ($pkg.Hash+'.exe')
        if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $pkg.Hash -or
            (Get-AuthenticodeSignature -LiteralPath $file).Status -ne 'Valid') {
            throw [IO.InvalidDataException]::new("无法核实 $($pkg.Name) 的版本和原厂签名，停止安装。")
        }
        Write-Output 'STELLA_TOOL_SETUP'
        Invoke-StellaToolSetup $pkg $file
    }
} finally {
    if ($jobs.Count) { $jobs | Remove-Job -Force }
}
