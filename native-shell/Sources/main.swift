import Cocoa
import CoreImage
import CryptoKit
import EventKit
import Foundation
import WebKit
import LocalAuthentication
import UserNotifications
import Darwin

// 每次进程启动生成唯一首页 URL，避免 WKWebView 按路径复用旧 HTML 文档。
private let legalKBFrontendVersion = "2026101601"
#if STELLA_SOURCE
private let legalKBPort = sourceRuntimePort()
#elseif STELLA_PUBLIC
private let legalKBPort = 18865
#else
private let legalKBPort = 8000
#endif
private let legalKBHomeURL: URL = {
    var components = URLComponents(string: "http://localhost:\(legalKBPort)/")!
    components.queryItems = [
        URLQueryItem(name: "native-shell", value: "1"),
        URLQueryItem(name: "frontend", value: legalKBFrontendVersion),
        URLQueryItem(name: "launch", value: String(Int(Date().timeIntervalSince1970))),
    ]
    return components.url!
}()
private let legalKBStatusURL = URL(string: "http://127.0.0.1:\(legalKBPort)/api/server-status")!

private let biometricChallengeURL = URL(string: "http://127.0.0.1:\(legalKBPort)/api/personal-center/biometric/challenge")!
private let biometricCompleteURL = URL(string: "http://127.0.0.1:\(legalKBPort)/api/personal-center/verify/biometric")!
private let loginBiometricChallengeURL = URL(string: "http://127.0.0.1:\(legalKBPort)/api/login/biometric/challenge")!
private let loginBiometricCompleteURL = URL(string: "http://127.0.0.1:\(legalKBPort)/api/login/biometric/verify")!

private func biometricRuntimeDirectory() -> URL? {
    let environment = ProcessInfo.processInfo.environment
    let home = FileManager.default.homeDirectoryForCurrentUser
#if STELLA_SOURCE
    if let path = environment["STELLA_SOURCE_RUNTIME"], !path.isEmpty {
        return URL(fileURLWithPath: (path as NSString).expandingTildeInPath, isDirectory: true)
    }
    return home.appendingPathComponent("Library/Application Support/StellaSource", isDirectory: true)
#elseif STELLA_PUBLIC
    return home.appendingPathComponent("Library/Application Support/StellaPublic", isDirectory: true)
#else
    if let path = environment["LEGAL_KB_RUNTIME_DIR"], !path.isEmpty {
        return URL(fileURLWithPath: (path as NSString).expandingTildeInPath, isDirectory: true)
    }
    guard let path = Bundle.main.object(forInfoDictionaryKey: "LegalKBFrontendPath") as? String,
          !path.isEmpty else { return nil }
    return URL(fileURLWithPath: path, isDirectory: true).deletingLastPathComponent()
#endif
}

private func biometricProof(challenge: String, purpose: String) -> String? {
    guard let url = biometricRuntimeDirectory()?.appendingPathComponent("data/.native-biometric-key") else { return nil }
    let descriptor = url.path.withCString { Darwin.open($0, O_RDONLY | O_NOFOLLOW | O_NONBLOCK) }
    guard descriptor >= 0 else { return nil }
    defer { Darwin.close(descriptor) }
    var metadata = stat()
    guard fstat(descriptor, &metadata) == 0,
          metadata.st_mode & mode_t(S_IFMT) == mode_t(S_IFREG),
          metadata.st_mode & 0o7777 == 0o600,
          metadata.st_uid == getuid(), metadata.st_size == 32 else { return nil }
    var data = Data(count: 32)
    let count = data.withUnsafeMutableBytes { buffer in
        Darwin.read(descriptor, buffer.baseAddress, buffer.count)
    }
    guard count == 32 else { return nil }
    let input = Data("stella-biometric-v1:\(purpose):\(challenge)".utf8)
    return HMAC<SHA256>.authenticationCode(for: input, using: SymmetricKey(data: data))
        .map { String(format: "%02x", $0) }.joined()
}

private final class BiometricURLDelegate: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

final class DirectoryMonitor {
    private var descriptor: Int32 = -1
    private var source: DispatchSourceFileSystemObject?
    private let queue = DispatchQueue(label: "com.liuzongjin.legalkb.frontend-monitor")
    private var pendingWork: DispatchWorkItem?

    init?(path: String, onChange: @escaping () -> Void) {
        descriptor = open(path, O_EVTONLY)
        guard descriptor >= 0 else { return nil }

        let source = DispatchSource.makeFileSystemObjectSource(
            fileDescriptor: descriptor,
            eventMask: [.write, .extend, .attrib, .link, .rename, .delete],
            queue: queue
        )
        source.setEventHandler { [weak self] in
            self?.pendingWork?.cancel()
            let work = DispatchWorkItem {
                DispatchQueue.main.async(execute: onChange)
            }
            self?.pendingWork = work
            self?.queue.asyncAfter(deadline: .now() + 0.55, execute: work)
        }
        source.setCancelHandler { [descriptor] in
            close(descriptor)
        }
        self.source = source
        source.resume()
    }

    deinit {
        pendingWork?.cancel()
        source?.cancel()
    }
}

private let shortcutModifierMask: NSEvent.ModifierFlags = [.command, .control, .option, .shift]

enum NativeShortcutAction: String, CaseIterable {
    case toggleSidebar
    case closeCurrentPage
    case openFada
    case openCaseManager
    case openPrepaidExpense
    case openCaseResearch
    case openAIAsk
    case openInterestCalculator
    case goHome

    var title: String {
        switch self {
        case .toggleSidebar: return "展开／隐藏侧边栏"
        case .closeCurrentPage: return "关闭当前文章或标签页"
        case .openFada: return "打开法答网"
        case .openCaseManager: return "打开案件管理"
        case .openPrepaidExpense: return "快速唤起新增收支记录"
        case .openCaseResearch: return "打开案件研究"
        case .openAIAsk: return "打开 AI增强"
        case .openInterestCalculator: return "打开计算工具"
        case .goHome: return "返回全部知识"
        }
    }

    var defaultBinding: ShortcutBinding {
        switch self {
        case .toggleSidebar: return ShortcutBinding(key: "s", modifiers: [.command, .option])
        case .closeCurrentPage: return ShortcutBinding(key: "w", modifiers: [.command])
        case .openFada: return ShortcutBinding(key: "f", modifiers: [.command, .option])
        case .openCaseManager: return ShortcutBinding(key: "m", modifiers: [.command, .option])
        case .openPrepaidExpense: return ShortcutBinding(key: "e", modifiers: [.command, .option])
        case .openCaseResearch: return ShortcutBinding(key: "r", modifiers: [.command, .option])
        case .openAIAsk: return ShortcutBinding(key: "a", modifiers: [.command, .option])
        case .openInterestCalculator: return ShortcutBinding(key: "i", modifiers: [.command, .option])
        case .goHome: return ShortcutBinding(key: "h", modifiers: [.command, .option])
        }
    }
}

struct ShortcutBinding: Codable, Equatable {
    let key: String
    let modifierRawValue: UInt

    init(key: String, modifiers: NSEvent.ModifierFlags) {
        self.key = key.lowercased()
        self.modifierRawValue = modifiers.intersection(shortcutModifierMask).rawValue
    }

    var modifiers: NSEvent.ModifierFlags {
        NSEvent.ModifierFlags(rawValue: modifierRawValue)
    }

    var isEnabled: Bool {
        !key.isEmpty && modifierRawValue != 0
    }

    static func from(event: NSEvent) -> ShortcutBinding? {
        let modifiers = event.modifierFlags.intersection(shortcutModifierMask)
        guard modifiers.contains(.command) || modifiers.contains(.control) || modifiers.contains(.option) else {
            return nil
        }
        guard let key = event.charactersIgnoringModifiers?.lowercased(), !key.isEmpty else {
            return nil
        }
        return ShortcutBinding(key: key, modifiers: modifiers)
    }

    func matches(event: NSEvent) -> Bool {
        guard isEnabled else { return false }
        let eventModifiers = event.modifierFlags.intersection(shortcutModifierMask)
        let eventKey = event.charactersIgnoringModifiers?.lowercased() ?? ""
        return eventModifiers.rawValue == modifierRawValue && eventKey == key
    }

    var displayText: String {
        guard isEnabled else { return "未设置" }
        var text = ""
        if modifiers.contains(.control) { text += "⌃" }
        if modifiers.contains(.option) { text += "⌥" }
        if modifiers.contains(.shift) { text += "⇧" }
        if modifiers.contains(.command) { text += "⌘" }
        let specialKeys = [
            "\r": "↩",
            "\t": "⇥",
            " ": "Space",
            String(UnicodeScalar(NSUpArrowFunctionKey)!): "↑",
            String(UnicodeScalar(NSDownArrowFunctionKey)!): "↓",
            String(UnicodeScalar(NSLeftArrowFunctionKey)!): "←",
            String(UnicodeScalar(NSRightArrowFunctionKey)!): "→",
        ]
        text += specialKeys[key] ?? key.uppercased()
        return text
    }
}

final class ShortcutStore {
    private let defaultsKey = "LegalKBNativeShortcutBindings"
    private var overrides: [String: ShortcutBinding] = [:]

    init() {
        guard
            let data = UserDefaults.standard.data(forKey: defaultsKey),
            let decoded = try? JSONDecoder().decode([String: ShortcutBinding].self, from: data)
        else { return }
        overrides = decoded
    }

    func binding(for action: NativeShortcutAction) -> ShortcutBinding {
        overrides[action.rawValue] ?? action.defaultBinding
    }

    func action(matching event: NSEvent) -> NativeShortcutAction? {
        // Editing shortcuts belong to WKWebView and must never be swallowed by
        // the native shortcut monitor, including bindings saved by older builds.
        guard !Self.isSystemEditingShortcut(event) else { return nil }
        return NativeShortcutAction.allCases.first { binding(for: $0).matches(event: event) }
    }

    func conflictingAction(for binding: ShortcutBinding, excluding action: NativeShortcutAction) -> NativeShortcutAction? {
        guard binding.isEnabled else { return nil }
        return NativeShortcutAction.allCases.first {
            $0 != action && self.binding(for: $0) == binding
        }
    }

    func isReserved(_ binding: ShortcutBinding) -> Bool {
        let applicationReserved = [
            ShortcutBinding(key: "q", modifiers: [.command]),
            ShortcutBinding(key: "r", modifiers: [.command]),
            ShortcutBinding(key: ",", modifiers: [.command]),
            ShortcutBinding(key: "f", modifiers: [.command, .control]),
        ]
        return applicationReserved.contains(binding) || Self.isSystemEditingShortcut(binding)
    }

    func reservedReason(for binding: ShortcutBinding) -> String? {
        if Self.isSystemEditingShortcut(binding) {
            return "这是 macOS 的系统编辑快捷键，不能设置为 Stella 快捷键。"
        }
        if isReserved(binding) {
            return "该组合键由应用保留，请选择其他快捷键。"
        }
        return nil
    }

    private static func isSystemEditingShortcut(_ event: NSEvent) -> Bool {
        guard let binding = ShortcutBinding.from(event: event) else { return false }
        return isSystemEditingShortcut(binding)
    }

