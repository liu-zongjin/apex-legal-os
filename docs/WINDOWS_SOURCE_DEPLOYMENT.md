# Windows 源码部署（试验版）

源码网页版是 Windows 面向普通用户的安装方式，适用于 Windows 10 1909 及以上和 Windows 11 的 Intel / AMD 64 位电脑。Stella 使用项目内的 Python 运行环境，在本机启动服务，再用默认浏览器打开工作台。此模式只准备 Git、64 位 Python 3.12 和项目依赖，无需下载 Rust、VS C++ 构建工具、WebView2 或法院自动化 Chromium 才能进入首页。

## 给 AI Agent 的任务

> 请从 https://github.com/liu-zongjin/apex-legal-os 的 `stella-stable` 分支在这台 Windows 电脑上安装 Stella 源码版。阅读仓库的 `docs/WINDOWS_SOURCE_DEPLOYMENT.md`，使用源码网页版。保留数据库、附件和配置；更新前备份并按下述真实资料验收和清理规则处理旧版本。验证桌面快捷方式能启动本机服务并打开工作台，退出后等待 18865 的 LISTEN 消失。失败时报告实际错误和最后完成的步骤。

## 源码网页版

安装、更新和打开桌面快捷方式时都会检查本次安装的 `.venv` 是否使用 64 位 CPython 3.12。仅激活其他项目的虚拟环境无法通过检查。候选版本校验失败时保留原快捷方式。

1. 检查系统架构、Git 和现有 Stella 安装。首次安装用 `git clone --depth 1 --single-branch --branch stella-stable https://github.com/liu-zongjin/apex-legal-os.git` 克隆到用户可写的长期目录。已有浏览器模式快捷方式时，先核对它指向的源码目录，使用下文的更新步骤。如电脑尚无 Git，可通过官方 Git for Windows 安装，或从官方源码 ZIP 临时执行文档所列的预检；完成后用 Git 克隆正式安装目录。不要将 ZIP、仅复制可见文件的目录或上级仓库下的普通子目录直接用作安装目录。
2. 在已核实的源码根目录打开 PowerShell，执行：

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\windows\source-install.ps1 -Action quick
   ```

   `quick` 和 `install` 在创建虚拟环境前检查本目录的 `.git`、实际 Git 根目录、有效提交和本地修改。`quick` 创建快捷方式前再次校验同一提交，并要求使用受管虚拟环境。核对输出的 40 位提交号与已核实的官方目标一致。不要在残缺目录中运行 `git init` 或复制其他仓库的 `.git` 来跳过检查。

   安装会检查本机依赖，仅在需要时通过 winget 补装 Git 和 Python。首次安装使用带文件校验的 Windows x64 依赖锁准备项目内 `.venv`，创建桌面快捷方式 **Stella Source (Browser)** 和 **退出 Stella**，并启动 Stella。已有依赖和指向同一源码目录的快捷方式可复用。若 winget 不可用，通过官方渠道补齐 Python 3.12 x64 和 Git 后重试。执行策略仅用于这一次 PowerShell 进程。
3. 确认浏览器实际显示工作台首页，地址是 `http://127.0.0.1:18865/`。日常双击 Stella 快捷方式，服务在后台启动，准备就绪后打开浏览器；首次启动和数据备份仍需时间。只关闭浏览器标签页会让本地服务继续运行；保存工作后双击桌面 **退出 Stella** 可正常关闭服务。退出后轮询 18865 的 `Listen` 状态直至消失，再双击重开并确认资料可读；`TIME_WAIT` 不是监听，不代表服务仍在运行。启动失败时查看 `%LOCALAPPDATA%\StellaSource\browser-server.log`，分享前去除个人信息。端口占用时先核实占用者。

首次安装需要下载 OCR 等大型依赖。若传输暂时中断，请保持安装窗口开启，支持续传的 pip 会尝试接着下载。关闭窗口后可在同一源码目录重跑上面的命令，pip 会尽量复用已完成的下载，未下载完的文件可能重新开始。若默认下载源较慢，可在启动安装的 PowerShell 进程中设置 `PIP_INDEX_URL` 指向自己信任的镜像，或使用 `PIP_FIND_LINKS` 指向已下载的 wheel 文件所在目录。首次锁定安装仍按依赖锁校验文件的 SHA-256。

