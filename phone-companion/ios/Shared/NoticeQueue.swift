import Foundation
import CryptoKit

struct Notice: Codable, Equatable {
    let id: String
    let sender: String
    let body: String
    let received_at: String
    let mode: String

    enum CodingKeys: String, CodingKey { case id, sender, body, received_at, mode }
    init(sender: String, body: String, received: Date?) {
        self.mode = "auto"
        self.id = UUID().uuidString
        self.sender = sender
        self.body = body
        self.received_at = received.map { ISO8601DateFormatter().string(from: $0) } ?? ""
    }
}

struct Acknowledgment: Decodable {
    let workspace: String
    let device: String
    let id: String
    let receipt: String
}

enum NoticeError: Error { case disabled, incomplete, unsuitable, mismatch, limit, stale }

final class StellaSMSNoticeQueue {
    let workspace: String
    let device: String
    private let key: SymmetricKey
    private let directory: URL
    private let files = FileManager.default

    init(directory: URL, key: SymmetricKey, workspace: String, device: String) throws {
        guard key.bitCount == 256, [workspace,device].allSatisfy({
            $0.range(of: #"^[a-f0-9]{32}$"#, options: .regularExpression) != nil && $0.count == 32
        }) else { throw NoticeError.mismatch }
        self.key = key
        self.workspace = workspace
        self.device = device
        self.directory = directory.appendingPathComponent(workspace + "-" + device, isDirectory: true)
        try files.createDirectory(at: self.directory, withIntermediateDirectories: true,
                                  attributes: [.posixPermissions: 0o700])
        var url = self.directory
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try url.setResourceValues(values)
    }

    private func context(_ id: String) -> Data {
        Data("stella-sms-v1/\(workspace)/\(device)/\(id)".utf8)
    }

    private func path(_ id: String) throws -> URL {
        guard UUID(uuidString: id)?.uuidString == id else { throw NoticeError.mismatch }
        return directory.appendingPathComponent(id + ".pending")
    }

    func pending() throws -> [String] {
        try files.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil)
            .filter { $0.pathExtension == "pending" }.map { $0.deletingPathExtension().lastPathComponent }.sorted()
    }

    func erase() throws { try files.removeItem(at:directory) }

    func capture(sender: String, body: String, received: Date?, complete: Bool) throws -> String {
        guard complete else { throw NoticeError.incomplete }
        let text = body.trimmingCharacters(in: .whitespacesAndNewlines)
        let compact = text.precomposedStringWithCompatibilityMapping
            .replacingOccurrences(of: #"[\s\p{Cf}]+"#, with: "", options: .regularExpression)
        let forbidden = "验证码|校验码|动态码|登录码|短信密码|一次性密码|口令|授权码|verificationcode|otp|切勿泄露|请勿转发"
        guard sender == "12368", (5...8192).contains(text.unicodeScalars.count), !text.contains("\0"),
              compact.range(of: forbidden, options: [.regularExpression, .caseInsensitive]) == nil,
              text.range(of: "法院|法庭|12368|仲裁委|检察院|人民调解", options: .regularExpression) != nil,
              text.range(of: "开庭|送达|案件|立案|缴费|执行|调解|传票|举证|审理|裁决|应诉|庭审|诉讼|保全|受理|排期|退费|文书|阅卷|补正|裁判", options: .regularExpression) != nil
            else { throw NoticeError.unsuitable }
        guard try pending().count < 250 else { throw NoticeError.limit }
        let item = Notice(sender: sender, body: text, received: received)
        let box = try AES.GCM.seal(JSONEncoder().encode(item), using: key, authenticating: context(item.id))
        guard let ciphertext = box.combined else { throw NoticeError.mismatch }
        #if os(iOS)
        try ciphertext.write(to: path(item.id), options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        #else
        try ciphertext.write(to: path(item.id), options: [.atomic])
        #endif
        return item.id
    }

    func read(_ id: String) throws -> Notice {
        let box = try AES.GCM.SealedBox(combined: Data(contentsOf: path(id)))
        let bytes = try AES.GCM.open(box, using: key, authenticating: context(id))
        let item = try JSONDecoder().decode(Notice.self, from: bytes)
        guard item.id == id else { throw NoticeError.mismatch }
        return item
    }

    // Call only after the transport has checked the paired computer's certificate.
    func confirm(id: String, response: Data) throws {
        let ack = try JSONDecoder().decode(Acknowledgment.self, from: response)
        guard ack.workspace == workspace, ack.device == device, ack.id == id,
              ack.receipt.count == 32,
              ack.receipt.range(of: #"^[a-f0-9]{32}$"#, options: .regularExpression) != nil else {
            throw NoticeError.mismatch
        }
        try files.removeItem(at: path(id))
    }
}
