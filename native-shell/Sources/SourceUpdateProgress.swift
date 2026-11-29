import Foundation

// The helper receives a newline-delimited protocol from a child process.
// Exit and pipe EOF are independent events and can arrive in either order.
struct SourceUpdateProgress {
    private(set) var message = "正在准备更新…"
    private(set) var error: String?
    private(set) var step: Int?
    private(set) var total: Int?
    private(set) var logPath = ""
    private(set) var previousPath = ""
    private(set) var cleanupMessage = "尚未确认清理结果，请查看更新日志。"
    private(set) var exitStatus: Int32?
    private(set) var streamClosed = false
    private(set) var finished = false

    mutating func consume(_ line: String) {
        guard !finished else { return }
        if line.hasPrefix("STATUS ") { message = String(line.dropFirst(7)) }
        else if line.hasPrefix("ERROR ") { error = String(line.dropFirst(6)) }
        else if line.hasPrefix("LOG ") { logPath = String(line.dropFirst(4)) }
        else if line.hasPrefix("PREVIOUS ") { previousPath = String(line.dropFirst(9)) }
        else if line.hasPrefix("CLEANUP ") { cleanupMessage = String(line.dropFirst(8)) }
        else if line.hasPrefix("STAGE ") {
            let fields = line.split(separator: " ", maxSplits: 3, omittingEmptySubsequences: true)
            guard fields.count == 4, let next = Int(fields[1]), let count = Int(fields[2]),
                  (1...100).contains(count), (1...count).contains(next),
                  step == nil || (count == total && next >= step!) else { return }
            step = next
            total = count
            message = String(fields[3])
        }
    }

    mutating func didExit(_ status: Int32) { if !finished { exitStatus = status } }
    mutating func didCloseStream() { if !finished { streamClosed = true } }
    mutating func markFinished() { finished = true }
    var readyToFinish: Bool { !finished && exitStatus != nil && streamClosed }

    mutating func finish(allowIncompleteStream: Bool = false) -> (success: Bool, message: String)? {
        guard !finished, let code = exitStatus, streamClosed || allowIncompleteStream else { return nil }
        finished = true
        if code == 0 && streamClosed {
            return (true, "更新完成，请检查原有案件与设置。")
        }
        if code == 0 {
            return (false, "更新进程已结束，但结果尚未确认，请检查日志。")
        }
        return (false, error ?? "更新进程已结束，更新未完成，请检查日志。")
    }
}
