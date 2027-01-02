// macOS research harness only. No arbitrary hosts, system inbox or real device credentials.
import Foundation
import CryptoKit
import Security

struct Fixture: Decodable {
    let port: UInt16
    let certificate: Data
    let token: String
}
final class ScratchVault: LocalVault {
    var item: Pairing?
    func save(_ value: Pairing) { item = value }
    func read() -> Pairing? { item }
    func clear() { item = nil }
}
@main
struct LocalLab {
    static func main() throws {
        let fixture = try JSONDecoder().decode(Fixture.self, from: FileHandle.standardInput.readDataToEndOfFile())
        let wrong = try LocalSession(loopback:fixture.port, pin:Data(repeating:0, count:32))
        defer { wrong.close() }
        do {
            _ = try wrong.pair(fixture.token)
            fatalError("wrong certificate accepted")
        } catch { precondition(wrong.rejected) }
        let target = try LocalSession(loopback:fixture.port, pin:Data(SHA256.hash(data:fixture.certificate)))
        defer { target.close() }
        let device = try target.pair(fixture.token)
        try target.test()
        let example = "STELLA-SMS-1|wKgXCqurq6urq6urq6urq6urq6urq6urq6urq6urq6urq6ur|" + String(repeating:"x",count:43)
        let sample = try Invitation(example)
        precondition(sample.ip == "192.168.23.10" && sample.pin == Data(repeating:171,count:32))
        precondition((try? Invitation(example.replacingOccurrences(of:"wKgXCq",with:"CAgICK"))) == nil)
        let packed = Data([192,168,23,10]) + Data(SHA256.hash(data:fixture.certificate))
        let base64 = packed.base64EncodedString().replacingOccurrences(of:"+",with:"-").replacingOccurrences(of:"/",with:"_")
        let qr = "STELLA-SMS-1|\(base64)|\(fixture.token)"
        let decoded = try Invitation(qr)
        precondition(decoded.pin == Data(SHA256.hash(data:fixture.certificate)))
        for ip in ["127.0.0.1", "192.168.001.10", "172.32.1.2", "10.0.0.1@other", "example.com", "8.8.8.8"] {
            precondition(!Invitation.privateIP(ip))
        }
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at:folder) }
        let key = SymmetricKey(size:.bits256)
        let vault = ScratchVault()
        vault.save(Pairing(ip:decoded.ip,pin:decoded.pin,auth:device,key:key.withUnsafeBytes { Data($0) }))
        var away = Inbox(vault:vault,root:folder)
        away.session = { _ in throw NoticeError.stale }
        let first = try away.status()
        precondition(first?.pending == 0 && first?.lastReceipt == nil)
        for i in 1...20 {
            let count = try away.process(("12368","【模拟法院】开庭通知 \(i)"))
            precondition(count == i)
        }
        let waiting = try away.status()
        precondition(waiting?.headline == "等待补传" && waiting?.lastReceipt == nil)
        var retry = Inbox(vault:vault,root:folder)
        retry.session = { _ in target }
        target.dropNextReceipt = true
        let retained = try retry.process()
        precondition(!target.dropNextReceipt && retained == 20)
        retry.session = { saved in
            let next = try LocalSession(loopback:fixture.port,pin:saved.pin)
            next.testAuth(saved.auth)
            return next
        }
        let remaining = try retry.process()
        precondition(remaining == 0)
        let delivered = try retry.status()
        precondition(delivered?.lastReceipt != nil && delivered?.headline == "已收到电脑回执")
        retry.session = { _ in throw NoticeError.disabled }
        do { try retry.process(("12368","【模拟法院】撤销后送达测试")); fatalError("accepted after revocation") }
        catch NoticeError.disabled {}
        let stopped = try retry.status()
        precondition(stopped?.stopped == true && stopped?.pending == 1)
        do { try retry.process(); fatalError("retried after revocation") } catch NoticeError.disabled {}
        try retry.forget()
        precondition(vault.item == nil)
        print("Swift TLS loopback: pin rejection, pairing, receipt loss, encrypted queue reopen and 20 ACKs")
    }
}