    private static func isSystemEditingShortcut(_ binding: ShortcutBinding) -> Bool {
        let command = NSEvent.ModifierFlags.command.rawValue
        let commandShift = NSEvent.ModifierFlags([.command, .shift]).rawValue
        let key = binding.key
        return (binding.modifierRawValue == command && ["a", "c", "v", "x", "z", "y"].contains(key)) ||
            (binding.modifierRawValue == commandShift && key == "z")
    }

    func set(_ binding: ShortcutBinding, for action: NativeShortcutAction) {
        overrides[action.rawValue] = binding
        save()
    }

    func clear(_ action: NativeShortcutAction) {
        overrides[action.rawValue] = ShortcutBinding(key: "", modifiers: [])
        save()
    }

    func resetAll() {
        overrides.removeAll()
        save()
    }

    private func save() {
        if let data = try? JSONEncoder().encode(overrides) {
            UserDefaults.standard.set(data, forKey: defaultsKey)
        }
    }
}

final class ShortcutRecorderButton: NSButton {
    var recordedBinding: ((ShortcutBinding?) -> Void)?
    private var currentBinding: ShortcutBinding
    private var isRecordingShortcut = false

    init(binding: ShortcutBinding) {
        currentBinding = binding
        super.init(frame: .zero)
        bezelStyle = .rounded
        target = self
        action = #selector(beginRecording)
        updateTitle()
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    override var acceptsFirstResponder: Bool { true }

    func setBinding(_ binding: ShortcutBinding) {
        currentBinding = binding
        isRecordingShortcut = false
        updateTitle()
    }

    @objc private func beginRecording() {
        isRecordingShortcut = true
        title = "请按新的快捷键…"
        window?.makeFirstResponder(self)
    }

    override func keyDown(with event: NSEvent) {
        guard isRecordingShortcut else {
            super.keyDown(with: event)
            return
        }
        if event.keyCode == 53 {
            isRecordingShortcut = false
            updateTitle()
            return
        }
        if event.keyCode == 51 || event.keyCode == 117 {
            isRecordingShortcut = false
            recordedBinding?(nil)
            return
        }
        guard let binding = ShortcutBinding.from(event: event) else {
            NSSound.beep()
            title = "需包含 ⌘、⌃ 或 ⌥"
            return
        }
        isRecordingShortcut = false
        recordedBinding?(binding)
    }

    private func updateTitle() {
        title = currentBinding.displayText
    }
}

final class ShortcutSettingsWindowController: NSWindowController {
    private let store: ShortcutStore
    private var recorders: [NativeShortcutAction: ShortcutRecorderButton] = [:]

    init(store: ShortcutStore) {
        self.store = store
        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 590, height: 550),
            styleMask: [.titled, .closable],
            backing: .buffered,
            defer: false
        )
        window.title = "快捷键设置"
        window.isReleasedWhenClosed = false
        super.init(window: window)
        buildContent()
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    override func showWindow(_ sender: Any?) {
        super.showWindow(sender)
        window?.center()
        window?.makeKeyAndOrderFront(sender)
    }

    private func buildContent() {
        guard let window = window else { return }
        let root = NSStackView()
        root.orientation = .vertical
        root.alignment = .leading
        root.spacing = 11
        root.edgeInsets = NSEdgeInsets(top: 22, left: 24, bottom: 20, right: 24)
        root.translatesAutoresizingMaskIntoConstraints = false

        let title = NSTextField(labelWithString: "Stella 快捷键")
        title.font = NSFont.systemFont(ofSize: 20, weight: .semibold)
        root.addArrangedSubview(title)

        let note = NSTextField(wrappingLabelWithString: "点击右侧按钮后直接按新的组合键。系统编辑快捷键（如 ⌘C、⌘V、⌘A）不可占用；快捷键只在 Stella 位于最前台时生效；按 Delete 可清除，按 Esc 可取消录制。")
        note.textColor = .secondaryLabelColor
        note.font = NSFont.systemFont(ofSize: 12)
        note.maximumNumberOfLines = 2
        root.addArrangedSubview(note)

        let separator = NSBox()
        separator.boxType = .separator
        root.addArrangedSubview(separator)
        separator.widthAnchor.constraint(equalTo: root.widthAnchor, constant: -48).isActive = true

        for action in NativeShortcutAction.allCases {
            let row = NSStackView()
            row.orientation = .horizontal
            row.alignment = .centerY
            row.spacing = 12

            let label = NSTextField(labelWithString: action.title)
            label.font = NSFont.systemFont(ofSize: 13)
            label.widthAnchor.constraint(equalToConstant: 310).isActive = true

            let recorder = ShortcutRecorderButton(binding: store.binding(for: action))
            recorder.widthAnchor.constraint(equalToConstant: 180).isActive = true
            recorder.recordedBinding = { [weak self, weak recorder] binding in
                self?.accept(binding, for: action, recorder: recorder)
            }
            recorders[action] = recorder

            row.addArrangedSubview(label)
            row.addArrangedSubview(recorder)
            root.addArrangedSubview(row)
        }

        let spacer = NSView()
        spacer.heightAnchor.constraint(equalToConstant: 3).isActive = true
        root.addArrangedSubview(spacer)

        let footer = NSStackView()
        footer.orientation = .horizontal
        footer.spacing = 10
        let resetButton = NSButton(title: "恢复默认快捷键", target: self, action: #selector(resetAll))
        resetButton.bezelStyle = .rounded
        let doneButton = NSButton(title: "完成", target: self, action: #selector(closeSettings))
        doneButton.bezelStyle = .rounded
        doneButton.keyEquivalent = "\r"
        footer.addArrangedSubview(resetButton)
        footer.addArrangedSubview(doneButton)
        root.addArrangedSubview(footer)

        window.contentView = NSView()
        window.contentView?.addSubview(root)
        NSLayoutConstraint.activate([
            root.leadingAnchor.constraint(equalTo: window.contentView!.leadingAnchor),
            root.trailingAnchor.constraint(equalTo: window.contentView!.trailingAnchor),
            root.topAnchor.constraint(equalTo: window.contentView!.topAnchor),
            root.bottomAnchor.constraint(equalTo: window.contentView!.bottomAnchor),
        ])
    }

    private func accept(_ binding: ShortcutBinding?, for action: NativeShortcutAction, recorder: ShortcutRecorderButton?) {
        guard let binding = binding else {
            store.clear(action)
            recorder?.setBinding(store.binding(for: action))
            return
        }
        if let reason = store.reservedReason(for: binding) {
            showWarning(reason)
            recorder?.setBinding(store.binding(for: action))
            return
        }
        if let conflict = store.conflictingAction(for: binding, excluding: action) {
            showWarning("该组合键已用于“\(conflict.title)”。")
            recorder?.setBinding(store.binding(for: action))
            return
        }
        store.set(binding, for: action)
        recorder?.setBinding(binding)
    }

    private func showWarning(_ message: String) {
        let alert = NSAlert()
        alert.messageText = "无法设置快捷键"
        alert.informativeText = message
        if let window = window {
            alert.beginSheetModal(for: window)
        }
    }

    @objc private func resetAll() {
        store.resetAll()
        for action in NativeShortcutAction.allCases {
            recorders[action]?.setBinding(store.binding(for: action))
        }
    }

    @objc private func closeSettings() {
        close()
    }
}

// WKDownload requires a new file. Keep a confirmed overwrite intact until
// WebKit finishes, then replace it atomically on the same volume.
private struct PendingReplacement {
    let destination: URL
    let temporary: URL

    init(_ url: URL) {
        destination = url
        temporary = url.deletingLastPathComponent().appendingPathComponent(".stella-" + UUID().uuidString + ".part")
    }

    func finish() throws {
        if Darwin.rename(temporary.path, destination.path) != 0 {
            throw NSError(domain: NSPOSIXErrorDomain, code: Int(errno), userInfo: [NSFilePathErrorKey: destination.path])
        }
    }

    func discard() {
        // Only a private, incomplete download. Never remove the user's destination.
        _ = Darwin.unlink(temporary.path)
    }
}

@available(macOS 11.3, *)
final class LegalKBWindowController: NSObject, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    let window: NSWindow
    let webView: WKWebView

    private var selectionContextMonitor: Any?
    private var replayingContextClick = false
    private var selectionContextGeneration = 0
    private var backendTimer: Timer?
    private var isWaitingForBackend = false
    private var pendingMenuTarget: String?
    private var frontendMonitors: [DirectoryMonitor] = []
    private var frontendReloadWork: DispatchWorkItem?
    private let frontendPath = Bundle.main.object(forInfoDictionaryKey: "LegalKBFrontendPath") as? String
    private var frontendFingerprint: String?
    private var monitoringVerifiedFrontend = false
    // Keep the store alive until the asynchronous macOS consent callback
    // finishes.  The same APEX bundle identity is used by the calendar helper.
    private let calendarStore = EKEventStore()
    // LAContext 的验证是异步的。按 requestId 持有到回调结束，避免系统认证面板
    // 尚未完成时上下文被提前释放，导致网页一直停在“等待指纹验证”。
    private var activeBiometricContexts: [String: LAContext] = [:]
    private var activeDownloads: [ObjectIdentifier: WKDownload] = [:]
    private var downloadProgressObservations: [ObjectIdentifier: NSKeyValueObservation] = [:]
    private var replacements: [ObjectIdentifier: PendingReplacement] = [:]
    private var downloadMetadata: [ObjectIdentifier: [String: Any]] = [:]
    private var downloadLastProgress: [ObjectIdentifier: Date] = [:]
    private var webContentRecoveryTimes: [Date] = []
    private var isDockIconOverridden = false
    private var brandIconUpdateVersion = 0
    private var overlaySnapshotInFlight = false
    private lazy var overlayBlurContext = CIContext(options: [
        .useSoftwareRenderer: true,
        .cacheIntermediates: false,
    ])

    var automaticFrontendRefresh: Bool {
        get {
            if UserDefaults.standard.object(forKey: "AutomaticFrontendRefresh") == nil {
                return true
            }
            return UserDefaults.standard.bool(forKey: "AutomaticFrontendRefresh")
        }
        set {
            UserDefaults.standard.set(newValue, forKey: "AutomaticFrontendRefresh")
            NotificationCenter.default.post(name: .automaticFrontendRefreshChanged, object: nil)
        }
    }

    override init() {
        let configuration = WKWebViewConfiguration()
#if STELLA_SOURCE
        configuration.websiteDataStore = sourceIsSmokeTest() ? .nonPersistent() : .default()
#else
        configuration.websiteDataStore = .default()
#endif
        configuration.preferences.javaScriptCanOpenWindowsAutomatically = true
        configuration.applicationNameForUserAgent = "LegalKB-NativeShell"

        // 允许网页直接播放录音（无需额外用户手势）
        configuration.mediaTypesRequiringUserActionForPlayback = .init()

        // 启用 WKWebView 的 getUserMedia（私有开关，macOS 12 之前由它控制；
        // 新系统上由 UIDelegate 授权回调决定，设置此开关无副作用）
        let preferences = configuration.preferences
        let mediaDevicesSelector = NSSelectorFromString("_setMediaDevicesEnabled:")
        if preferences.responds(to: mediaDevicesSelector) {
            typealias Setter = @convention(c) (AnyObject, Selector, Bool) -> Void
            let setter = unsafeBitCast(preferences.method(for: mediaDevicesSelector), to: Setter.self)
            setter(preferences, mediaDevicesSelector, true)
        }

        webView = WKWebView(frame: .zero, configuration: configuration)
        window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1280, height: 820),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )

