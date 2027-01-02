import Foundation

protocol PairedSession {
    // A real adapter must check local routing and the pinned certificate before any request.
    func pairedWith(workspace: String, device: String) -> Bool
    func post(_ data: Data) throws -> (Int, Data)
}

final class PhoneAction {
    private let queue: StellaSMSNoticeQueue
    private var active = false

    init(_ queue: StellaSMSNoticeQueue) { self.queue = queue }
    func confirmPairing() { active = true }
    func revoke() { active = false }

    func receive(from: String, body: String, time: Date?, complete: Bool) throws {
        guard active else { throw NoticeError.disabled }
        _ = try queue.capture(sender: from, body: body, received: time, complete: complete)
    }

    func retry(_ session: PairedSession, deadline: TimeInterval = .infinity) throws {
        guard active else { throw NoticeError.disabled }
        for id in try queue.pending() {
            if ProcessInfo.processInfo.systemUptime >= deadline { return }
            guard session.pairedWith(workspace: queue.workspace, device: queue.device) else {
                throw NoticeError.mismatch
            }
            let item = try queue.read(id)
            let (code, response) = try session.post(JSONEncoder().encode(item))
            switch code {
            case 200: try queue.confirm(id: id, response: response)
            case 401, 403: revoke(); throw NoticeError.disabled
            case 409, 422: continue  // retain for review without blocking other items
            default: throw NoticeError.stale
            }
        }
    }
}
