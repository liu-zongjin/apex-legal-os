# Isolated source-entry tests. Never provision software or contact a live repository.
$ErrorActionPreference = 'Stop'
$source = Join-Path $PSScriptRoot 'source-welcome.ps1'
$tokens = $errors = $null
$ast = [Management.Automation.Language.Parser]::ParseFile($source, [ref]$tokens, [ref]$errors)
if ($errors.Count) { throw ($errors | Out-String) }
$functions = $ast.FindAll({param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst]}, $true)
$parser = $functions | Where-Object Name -eq 'Test-StellaReleaseAdvertisement'
. ([scriptblock]::Create($parser.Extent.Text))
if (Test-StellaReleaseAdvertisement ('001e# service=git-upload-pack' + ('0'*40) + ' capabilities^{}')) { throw 'empty channel' }
if (Test-StellaReleaseAdvertisement (('a'*40) + ' refs/heads/stella-releases-old')) { throw 'wrong branch' }
if (-not (Test-StellaReleaseAdvertisement (('a'*40) + ' refs/heads/stella-releases' + [char]0))) { throw 'missing branch' }
$supportNote = $functions | Where-Object Name -eq 'Get-StellaSupportNote'
. ([scriptblock]::Create($supportNote.Extent.Text))
if ((Get-StellaSupportNote 'D:\fixture\个人测试\example.txt') -match 'fixture|example|个人测试') { throw 'private data in help' }
if ((Get-StellaSupportNote 'port') -notmatch '18865') { throw 'missing local port instructions' }
if ((Get-StellaSupportNote 'policy') -notmatch '签名') { throw 'missing signing instructions' }

# Stub the process boundary. The timeout must leave Windows setup running
# and a second click must not launch another copy of that installer.
& {
    $setup = Join-Path $PSScriptRoot 'source-tools.ps1'
    $toolAst = [Management.Automation.Language.Parser]::ParseFile($setup,[ref]$tokens,[ref]$errors)
    if ($errors.Count) { throw ($errors | Out-String) }
    $helper = $toolAst.Find({param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] -and
        $node.Name -eq 'Invoke-StellaToolSetup'}, $true)
    . ([scriptblock]::Create($helper.Extent.Text))
    $calls = @{started=0; running=$false; ended=$false; disposed=0; exitCode=0}
    $package = @{Hash='a'*64; Name='fixture'; Arguments='/safe-test'}
    function Get-Process($Name,$ErrorAction) {
        if ($Name -ne $package.Hash) { throw 'unchecked name' }
        if ($calls.running) { return 'fixture' }
    }
    function Start-Process($FilePath,$ArgumentList,[switch]$PassThru) {
        if ($FilePath -ne 'invalid-installer' -or $ArgumentList -ne '/safe-test' -or -not $PassThru) { throw 'setup arguments' }
        $calls.started++
        $child = [pscustomobject]@{ExitCode=$calls.exitCode}
        $child | Add-Member ScriptMethod WaitForExit {
            param($limit)
            if ($limit -ne 600000) { throw 'unbounded wait' }
            return $calls.ended
        }
        $child | Add-Member ScriptMethod Dispose { $calls.disposed++ }
        return $child
    }
    foreach ($running in @($false,$true)) {
        $calls.running = $running
        try { Invoke-StellaToolSetup $package 'invalid-installer'; throw 'expected timeout' }
        catch [TimeoutException] { }
        if ($calls.started -ne 1 -or $calls.disposed -ne 1) { throw 'duplicate setup or leaked handle' }
    }
    $calls.ended = $true
    $calls.running = $false
    Invoke-StellaToolSetup $package 'invalid-installer'
    $calls.exitCode = 1
    try { Invoke-StellaToolSetup $package 'invalid-installer'; throw 'expected setup error' }
    catch { if ($_.Exception.Message -notmatch '安装未完成') { throw } }
}