若没有 **退出 Stella**，可从 PowerShell 使用旧安装自己的 Python 正常停服（不要凭端口强杀其他进程）：

```powershell
& "<实际旧源码目录>\.venv\Scripts\python.exe" "<实际旧源码目录>\scripts\windows\source_server.py" --runtime (Join-Path $env:LOCALAPPDATA 'StellaSource') --stop
for ($i = 0; $i -lt 30; $i++) {
    if (-not (Get-NetTCPConnection -LocalPort 18865 -State Listen -ErrorAction SilentlyContinue)) { break }
    Start-Sleep -Seconds 1
}
Get-NetTCPConnection -LocalPort 18865 -State Listen -ErrorAction SilentlyContinue
```

如果仍有监听，检查其 PID 和命令行，确认归属后再处理。更新时若缺少退出入口，更新器会新建并提示。

已有源码和 Python 环境时，也可用 `-Action browser` 直接启动并自动打开页面。没有 Git 时，先从官方来源获取源码 ZIP，在临时目录运行 `-Action provision -BrowserMode`，安装后重新打开终端再克隆。此方式同样会补装缺失的 Python。

案件、附件和设置使用 `%LOCALAPPDATA%\StellaSource`，此前安装过 Tauri 源码版的用户可以继续读取这一目录中的资料。切换前先关闭正在运行的 Stella；两种方式共享同一资料锁。历史独立安装包的资料目录不自动导入。包含更新器的源码网页版可在工作台检查和更新。用户可根据所用浏览器的功能，自行决定是否将网页保存为应用；这不是安装要求。

### 首次用到法院服务浏览器时

法院官网登录、需浏览器的文书下载等功能，可在使用前请 AI 助手从已安装的源码目录运行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\windows\source-install.ps1 -Action install-browser
```

成功后重试该功能。Chromium 使用 Playwright 的本机共享缓存；相同版本可在不同源码目录复用。下载失败只需重试这一项。AI、邮件、OCR 和文档转换按实际功能另行配置。

### 浏览器模式的源码更新

请先从官方 `stella-stable` 分支获取新版引导源码；不要使用旧安装里的脚本。临时引导目录建议按下面的受管名称创建，完成真实资料验收后可自动检查并清理：

```powershell
$bootstrap = Join-Path ([IO.Path]::GetTempPath()) ('StellaSourceBootstrap-' + [guid]::NewGuid().ToString('N'))
git clone --progress --depth 1 --single-branch --branch stella-stable https://github.com/liu-zongjin/apex-legal-os.git $bootstrap
```

若下载慢，请保持窗口打开；更新器每 30 秒输出耗时和 Git 实际返回的接收进度，自动重试网络中断。默认每次最多等待 3600 秒，可设置进程环境变量 `STELLA_SOURCE_FETCH_TIMEOUT` 为 60–14400 秒。已完成的 Git 对象可复用；不完整的 pack 不保证断点续传。`update-progress-*.log` 和步骤日志位于 `%LOCALAPPDATA%\StellaSourceUpdateLogs`。失败记录包含阶段、命令、退出码和错误尾部。上传或转发日志前请脱敏。

包含更新器的受管源码客户端可通过工作台“检查更新”查看经确认的稳定版本，保存工作后选择“已保存，前往更新”。后台正常退出，独立窗口准备并验证候选源码，备份资料后切换快捷方式，再启动并检查新版。自动检查在启动、重新激活或网络恢复时进行，最多每 24 小时一次；手动检查不受限制。稳定版本以官方仓库 `stella-stable` 为准，缺少稳定分支时不会自动切换。可以跳过中间版本，更新器会按需补取 Git 历史，核实目标包含当前提交后直接准备目标版本。

资料备份位于 `%LOCALAPPDATA%\StellaSourceBackups`，更新及清理记录位于 `%LOCALAPPDATA%\StellaSourceUpdateLogs`。更新时保留当前环境的精确依赖版本；新版要求与之冲突时暂停并请 AI 协助。浏览器仍使用资料、源码存在修改、版本关系无法确认、资料含不明链接、备份或候选验证失败时会停止。Git 错误记录命令、退出码和错误输出；分享日志前请去除私人信息。

**上一把源码和备份一起删干净。** 默认不为回退而保留上一版。更新器先用临时空白资料冒烟，切换前完整备份真实资料；随后用真实资料启动新版，正常退出再重启，并核对首页、案件接口、版本标记、两份数据库的 `quick_check`、关键表记录及资料目录内的设置和附件。外部案件文件夹的文件不由此流程移动或删除。只有这些检查通过，才清理可确认归属的旧受管源码、快捷方式备份、已完成且数据库完整的受管资料备份和启动前数据库备份，以及不再被其他 worktree 引用的受管源码缓存。记录包含路径、字节数、时间、删除或保留原因；已删除的副本不能再用于回退。更新时仍需预留足够备份空间。

清理不会把任意目录当作旧版本：缺少环境清单、存在额外文件、仍有已发现快捷方式引用或身份不明确的目录会保留并记录；不完整的资料备份、手工克隆、无法核验的快捷方式备份和 `baseline.db` 等无法确认归属的文件不会被批量删除。若验收失败或清理途中出错，尚未清理的备份保留，按日志排查；数据库已迁移时不能只用旧入口直接回退。空白资料冒烟不能代替真实资料验收。

首次安装与应用内更新默认使用经过验证的 `stella-stable`。如果当前安装领先于 stable，不会降级：继续使用下面的手工 `main` 更新，或等待 stable 推进并包含当前提交。手工更新同样只允许所选官方分支的精确提交及其后继关系，不支持任意 URL 或任意提交回退。

旧版浏览器客户端需要先通过 AI 或手动方式更新一次。人工处理时先核对桌面 **Stella Source (Browser)** 指向的旧源码目录、检查源码修改并按上文停服。按本节开头的命令从官方 `stella-stable` 获取**独立引导源码**，核对所选分支的 40 位提交号，再从引导源码运行完整流程。该流程会把新版本放进 `%LOCALAPPDATA%\StellaSourceVersions\candidate-<32位标识>`，即使旧版本位于其他目录也可以更新；非受管旧目录只报告并保留：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "<引导源码目录>\scripts\windows\source-update.ps1" -CurrentRoot "<实际旧源码目录>" -ExpectedRevision <所选分支的40位提交号> -Channel stable -BrowserMode
```

