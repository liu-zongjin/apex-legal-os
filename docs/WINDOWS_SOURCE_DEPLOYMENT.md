# Windows 源码部署（试验版）

源码网页版是 Windows 面向普通用户的安装方式，适用于 Windows 10 1909 及以上和 Windows 11 的 Intel / AMD 64 位电脑。Stella 使用项目内的 Python 运行环境，在本机启动服务，再用默认浏览器打开工作台。此模式只准备 Git、64 位 Python 3.12 和项目依赖，无需下载 Rust、VS C++ 构建工具、WebView2 或法院自动化 Chromium 才能进入首页。

## 给 AI Agent 的任务

> 请从 https://github.com/liu-zongjin/apex-legal-os 的 main 分支在这台 Windows 电脑上安装 Stella 源码版。阅读仓库的 `docs/WINDOWS_SOURCE_DEPLOYMENT.md`，使用源码网页版。保留现有安装、快捷方式、数据库、附件和配置。验证桌面快捷方式能启动本机服务并打开工作台，退出后端口释放。失败时报告实际错误和最后完成的步骤。

## 源码网页版

1. 检查系统架构、Git 和现有 Stella 安装。首次安装用 `git clone --depth 1 --single-branch --branch main https://github.com/liu-zongjin/apex-legal-os.git` 克隆到用户可写的长期目录。已有浏览器模式快捷方式时，先核对它指向的源码目录，使用下文的更新步骤。如电脑尚无 Git，可通过官方 Git for Windows 安装，或从官方源码 ZIP 临时执行文档所列的预检；完成后用 Git 克隆正式安装目录。
2. 在已核实的源码根目录打开 PowerShell，执行：

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\windows\source-install.ps1 -Action quick
   ```

   安装会检查本机依赖，仅在需要时通过 winget 补装 Git 和 Python，准备项目内 `.venv`，创建桌面快捷方式 **Stella Source (Browser)** 和 **退出 Stella**，并启动 Stella。已有依赖和指向同一源码目录的快捷方式可复用。若 winget 不可用，通过官方渠道补齐 Python 3.12 x64 和 Git 后重试。执行策略仅用于这一次 PowerShell 进程。
3. 确认浏览器实际显示工作台首页，地址是 `http://127.0.0.1:18865/`。日常双击 Stella 快捷方式，服务在后台启动，准备就绪后打开浏览器；首次启动和数据备份仍需时间。只关闭浏览器标签页会让本地服务继续运行；保存工作后双击桌面 **退出 Stella** 可正常关闭服务。请验证退出后端口释放、双击重开可以读取已有资料。启动失败时查看 `%LOCALAPPDATA%\StellaSource\browser-server.log`，分享前去除个人信息。端口占用时先核实占用者。

已有源码和 Python 环境时，也可用 `-Action browser` 直接启动并自动打开页面。没有 Git 时，先从官方来源获取源码 ZIP，在临时目录运行 `-Action provision -BrowserMode`，安装后重新打开终端再克隆。此方式同样会补装缺失的 Python。

案件、附件和设置使用 `%LOCALAPPDATA%\StellaSource`，此前安装过 Tauri 源码版的用户可以继续读取这一目录中的资料。切换前先关闭正在运行的 Stella；两种方式共享同一资料锁。历史独立安装包的资料目录不自动导入。包含更新器的源码网页版可在工作台检查和更新。用户可根据所用浏览器的功能，自行决定是否将网页保存为应用；这不是安装要求。

### 首次用到法院服务浏览器时

法院官网登录、需浏览器的文书下载等功能，可在使用前请 AI 助手从已安装的源码目录运行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\windows\source-install.ps1 -Action install-browser
```

成功后重试该功能。Chromium 使用 Playwright 的本机共享缓存；相同版本可在不同源码目录复用。下载失败只需重试这一项。AI、邮件、OCR 和文档转换按实际功能另行配置。

### 浏览器模式的源码更新

包含更新器的受管源码客户端可通过工作台“检查更新”查看经确认的稳定版本，保存工作后选择“已保存，前往更新”。后台正常退出，独立窗口准备并验证候选源码，备份资料后切换快捷方式，再启动并检查新版。自动检查在启动、重新激活或网络恢复时进行，最多每 24 小时一次；手动检查不受限制。稳定版本以官方仓库 `stella-stable` 为准，缺少稳定分支时不会自动切换。

资料备份位于 `%LOCALAPPDATA%\StellaSourceBackups`，更新日志位于 `%LOCALAPPDATA%\StellaSourceUpdateLogs`。旧源码和快捷方式备份保留。更新时保留当前环境的精确依赖版本；新版要求与之冲突时暂停并请 AI 协助。浏览器仍使用资料、源码存在修改、版本先后关系无法确认、资料含不明链接、备份或候选验证失败时会停止。更新后的数据库若已迁移，回退前须核对旧程序和备份的兼容性，不自动覆盖数据库。向他人提供日志前请去除私人信息。

更新会复用受管下载缓存，但各源码版本保留独立 Python 环境。成功更新后，只会清理由此流程记录且内容未被修改的更早受管环境；当前版本、上一版本和存在新增或修改的环境均保留。资料备份不会因此自动删除，更新时仍需预留足够磁盘空间。

旧版浏览器客户端需要先通过 AI 或手动方式更新一次，才能获得应用内入口。人工处理时先读取桌面 **Stella Source (Browser)** 快捷方式指向的旧源码目录，检查现有资料并停止正在运行的 Stella，备份整个 `%LOCALAPPDATA%\StellaSource`。从官方 `main` 获取独立的引导源码，确认其中包含新版 `scripts/source_checkout.py`，核对官方稳定分支的 40 位提交号，再从引导源码运行新版脚本：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "<引导源码目录>\scripts\windows\source-update.ps1" -CurrentRoot "<实际旧源码目录>" -ExpectedRevision <稳定分支提交号> -BrowserMode
```

将占位符替换成已核实的路径和提交号；旧目录中的脚本可能尚不支持稳定分支，不应误用。若稳定分支尚未建立，可由 AI 按旧版部署说明先将官方 `main` 安装到独立目录，保留旧入口和资料。更新会在独立目录下载和验证候选版本，用临时空白资料检查首页、启动与退出，通过后才切换浏览器快捷方式。重新打开并确认原有案件可读。旧源码与快捷方式备份可用于排查；如已发生数据库迁移，回退前须核对备份与数据库兼容性。

从仍显示黑色窗口的旧版首次更新后，如果桌面入口仍指向 `python.exe`，请在已核实的新源码目录执行 `-Action quick -NoLaunch`，升级同一安装的桌面入口并创建退出入口；不要覆盖指向其他安装的快捷方式。

## 历史 Windows 原生客户端

Windows 原生客户端已停止提供和常规维护。历史源码和用户资料予以保留，不在正常源码网页版安装、更新或测试流程中编译该客户端。原客户端的已有资料如需迁移，应先确认实际路径并备份，不自动删除或覆盖。