        super.init()

        configuration.userContentController.add(self, name: "biometric")
        configuration.userContentController.add(self, name: "clipboard")
        configuration.userContentController.add(self, name: "brandIcon")
        configuration.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: "overlayBackdrop")
        window.title = "Stella"
        window.minSize = NSSize(width: 960, height: 620)
        window.center()
#if STELLA_SOURCE
        if sourceIsSmokeTest() { window.isRestorable = false }
        else { window.setFrameAutosaveName("LegalKBMainWindow") }
#else
        window.setFrameAutosaveName("LegalKBMainWindow")
#endif
        window.delegate = self
        window.contentView = webView
        window.backgroundColor = NSColor(calibratedWhite: 0.97, alpha: 1)
        window.collectionBehavior.insert(.fullScreenPrimary)

        webView.navigationDelegate = self
        webView.uiDelegate = self
        // Document canvases own their zoom, never magnify the surrounding workspace.
        webView.allowsMagnification = false

        configureSelectionContextMenu()
#if STELLA_SOURCE
        if !sourceIsSmokeTest() { requestCalendarAccess() }
#else
        requestCalendarAccess()
#endif
#if STELLA_SOURCE
        if !sourceIsSmokeTest() { configureFrontendMonitor() }
#else
        configureFrontendMonitor()