若明确需要手工更新至 `main`，将 `-Channel stable` 改为 `-Channel main`。可用 `git ls-remote --refs https://github.com/liu-zongjin/apex-legal-os.git refs/heads/main` 核对 main 提交；stable 对应 `refs/heads/stella-stable`。带 `-BrowserMode` 直接调用会执行完整的备份、切换、真实资料验收和清理流程。更新后可查看 `%LOCALAPPDATA%\StellaSource\source-ready-channel.json`，仅当其 revision 与就绪版本一致时有效；旧版或手工安装没有该文件时来源未知。

若旧源码是手工克隆，且已确认应删除，可在上述命令后额外指定 `-AdoptPrevious`。该选项仅适用于手工浏览器更新，先验证真实资料，再检查旧目录的官方 Git 来源、未提交和忽略文件、额外引用、受管虚拟环境、正在使用的进程及其他快捷方式；不能确认时保留并记明原因。只有位于系统临时目录、名称符合 `StellaSourceBootstrap-<32位标识>` 且源码、来源与目标版本均可确认的引导源码才会自动清理，其他引导目录需自行核对。执行更新前应让其他终端离开旧源码和引导源码目录，否则会因仍被使用而保留。清理日志逐项记录大小，并输出删除及保留总量。

如果更新已完成，旧源码在清理记录中被保留，也可在确认应删除后，通过当前源码的 Python 执行下面的接管命令。将三个占位路径替换为该次更新产生的事务 JSON、清理 JSONL 和事务记录的旧源码目录（日志均位于 `%LOCALAPPDATA%\StellaSourceUpdateLogs`）：

```powershell
& "<当前源码目录>\.venv\Scripts\python.exe" "<当前源码目录>\scripts\windows\source_update_cleanup.py" --transaction "<transaction-标识.json>" --audit "<cleanup-标识.jsonl>" --adopt "<旧源码目录>"
```

