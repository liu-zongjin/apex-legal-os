import Cocoa
import Foundation

// NSApplication may spin a nested run loop while awaiting terminateLater.
// Never enter that loop from a main-dispatch callback: the backend shutdown
// reply is delivered on that same serial queue. Return to AppKit first.
func sourceRequestUpdateTermination() {
    Timer.scheduledTimer(withTimeInterval: 0.01, repeats: false) { _ in
        NSApp.terminate(nil)
    }
}

// Source installations follow only the explicitly promoted stable source ref.
// Developer and modified checkouts are never replaced automatically.
final class ApplicationUpdates: NSObject {
    static let shared = ApplicationUpdates()
    private let updatePrompt = "请按 https://github.com/liu-zongjin/apex-legal-os/blob/stella-stable/docs/MACOS_SOURCE_DEPLOYMENT.md 检查正在运行的 Stella 源码版、Dock 入口、应用构建提交和对应源码的 .git。保留旧源码、案件、附件、数据库和设置。无法核实时在新目录完整克隆 stella-stable，勿用 ZIP 或直接 git init。请从常用入口重开，核对原资料并再次点击检查更新。失败时保留原安装并说明原因。"
    private let lastCheckKey = "StellaSourceStableLastCheck"
    private var checking = false
    private var manualRequested = false

    private struct Result {
        let title: String
        let detail: String
        let revision: String?
        let offerInstructions: Bool
        var canRepair = false
    }