#endif
        loadApplication()
    }

    // The application menu handles Command+R before WKWebView receives it.
    // Let a page binding take precedence, preserving reload when unbound.
    func performReloadShortcutOrReload() {
        let script = "typeof window.stellaHandleNativeReloadShortcut === 'function' && window.stellaHandleNativeReloadShortcut()"
        webView.evaluateJavaScript(script) { [weak self] result, _ in
            if (result as? Bool) != true { self?.reloadApplication() }
        }
    }

    /// Script-disabled mail frames cannot run WebKit document callbacks. A
    /// window-local context click invokes only our trusted loopback host menu.
    /// Unhandled clicks are replayed, preserving native/browser business menus.
    private func configureSelectionContextMenu() {
        selectionContextMonitor = NSEvent.addLocalMonitorForEvents(matching: [.rightMouseDown, .leftMouseDown]) { [weak self] event in
            guard let self = self, !self.replayingContextClick,
                  event.window === self.window,
                  event.type == .rightMouseDown || event.modifierFlags.contains(.control),
                  let url = self.webView.url,
                  ["localhost", "127.0.0.1"].contains(url.host ?? ""),
                  url.port == legalKBHomeURL.port else { return event }
            let point = self.webView.convert(event.locationInWindow, from: nil)
            let bounds = self.webView.bounds
            guard bounds.contains(point), bounds.width > 0, bounds.height > 0 else { return event }
            let x = (point.x - bounds.minX) / bounds.width
            let y = self.webView.isFlipped ? (point.y - bounds.minY) / bounds.height : (bounds.maxY - point.y) / bounds.height
            self.selectionContextGeneration += 1
            let generation = self.selectionContextGeneration
            var completed = false
            let replay = { [weak self] in
                guard let self = self, !completed, self.selectionContextGeneration == generation else { return }
                completed = true
                self.replayingContextClick = true
                NSApp.sendEvent(event)
                self.replayingContextClick = false
            }
            let timeout = DispatchWorkItem(block: replay)
            DispatchQueue.main.asyncAfter(deadline: .now() + 1, execute: timeout)
            let script = "typeof window.apexOpenSelectionMenuAtPoint === 'function' && window.apexOpenSelectionMenuAtPoint(\(x), \(y))"
            self.webView.evaluateJavaScript(script) { result, error in
                guard !completed, self.selectionContextGeneration == generation else { return }
                timeout.cancel()
                if error == nil, (result as? Bool) == true {
                    completed = true
                } else {
                    replay()
                }
            }
            return nil
        }
    }

    private func requestCalendarAccess() {
        let completion: @convention(block) (Bool, Error?) -> Void = { _, _ in }
        let fullAccessSelector = NSSelectorFromString("requestFullAccessToEventsWithCompletion:")
        if calendarStore.responds(to: fullAccessSelector), let implementation = calendarStore.method(for: fullAccessSelector) {
            typealias FullAccessRequest = @convention(c) (AnyObject, Selector, @escaping @convention(block) (Bool, Error?) -> Void) -> Void
            let request = unsafeBitCast(implementation, to: FullAccessRequest.self)
            request(calendarStore, fullAccessSelector, completion)
        } else {
            calendarStore.requestAccess(to: .event) { _, _ in }
        }
    }

    deinit {
        if let monitor = selectionContextMonitor { NSEvent.removeMonitor(monitor) }
        frontendReloadWork?.cancel()
        backendTimer?.invalidate()
    }

    func showWindow(enterFullScreen: Bool = true) {
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        guard enterFullScreen else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { [weak self] in
            guard let self = self, !self.window.styleMask.contains(.fullScreen) else { return }
            self.window.toggleFullScreen(nil)
        }
    }

    func loadApplication() {
        backendTimer?.invalidate()
        backendTimer = nil
        isWaitingForBackend = false
        loadFreshApplicationDocument(url: legalKBHomeURL)
    }

    func reloadApplication() {
        guard webView.url?.host == "localhost" || webView.url?.host == "127.0.0.1" else {
            loadApplication()
            return
        }
        let current = webView.url
        // A native navigation may skip JavaScript beforeunload entirely.
        let check = "typeof window.stellaPrepareEditorReload !== 'function' || window.stellaPrepareEditorReload()"
        webView.evaluateJavaScript(check) { [weak self] result, error in
            guard let self = self, self.webView.url == current else { return }
            guard error == nil, (result as? Bool) == true else {
                if let error = error { NSLog("Cannot check editor state before reload: %@", error.localizedDescription) }
                return
            }
            self.reloadCurrentDocument()
        }
    }

    private func reloadCurrentDocument() {
        var components = URLComponents(url: webView.url ?? legalKBHomeURL, resolvingAgainstBaseURL: false)
        var items = components?.queryItems ?? []
        items.removeAll { $0.name == "reload" }
        items.append(URLQueryItem(name: "reload", value: String(Int(Date().timeIntervalSince1970 * 1000))))
        components?.queryItems = items
        loadFreshApplicationDocument(url: components?.url ?? legalKBHomeURL)
    }

    private func loadFreshApplicationDocument(url: URL) {
        // Versioned assets retain their cache. HTML revalidates on navigation.
        // Cache/SW repair remains available from the existing web repair action.
        var request = URLRequest(url: url)
        request.cachePolicy = .reloadRevalidatingCacheData
        request.setValue("no-cache", forHTTPHeaderField: "Cache-Control")
        request.timeoutInterval = 15
        webView.load(request)
    }

    func toggleFullScreen() {
        window.toggleFullScreen(nil)
    }

    func toggleAutomaticFrontendRefresh() {
        automaticFrontendRefresh.toggle()
    }

    func applicationDidBecomeActive() {
        guard !checkVerifiedFrontend(), automaticFrontendRefresh else { return }
        let fingerprint = currentFrontendFingerprint()
        if let fingerprint = fingerprint, let previous = frontendFingerprint, fingerprint != previous {
            frontendFingerprint = fingerprint
            reloadApplication()
        }
    }

    func applicationDidResignActive() {
        // macOS owns presentation state while the app occupies a full-screen Space.
    }

    func openCourtOnlineService(recordID: Int? = nil) {
        showWindow()
        let value = recordID ?? 0
        webView.evaluateJavaScript("window.openCourtOnlineService && window.openCourtOnlineService(\(value))")
    }

    func openMenuTarget(_ target: String) {
        showWindow(enterFullScreen: false)
        pendingMenuTarget = target
        if !webView.isLoading { dispatchMenuTarget() }
    }

    private func dispatchMenuTarget() {
        guard let target = pendingMenuTarget, let url = webView.url,
              url.path == "/", let origin = biometricOrigin(url) else { return }
        pendingMenuTarget = nil
        // Reuse the workspace's allowlisted destinations without navigating away from open drafts.
        webView.callAsyncJavaScript("""
            if (location.origin !== origin || location.pathname !== '/') return;
            async function openDestination() {
                try {
                    if (target === 'case-home') return activateCaseHome();
                    if (target === 'case-lookup') return openCaseHomeLookup();
                    if (target === 'manual') return openUserManualFromSettings();
                    const links = await import(location.origin + '/static/user-manual-links.js?v=2026121501');
                    await links.openManualTarget(window, target);
                } catch (error) {
                    console.warn('Stella 菜单跳转失败', target, error);
                    showToast('暂时无法打开该功能，请检查本机服务后重试。', 'warning');
                }
            }
            if (typeof appStartupComplete !== 'undefined' && appStartupComplete) {
                await openDestination();
            } else {
                window.removeEventListener('apex:app-ready', window.stellaMenuOnReady);
                window.stellaMenuOnReady = openDestination;
                window.addEventListener('apex:app-ready', openDestination, { once: true });
            }
            """, arguments: ["target": target, "origin": origin], in: nil, in: .page) { result in
                if case .failure(let error) = result {
                    NSLog("Stella menu: %@", error.localizedDescription)
                    NSSound.beep()
                }
            }
    }

    func windowWillClose(_ notification: Notification) {
        // 后台法院同步启用时，关闭窗口只隐藏 APEX；菜单栏与系统通知仍可工作。
        window.orderOut(nil)
    }

    private func configureFrontendMonitor() {
        guard let path = frontendPath, !path.isEmpty, !checkVerifiedFrontend(),
              FileManager.default.fileExists(atPath: path) else { return }
        let watchedFiles = [
            "index.html",
            "style.css",
            "app.js",
            "search-shortcut.js",
            "case-manager.html",
            "case-manager-sw.js",
            "recording.html",
            "recording.js",
        ]
        frontendMonitors = watchedFiles.compactMap { filename in
            DirectoryMonitor(path: (path as NSString).appendingPathComponent(filename)) { [weak self] in
                self?.scheduleFrontendReload()
            }
        }
        frontendFingerprint = currentFrontendFingerprint()
    }

    // The private launcher atomically replaces active only after the new service
    // starts. Watch its parent so the descriptor survives successive replacements.
    @discardableResult
    private func checkVerifiedFrontend() -> Bool {
#if STELLA_SOURCE || STELLA_PUBLIC
        return false
#else
        guard let path = frontendPath, !path.isEmpty else { return false }
        let store = URL(fileURLWithPath: path, isDirectory: true)
            .deletingLastPathComponent().appendingPathComponent(".private/verified-service")
        let active = store.appendingPathComponent("active")
        if !monitoringVerifiedFrontend {
            guard FileManager.default.fileExists(atPath: active.path) else { return false }
            monitoringVerifiedFrontend = true
            frontendFingerprint = nil
            frontendMonitors = [DirectoryMonitor(path: store.path) { [weak self] in
                self?.checkVerifiedFrontend()
            }].compactMap { $0 }
        }
        // Never fall back to an unfinished working tree if a marker is unreadable.
        guard let release = try? String(contentsOf: active, encoding: .ascii),
              release.count == 18, release.hasPrefix("r-"), release.dropFirst(2).allSatisfy({ $0.isHexDigit }),
              let revision = try? String(contentsOf: store.appendingPathComponent(release)
                  .appendingPathComponent("frontend-revision"), encoding: .ascii),
              revision.count == 16, revision.allSatisfy({ $0.isHexDigit }) else { return true }
        let previous = frontendFingerprint
        frontendFingerprint = revision
        if let previous = previous, revision != previous, automaticFrontendRefresh, !isWaitingForBackend {
            reloadApplication()
        }
        return true
#endif
    }

    private func currentFrontendFingerprint() -> String? {
        guard let path = frontendPath else { return nil }
        let watchedFiles = ["index.html", "style.css", "app.js", "search-shortcut.js"]
        let parts = watchedFiles.compactMap { filename -> String? in
            let filePath = (path as NSString).appendingPathComponent(filename)
            guard let attrs = try? FileManager.default.attributesOfItem(atPath: filePath) else { return nil }
            let modified = (attrs[.modificationDate] as? Date)?.timeIntervalSince1970 ?? 0
            let size = (attrs[.size] as? NSNumber)?.int64Value ?? 0
            return "\(filename):\(modified):\(size)"
        }
        return parts.isEmpty ? nil : parts.joined(separator: "|")
    }

    private func scheduleFrontendReload() {
        frontendReloadWork?.cancel()
        let work = DispatchWorkItem { [weak self] in
            guard let self = self, !self.checkVerifiedFrontend() else { return }
            if self.automaticFrontendRefresh {
                self.frontendFingerprint = self.currentFrontendFingerprint()
                self.reloadApplication()
            }
            // Codex may atomically replace a file. Reopen the paths so monitoring
            // continues against the newly created file descriptors.
            self.configureFrontendMonitor()
        }
        frontendReloadWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.8, execute: work)
    }

    private func showWaitingForBackend() {
        guard !isWaitingForBackend else { return }
        isWaitingForBackend = true
        let html = """
        <!doctype html>
        <html lang="zh-CN">
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width,initial-scale=1">
        <style>
          *{box-sizing:border-box}html,body{height:100%;margin:0}
          body{display:grid;place-items:center;background:#f7f8fc;color:#334155;
               font-family:-apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif}
          main{text-align:center;transform:translateY(-3vh)}
          .mark{width:58px;height:58px;margin:0 auto 18px;display:grid;place-items:center;
                border-radius:17px;background:#fff;color:#8b1f1f;
                box-shadow:0 12px 34px rgba(15,23,42,.10)}
          h1{margin:0 0 9px;font-size:20px;font-weight:680;letter-spacing:.08em}
          p{margin:0;color:#94a3b8;font-size:13px}
          .dots::after{content:"";animation:dots 1.2s steps(4,end) infinite}
          @keyframes dots{0%{content:""}25%{content:"."}50%{content:".."}75%,100%{content:"..."}}
          @media(prefers-color-scheme:dark){body{background:#111720;color:#e5e7eb}.mark{background:#1b2431}}
        </style>
        <main>
          <div class="mark">
            <svg width="30" height="30" viewBox="0 0 30 30" fill="none" aria-hidden="true">
              <path d="M5 25h20M7.5 22h15M9 11.5v10.5M15 11.5v10.5M21 11.5v10.5M5.5 9.5h19L15 4 5.5 9.5Z"
                    stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>
            </svg>
          </div>
          <h1>Stella</h1>
          <p>正在连接本地服务<span class="dots"></span></p>
        </main>
        </html>
        """
        webView.loadHTMLString(html, baseURL: nil)
        startBackendProbe()
    }

    private func startBackendProbe() {
        backendTimer?.invalidate()
        backendTimer = Timer.scheduledTimer(withTimeInterval: 1.5, repeats: true) { [weak self] _ in
            self?.probeBackend()
        }
        probeBackend()
    }

    private func probeBackend() {
        var request = URLRequest(url: legalKBStatusURL)
        request.cachePolicy = .reloadIgnoringLocalCacheData
        request.timeoutInterval = 1.2
        URLSession.shared.dataTask(with: request) { [weak self] data, response, _ in
            guard let http = response as? HTTPURLResponse, http.statusCode == 200 else { return }
            guard let data = data,
                  let status = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  status["source_status"] as? String == "current",
                  status["restart_required"] as? Bool == false else { return }
            DispatchQueue.main.async {
                guard let self = self, self.isWaitingForBackend else { return }
                self.backendTimer?.invalidate()
                self.backendTimer = nil
                self.loadApplication()
            }
        }.resume()
    }

    private func isLocalApplicationURL(_ url: URL?) -> Bool {
        guard let url = url else { return false }
        if url.scheme == "about" || url.scheme == "data" || url.scheme == "blob" {
            return true
        }
        return url.host == "localhost" || url.host == "127.0.0.1"
    }

    private func biometricOrigin(_ url: URL?) -> String? {
        guard let url = url, url.scheme == "http", url.port == legalKBPort,
              let host = url.host, host == "localhost" || host == "127.0.0.1" else { return nil }
        return "http://\(host):\(legalKBPort)"
    }

    private func openExternalURLRequest(_ url: URL) -> Bool {
        guard url.scheme == "legalkb-external" else { return false }

        let components = URLComponents(url: url, resolvingAgainstBaseURL: false)
        guard
            let rawTarget = components?.queryItems?.first(where: { $0.name == "url" })?.value,
            let targetURL = URL(string: rawTarget),
            ["http", "https", "mailto"].contains(targetURL.scheme?.lowercased() ?? "")
        else {
            NSSound.beep()
            return true
        }

        NSWorkspace.shared.open(targetURL)
        return true
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        if let url = webView.url, (url.scheme == "http" || url.scheme == "https"),
           isLocalApplicationURL(url) {
#if STELLA_SOURCE
            if sourceIsSmokeTest(), url.scheme == legalKBHomeURL.scheme,
               url.host == legalKBHomeURL.host, url.port == legalKBPort, url.path == "/",
               let runtime = ProcessInfo.processInfo.environment["STELLA_SOURCE_RUNTIME"],
               let value = ProcessInfo.processInfo.environment["STELLA_SOURCE_TEST_WEBVIEW_TOKEN"],
               let token = UUID(uuidString: value) {
                // Confirm the actual local WebKit document, not a server-only probe.
                let check = "!!(document.getElementById('sidebar') && document.getElementById('tab-page-main'))"
                webView.evaluateJavaScript(check) { [weak self] result, error in
                    guard let self = self, error == nil, result as? Bool == true,
                          !self.window.isVisible, self.webView.url == url else { return }
                    let directory = URL(fileURLWithPath: runtime, isDirectory: true)
                    let id = token.uuidString.lowercased()
                    let ready = directory.appendingPathComponent("webview-ready-" + id)
                    let done = directory.appendingPathComponent("verify-complete-" + id)
                    do { try Data(id.utf8).write(to: ready, options: .withoutOverwriting) }
                    catch { return }
                    Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { timer in
                        guard FileManager.default.fileExists(atPath: done.path) else { return }
                        timer.invalidate()
                        sourceRequestUpdateTermination()
                    }
                }
            }
#endif
            isWaitingForBackend = false
            backendTimer?.invalidate()
            backendTimer = nil
            dispatchMenuTarget()
        }
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        let now = Date()
        webContentRecoveryTimes = webContentRecoveryTimes.filter { now.timeIntervalSince($0) < 60 }
        webContentRecoveryTimes.append(now)
        NSLog("APEX WebKit content process terminated; recovery attempt %d", webContentRecoveryTimes.count)

        // Tab state and drafts are continuously kept by the web app. Reload the
        // same local URL so a WebKit process failure does not close the App.
        if webContentRecoveryTimes.count <= 3 {
            let recoveryURL = isLocalApplicationURL(webView.url) ? (webView.url ?? legalKBHomeURL) : legalKBHomeURL
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { [weak self] in
                self?.loadFreshApplicationDocument(url: recoveryURL)
            }
            return
        }

        let alert = NSAlert()
        alert.alertStyle = .warning
        alert.messageText = "页面进程反复中断"
        alert.informativeText = "Stella 已保留本地状态。请先重新载入；如果仍然出现，可完全退出后再次打开。"
        alert.addButton(withTitle: "重新载入")
        alert.addButton(withTitle: "稍后处理")
        alert.beginSheetModal(for: window) { [weak self] response in
            guard response == .alertFirstButtonReturn else { return }
            self?.webContentRecoveryTimes.removeAll()
            self?.loadApplication()
        }
    }

    // 媒体捕获授权：旧版 macOS 11.3 SDK 没有 WKMediaCaptureType /
    // WKPermissionDecision 类型，这里用 @objc 选择器在运行时注册
    // macOS 12+ 的授权回调，WebKit 通过 respondsToSelector 找到它。
    // WKPermissionDecision: 0 = prompt, 1 = grant, 2 = deny
    // WKMediaCaptureType:   1 = camera, 2 = microphone
    @objc(webView:requestMediaCapturePermissionFor:initiatedByFrame:type:decisionHandler:)
    func webViewMediaCapturePermission(_ webView: WKWebView,
                                       origin: AnyObject,
                                       frame: AnyObject,
                                       type: Int,
                                       decisionHandler: @escaping @convention(block) (Int) -> Void) {
        decisionHandler((type & 2) != 0 ? 1 : 2)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        let code = (error as NSError).code
        if code == NSURLErrorCannotConnectToHost ||
            code == NSURLErrorTimedOut ||
            code == NSURLErrorNetworkConnectionLost {
            showWaitingForBackend()
        }
    }

    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationAction: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        guard let url = navigationAction.request.url else {
            decisionHandler(.cancel)
            return
        }

        if openExternalURLRequest(url) {
            decisionHandler(.cancel)
            return
        }

        if isLocalApplicationURL(url) {
            if navigationAction.targetFrame == nil {
                webView.load(navigationAction.request)
                decisionHandler(.cancel)
            } else {
                decisionHandler(.allow)
            }
            return
        }

        if url.scheme == "http" || url.scheme == "https" || url.scheme == "mailto" {
            NSWorkspace.shared.open(url)
            decisionHandler(.cancel)
            return
        }

        decisionHandler(.allow)
    }

    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationResponse: WKNavigationResponse,
        decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void
    ) {
        let response = navigationResponse.response
        if navigationResponse.isForMainFrame,
           isLocalApplicationURL(response.url),
           let http = response as? HTTPURLResponse,
           http.statusCode == 503 {
            decisionHandler(.cancel)
            DispatchQueue.main.async { [weak self] in
                self?.showWaitingForBackend()
            }
            return
        }
        let disposition = (response as? HTTPURLResponse)?
            .value(forHTTPHeaderField: "Content-Disposition")?
            .lowercased() ?? ""
        if disposition.contains("attachment") || !navigationResponse.canShowMIMEType {
            decisionHandler(.download)
        } else {
            decisionHandler(.allow)
        }
    }

    func webView(
        _ webView: WKWebView,
        navigationAction: WKNavigationAction,
        didBecome download: WKDownload
    ) {
        retainAndConfigure(download)
    }

    func webView(
        _ webView: WKWebView,
        navigationResponse: WKNavigationResponse,
        didBecome download: WKDownload
    ) {
        retainAndConfigure(download)
    }

    private func retainAndConfigure(_ download: WKDownload) {
        activeDownloads[ObjectIdentifier(download)] = download
        download.delegate = self
        let key = ObjectIdentifier(download)
        downloadMetadata[key] = ["id": UUID().uuidString, "url": download.originalRequest?.url?.absoluteString ?? ""]
        downloadProgressObservations[key] = download.progress.observe(\.completedUnitCount, options: [.new]) { [weak self, weak download] _, _ in
            DispatchQueue.main.async {
                guard let self = self, let download = download else { return }
                if let last = self.downloadLastProgress[key], Date().timeIntervalSince(last) < 0.4 { return }
                self.downloadLastProgress[key] = Date()
                self.emitDownloadProgress(download, status: "downloading")
            }
        }
    }

    private func emitDownloadProgress(_ download: WKDownload, status: String, error: String = "") {
        let key = ObjectIdentifier(download)
        guard var payload = downloadMetadata[key], payload["name"] != nil else { return }
        payload["status"] = status
        payload["received_bytes"] = max(0, download.progress.completedUnitCount)
        payload["total_bytes"] = max(0, download.progress.totalUnitCount)
        payload["error"] = error
        guard let data = try? JSONSerialization.data(withJSONObject: payload), let json = String(data: data, encoding: .utf8) else { return }
        // Route only to the same-origin frame that created this staged artifact.
        let script = """
        (() => { const event = \(json); const candidates = [window];
          for (let i=0;i<window.frames.length;i++) { try { if(window.frames[i].location.origin===location.origin)candidates.push(window.frames[i]); } catch(_) {} }
          const owner = candidates.find(w=>w.ApexDownloads?.nativeMatches(event)) || candidates.find(w=>w.ApexDownloads && (event.record_id || event.url.includes('/court-online/downloads/')));
          if(owner) { const id=owner.ApexDownloads.nativeRecord(event); owner.ApexDownloads.nativeEvent(event); return id; } return '';
        })();
        """
        webView.evaluateJavaScript(script) { [weak self] result, _ in
            guard let identity = result as? String, !identity.isEmpty, self?.downloadMetadata[key] != nil else { return }
            self?.downloadMetadata[key]?["record_id"] = identity
        }
    }

    private func releaseDownload(_ download: WKDownload) {
        let key = ObjectIdentifier(download)
        downloadProgressObservations.removeValue(forKey: key)?.invalidate()
        replacements.removeValue(forKey: key)?.discard()
        downloadMetadata.removeValue(forKey: key)
        downloadLastProgress.removeValue(forKey: key)
        activeDownloads.removeValue(forKey: key)
    }

    func download(
        _ download: WKDownload,
        decideDestinationUsing response: URLResponse,
        suggestedFilename: String,
        completionHandler: @escaping (URL?) -> Void
    ) {
        let key = ObjectIdentifier(download)
        downloadMetadata[key]?["name"] = suggestedFilename
        emitDownloadProgress(download, status: "preparing")
        let panel = NSSavePanel()
        // A prior case folder may still be remembered by the system save panel.
        if let http = response as? HTTPURLResponse,
           http.value(forHTTPHeaderField: "X-Stella-Save-Directory") == "downloads" {
            panel.directoryURL = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first
        }
        panel.nameFieldStringValue = suggestedFilename
        panel.canCreateDirectories = true
        panel.beginSheetModal(for: window) { result in
            guard result == .OK, let url = panel.url else {
                completionHandler(nil)
                return
            }
            if FileManager.default.fileExists(atPath: url.path) {
                self.replacements[key] = PendingReplacement(url)
            }
            self.downloadMetadata[key]?["path"] = url.path
            self.emitDownloadProgress(download, status: "downloading")
            completionHandler(self.replacements[key]?.temporary ?? url)
        }
    }

    func downloadDidFinish(_ download: WKDownload) {
        let key = ObjectIdentifier(download)
        if let pending = replacements[key] {
            do {
                try pending.finish()
                replacements.removeValue(forKey: key)
            } catch {
                self.download(download, didFailWithError: error, resumeData: nil)
                return
            }
        }
        emitDownloadProgress(download, status: "completed")
        releaseDownload(download)
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        emitDownloadProgress(download, status: "failed", error: error.localizedDescription)
        releaseDownload(download)
        let alert = NSAlert(error: error)
        alert.messageText = "下载没有完成"
        alert.beginSheetModal(for: window)
    }

    func webView(
        _ webView: WKWebView,
        runJavaScriptAlertPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping () -> Void
    ) {
        let alert = NSAlert()
        alert.messageText = "Stella"
        alert.informativeText = message
        alert.alertStyle = .informational
        alert.addButton(withTitle: "确定")
        alert.beginSheetModal(for: window) { _ in
            completionHandler()
        }
    }

    func webView(
        _ webView: WKWebView,
        runJavaScriptConfirmPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping (Bool) -> Void
    ) {
        let alert = NSAlert()
        alert.messageText = "请确认"
        alert.informativeText = message
        alert.alertStyle = .warning
        alert.addButton(withTitle: "确认")
        alert.addButton(withTitle: "取消")
        alert.beginSheetModal(for: window) { response in
            completionHandler(response == .alertFirstButtonReturn)
        }
    }

    func webView(
        _ webView: WKWebView,
        runJavaScriptTextInputPanelWithPrompt prompt: String,
        defaultText: String?,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping (String?) -> Void
    ) {
        let input = NSTextField(frame: NSRect(x: 0, y: 0, width: 360, height: 24))
        input.stringValue = defaultText ?? ""

        let alert = NSAlert()
        alert.messageText = "请输入"
        alert.informativeText = prompt
        alert.alertStyle = .informational
        alert.accessoryView = input
        alert.addButton(withTitle: "确定")
        alert.addButton(withTitle: "取消")
        alert.beginSheetModal(for: window) { response in
            completionHandler(response == .alertFirstButtonReturn ? input.stringValue : nil)
        }
    }

    func webView(
        _ webView: WKWebView,
        runOpenPanelWith parameters: WKOpenPanelParameters,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping ([URL]?) -> Void
    ) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = false
        panel.canChooseFiles = true
        panel.beginSheetModal(for: window) { result in
            completionHandler(result == .OK ? panel.urls : nil)
        }
    }

    func webView(
        _ webView: WKWebView,
        createWebViewWith configuration: WKWebViewConfiguration,
        for navigationAction: WKNavigationAction,
        windowFeatures: WKWindowFeatures
    ) -> WKWebView? {
        guard let url = navigationAction.request.url else { return nil }
        if isLocalApplicationURL(url) {
            webView.load(navigationAction.request)
        } else {
            NSWorkspace.shared.open(url)
        }
        return nil
    }
}

