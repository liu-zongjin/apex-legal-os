import Foundation
import CryptoKit

let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
defer { try? FileManager.default.removeItem(at: folder) }
let workspace = String(repeating: "a", count: 32)
let device = String(repeating: "b", count: 32)
let key = SymmetricKey(size: .bits256)
func load() throws -> StellaSMSNoticeQueue {
    try StellaSMSNoticeQueue(directory: folder, key: key, workspace: workspace, device: device)
}
func mustReject(_ action: () throws -> Void) {
    do { try action(); fatalError("Unexpected acceptance") } catch {}
}
final class Computer: PairedSession {
    var trusted = false
    var requests = 0, code = 200
    var wrongDevice = false
    var saved = [String: Notice]()
    var firstReceiptLost = true
    func pairedWith(workspace: String, device: String) -> Bool {
        trusted && workspace == String(repeating:"a", count:32) && device == String(repeating:"b", count:32)
    }
    func post(_ bytes: Data) throws -> (Int, Data) {
        requests += 1
        let item = try JSONDecoder().decode(Notice.self,from: bytes)
        if code != 200 { return (code, Data()) }
        if let existing = saved[item.id] { precondition(existing == item) }
        saved[item.id] = item
        if firstReceiptLost { firstReceiptLost = false; throw NoticeError.stale }
        return (200, try JSONSerialization.data(withJSONObject: [
            "id":item.id, "workspace":workspace, "device":wrongDevice ? "other" : device,
            "receipt":String(repeating:"f",count:32)]))
    }
}
let queue = try load(), computer = Computer()
let action = PhoneAction(queue)
let text = "【模拟法院】开庭通知"
mustReject { try action.receive(from:"12368",body:text,time:nil,complete:true) }
action.confirmPairing()
for n in 0..<20 {
    try action.receive(from:"12368",body:text+" \(n)",time:nil,complete:true)
    mustReject { try action.receive(from:"unknown",body:text,time:nil,complete:true) }
    mustReject { try action.receive(from:"12368",body:text,time:nil,complete:false) }
    if n < 10 {
        mustReject { try action.receive(from:"12368",body:text+" 验 证\u{200B}码",time:nil,complete:true) }
        mustReject { try action.receive(from:"12368",body:text+" Ｏ ＴＰ",time:nil,complete:true) }
        mustReject { try action.receive(from:"12368",body:"购物通知 \(n)",time:nil,complete:true) }
    }
}
let ids = try queue.pending()
precondition(ids.count == 20)
for file in FileManager.default.enumerator(atPath: folder.path)! {
    guard let path = file as? String, path.hasSuffix(".pending") else { continue }
    let raw = try Data(contentsOf: folder.appendingPathComponent(path))
    precondition(raw.range(of: Data(text.utf8)) == nil)
}
let other = try StellaSMSNoticeQueue(directory:folder,key:SymmetricKey(size:.bits256),workspace:workspace,device:device)
mustReject { _ = try other.read(ids[0]) }
mustReject { try action.retry(computer) }
precondition(computer.requests == 0)
computer.trusted = true
mustReject { try action.retry(computer) } // first receipt lost
let reopened = try load(), resumed = PhoneAction(reopened)
let pending = try reopened.pending()
precondition(pending == ids)
resumed.confirmPairing()
computer.wrongDevice = true
mustReject { try resumed.retry(computer) }
computer.wrongDevice = false
computer.code = 503
mustReject { try resumed.retry(computer) }
computer.code = 401
mustReject { try resumed.retry(computer) }
computer.code = 200
mustReject { try resumed.retry(computer) }
resumed.confirmPairing()
try resumed.retry(computer)
let left = try reopened.pending()
precondition(left.isEmpty && computer.saved.count == 20)
precondition(computer.saved.values.allSatisfy { $0.received_at.isEmpty })
print("Swift lab: 20 retained and delivered once, 30 private/OTP rejected, re-open, revocation and misplaced receipts tested")