$directory = Join-Path ([IO.Path]::GetTempPath()) ('Stella 首装 ' + [guid]::NewGuid().ToString('N'))
$original = $env:LOCALAPPDATA
$originalRegion = $env:STELLA_DOWNLOAD_REGION
$originalEncoding = $env:PYTHONUTF8
try {
    $env:LOCALAPPDATA = $directory
    $tools = Join-Path $directory 'windows'
    [void][IO.Directory]::CreateDirectory($tools)
    $fake = Join-Path $tools 'source-welcome.ps1'
    $network = $functions | Where-Object Name -eq 'Test-StellaReleaseAvailable'
    $script = $ast.Extent.Text.Replace($network.Extent.Text, 'function Test-StellaReleaseAvailable { return $false }')
    $port = $functions | Where-Object Name -eq 'Test-StellaWorkspacePort'
    $space = $functions | Where-Object Name -eq 'Test-StellaSpaceLow'
    $script = $script.Replace($port.Extent.Text, 'function Test-StellaWorkspacePort { return $true }')
    $script = $script.Replace($space.Extent.Text, 'function Test-StellaSpaceLow { return $false }')
    $script = $script.Replace("[Environment]::GetFolderPath('DesktopDirectory')", '$env:LOCALAPPDATA')
    if ($script.Contains('https://') -or $script.Contains('GetFolderPath') -or $script.Contains('.Bind(')) { throw 'test isolation failed' }
    [IO.File]::WriteAllText($fake, $script, [Text.Encoding]::UTF8)
    $state = [hashtable]::Synchronized(@{})
    & $fake -InstallState $state
    if ($state.message -notmatch '完整解压' -or -not $state.closeOnly) { throw $state.message }
    foreach ($name in @('source-tools.ps1','source-prerequisites.ps1','..\source_routes.py',
                          '..\source-release.pub','..\python_dependency_locks.py')) {
        [IO.File]::WriteAllText((Join-Path $tools $name), "throw 'unexpected provisioning'")
    }
    $job = [PowerShell]::Create()
    try {
        [void]$job.AddCommand($fake).AddParameter('InstallState', $state)
        $task = $job.BeginInvoke()
        if (-not $task.AsyncWaitHandle.WaitOne(10000)) { throw 'installer did not return' }
        [void]$job.EndInvoke($task)
        if ($job.HadErrors -or $state.message -notmatch '还没有提供可安装的版本' -or -not $state.closeOnly) { throw $state.message }
    } finally { $job.Dispose() }
    $online = $script.Replace('function Test-StellaReleaseAvailable { return $false }',
                             'function Test-StellaReleaseAvailable { return $true }')
    $requirements = Join-Path $tools 'source-prerequisites.ps1'
    $blocked = $online.Replace('function Test-StellaWorkspacePort { return $true }',
                               'function Test-StellaWorkspacePort { return $false }')
    [IO.File]::WriteAllText($fake,$blocked,[Text.Encoding]::UTF8)
    & $fake -InstallState $state
    if ($state.issue -ne 'port' -or $state.done) { throw 'port conflict allowed provisioning' }
    $low = $online.Replace('function Test-StellaSpaceLow { return $false }',
                           'function Test-StellaSpaceLow { return $true }')
    [IO.File]::WriteAllText($fake,$low,[Text.Encoding]::UTF8)
    & $fake -InstallState $state
    if ($state.issue -ne 'space' -or $state.done -or $state.closeOnly) { throw 'missing space warning' }
    $state.spaceConfirmed = $true
    [IO.File]::WriteAllText($requirements, "throw [TimeoutException]::new('fake installer')")
    & $fake -InstallState $state
    if ($state.step -ne 2 -or $state.done -or $state.closeOnly -or $state.message -notmatch '任务栏') { throw $state.message }
    [IO.File]::WriteAllText($fake,$online,[Text.Encoding]::UTF8)
    foreach ($pair in @(@('IO.InvalidDataException','signature'),@('UnauthorizedAccessException','policy'),
                        @('Management.Automation.PSSecurityException','policy'))) {
        [IO.File]::WriteAllText($requirements, ('throw [' + $pair[0] + ']::new("private-fixture")'))
        & $fake -InstallState $state
        if ($state.issue -ne $pair[1] -or $state.message -match 'private-fixture') { throw $state.message }
    }

    # Use a synthetic launcher and no network, browser or COM shortcut.
    [IO.File]::WriteAllText($requirements, @'
param([switch]$BrowserMode,[switch]$FindPython)
if ($FindPython) { Join-Path $PSScriptRoot 'bootstrap.ps1' }
'@)
    [IO.File]::WriteAllText((Join-Path $tools 'bootstrap.ps1'), @'
$target = $args[$args.IndexOf('--bootstrap') + 1]
$installer = Join-Path $target 'scripts\windows'
[void][IO.Directory]::CreateDirectory($installer)
[void][IO.Directory]::CreateDirectory((Join-Path $target '.venv\Scripts'))
[IO.File]::WriteAllText((Join-Path $target '.venv\.stella-source-managed'), 'fresh-lock-v1')
if ($args -contains '--resume-revision') {
    [IO.File]::WriteAllText((Join-Path $installer 'source-install.ps1'), '$InstallState.stopWaiting = $true; exit 0')
} else {
    [IO.File]::WriteAllText((Join-Path $installer 'source-install.ps1'), 'exit 1')
}
'b' * 40
exit 0
'@)
    & $fake -InstallState $state
    if ($state.step -ne 4 -or $state.done -or -not $state.candidate) { throw $state.message }
    $previous = $state.candidate
    & $fake -InstallState $state
    if ($state.step -ne 5 -or -not $state.existing -or $state.ready -or $previous -ne $state.candidate) { throw $state.message }

    $launcher = $functions | Where-Object Name -eq 'Get-StellaManagedLauncher'
    . ([scriptblock]::Create($launcher.Extent.Text))
    $candidate = Join-Path $directory ('StellaSourceVersions\' + $previous)
    $server = Join-Path $candidate 'scripts\windows\source_server.py'
    $python = Join-Path $candidate '.venv\Scripts\pythonw.exe'
    foreach ($file in @($server,$python)) { [IO.File]::WriteAllText($file, 'fixture') }
    $profilePath = Join-Path $directory 'StellaSource'
    $shortcut = @{WorkingDirectory=$candidate; TargetPath=$python;
                  Arguments=('"'+$server+'" --runtime "'+$profilePath+'" --open-browser')}
    $valid = Get-StellaManagedLauncher $shortcut
    if ($valid.FilePath -ne $python -or $valid.ArgumentList -ne $shortcut.Arguments) { throw 'managed launch failed' }
    foreach ($key in $shortcut.Keys) {
        $wrong = $shortcut.Clone()
        $wrong[$key] += '.other'
        if (Get-StellaManagedLauncher $wrong) { throw 'untrusted shortcut accepted' }
    }
    [IO.File]::WriteAllText((Join-Path $candidate '.venv\.stella-source-managed'), 'foreign')
    if (Get-StellaManagedLauncher $shortcut) { throw 'unknown environment accepted' }
    [void][IO.Directory]::CreateDirectory($profilePath)
    $data = Join-Path $profilePath 'legal_kb.db'
    [IO.File]::WriteAllText($data, 'fixture')
    & $fake -InstallState $state
    if (-not $state.done -or $state.message -notmatch '保留原资料' -or [IO.File]::ReadAllText($data) -ne 'fixture') {
        throw 'existing profile changed'
    }
    [IO.File]::WriteAllText((Join-Path $directory 'Stella Source (Browser).lnk'), 'fixture')
    & $fake -InstallState $state
    if (-not $state.existing -or -not $state.done -or $state.ready -or $state.step -ne 1) { throw 'existing launcher ignored' }
} finally {
    $env:LOCALAPPDATA = $original
    $env:STELLA_DOWNLOAD_REGION = $originalRegion
    $env:PYTHONUTF8 = $originalEncoding
    if (Test-Path -LiteralPath $directory) { Remove-Item -LiteralPath $directory -Recurse -Force }
}
Write-Output 'Windows source welcome checks passed.'