@available(macOS 11.3, *)
extension LegalKBWindowController: WKScriptMessageHandlerWithReply {
    func userContentController(
        _ userContentController: WKUserContentController,
        didReceive message: WKScriptMessage,
        replyHandler: @escaping (Any?, String?) -> Void
    ) {
        let bounds = webView.bounds
        let origin = message.frameInfo.securityOrigin
        guard message.name == "overlayBackdrop",
              origin.protocol == legalKBHomeURL.scheme, origin.host == legalKBHomeURL.host,
              legalKBHomeURL.port == origin.port,
              let sourceURL = message.frameInfo.request.url,
              sourceURL.scheme == legalKBHomeURL.scheme, sourceURL.path != "/api/proxy",
              let url = webView.url,
              url.scheme == legalKBHomeURL.scheme, url.host == legalKBHomeURL.host,
              url.port == legalKBHomeURL.port, url.path == "/",
              !NSWorkspace.shared.accessibilityDisplayShouldReduceTransparency,
              !overlaySnapshotInFlight, !bounds.isEmpty,
              let region = message.body as? [String: Double],
              let x = region["x"], let y = region["y"],
              let width = region["width"], let height = region["height"],
              let blur = region["blur"], (0...0.5).contains(blur),
              (0...1).contains(x), (0...1).contains(y),
              (0.01...1).contains(width), (0.01...1).contains(height) else {
            replyHandler(NSNull(), nil)
            return
        }

        let rect = CGRect(x: bounds.minX + CGFloat(x) * bounds.width, y: bounds.minY + CGFloat(y) * bounds.height,
                          width: CGFloat(width) * bounds.width, height: CGFloat(height) * bounds.height).intersection(bounds)
        guard !rect.isEmpty else {
            replyHandler(NSNull(), nil)
            return
        }
        overlaySnapshotInFlight = true
        let snapshot = WKSnapshotConfiguration()
        snapshot.rect = rect
        // Use the last presented frame so opening a mask does not flush the
        // dashboard, scrolling content, and embedded pages into a new frame.
        snapshot.afterScreenUpdates = false
        // Bound both dimensions before capturing. WebKit may return Retina pixels.
        snapshot.snapshotWidth = NSNumber(value: Double(min(rect.width, 192 * min(1, rect.width / rect.height))))
        webView.takeSnapshot(with: snapshot) { [weak self] image, _ in
            guard let self = self else {
                replyHandler(NSNull(), nil)
                return
            }
            defer { self.overlaySnapshotInFlight = false }
            guard self.webView.url == url, self.webView.bounds == bounds,
                  let colorSpace = CGColorSpace(name: CGColorSpace.sRGB),
                  let raster = image?.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
                replyHandler(NSNull(), nil)
                return
            }
            let input = CIImage(cgImage: raster)
            let radius = max(blur, Double(8 / rect.width)) * Double(input.extent.width)
            let blurred = input.clampedToExtent()
                .applyingGaussianBlur(sigma: radius)
                .cropped(to: input.extent)
            guard let bytes = self.overlayBlurContext.jpegRepresentation(
                of: blurred, colorSpace: colorSpace, options: [:]
            ) else {
                replyHandler(NSNull(), nil)
                return
            }
            replyHandler("data:image/jpeg;base64," + bytes.base64EncodedString(), nil)
        }
    }
}

@available(macOS 11.3, *)
extension LegalKBWindowController: WKScriptMessageHandler {
    func userContentController(
        _ userContentController: WKUserContentController,
        didReceive message: WKScriptMessage
    ) {
        guard let body = message.body as? [String: Any] else { return }
        if message.name == "brandIcon" {
            guard message.frameInfo.isMainFrame, isLocalApplicationURL(webView.url) else { return }
            updateBrandDockIcon(body["logo"] as? String ?? "")
            return
        }
        guard message.name == "biometric" else {
            guard message.name == "clipboard" else { return }
            let action = body["action"] as? String ?? ""
            let requestId = body["requestId"] as? String ?? ""
            handleClipboardRequest(action: action, requestId: requestId, body: body)
            return
        }
        let action = body["action"] as? String ?? ""
        let requestId = body["requestId"] as? String ?? ""
        let frame = message.frameInfo
        guard let origin = biometricOrigin(frame.request.url), origin == biometricOrigin(webView.url),
              frame.securityOrigin.host == frame.request.url?.host else { return }
        handleBiometricRequest(action: action, requestId: requestId) { [weak self] payload in
            self?.replyBiometric(frame: frame, origin: origin, requestId: requestId, payload: payload)
        }
    }

