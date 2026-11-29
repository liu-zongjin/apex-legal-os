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
    private var logPath = ""
    private var previousPath = ""
    private var cleanupMessage = "尚未确认清理结果，请查看更新日志。"
    private var finished = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        let panel = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 460, height: 220),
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
        spinner.style = .spinning
        spinner.controlSize = .regular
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
            closeButton.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -24),
            closeButton.bottomAnchor.constraint(equalTo: content.bottomAnchor, constant: -20),
            revealButton.trailingAnchor.constraint(equalTo: closeButton.leadingAnchor, constant: -10),
            revealButton.centerYAnchor.constraint(equalTo: closeButton.centerYAnchor)
        ])
        panel.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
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
        output.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            guard !data.isEmpty else { return }
            DispatchQueue.main.async { self?.consume(data) }
        }
        child.terminationHandler = { [weak self] child in
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) {
                output.fileHandleForReading.readabilityHandler = nil
                self?.complete(child.terminationStatus == 0, nil)
            }
        }
        do {
            process = child
            try child.run()
        } catch {
            output.fileHandleForReading.readabilityHandler = nil
            complete(false, "无法启动更新程序，原应用未更改。")
        }
    }

    private func consume(_ data: Data) {
        buffer.append(data)
        while let newline = buffer.firstIndex(of: 0x0a) {
            let line = String(decoding: buffer[..<newline], as: UTF8.self)
            buffer.removeSubrange(...newline)
            if line.hasPrefix("STATUS ") { message.stringValue = String(line.dropFirst(7)) }
            else if line.hasPrefix("ERROR ") { message.stringValue = String(line.dropFirst(6)) }
            else if line.hasPrefix("LOG ") { logPath = String(line.dropFirst(4)) }
            else if line.hasPrefix("PREVIOUS ") { previousPath = String(line.dropFirst(9)) }
            else if line.hasPrefix("CLEANUP ") { cleanupMessage = String(line.dropFirst(8)) }
        }
    }

    private func complete(_ success: Bool, _ explicit: String?) {
        guard !finished else { return }
        finished = true
        spinner.stopAnimation(nil)
        spinner.isHidden = true
        closeButton.isEnabled = true
        revealButton.isHidden = previousPath.isEmpty || !FileManager.default.fileExists(atPath: previousPath)
        if let explicit = explicit { message.stringValue = explicit }
        else if success { message.stringValue = "更新完成，请检查原有案件与设置。" }
        else if message.stringValue == "正在准备更新…" { message.stringValue = "更新未完成，现有资料已保留。" }
        if success {
            details.stringValue = cleanupMessage + (cleanupMessage.contains("保留") && !logPath.isEmpty ? "\n诊断日志：\(logPath)" : "")
        } else if logPath.isEmpty {
            details.stringValue = "请保留现有资料，并根据提示检查后重试。"
        } else {
            details.stringValue = "诊断日志：\(logPath)\n请勿将日志中的私人信息直接公开。"
        }
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool { finished }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        finished ? .terminateNow : .terminateCancel
    }
    @objc private func closeWindow() { NSApp.terminate(nil) }
    @objc private func revealPrevious() {
        guard !previousPath.isEmpty else { return }
        NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: previousPath)])
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}

let app = NSApplication.shared
let delegate = UpdateWindow()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
