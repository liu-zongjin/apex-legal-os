import Foundation
import CryptoKit

struct Pairing: Codable {
    let ip: String
    let pin: Data
    let auth: Device
    let key: Data
    var stopped = false
    var lastReceipt: Date?
}

// Only non-sensitive state may be shown outside the vault.
struct InboxState {
    let address: String
    let pending: Int
    let stopped: Bool
    let lastReceipt: Date?

    var headline: String {
        if stopped { return "投递已停止" }
        if pending > 0 { return "等待补传" }
        if lastReceipt != nil { return "已收到电脑回执" }
        return "已连接，尚未验证自动收件"
    }
}

protocol LocalVault {
    func read() throws -> Pairing?
    func save(_ entry: Pairing) throws
    func clear() throws
}

// Called serially. An automation can never select a new computer or queue.
struct Inbox {
    let vault: LocalVault
    let root: URL
    var session: (Pairing) throws -> LocalSession = { try LocalSession(ip:$0.ip, pin:$0.pin, auth:$0.auth) }
    private func outbox(_ entry: Pairing) throws -> StellaSMSNoticeQueue {
        try StellaSMSNoticeQueue(directory:root, key:SymmetricKey(data:entry.key),
                                 workspace:entry.auth.workspace, device:entry.auth.device)
    }

    func connect(_ invitation: Invitation) throws {
        guard try vault.read() == nil else { throw NoticeError.disabled }
        let client = try LocalSession(ip:invitation.ip, pin:invitation.pin, auth:nil)
        defer { client.close() }
        let device = try client.pair(invitation.token)
        try client.test()
        let entry = Pairing(ip:invitation.ip, pin:invitation.pin, auth:device,
                            key:SymmetricKey(size:.bits256).withUnsafeBytes { Data($0) })
        _ = try outbox(entry)
        try vault.save(entry)
    }

    func status() throws -> InboxState? {
        guard let entry = try vault.read() else { return nil }
        return InboxState(address:entry.ip, pending:try outbox(entry).pending().count,
                          stopped:entry.stopped, lastReceipt:entry.lastReceipt)
    }

    // The user must explicitly confirm erasing the local encrypted outbox.
    func forget() throws {
        guard let entry = try vault.read() else { return }
        let queue = try outbox(entry)
        try vault.clear()
        try queue.erase()
    }

    @discardableResult
    func process(_ input: (from:String, body:String)? = nil) throws -> Int {
        guard var entry = try vault.read(), !entry.stopped else { throw NoticeError.disabled }
        let queue = try outbox(entry)
        let action = PhoneAction(queue)
        action.confirmPairing()
        if let input = input {
            // Only the actual SMS sender and original message variable, never a notification preview.
            // Shortcuts provides no verified SMS delivery timestamp on every OS.
            try action.receive(from:input.from, body:input.body, time:nil, complete:true)
        }
        let before = try queue.pending().count
        if before == 0 { return 0 }
        do {
            let client = try session(entry)
            defer { client.close() }
            do { try action.retry(client, deadline:ProcessInfo.processInfo.systemUptime + 8) }
            catch { if client.rejected { throw NoticeError.mismatch }; throw error }
        } catch NoticeError.stale {
            // A successful local capture is not a successful delivery. Keep the same ID for Wi-Fi re-entry.
        } catch {
            if (error as? NoticeError) == .disabled || (error as? NoticeError) == .mismatch {
                entry.stopped = true
                try vault.save(entry)
            }
            throw error
        }
        let remaining = try queue.pending().count
        if remaining < before {
            entry.lastReceipt = Date()
            try vault.save(entry)
        }
        return remaining
    }
}
