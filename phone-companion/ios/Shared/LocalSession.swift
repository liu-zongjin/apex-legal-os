// All methods called by a single off-main serial queue. No credentials in shortcut parameters.
import Foundation
import CryptoKit
import Security
import Darwin

struct Invitation {
    let ip: String
    let pin: Data
    let hint: String
    let token: String

    static func privateIP(_ ip: String) -> Bool {
        let numbers = ip.components(separatedBy: ".").compactMap { UInt8($0) }
        guard numbers.count == 4, numbers.map({ String($0) }).joined(separator: ".") == ip else { return false }
        return numbers[0] == 10 || (numbers[0] == 172 && (16...31).contains(numbers[1]))
            || (numbers[0] == 192 && numbers[1] == 168)
    }

    init(_ value: String) throws {
        let parts = value.components(separatedBy: "|")
        guard parts.count == 3, parts[0] == "STELLA-SMS-1",
              parts[1].utf8.count == 48, parts[1].range(of:"^[A-Za-z0-9_-]{48}$", options:.regularExpression) != nil,
              parts[2].utf8.count == 43, parts[2].range(of:"^[A-Za-z0-9_-]{43}$", options:.regularExpression) != nil,
              let packed = Data(base64Encoded:parts[1].replacingOccurrences(of:"-",with:"+")
                    .replacingOccurrences(of:"_",with:"/")), packed.count == 36
            else { throw NoticeError.mismatch }
        ip = packed.prefix(4).map { String($0) }.joined(separator:".")
        guard Self.privateIP(ip) else { throw NoticeError.mismatch }
        pin = Data(packed.dropFirst(4))
        hint = pin.prefix(6).map { String(format:"%02x",$0) }.joined()
        token = parts[2]
    }
}

struct Device: Codable {
    let device: String
    let workspace: String
    let token: String
}

private func onWiFiSubnet(_ ip: String) -> Bool {
    var head: UnsafeMutablePointer<ifaddrs>?
    guard Invitation.privateIP(ip), getifaddrs(&head) == 0 else { return false }
    defer { freeifaddrs(head) }
    var cursor = head
    while let node = cursor {
        let iface = node.pointee
        cursor = iface.ifa_next
        guard String(cString:iface.ifa_name) == "en0",
              iface.ifa_flags & UInt32(IFF_UP) != 0,
              let addr = iface.ifa_addr, let mask = iface.ifa_netmask,
              addr.pointee.sa_family == UInt8(AF_INET), mask.pointee.sa_family == UInt8(AF_INET)
            else { continue }
        let local = addr.withMemoryRebound(to:sockaddr_in.self,capacity:1) { $0.pointee.sin_addr.s_addr }
        let bits = mask.withMemoryRebound(to:sockaddr_in.self,capacity:1) { $0.pointee.sin_addr.s_addr }
        if bits != 0 && local != inet_addr(ip) && (local & bits) == (inet_addr(ip) & bits) { return true }
    }
    return false
}