    func start() {
        guard ProcessInfo.processInfo.environment["STELLA_SOURCE_TEST_AUTO_QUIT"] == nil else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 15) { self.check(manual: false) }
        NotificationCenter.default.addObserver(forName: NSApplication.didBecomeActiveNotification,
                                               object: nil, queue: .main) { [weak self] _ in
            self?.check(manual: false)
        }
    }

    func addMenuItem(to menu: NSMenu) {
        let item = NSMenuItem(title: "检查更新…", action: #selector(checkUpdates), keyEquivalent: "")
        item.target = self
        menu.addItem(item)
    }

    @objc func checkUpdates() { check(manual: true) }

    private func check(manual: Bool) {
        // A manual click during the automatic check must still show its result.
        if manual { manualRequested = true }
        guard !checking else { return }
        let now = Date().timeIntervalSince1970
        if !manual && now - UserDefaults.standard.double(forKey: lastCheckKey) < 24 * 60 * 60 { return }
        UserDefaults.standard.set(now, forKey: lastCheckKey)
        checking = true
        let root = Bundle.main.object(forInfoDictionaryKey: "StellaSourceRoot") as? String
        let managed = Bundle.main.object(forInfoDictionaryKey: "StellaManagedSourceUpdate") as? Bool == true
        DispatchQueue.global(qos: .utility).async {
            let result = Self.checkSource(root: root, managed: managed)
            DispatchQueue.main.async {
                let present = self.manualRequested || result.revision != nil
                self.checking = false
                self.manualRequested = false
                if present { self.show(result, root: root) }
            }
        }
    }

    private func show(_ result: Result, root: String?) {
        let alert = NSAlert()
        alert.messageText = result.title
        alert.informativeText = result.detail
        if let revision = result.revision, let root = root {
            alert.addButton(withTitle: "立即更新")
            alert.addButton(withTitle: "稍后")
            alert.addButton(withTitle: "查看更新记录")
            let choice = alert.runModal()
            if choice == .alertFirstButtonReturn { beginUpdate(root: root, revision: revision) }
            else if choice == .alertThirdButtonReturn,
                    let url = URL(string: "https://github.com/liu-zongjin/apex-legal-os/blob/stella-stable/CHANGELOG.md") {
                NSWorkspace.shared.open(url)
            }
        } else if result.offerInstructions {
            if result.canRepair { alert.addButton(withTitle: "核对并修复") }
            alert.addButton(withTitle: "复制检查指令")
            alert.addButton(withTitle: "关闭")
            let choice = alert.runModal()
            if result.canRepair, choice == .alertFirstButtonReturn, let root = root {
                repair(root: root)
            } else if choice == (result.canRepair ? .alertSecondButtonReturn : .alertFirstButtonReturn) {
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(updatePrompt + "\n本次提示：" + result.title + "。" + result.detail, forType: .string)
            }
        } else {
            alert.addButton(withTitle: "知道了")
            alert.runModal()
        }
    }

    private func repair(root: String) {
        checking = true
        DispatchQueue.global(qos: .userInitiated).async {
            let result = Self.repairAndCheck(root: root)
            DispatchQueue.main.async {
                self.checking = false
                self.manualRequested = false
                self.show(result, root: root)
            }
        }
    }

    private static func repairAndCheck(root: String) -> Result {
        struct Repair: Decodable {
            let revision: String?
            let error: String?
        }
        let message: String
        if let script = Bundle.main.path(forResource: "source_repair", ofType: "py"),
           let output = run("/usr/bin/env", [root + "/.venv/bin/python", "-I", "-B", "-S", script, "--confirmed"], timeout: 180),
           let response = try? JSONDecoder().decode(Repair.self, from: Data(output.utf8)) {
            if let restored = revision(in: response.revision) {
                let check = checkSource(root: root, managed: true)
                return Result(title: check.title, detail: "已恢复本地版本记录（\(restored.prefix(8))）。" + check.detail,
                              revision: check.revision, offerInstructions: check.offerInstructions)
            }
            message = response.error ?? "请保留原安装并核对源码。"
        } else {
            message = "请重新检查更新，核实本地版本记录和修复组件。"
        }
        return Result(title: "无法确认版本记录已恢复", detail: message, revision: nil, offerInstructions: true)
    }

    private func beginUpdate(root: String, revision: String) {
        let confirmation = NSAlert()
        confirmation.messageText = "保存工作并更新 Stella"
        confirmation.informativeText = "继续后 Stella 将正常退出。更新程序会准备并验证新版本，完整备份现有资料，再切换应用。备份可能需要较多磁盘空间。"
        confirmation.addButton(withTitle: "已保存，开始更新")
        confirmation.addButton(withTitle: "稍后")
        guard confirmation.runModal() == .alertFirstButtonReturn else { return }

        guard let executable = Bundle.main.executableURL?.deletingLastPathComponent()
                .appendingPathComponent("SourceUpdateHelper"),
              FileManager.default.isExecutableFile(atPath: executable.path),
              FileManager.default.isExecutableFile(atPath: root + "/.venv/bin/python"),
              FileManager.default.fileExists(atPath: root + "/scripts/macos/source-update.py") else {
            let alert = NSAlert()
            alert.messageText = "无法启动更新程序"
            alert.informativeText = "请保留当前安装，并让 AI 检查源码客户端。"
            alert.runModal()
            return
        }
        let runtime = ProcessInfo.processInfo.environment["STELLA_SOURCE_RUNTIME"]
            ?? FileManager.default.homeDirectoryForCurrentUser
                .appendingPathComponent("Library/Application Support/StellaSource", isDirectory: true).path
        let helper = Process()
        helper.executableURL = executable
        helper.arguments = [root, Bundle.main.bundlePath, runtime, revision,
                            String(ProcessInfo.processInfo.processIdentifier), "stella-source-update-v1"]
        do {
            try helper.run()
            sourceRequestUpdateTermination()
        } catch {
            let alert = NSAlert()
            alert.messageText = "无法打开更新窗口"
            alert.informativeText = "当前应用和资料未更改。"
            alert.runModal()
        }
    }

    private static func checkSource(root: String?, managed: Bool) -> Result {
        func problem(_ title: String, _ detail: String) -> Result {
            Result(title: title, detail: detail, revision: nil, offerInstructions: true)
        }
        guard managed else {
            return problem("当前应用保留本地源码连接", "此应用不是受管源码安装，不能自动替换。请保留现有工作区和资料。")
        }
        guard let root = root, !root.isEmpty, FileManager.default.fileExists(atPath: root) else {
            return problem("无法访问 Stella 源码目录", "请检查实际入口连接的目录是否已经移动，或缺少访问权限。")
        }
        // Use the bundled checker before trusting any scripts in the checkout.
        struct LocalCheck: Decodable {
            let git: String?
            let revision: String?
            let recovered: Bool?
            let missing: Bool?
            let title: String?
            let detail: String?
        }
        guard let script = Bundle.main.path(forResource: "source_check", ofType: "py"),
              let output = run("/usr/bin/env", [root + "/.venv/bin/python", "-I", "-B", "-S", script, root], timeout: 90),
              let check = try? JSONDecoder().decode(LocalCheck.self, from: Data(output.utf8)) else {
            return problem("无法启动本地版本检查", "请检查源码客户端的 Python 环境和内置检查程序。")
        }
        guard let current = revision(in: check.revision), let executable = check.git else {
            if check.missing == true,
               revision(in: Bundle.main.object(forInfoDictionaryKey: "StellaSourceRevision") as? String) != nil,
               Bundle.main.path(forResource: "source_repair", ofType: "py") != nil {
                return Result(title: "源码目录缺少 Git 仓库信息",
                              detail: "可离线核对本机源码。只有与安装版本完全一致时才补回 .git，保留源码和资料。修复后将联网检查更新。",
                              revision: nil, offerInstructions: true, canRepair: true)
            }
            return problem(check.title ?? "无法确认本地源码版本", check.detail ?? "请保留原安装并检查 Git 与源码。")
        }
        if let built = Bundle.main.object(forInfoDictionaryKey: "StellaSourceRevision") as? String,
           built != current {
            return problem("应用构建版本与本地源码不一致", "请核对正在运行的应用、Dock 入口和对应源码，保留原安装。")
        }
        func git(_ arguments: [String], timeout: TimeInterval) -> String? {
            run(executable, ["-c", "core.hooksPath=/dev/null"] + arguments, timeout: timeout)
        }
        let remoteArgs = ["-c", "http.lowSpeedLimit=1", "-c", "http.lowSpeedTime=15", "ls-remote", "--refs",
                          "https://github.com/liu-zongjin/apex-legal-os.git", "refs/heads/stella-stable"]
        let remoteOutput = git(remoteArgs, timeout: 30)
        let remote = revision(in: remoteOutput?.components(separatedBy: "\t").first)
            ?? revision(in: git(["-c", "http.version=HTTP/1.1"] + remoteArgs, timeout: 30)?
                .components(separatedBy: "\t").first)
        guard let remote = remote else {
            return problem("无法读取 GitHub 稳定版本", "本地 Git 版本检查已通过，请检查 GitHub 连接或稍后重试。")
        }
        guard current != remote else {
            return Result(title: "Stella 已是最新稳定版本",
                          detail: check.recovered == true ? "已通过原始 Git 记录确认版本。请保留源码缓存，以便后续更新。" : "", revision: nil, offerInstructions: false)
        }
        // A known ancestor is strictly older, even in a shallow checkout.
        // Missing objects or incomplete history are handled by the updater's
        // full ancestry check; do not infer that they indicate a downgrade.
        if check.recovered != true, git(["-C", root, "merge-base", "--is-ancestor", remote, current], timeout: 15) != nil {
            return Result(title: "本机源码包含较新的修改",
                          detail: "当前稳定版本早于本机源码。为保留已有修复，暂不进行更新。",
                          revision: nil, offerInstructions: false)
        }
        let notice = check.recovered == true ? "工作树链接丢失，已核对原始 Git 记录。更新将保留原源码目录。\n" : ""
        return Result(title: "Stella 有可用更新", detail: notice + "稳定源码版本：\(remote.prefix(8))。请先保存工作；更新前会验证新版并备份资料。", revision: remote, offerInstructions: false)
    }

    private static func revision(in value: String?) -> String? {
        guard let value = value, value.range(of: "^[0-9a-f]{40}$", options: .regularExpression) != nil else { return nil }
        return value
    }

    private static func run(_ path: String, _ arguments: [String], timeout: TimeInterval) -> String? {
        let child = Process()
        let output = Pipe()
        child.executableURL = URL(fileURLWithPath: path)
        child.arguments = arguments
        child.standardOutput = output
        child.standardError = FileHandle.nullDevice
        child.standardInput = FileHandle.nullDevice
        var environment = ProcessInfo.processInfo.environment
        environment["GIT_TERMINAL_PROMPT"] = "0"
        environment.removeValue(forKey: "__PYVENV_LAUNCHER__")
        for name in ["GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                     "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_SHALLOW_FILE", "GIT_GRAFT_FILE"] {
            environment.removeValue(forKey: name)
        }
        child.environment = environment
        do { try child.run() } catch { return nil }
        let deadline = DispatchWorkItem { if child.isRunning { child.terminate() } }
        DispatchQueue.global().asyncAfter(deadline: .now() + timeout, execute: deadline)
        defer { deadline.cancel() }
        let data = output.fileHandleForReading.readDataToEndOfFile()
        child.waitUntilExit()
        guard child.terminationStatus == 0 else { return nil }
        return String(data: data, encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines)
    }
}
