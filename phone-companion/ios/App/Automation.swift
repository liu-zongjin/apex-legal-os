import AppIntents
import Security
import Foundation
import BackgroundTasks

extension NoticeError: LocalizedError {
    var errorDescription: String? {
        switch self {
        case .incomplete: return "请在快捷指令中选择收到信息的发件人号码和完整正文。"
        case .disabled: return "请解锁 iPhone，打开 Stella 短信助手检查电脑授权。"
        case .mismatch: return "未能验证原电脑或回执。请检查配对，请勿改投其他电脑。"
        case .limit: return "待发已满。请保留原短信，连接原电脑补传。"
        case .stale: return "暂时无法连接原电脑。请确认 Stella 正在运行。"
        case .unsuitable: return "信息不在司法短信接收范围。"
        }
    }
}

struct DeviceVault: LocalVault {
    private var query: [String:Any] {
        [kSecClass as String:kSecClassGenericPassword,
         kSecAttrService as String:"org.stella.notices.pairing.v1",
         kSecAttrAccount as String:"desktop", kSecAttrSynchronizable as String:false]
    }
    func read() throws -> Pairing? {
        var criteria = query
        criteria[kSecReturnData as String] = true
        var match: CFTypeRef?
        let code = SecItemCopyMatching(criteria as CFDictionary,&match)
        if code == errSecItemNotFound { return nil }
        guard code == errSecSuccess, let bytes = match as? Data else { throw NoticeError.disabled }
        return try JSONDecoder().decode(Pairing.self, from:bytes)
    }
    func save(_ entry: Pairing) throws {
        let changes: [String:Any] = [kSecValueData as String:try JSONEncoder().encode(entry),
            kSecAttrAccessible as String:kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly]
        var result = SecItemUpdate(query as CFDictionary, changes as CFDictionary)
        if result == errSecItemNotFound {
            result = SecItemAdd(query.merging(changes) { _,new in new } as CFDictionary,nil)
        }
        guard result == errSecSuccess else { throw NoticeError.disabled }
    }
    func clear() throws {
        guard SecItemDelete(query as CFDictionary) == errSecSuccess else { throw NoticeError.disabled }
    }
}

enum Assistant {
    static let retryID = "org.stella.notices.retry"
    static let statusChanged = Notification.Name("org.stella.notices.statusChanged")
    private static let worker = DispatchQueue(label:"org.stella.notices.inbox")
    // iOS decides when a refresh is allowed. Wi-Fi and time automations remain independent.
    static func deliver(_ input: (from:String, body:String)? = nil) async throws {
        defer { NotificationCenter.default.post(name: statusChanged, object: nil) }
        try await run { inbox in
            let pending = try inbox.process(input)
            if pending > 0 {
                let request = BGAppRefreshTaskRequest(identifier:retryID)
                request.earliestBeginDate = Date(timeIntervalSinceNow:15*60)
                try? BGTaskScheduler.shared.submit(request)
            } else {
                BGTaskScheduler.shared.cancel(taskRequestWithIdentifier:retryID)
            }
        }
    }
    static func run<T>(_ operation: @escaping (Inbox) throws -> T) async throws -> T {
        try await withCheckedThrowingContinuation { continuation in
            worker.async {
                continuation.resume(with:Result {
                    let directory = try FileManager.default.url(for:.applicationSupportDirectory,
                        in:.userDomainMask, appropriateFor:nil, create:true)
                    return try operation(Inbox(vault:DeviceVault(), root:directory))
                })
            }
        }
    }
}

struct ReceiveCourtNotice: AppIntent {
    static var title: LocalizedStringResource = "接收 12368 司法短信"
    static var description = IntentDescription("仅使用收到的信息的发件人号码和完整正文，不要填固定号码或粘贴验证码。")
    static var openAppWhenRun = false
    @Parameter(title:"信息的发件人号码") var sender: String?
    @Parameter(title:"信息的完整正文") var body: String?
    static var parameterSummary: some ParameterSummary {
        Summary("接收来自 \(\.$sender) 的 \(\.$body)")
    }
    func perform() async throws -> some IntentResult {
        guard let sender, let body, !sender.isEmpty, !body.isEmpty else { throw NoticeError.incomplete }
        let input = (from:sender, body:body)
        do {
            try await Assistant.deliver(input)
        } catch NoticeError.unsuitable {
            // Excluded messages do not produce notifications or fill the queue.
        }
        return .result()
    }
}

struct ResendCourtNotices: AppIntent {
    static var title: LocalizedStringResource = "补传司法短信"
    static var openAppWhenRun = false
    func perform() async throws -> some IntentResult {
        try await Assistant.deliver()
        return .result()
    }
}