final class LocalSession: NSObject, URLSessionTaskDelegate, PairedSession {
    private let ip: String
    private let pin: Data
    private let port: UInt16
    private var auth: Device?
    private(set) var rejected = false
    private lazy var session: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.httpShouldSetCookies = false
        config.httpCookieStorage = nil
        config.urlCredentialStorage = nil
        config.urlCache = nil
        config.connectionProxyDictionary = [:]
        config.allowsCellularAccess = false
        config.waitsForConnectivity = false
        config.timeoutIntervalForRequest = 4
        config.timeoutIntervalForResource = 5
        return URLSession(configuration: config, delegate: self, delegateQueue: nil)
    }()

    init(ip: String, pin: Data, auth: Device?) throws {
        guard Invitation.privateIP(ip), pin.count == 32 else { throw NoticeError.mismatch }
        self.ip = ip
        self.pin = pin
        self.auth = auth
        port = 18867
    }
    #if SMS_TEST && os(macOS)
    var dropNextReceipt = false
    func testAuth(_ saved: Device) { auth = saved }
    init(loopback: UInt16, pin: Data) throws {
        ip = "127.0.0.1"
        port = loopback
        self.pin = pin
    }
    #endif

    func close() { session.invalidateAndCancel() }
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
    func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        let space = challenge.protectionSpace
        guard space.authenticationMethod == NSURLAuthenticationMethodServerTrust,
              space.host == ip, space.port == Int(port),
              let trust = space.serverTrust, let leaf = SecTrustGetCertificateAtIndex(trust, 0),
              Data(SHA256.hash(data: SecCertificateCopyData(leaf) as Data)) == pin,
              SecTrustSetNetworkFetchAllowed(trust, false) == errSecSuccess,
              SecTrustSetAnchorCertificates(trust, [leaf] as CFArray) == errSecSuccess,
              SecTrustSetAnchorCertificatesOnly(trust, true) == errSecSuccess,
              SecTrustEvaluateWithError(trust, nil) else {
            rejected = true
            completionHandler(.cancelAuthenticationChallenge, nil)
            return
        }
        completionHandler(.useCredential, URLCredential(trust: trust))
    }
    func pairedWith(workspace: String, device: String) -> Bool {
        auth?.workspace == workspace && auth?.device == device
    }
    func post(_ data: Data) throws -> (Int, Data) {
        guard auth != nil else { throw NoticeError.disabled }
        return try request("send",data)
    }
    private func request(_ path: String, _ data: Data) throws -> (Int, Data) {
        #if SMS_TEST && os(macOS)
        guard ip == "127.0.0.1" else { throw NoticeError.mismatch }
        #else
        guard onWiFiSubnet(ip) else { throw NoticeError.stale }
        #endif
        guard let url = URL(string:"https://\(ip):\(port)/phone-sms/\(path)") else { throw NoticeError.mismatch }
        var req = URLRequest(url:url)
        req.httpMethod = "POST"
        req.httpBody = data
        req.setValue("application/json", forHTTPHeaderField:"Content-Type")
        req.setValue("send-v1", forHTTPHeaderField:"X-Stella-SMS")
        if let device = auth {
            req.setValue(device.token, forHTTPHeaderField:"X-Stella-SMS-Token")
            req.setValue(device.workspace, forHTTPHeaderField:"X-Stella-Workspace")
            req.setValue(device.device, forHTTPHeaderField:"X-Stella-Device")
        }
        let done = DispatchSemaphore(value:0)
        var answer: (Int, Data)?
        let task = session.dataTask(with:req) { bytes, reply, err in
            if err == nil, let http = reply as? HTTPURLResponse, http.url == url,
               let bytes = bytes, bytes.count <= 4096 {
                answer = (http.statusCode, bytes)
            }
            done.signal()
        }
        task.resume()
        guard done.wait(timeout: .now()+6) == .success, let response = answer else {
            task.cancel()
            throw rejected ? NoticeError.mismatch : NoticeError.stale
        }
        #if SMS_TEST && os(macOS)
        if path == "send" && dropNextReceipt && response.0 == 200 {
            dropNextReceipt = false
            throw NoticeError.stale
        }
        #endif
        return response
    }
    func pair(_ token: String) throws -> Device {
        guard auth == nil else { throw NoticeError.disabled }
        let (status, data) = try request("pair",JSONEncoder().encode(["token":token]))
        guard status == 200 else { throw NoticeError.disabled }
        let result = try JSONDecoder().decode(Device.self, from:data)
        guard [result.device, result.workspace].allSatisfy({ $0.count == 32 &&
              $0.range(of:"^[a-f0-9]{32}$",options:.regularExpression) != nil }),
              result.token.count == 43, result.token.range(of:"^[A-Za-z0-9_-]{43}$",options:.regularExpression) != nil
            else { throw NoticeError.mismatch }
        auth = result
        return result
    }
    func test() throws {
        guard let saved = auth else { throw NoticeError.disabled }
        let (code, data) = try request("test",Data("{}".utf8))
        struct Probe: Decodable { let workspace:String; let device:String; let test:Bool }
        guard code == 200, let result = try? JSONDecoder().decode(Probe.self, from:data),
              result.test, result.workspace == saved.workspace, result.device == saved.device
            else { throw NoticeError.mismatch }
    }
}