    private func updateBrandDockIcon(_ dataURL: String) {
        brandIconUpdateVersion += 1
        let version = brandIconUpdateVersion
        guard !dataURL.isEmpty else {
            restoreBundledDockIcon()
            return
        }
        guard dataURL.count < 3_000_000,
              let comma = dataURL.firstIndex(of: ","),
              ["data:image/png;base64", "data:image/webp;base64"].contains(String(dataURL[..<comma]).lowercased()),
              let data = Data(base64Encoded: String(dataURL[dataURL.index(after: comma)...])),
              let source = NSImage(data: data), source.size.width > 0, source.size.height > 0 else { return }

        // Reuse the packaged icns for the Stella artwork, including copies
        // that were saved with different PNG compression or color metadata.
        // A newly drawn NSImage can have a different Dock footprint and mask.
        if let path = Bundle.main.path(forResource: "StellaBrand", ofType: "png"),
           let packagedLogo = try? Data(contentsOf: URL(fileURLWithPath: path)),
           (data == packagedLogo || matchesBundledBrand(source, at: path)) {
            restoreBundledDockIcon()
            return
        }

        guard let bitmap = NSBitmapImageRep(
            bitmapDataPlanes: nil,
            pixelsWide: 1024,
            pixelsHigh: 1024,
            bitsPerSample: 8,
            samplesPerPixel: 4,
            hasAlpha: true,
            isPlanar: false,
            colorSpaceName: .deviceRGB,
            bytesPerRow: 0,
            bitsPerPixel: 0
        ), let context = NSGraphicsContext(bitmapImageRep: bitmap) else { return }

        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = context
        context.imageInterpolation = .high
        let tile = NSRect(x: 36, y: 36, width: 952, height: 952)
        let shadow = NSShadow()
        shadow.shadowBlurRadius = 18
        shadow.shadowOffset = NSSize(width: 0, height: -7)
        shadow.shadowColor = NSColor.black.withAlphaComponent(0.16)
        shadow.set()
        NSColor.white.setFill()
        NSBezierPath(roundedRect: tile, xRadius: 206, yRadius: 206).fill()
        shadow.shadowColor = .clear
        shadow.set()
        let scale = min(1024 / source.size.width, 1024 / source.size.height)
        let width = source.size.width * scale
        let height = source.size.height * scale
        source.draw(in: NSRect(x: (1024 - width) / 2, y: (1024 - height) / 2, width: width, height: height))
        NSGraphicsContext.restoreGraphicsState()
        guard let canvas = bitmap.representation(using: .png, properties: [:]) else { return }
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let iconData = self?.makeDockIcon(from: canvas)
            DispatchQueue.main.async { [weak self] in
                guard let self = self, self.brandIconUpdateVersion == version,
                      let iconData = iconData,
                      let icon = NSImage(data: iconData) else { return }
                NSApp.applicationIconImage = icon
                self.isDockIconOverridden = true
            }
        }
    }

    private func makeDockIcon(from canvas: Data) -> Data? {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("stella-dock-\(UUID().uuidString)", isDirectory: true)
        let iconset = root.appendingPathComponent("AppIcon.iconset", isDirectory: true)
        let source = root.appendingPathComponent("canvas.png")
        let output = root.appendingPathComponent("AppIcon.icns")
        defer { try? FileManager.default.removeItem(at: root) }

        do {
            try FileManager.default.createDirectory(at: iconset, withIntermediateDirectories: true)
            try canvas.write(to: source)
            for (name, side) in [
                ("icon_16x16.png", 16), ("icon_16x16@2x.png", 32),
                ("icon_32x32.png", 32), ("icon_32x32@2x.png", 64),
                ("icon_128x128.png", 128), ("icon_128x128@2x.png", 256),
                ("icon_256x256.png", 256), ("icon_256x256@2x.png", 512),
                ("icon_512x512.png", 512)
            ] {
                let resize = Process()
                resize.executableURL = URL(fileURLWithPath: "/usr/bin/sips")
                resize.arguments = ["-z", String(side), String(side), source.path,
                                    "--out", iconset.appendingPathComponent(name).path]
                resize.standardOutput = FileHandle.nullDevice
                resize.standardError = FileHandle.nullDevice
                try resize.run()
                resize.waitUntilExit()
                guard resize.terminationStatus == 0 else { return nil }
            }
            try canvas.write(to: iconset.appendingPathComponent("icon_512x512@2x.png"))
            let package = Process()
            package.executableURL = URL(fileURLWithPath: "/usr/bin/iconutil")
            package.arguments = ["-c", "icns", iconset.path, "-o", output.path]
            package.standardOutput = FileHandle.nullDevice
            package.standardError = FileHandle.nullDevice
            try package.run()
            package.waitUntilExit()
            guard package.terminationStatus == 0 else { return nil }
            return try Data(contentsOf: output)
        } catch {
            return nil
        }
    }

    private func matchesBundledBrand(_ source: NSImage, at path: String) -> Bool {
        guard let bundled = NSImage(contentsOfFile: path) else { return false }

        func pixels(for image: NSImage) -> [UInt8]? {
            let side = 256
            guard let bitmap = NSBitmapImageRep(
                bitmapDataPlanes: nil,
                pixelsWide: side,
                pixelsHigh: side,
                bitsPerSample: 8,
                samplesPerPixel: 4,
                hasAlpha: true,
                isPlanar: false,
                colorSpaceName: .deviceRGB,
                bytesPerRow: 0,
                bitsPerPixel: 0
            ), let context = NSGraphicsContext(bitmapImageRep: bitmap),
               let bytes = bitmap.bitmapData else { return nil }
            memset(bytes, 0, bitmap.bytesPerRow * side)
            NSGraphicsContext.saveGraphicsState()
            NSGraphicsContext.current = context
            context.imageInterpolation = .high
            let scale = min(CGFloat(side) / image.size.width, CGFloat(side) / image.size.height)
            image.draw(in: NSRect(
                x: (CGFloat(side) - image.size.width * scale) / 2,
                y: (CGFloat(side) - image.size.height * scale) / 2,
                width: image.size.width * scale,
                height: image.size.height * scale
            ))
            NSGraphicsContext.restoreGraphicsState()
            return Array(UnsafeBufferPointer(start: bytes, count: bitmap.bytesPerRow * side))
        }

        guard let sourcePixels = pixels(for: source),
              let bundledPixels = pixels(for: bundled),
              sourcePixels.count == bundledPixels.count else { return false }
        return zip(sourcePixels, bundledPixels).allSatisfy { abs(Int($0) - Int($1)) <= 2 }
    }

    private func restoreBundledDockIcon() {
        // On first launch the system is already showing AppIcon.icns. Leave
        // that instance untouched so the open and closed Dock states agree.
        guard isDockIconOverridden else { return }
        if let path = Bundle.main.path(forResource: "AppIcon", ofType: "icns"),
           let icon = NSImage(contentsOfFile: path) {
            NSApp.applicationIconImage = icon
            isDockIconOverridden = false
        }
    }

    private func handleBiometricRequest(action: String, requestId: String, reply: @escaping ([String: Any]) -> Void) {
        let context = LAContext()
        context.localizedCancelTitle = "取消"
        var error: NSError?
        let available = context.canEvaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, error: &error)
        if action == "available" {
            reply(["available": available, "error": error?.localizedDescription ?? ""])
            return
        }
        guard action == "verify" || action == "enroll" || action == "login" else {
            reply(["ok": false, "error": "未知的指纹操作"])
            return
        }
        guard available else {
            reply(["ok": false, "error": error?.localizedDescription ?? "本机未开启或未录入指纹，请使用密码验证"])
            return
        }
        activeBiometricContexts[requestId] = context
        context.evaluatePolicy(
            .deviceOwnerAuthenticationWithBiometrics,
            localizedReason: action == "login" ? "验证指纹以登录 Stella" : "验证指纹以管理个人中心"
        ) { [weak self] success, evalError in
            guard let self = self else { return }
            DispatchQueue.main.async {
                self.activeBiometricContexts.removeValue(forKey: requestId)
            }
            guard success else {
                reply(["ok": false, "error": evalError?.localizedDescription ?? "指纹验证未通过"])
                return
            }
            self.exchangeBiometricSession(action: action, reply: reply)
        }
    }

    /// Touch ID 通过后签署一次性挑战。共享密钥留在本机文件中。
    private func exchangeBiometricSession(action: String, reply: @escaping ([String: Any]) -> Void) {
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self = self else { return }
            let login = action == "login"
            do {
                let challengePayload = try self.syncJSONRequest(
                    url: login ? loginBiometricChallengeURL : biometricChallengeURL,
                    method: "GET", body: nil
                )
                guard let challenge = challengePayload["challenge"] as? String, !challenge.isEmpty,
                      let proof = biometricProof(challenge: challenge, purpose: login ? "login" : "personal-center:\(action)") else {
                    reply(["ok": false, "error": "本机 Touch ID 桥接不可用，请使用密码验证"])
                    return
                }
                let result = try self.syncJSONRequest(
                    url: login ? loginBiometricCompleteURL : biometricCompleteURL,
                    method: "POST", body: ["challenge": challenge, "proof": proof, "action": action]
                )
                reply(result)
            } catch {
                reply(["ok": false, "error": "无法验证 Touch ID：\(error.localizedDescription)"])
            }
        }
    }

    private func syncJSONRequest(url: URL, method: String, body: [String: Any]?) throws -> [String: Any] {
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.timeoutInterval = 10
        request.cachePolicy = .reloadIgnoringLocalCacheData
        if let body = body {
            request.httpBody = try JSONSerialization.data(withJSONObject: body, options: [])
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        var result: Result<[String: Any], Error>?
        let semaphore = DispatchSemaphore(value: 0)
        let session = URLSession(configuration: .ephemeral, delegate: BiometricURLDelegate(), delegateQueue: nil)
        defer { session.finishTasksAndInvalidate() }
        let task = session.dataTask(with: request) { data, response, error in
            defer { semaphore.signal() }
            if let error = error {
                result = .failure(error)
                return
            }
            guard let data = data,
                  let payload = (try? JSONSerialization.jsonObject(with: data, options: [])) as? [String: Any] else {
                result = .failure(NSError(
                    domain: "LegalKBBiometric",
                    code: -1,
                    userInfo: [NSLocalizedDescriptionKey: "本地服务返回格式无法识别"]
                ))
                return
            }
            if let http = response as? HTTPURLResponse, !(200..<300).contains(http.statusCode) {
                let detail = payload["detail"] as? String ?? "请求失败"
                result = .failure(NSError(
                    domain: "LegalKBBiometric",
                    code: http.statusCode,
                    userInfo: [NSLocalizedDescriptionKey: detail]
                ))
                return
            }
            result = .success(payload)
        }
        task.resume()
        guard semaphore.wait(timeout: .now() + 12) == .success, let result = result else {
            task.cancel()
            throw NSError(
                domain: "LegalKBBiometric",
                code: -2,
                userInfo: [NSLocalizedDescriptionKey: "本地服务响应超时"]
            )
        }
        switch result {
        case .success(let payload):
            return payload
        case .failure(let error):
            throw error
        }
    }

    // 系统剪贴板文件互通：前端在案件文件页按 ⌘C/⌘V 时，
    // 读取或写入 NSPasteboard 中的文件路径，实现与访达之间的复制粘贴。
    private func handleClipboardRequest(action: String, requestId: String, body: [String: Any]) {
        switch action {
        case "readFiles":
            replyClipboard(requestId: requestId, payload: clipboardFilePaths())
        case "writeFiles":
            let paths = (body["paths"] as? [String]) ?? []
            let ok = writeFilePathsToClipboard(paths)
            replyClipboard(requestId: requestId, payload: ["ok": ok, "count": paths.count])
        default:
            replyClipboard(requestId: requestId, payload: ["ok": false, "error": "未知的剪贴板操作"])
        }
    }

    /// 读取系统剪贴板中的文件路径（访达或其它文件管理器复制后写入）。
    private func clipboardFilePaths() -> [String: Any] {
        let pasteboard = NSPasteboard.general
        var paths: [String] = []

        // readObjects 是 AppKit 读取文件列表的标准方式，可一次取回全部文件，
        // 兼容访达写入的 public.file-url / NSFilenamesPboardType 格式。
        if let urls = pasteboard.readObjects(
            forClasses: [NSURL.self],
            options: [.urlReadingFileURLsOnly: true]
        ) as? [URL] {
            paths = urls.map { $0.path }
        }

        // 兜底：手动解析原始剪贴板数据（部分第三方应用格式 readObjects 读不到）。
        if paths.isEmpty {
            let fileURLType = NSPasteboard.PasteboardType("public.file-url")
            if let strings = pasteboard.propertyList(forType: fileURLType) as? [String] {
                paths = strings.compactMap { URL(string: $0)?.path }
            } else if let single = pasteboard.propertyList(forType: fileURLType) as? String {
                paths = single.split(separator: "\n").compactMap { URL(string: String($0))?.path }
            } else if let dataArray = pasteboard.propertyList(forType: fileURLType) as? [Data] {
                for data in dataArray {
                    var bytes = [UInt8](data)
                    while let last = bytes.last, last == 0 { bytes.removeLast() }
                    if let text = String(bytes: bytes, encoding: .utf8),
                       let url = URL(string: text) {
                        paths.append(url.path)
                    }
                }
            }
        }

        // 部分应用只写 NSFilenamesPboardType。
        if paths.isEmpty {
            let filenamesType = NSPasteboard.PasteboardType("NSFilenamesPboardType")
            if let names = pasteboard.propertyList(forType: filenamesType) as? [String] {
                paths = names
            }
        }

        // 拖放承诺文件（某些场景延迟提供内容）仅保留其 URL。
        if paths.isEmpty {
            let promisedType = NSPasteboard.PasteboardType("com.apple.pasteboard.promised-file-url")
            if let names = pasteboard.propertyList(forType: promisedType) as? [String] {
                paths = names.compactMap { URL(string: $0)?.path }
            }
        }

        // 只保留本机真实存在的路径，避免把纯文本粘贴当成文件。
        let fileManager = FileManager.default
        return ["ok": true, "paths": paths.filter { fileManager.fileExists(atPath: $0) }]
    }

    /// 把案件文件路径写入系统剪贴板，访达可以直接粘贴。
    private func writeFilePathsToClipboard(_ paths: [String]) -> Bool {
        let valid = paths.filter { !$0.isEmpty }
        guard !valid.isEmpty else { return false }
        let urls = valid.map { URL(fileURLWithPath: $0) }
        let pasteboard = NSPasteboard.general
        pasteboard.clearContents()
        return pasteboard.writeObjects(urls as [NSURL])
    }

    private func replyClipboard(requestId: String, payload: [String: Any]) {
        DispatchQueue.main.async { [weak self] in
            guard let self = self else { return }
            guard
                let data = try? JSONSerialization.data(withJSONObject: [requestId, payload], options: []),
                let args = String(data: data, encoding: .utf8)
            else { return }
            // 案件文件页运行在顶层窗口的 iframe 中，必须遍历并投递给每个子 frame。
            let script = """
            (function () {
              var args = \(args);
              if (typeof window.__cfClipboardReply === 'function') { window.__cfClipboardReply(args[0], args[1]); }
              var message = { type: 'cfClipboardReply', requestId: args[0], payload: args[1] };
              function notifyChildren(parentWindow) {
                var count = 0;
                try { count = parentWindow.frames.length; } catch (e) { return; }
                for (var i = 0; i < count; i++) {
                  var child = parentWindow.frames[i];
                  try { child.postMessage(message, '*'); } catch (e) {}
                  try { notifyChildren(child); } catch (e) {}
                }
              }
              notifyChildren(window);
            })();
            """
            self.webView.evaluateJavaScript(script, completionHandler: nil)
        }
    }

    private func replyBiometric(frame: WKFrameInfo, origin: String, requestId: String, payload: [String: Any]) {
        DispatchQueue.main.async { [weak self] in
            guard let self = self, self.biometricOrigin(self.webView.url) == origin else { return }
            self.webView.callAsyncJavaScript("""
                if (window.location.origin !== origin) return;
                window.__pcBiometricReply?.(requestId, payload);
                window.__pcSettingsBiometricReply?.(requestId, payload);
                """, arguments: ["origin": origin, "requestId": requestId, "payload": payload],
                in: frame, in: .page, completionHandler: nil)
        }
    }

}

