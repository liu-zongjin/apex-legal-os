import Cocoa
import Foundation

// This small companion stays open after the source app exits. The actual
// updater runs from the previous checkout and emits progress, not user data.
final class UpdateWindow: NSObject, NSApplicationDelegate, NSWindowDelegate {
    private var window: NSWindow!
    private let message = NSTextField(wrappingLabelWithString: "正在准备更新…")
    private let details = NSTextField(wrappingLabelWithString: "请保持电脑开机并连接网络。")
    private let spinner = NSProgressIndicator()
    private let closeButton = NSButton(title: "关闭", target: nil, action: nil)
    private let revealButton = NSButton(title: "查看旧版本", target: nil, action: nil)
    private var process: Process?
    private var buffer = Data()
    private var progress = SourceUpdateProgress()
    private let startedAt = Date()
    private var elapsedTimer: Timer?

    func applicationDidFinishLaunching(_ notification: Notification) {
        let panel = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 520, height: 260),
                             styleMask: [.titled, .closable], backing: .buffered, defer: false)
        window = panel
        panel.title = "Stella 更新"
        panel.delegate = self
        panel.center()
        let content = NSView(frame: panel.contentRect(forFrameRect: panel.frame))
        panel.contentView = content

        message.font = .systemFont(ofSize: 18, weight: .semibold)
        details.font = .systemFont(ofSize: 12)
        details.textColor = .secondaryLabelColor
        spinner.style = .bar
        spinner.controlSize = .regular
        spinner.isIndeterminate = true
        spinner.translatesAutoresizingMaskIntoConstraints = false
        spinner.widthAnchor.constraint(equalToConstant: 350).isActive = true
        spinner.startAnimation(nil)
        closeButton.target = self
        closeButton.action = #selector(closeWindow)
        closeButton.isEnabled = false
        revealButton.target = self
        revealButton.action = #selector(revealPrevious)
        revealButton.isHidden = true

        let stack = NSStackView(views: [message, details, spinner])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 14
        stack.translatesAutoresizingMaskIntoConstraints = false
        closeButton.translatesAutoresizingMaskIntoConstraints = false
        revealButton.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(stack)
        content.addSubview(closeButton)
        content.addSubview(revealButton)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 24),
            stack.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -24),
            stack.topAnchor.constraint(equalTo: content.topAnchor, constant: 24),
            stack.bottomAnchor.constraint(lessThanOrEqualTo: closeButton.topAnchor, constant: -12),
            closeButton.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -24),
            closeButton.bottomAnchor.constraint(equalTo: content.bottomAnchor, constant: -20),
            revealButton.trailingAnchor.constraint(equalTo: closeButton.leadingAnchor, constant: -10),
            revealButton.centerYAnchor.constraint(equalTo: closeButton.centerYAnchor)
        ])
        panel.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        refreshRunningDetails()
        elapsedTimer = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in
            self?.refreshRunningDetails()
        }
        begin()
    }

    private func begin() {
        guard CommandLine.arguments.count == 7 else {
            complete(false, "更新参数不完整，原应用未更改。")
            return
        }
        let root = CommandLine.arguments[1]
        let arguments = Array(CommandLine.arguments[2...6])
        let child = Process()
        child.executableURL = URL(fileURLWithPath: "/usr/bin/env")
        child.arguments = [root + "/.venv/bin/python", root + "/scripts/macos/source-update.py",
                           "--root", root, "--app", arguments[0], "--runtime", arguments[1],
                           "--revision", arguments[2], "--parent-pid", arguments[3]]
        // The last argument is a fixed protocol marker; do not accept another
        // command or script from the caller.
        guard arguments[4] == "stella-source-update-v1" else {
            complete(false, "更新参数无效，原应用未更改。")
            return
        }
        var environment = ProcessInfo.processInfo.environment
        for name in ["PYTHONHOME", "PYTHONPATH", "__PYVENV_LAUNCHER__", "VIRTUAL_ENV"] {
            environment.removeValue(forKey: name)
        }
        environment["PYTHONUNBUFFERED"] = "1"
        child.environment = environment
        let output = Pipe()
        child.standardOutput = output
        child.standardError = output
        child.standardInput = FileHandle.nullDevice
        // Read on one serial worker until EOF. Dispatching each chunk and EOF
        // in order ensures the final ERROR is observed before completion.
        DispatchQueue.global(qos: .utility).async { [weak self] in
            while true {
                let data = output.fileHandleForReading.availableData
                if data.isEmpty { break }
                DispatchQueue.main.async { self?.consume(data) }
            }
            DispatchQueue.main.async { self?.streamDidClose() }
        }
        child.terminationHandler = { [weak self] child in
            let code = child.terminationReason == .uncaughtSignal && child.terminationStatus == 0
                ? Int32(-1) : child.terminationStatus
            DispatchQueue.main.async {
                self?.progress.didExit(code)
                self?.finishWhenReady()
                // A descendant might retain the pipe after the updater exits.
                // Never leave a finished process displayed as still running.
                DispatchQueue.main.asyncAfter(deadline: .now() + 3) {
                    self?.finishWhenReady(allowIncompleteStream: true)
                }
            }
        }
        do {
            process = child
            try child.run()
        } catch {
            complete(false, "无法启动更新程序，原应用未更改。")
        }
    }

    private func consume(_ data: Data) {
        guard !progress.finished else { return }
        buffer.append(data)
        while let newline = buffer.firstIndex(of: 0x0a) {
            let line = String(decoding: buffer[..<newline], as: UTF8.self)
            buffer.removeSubrange(...newline)
            progress.consume(line)
        }
        if buffer.count > 65536 { buffer.removeAll() }
        message.stringValue = progress.message
        if let step = progress.step, let total = progress.total {
            spinner.isIndeterminate = false
            spinner.minValue = 0
            spinner.maxValue = Double(total)
            spinner.doubleValue = Double(step - 1)
        }
        refreshRunningDetails()
    }

    private func streamDidClose() {
        if !buffer.isEmpty {
            progress.consume(String(decoding: buffer, as: UTF8.self))
            buffer.removeAll()
        }
        progress.didCloseStream()
        finishWhenReady()
    }

    private func finishWhenReady(allowIncompleteStream: Bool = false) {
        guard let result = progress.finish(allowIncompleteStream: allowIncompleteStream) else { return }
        complete(result.success, result.message)
    }

    private func refreshRunningDetails() {
        guard !progress.finished else { return }
        let seconds = max(0, Int(Date().timeIntervalSince(startedAt)))
        let elapsed = seconds < 60 ? "\(seconds) 秒" : "\(seconds / 60) 分 \(seconds % 60) 秒"
        let stage = progress.step.flatMap { step in progress.total.map { "第 \(step) / \($0) 步 · " } } ?? ""
        var detail = "\(stage)已用 \(elapsed)"
        if !progress.logPath.isEmpty,
           let attributes = try? FileManager.default.attributesOfItem(atPath: progress.logPath),
           let updated = attributes[.modificationDate] as? Date {
            let age = max(0, Int(Date().timeIntervalSince(updated)))
            let lastWrite = age < 60 ? "\(age) 秒" : "\(age / 60) 分"
            detail += " · 日志更新于 \(lastWrite)前"
        }
        if let step = progress.step, (2...4).contains(step) {
            detail += "\n准备期间可以重新打开旧版。备份和切换前请退出 Stella。"
        } else {
            detail += "\n剩余时间取决于网络和电脑性能。"
        }
        details.stringValue = detail
    }

    private func complete(_ success: Bool, _ text: String) {
        progress.markFinished()
        elapsedTimer?.invalidate()
        elapsedTimer = nil
        spinner.stopAnimation(nil)
        spinner.isHidden = true
        closeButton.isEnabled = true
        revealButton.isHidden = progress.previousPath.isEmpty || !FileManager.default.fileExists(atPath: progress.previousPath)
        message.stringValue = text
        if success {
            details.stringValue = progress.cleanupMessage + (progress.cleanupMessage.contains("保留") && !progress.logPath.isEmpty ? "\n诊断日志：\(progress.logPath)" : "")
        } else if progress.logPath.isEmpty {
            details.stringValue = "请保留现有资料，并根据提示检查后重试。"
        } else {
            details.stringValue = "诊断日志：\(progress.logPath)\n请勿将日志中的私人信息直接公开。"
        }
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool { progress.finished }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        progress.finished ? .terminateNow : .terminateCancel
    }
    @objc private func closeWindow() { NSApp.terminate(nil) }
    @objc private func revealPrevious() {
        guard !progress.previousPath.isEmpty else { return }
        NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: progress.previousPath)])
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}

@main
struct SourceUpdateHelperMain {
    static func main() {
        let app = NSApplication.shared
        let delegate = UpdateWindow()
        app.delegate = delegate
        app.setActivationPolicy(.regular)
        app.run()
        _ = delegate // Keep the weak NSApplication delegate alive for app.run().
    }
}