命令会重新核对原事务和完成的验收记录、当前版本及数据库、旧源码历史和使用情况，并将结果追加到原清理记录。无法核对时保留旧目录；被删除的源码副本不能再用于回退。

### 检查更新时缺少 Git 信息

新版受管安装和更新在项目的 `.venv` 内保存当前目录的版本清单，用于核对安装位置、原提交和源码文件。保留 `.venv` 和 `.git`，不要复制其他安装的清单。若之后丢失整个 `.git`，从日常桌面快捷方式打开工作台，点击“检查更新”，选择“核对并修复”。后台检查和“稍后”均不写入版本记录。

核对桌面快捷方式和源码文件后，程序只补回缺失的 Git 记录，随后重新联网检查稳定版。确认“已是最新稳定版本”或根据提示另行确认更新。更新完成后确认原资料能用，退出并从常用快捷方式重开，再点一次“检查更新”。已有本地修改、已有 Git 目录或指针、上级仓库、清单无效或入口不一致时，保留原件并检查原因。

### 没有修复入口或无法核实版本

旧版仍可打开。先核对桌面快捷方式实际指向的源码目录，按下方说明离线检查。若缺少 `.git`、工作树连接失效或仓库根目录不匹配，停止常规更新，保留原目录及本地修改。切勿按父目录的提交号或单独的就绪标记推断旧版。

在另一长期目录重新克隆已核实的官方源码。先核对旧版来源、新旧版本关系及本地差异，无法排除降级或丢失修改时暂停切换。保存工作并按上文正常停服，确认 18865 已释放，从新源码目录执行资料备份。

```powershell
& "<实际旧源码目录>\.venv\Scripts\python.exe" .\scripts\windows\source_profile_backup.py --runtime (Join-Path $env:LOCALAPPDATA 'StellaSource') --destination (Join-Path $env:LOCALAPPDATA 'StellaSourceBackups')
```

核实备份成功后，从新源码目录按下文使用 `-Action quick -NoLaunch -TakeoverFrom` 接管已确认的旧入口。启动、正常退出、重启后核对原资料和工作台的“检查更新”。手工接管不执行自动更新的完整验收及清理，保留旧目录和备份。

### 更新中断后的恢复

保留日志和资料，先确认没有其他更新正在运行。若受管源码缓存残留 `shallow.lock`，新版会保留原缓存并使用独立缓存继续；验收通过后，仅在没有 Git 进程和 worktree 引用时检查清理原缓存及可识别的临时缓存。不要仅凭锁文件存在就手工删除，更不要删除运行资料目录。若锁仍被占用、缓存来源不明或下载失败，请保留日志并检查 `failure-*.json`。强制终止进程可能无法写入失败记录，但进度日志会保留最后心跳。

下载包文件名中的提交号本身不能证明包内容与 Git 提交一致，因此不自动用未验证的源码压缩包替代 Git 历史和版本校验。

`-Action quick -NoLaunch` 可修复**已经指向同一源码目录**的入口。如果旧入口指向另一套源码，先核实并停服，再从新源码目录显式运行 `-Action quick -NoLaunch -TakeoverFrom "<实际旧源码目录>"`；只接管与该旧目录完全匹配的 Stella 快捷方式，备份存放在 `%LOCALAPPDATA%\StellaSourceShortcutBackups`。自行接管的备份不属于自动更新事务，核实后可自行处理。

### 检查本机版本与占用

在新版引导源码中，使用已有安装的 Python 运行：

```powershell
& "<实际旧源码目录>\.venv\Scripts\python.exe" "<引导源码目录>\scripts\windows\source-update-inspect.py"
```

它只读取桌面入口及 Git 状态、就绪版本与通道、18865 的监听进程、受管源码和备份清单及体积；输出可能含私人路径、命令行和修改文件名，分享前应脱敏。非受管的其他目录需要另行核对。

## 历史 Windows 原生客户端

Windows 原生客户端已停止提供和常规维护。历史源码和用户资料予以保留，不在正常源码网页版安装、更新或测试流程中编译该客户端。原客户端的已有资料如需迁移，应先确认实际路径并备份，不自动删除或覆盖。