extension Notification.Name {
    static let automaticFrontendRefreshChanged = Notification.Name("LegalKBAutomaticFrontendRefreshChanged")
}

@available(macOS 11.3, *)
final class AppDelegate: NSObject, NSApplicationDelegate, UNUserNotificationCenterDelegate {
    private var controller: LegalKBWindowController?
    private var autoRefreshMenuItem: NSMenuItem?
    private var statusItem: NSStatusItem?
    private var courtTimer: Timer?
    private var knownCourtRecordIDs: Set<Int> = []
    private var hasPrimedCourtRecords = false

    func applicationDidFinishLaunching(_ notification: Notification) {
#if STELLA_PUBLIC
        PublicDistribution.shared.start { [weak self] success in
            guard let self = self else { return }
            if success { self.finishLaunching() }
            else {
                let alert = NSAlert()
                alert.messageText = "Stella 启动未完成"
                alert.informativeText = "请确认没有其他 Stella 公开版正在运行。详细信息保存在本地数据目录的 server.log 中。"
                alert.runModal()
                NSApp.terminate(nil)
            }
        }
#elseif STELLA_SOURCE
        SourceDistribution.shared.start { [weak self] success in
            if success { self?.finishLaunching() }
            else if sourceIsSmokeTest() {
                // The updater owns failure reporting and uses a temporary port.
                sourceRequestUpdateTermination()
            } else {
                let alert = NSAlert()
                alert.messageText = "Stella 源码版启动未完成"
                alert.informativeText = "请检查端口 18866 和本地源码版日志。现有资料不会被覆盖。"
                alert.runModal()
                Timer.scheduledTimer(withTimeInterval: 0.01, repeats: false) { _ in NSApp.terminate(nil) }
            }
        }
#else
        finishLaunching()
#endif
    }

    private func finishLaunching() {
        ApplicationUpdates.shared.start()
        controller = LegalKBWindowController()
#if STELLA_SOURCE
        if sourceIsSmokeTest(),
           let text = ProcessInfo.processInfo.environment["STELLA_SOURCE_TEST_AUTO_QUIT"],
           let seconds = Double(text) {
            Timer.scheduledTimer(withTimeInterval: seconds, repeats: false) { _ in
                if ProcessInfo.processInfo.environment["STELLA_SOURCE_TEST_UPDATE_QUIT"] == "1" {
                    DispatchQueue.main.async { sourceRequestUpdateTermination() }
                } else {
                    NSApp.terminate(nil)
                }
            }
            return
        }
#endif
        buildMainMenu()
        buildStatusItem()
        configureCourtNotifications()
        controller?.showWindow()
        NotificationCenter.default.addObserver(
            self,
            selector: #selector(syncAutoRefreshMenuItem),
            name: .automaticFrontendRefreshChanged,
            object: nil
        )
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
#if STELLA_PUBLIC
        return PublicDistribution.shared.terminate(sender)
#elseif STELLA_SOURCE
        return SourceDistribution.shared.terminate(sender)
#else
        return .terminateNow
#endif
    }

    func applicationWillTerminate(_ notification: Notification) {
        courtTimer?.invalidate()
    }

    func applicationDidBecomeActive(_ notification: Notification) {
        controller?.applicationDidBecomeActive()
    }

    func applicationDidResignActive(_ notification: Notification) {
        controller?.applicationDidResignActive()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        return false
    }

    private func statusBrandImage() -> NSImage? {
        // Pixel bounds of the final letter and its orbit in the bundled 1254 × 1254 wordmark.
        guard let url = Bundle.main.url(forResource: "StellaBrand", withExtension: "png"),
              let source = NSImage(contentsOf: url)?.cgImage(forProposedRect: nil, context: nil, hints: nil),
              let letter = source.cropping(to: CGRect(x: 823, y: 567, width: 315, height: 212)) else { return nil }
        let height: CGFloat = 17
        let image = NSImage(cgImage: letter, size: NSSize(width: height * CGFloat(letter.width) / CGFloat(letter.height), height: height))
        image.isTemplate = true
        image.accessibilityDescription = "Stella"
        return image
    }

    private func buildStatusItem() {
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        if let image = statusBrandImage() { item.button?.image = image }
        else { item.button?.title = "Stella" }
        item.button?.toolTip = "Stella"
        let menu = NSMenu()

        func add(_ title: String, _ symbol: String, _ target: String, to parent: NSMenu) {
            let entry = parent.addItem(withTitle: title, action: #selector(openDestination(_:)), keyEquivalent: "")
            entry.image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)
            entry.target = self
            entry.representedObject = target
        }
        func group(_ title: String, _ symbol: String) -> NSMenu {
            let entry = menu.addItem(withTitle: title, action: nil, keyEquivalent: "")
            entry.image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)
            let submenu = NSMenu(title: title)
            entry.submenu = submenu
            return submenu
        }

