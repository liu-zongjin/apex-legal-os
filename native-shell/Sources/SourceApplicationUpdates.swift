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
    private let updatePrompt = "请根据 https://github.com/liu-zongjin/apex-legal-os 中 docs/MACOS_SOURCE_DEPLOYMENT.md 的源码更新步骤，检查此 Mac 上的 Stella 源码版。请先检查 Git、现有源码目录和 GitHub 连通性，保留旧源码、案件、附件、数据库和设置。验证新版能正常打开、读取原有资料并退出，失败时保留旧入口并说明具体原因。"
    private let lastCheckKey = "StellaSourceStableLastCheck"
    private var checking = false

    private struct Result {
        let title: String
        let detail: String
        let revision: String?
        let offerInstructions: Bool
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
                defer { self.checking = false }
                if manual || result.revision != nil { self.show(result, root: root) }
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
            alert.addButton(withTitle: "复制检查指令")
            alert.addButton(withTitle: "关闭")
            if alert.runModal() == .alertFirstButtonReturn {
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(updatePrompt, forType: .string)
            }
        } else {
            alert.addButton(withTitle: "知道了")
            alert.runModal()
        }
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
        let failed = "暂时无法检查源码更新"
        guard managed else {
            return Result(title: "当前应用保留本地源码连接", detail: "此应用不是受管源码安装，不能自动替换。请保留现有工作区和资料。", revision: nil, offerInstructions: true)
        }
        var directory: ObjCBool = false
        guard let root = root, !root.isEmpty,
              FileManager.default.fileExists(atPath: root, isDirectory: &directory), directory.boolValue else {
            return Result(title: failed, detail: "找不到 Stella 连接的源码目录。", revision: nil, offerInstructions: true)
        }
        guard git(["--version"], timeout: 10) != nil,
              FileManager.default.fileExists(atPath: URL(fileURLWithPath: root).appendingPathComponent(".git").path),
              let current = revision(in: git(["-C", root, "rev-parse", "HEAD"], timeout: 10)),
              let changes = git(["-C", root, "status", "--porcelain", "--untracked-files=normal"], timeout: 15) else {
            return Result(title: failed, detail: "无法读取本地 Git 源码版本，请检查 Git 与源码目录。", revision: nil, offerInstructions: true)
        }
        guard changes.isEmpty else {
            return Result(title: "本地源码包含修改", detail: "为保留这些修改，Stella 不会自动切换。请先检查或请 AI 协助。", revision: nil, offerInstructions: true)
        }
        let remoteArgs = ["-c", "http.lowSpeedLimit=1", "-c", "http.lowSpeedTime=15", "ls-remote", "--refs",
                          "https://github.com/liu-zongjin/apex-legal-os.git", "refs/heads/stella-stable"]
        let remoteOutput = git(remoteArgs, timeout: 30)
        let remote = revision(in: remoteOutput?.components(separatedBy: "\t").first)
            ?? revision(in: git(["-c", "http.version=HTTP/1.1"] + remoteArgs, timeout: 30)?
                .components(separatedBy: "\t").first)
        guard let remote = remote else {
            return Result(title: failed, detail: "尚未读取到稳定版本。请检查 GitHub 网络或稍后重试。", revision: nil, offerInstructions: true)
        }
        guard current != remote else {
            return Result(title: "Stella 已是最新稳定版本", detail: "", revision: nil, offerInstructions: false)
        }
        // A known ancestor is strictly older, even in a shallow checkout.
        // Missing objects or incomplete history are handled by the updater's
        // full ancestry check; do not infer that they indicate a downgrade.
        if git(["-C", root, "merge-base", "--is-ancestor", remote, current], timeout: 15) != nil {
            return Result(title: "本机源码包含较新的修改",
                          detail: "当前稳定版本早于本机源码。为保留已有修复，暂不进行更新。",
                          revision: nil, offerInstructions: false)
        }
        return Result(title: "Stella 有可用更新", detail: "稳定源码版本：\(remote.prefix(8))。请先保存工作；更新前会验证新版并备份资料。", revision: remote, offerInstructions: false)
    }

    private static func revision(in value: String?) -> String? {
        guard let value = value, value.range(of: "^[0-9a-f]{40}$", options: .regularExpression) != nil else { return nil }
        return value
    }

    private static func git(_ arguments: [String], timeout: TimeInterval) -> String? {
        let child = Process()
        let output = Pipe()
        child.executableURL = URL(fileURLWithPath: "/usr/bin/git")
        child.arguments = arguments
        child.standardOutput = output
        child.standardError = FileHandle.nullDevice
        child.standardInput = FileHandle.nullDevice
        var environment = ProcessInfo.processInfo.environment
        environment["GIT_TERMINAL_PROMPT"] = "0"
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