        let show = menu.addItem(withTitle: "显示 Stella", action: #selector(showAPEX), keyEquivalent: "")
        show.target = self
        show.image = NSImage(systemSymbolName: "macwindow", accessibilityDescription: nil)
        add("页面总览", "square.grid.2x2", "pages", to: menu)
        menu.addItem(.separator())
        add("案件速查", "magnifyingglass", "case-lookup", to: menu)
        add("法院在线服务 · 一张网", "building.columns", "court_online_service", to: menu)
        add("AI 增强", "sparkles", "ai.ask", to: menu)
        add("搜索知识库", "books.vertical", "search", to: menu)
        add("电子邮箱", "envelope", "qq_mail", to: menu)
        menu.addItem(.separator())

        let cases = group("案件与日程", "folder")
        add("案件首页", "house", "case-home", to: cases)
        add("新建案件…", "plus.rectangle", "case.new", to: cases)
        add("新建系列案件…", "rectangle.stack.badge.plus", "case.series", to: cases)
        add("委托人管理", "person.2", "case.clients", to: cases)
        add("对方管理", "person.crop.square", "case.opponents", to: cases)
        cases.addItem(.separator())
        add("案件日历", "calendar", "case.caseCalendar", to: cases)
        add("待办事项", "checklist", "case.todos", to: cases)
        add("开庭提醒", "bell", "case.hearings", to: cases)
        add("财产保全", "lock.shield", "case.preservations", to: cases)
        add("上诉与异议期", "clock", "case.appeals", to: cases)
        add("案件统计", "chart.bar", "case-stats", to: cases)

        let court = group("法院与立案", "building.columns")
        add("法院通讯录", "person.crop.rectangle", "court_directory", to: court)
        add("自动化立案", "doc.badge.plus", "automated_filing", to: court)
        add("司法短信", "message", "case.judicialMessages", to: court)
        court.addItem(.separator())
        add("一张网待办", "checkmark.circle", "court.todo", to: court)
        add("法院消息", "bubble.left", "court.message", to: court)
        add("电子送达", "envelope.open", "court.delivery", to: court)
        add("我的案件", "folder", "court.cases", to: court)
        add("立案预约", "calendar.badge.plus", "court.layy", to: court)
        add("开庭扫描", "viewfinder", "court.hearings", to: court)
        add("在线阅卷", "book", "court.readings", to: court)
        add("卷宗下载进度", "arrow.down.circle", "court_downloads", to: court)

        let workflows = group("案件中台与归档", "rectangle.3.group")
        add("案件中台", "square.grid.2x2", "case_workflows", to: workflows)
        add("案件时间轴", "timeline.selection", "flow.timeline", to: workflows)
        add("诉讼可视化", "point.3.connected.trianglepath.dotted", "flow.visualization", to: workflows)
        add("材料分析", "doc.text.magnifyingglass", "flow.tasks", to: workflows)
        add("案件关联知识", "link", "flow.knowledge", to: workflows)
        add("核对文书事实", "checkmark.seal", "flow.fact", to: workflows)
        add("按文书编排证据", "list.number", "flow.evidence", to: workflows)
        add("案件研究", "text.magnifyingglass", "flow.research", to: workflows)
        workflows.addItem(.separator())
        add("案卷归档", "archivebox", "case_archive", to: workflows)

        let research = group("知识与检索", "book")
        add("全部知识", "books.vertical", "all_knowledge", to: research)
        add("添加知识…", "plus.circle", "add_knowledge", to: research)
        add("我的笔记", "note.text", "notes", to: research)
        add("最近阅读", "clock", "recent_workspace", to: research)
        add("今日推荐", "star", "recommendations", to: research)
        research.addItem(.separator())
        add("法律法规", "book.closed", "laws", to: research)
        add("法答网", "questionmark.circle", "fada", to: research)
        add("法律知识中心", "building.columns", "center", to: research)
        add("探索", "safari", "explore", to: research)
        add("案件 AI 管理", "folder.badge.person.crop", "case_ai", to: research)
        add("AI 对话历史", "bubble.left.and.bubble.right", "ai.history", to: research)

        let documents = group("文书与计算", "doc.text")
        add("所函", "doc", "suohan", to: documents)
        add("授权委托书", "signature", "power_attorney", to: documents)
        add("法定代表人证明书", "person.text.rectangle", "rep_identity", to: documents)
        add("文书合集", "doc.on.doc", "document_bundle", to: documents)
        add("业务审批表", "list.clipboard", "business_approval", to: documents)
        add("快速报批", "checkmark.circle", "quick_approval", to: documents)
        documents.addItem(.separator())
        add("利息计算", "percent", "calc.interest", to: documents)
        add("诉讼仲裁费计算", "plus.slash.minus", "calc.fee", to: documents)
        add("风险代理律师费计算", "function", "calc.risk", to: documents)

        let office = group("办公工具", "tray.2")
        add("下载中心", "arrow.down.circle", "download_center", to: office)
        add("扫描件收件箱", "scanner", "scanner_inbox", to: office)
        add("会议录音", "waveform", "recording", to: office)
        add("会议室预订", "calendar", "mingsi_meeting", to: office)
        add("发票中心", "doc.plaintext", "invoice_center", to: office)
        add("团队费用管理", "creditcard", "team_expenses", to: office)

        menu.addItem(.separator())
        add("设置…", "gearshape", "settings", to: menu)
        add("使用说明书", "questionmark.circle", "manual", to: menu)
        ApplicationUpdates.shared.addMenuItem(to: menu)
        menu.items.last?.image = NSImage(systemSymbolName: "arrow.triangle.2.circlepath", accessibilityDescription: nil)
        menu.addItem(.separator())
        let quit = menu.addItem(withTitle: "退出 Stella", action: #selector(quitAPEX), keyEquivalent: "q")
        quit.target = self
        quit.image = NSImage(systemSymbolName: "power", accessibilityDescription: nil)
        item.menu = menu
        statusItem = item
    }

    @objc private func showAPEX() { controller?.showWindow(enterFullScreen: false) }
    @objc private func openDestination(_ sender: NSMenuItem) {
        if let target = sender.representedObject as? String { controller?.openMenuTarget(target) }
    }
    @objc private func quitAPEX() { NSApp.terminate(nil) }

    private func activeUndoManager() -> UndoManager? {
        NSApp.keyWindow?.firstResponder?.undoManager ?? controller?.webView.undoManager
    }

    @objc private func performUndo(_ sender: Any?) {
        activeUndoManager()?.undo()
    }

    @objc private func performRedo(_ sender: Any?) {
        activeUndoManager()?.redo()
    }

    private func configureCourtNotifications() {
        let center = UNUserNotificationCenter.current()
        center.delegate = self
        center.requestAuthorization(options: [.alert, .sound]) { _, _ in }
        courtTimer = Timer.scheduledTimer(withTimeInterval: 45, repeats: true) { [weak self] _ in self?.pollCourtNotifications() }
        pollCourtNotifications()
    }

    private func pollCourtNotifications() {
        let url = URL(string: "http://127.0.0.1:\(legalKBPort)/api/case-manager/court-online/records?unread=true&page_size=20")!
        URLSession.shared.dataTask(with: url) { [weak self] data, _, _ in
            guard let self = self, let data = data,
                  let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let items = root["items"] as? [[String: Any]] else { return }
            let ids = Set(items.compactMap { ($0["id"] as? NSNumber)?.intValue })
            defer { self.knownCourtRecordIDs = ids; self.hasPrimedCourtRecords = true }
            guard self.hasPrimedCourtRecords else { return }
            for item in items where !self.knownCourtRecordIDs.contains((item["id"] as? NSNumber)?.intValue ?? -1) {
                let content = UNMutableNotificationContent()
                content.title = "Stella · 法院在线服务"
                content.body = (item["title"] as? String) ?? "收到新的法院在线服务消息"
                content.sound = .default
                content.userInfo = ["route": "courtOnline", "recordId": item["id"] ?? 0]
                let request = UNNotificationRequest(identifier: "court-online-\(UUID().uuidString)", content: content, trigger: nil)
                UNUserNotificationCenter.current().add(request)
            }
        }.resume()
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse, withCompletionHandler completionHandler: @escaping () -> Void) {
        if (response.notification.request.content.userInfo["route"] as? String) == "courtOnline" {
            let recordID = response.notification.request.content.userInfo["recordId"] as? Int
                ?? (response.notification.request.content.userInfo["recordId"] as? NSNumber)?.intValue
            DispatchQueue.main.async { self.controller?.openCourtOnlineService(recordID: recordID) }
        }
        completionHandler()
    }

    private func buildMainMenu() {
        let mainMenu = NSMenu()

        let appMenuItem = NSMenuItem()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "关于 Stella", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        ApplicationUpdates.shared.addMenuItem(to: appMenu)
#if STELLA_PUBLIC
        PublicDistribution.shared.addMenuItems(to: appMenu)
#endif
        appMenu.addItem(.separator())
        let quitItem = NSMenuItem(title: "退出 Stella", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appMenu.addItem(quitItem)
        appMenuItem.submenu = appMenu
        mainMenu.addItem(appMenuItem)

        // WKWebView relies on the responder-chain edit actions for the standard
        // macOS editing shortcuts. Without these menu items, forwarding the
        // key event alone does not reliably trigger undo/redo/copy/paste/select-all.
        let editMenuItem = NSMenuItem()
        let editMenu = NSMenu(title: "编辑")
        let undoItem = NSMenuItem(title: "撤销", action: #selector(performUndo(_:)), keyEquivalent: "z")
        undoItem.keyEquivalentModifierMask = [.command]
        undoItem.target = self
        editMenu.addItem(undoItem)
        let redoItem = NSMenuItem(title: "重做", action: #selector(performRedo(_:)), keyEquivalent: "z")
        redoItem.keyEquivalentModifierMask = [.command, .shift]
        redoItem.target = self
        editMenu.addItem(redoItem)
        editMenu.addItem(.separator())
        editMenu.addItem(withTitle: "剪切", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "复制", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "粘贴", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "全选", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editMenuItem.submenu = editMenu
        mainMenu.addItem(editMenuItem)

        let viewMenuItem = NSMenuItem()
        let viewMenu = NSMenu(title: "显示")

        let reloadItem = NSMenuItem(title: "重新载入", action: #selector(reloadApplication), keyEquivalent: "r")
        reloadItem.target = self
        viewMenu.addItem(reloadItem)

        let autoItem = NSMenuItem(title: "前端改动后自动刷新", action: #selector(toggleAutomaticFrontendRefresh), keyEquivalent: "")
        autoItem.target = self
        autoRefreshMenuItem = autoItem
        viewMenu.addItem(autoItem)

        let fullScreenItem = NSMenuItem(title: "进入/退出沉浸模式", action: #selector(toggleFullScreen), keyEquivalent: "f")
        fullScreenItem.keyEquivalentModifierMask = [.command, .control]
        fullScreenItem.target = self
        viewMenu.addItem(fullScreenItem)

        viewMenuItem.submenu = viewMenu
        mainMenu.addItem(viewMenuItem)

        NSApp.mainMenu = mainMenu
        syncAutoRefreshMenuItem()
    }

    @objc private func reloadApplication() {
        if let event = NSApp.currentEvent, event.type == .keyDown,
           event.modifierFlags.intersection(shortcutModifierMask) == [.command],
           event.charactersIgnoringModifiers?.lowercased() == "r" {
            controller?.performReloadShortcutOrReload()
            return
        }
        controller?.reloadApplication()
    }

    @objc private func toggleFullScreen() {
        controller?.toggleFullScreen()
    }

    @objc private func toggleAutomaticFrontendRefresh() {
        controller?.toggleAutomaticFrontendRefresh()
    }

    @objc private func syncAutoRefreshMenuItem() {
        autoRefreshMenuItem?.state = controller?.automaticFrontendRefresh == true ? .on : .off
    }
}

if #available(macOS 11.3, *) {
    let application = NSApplication.shared
    let delegate = AppDelegate()
#if STELLA_SOURCE
    application.setActivationPolicy(sourceIsSmokeTest() ? .accessory : .regular)
#else
    application.setActivationPolicy(.regular)
#endif
    application.delegate = delegate
    application.run()
} else {
    fputs("Stella 法律操作系统需要 macOS 11.3 或更高版本。\\n", stderr)
    exit(1)
}
