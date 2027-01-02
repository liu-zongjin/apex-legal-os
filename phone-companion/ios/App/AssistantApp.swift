import SwiftUI
import VisionKit
import Vision
import Combine
import AVFoundation
import UIKit

@main
struct AssistantApp: App {
    var body: some Scene {
        WindowGroup { PairingView() }
            .backgroundTask(.appRefresh(Assistant.retryID)) { try? await Assistant.deliver() }
    }
}

struct PairingView: View {
    @Environment(\.scenePhase) private var phase
    @Environment(\.openURL) private var openURL
    @State private var info: InboxState?
    @State private var scanning = false
    @State private var busy = false
    @State private var invitation: Invitation?
    @State private var erase = false
    @State private var problem = ""
    @State private var offerSettings = false
    @State private var camera = AVCaptureDevice.authorizationStatus(for: .video)

    var body: some View {
        NavigationStack {
            List {
                if let state = info {
                    connection(state)
                    if !state.stopped {
                        if state.lastReceipt == nil && state.pending == 0 {
                            automation
                        } else {
                            DisclosureGroup("查看自动化设置") { automation }
                        }
                    }
                    Button("解除本机配对", role: .destructive) { erase = true }
                } else if let qr = invitation {
                    Section("请与电脑上的两项信息核对") {
                        LabeledContent("电脑地址", value: qr.ip)
                        LabeledContent("指纹前 12 位", value: qr.hint).monospacedDigit()
                        Text("确认后如系统询问，请允许访问本地网络。助手会自动测试连接。")
                        Button("一致，连接这台电脑") {
                            update { try $0.connect(qr) }
                        }
                        Button("重新扫码") {
                            invitation = nil
                            scan()
                        }
                    }
                } else {
                    setup
                }
                if busy { ProgressView("正在检查连接…") }
                if !problem.isEmpty {
                    Text(problem).foregroundStyle(.red)
                    if offerSettings { settings }
                }
            }
            .navigationTitle("Stella 短信助手")
            .disabled(busy)
            .sheet(isPresented: $scanning) {
                Scanner { value in
                    scanning = false
                    invitation = try? Invitation(value)
                    problem = invitation == nil ? "未识别自动收件码，请确认电脑显示的是自动收件码。" : ""
                }
            }
            .confirmationDialog("删除本机授权及所有待发副本？系统短信不受影响。请同时在电脑解除授权。",
                                isPresented: $erase, titleVisibility: .visible) {
                Button("删除授权及待发副本", role: .destructive) {
                    update { try $0.forget() }
                }
            }
            .task { resume() }
            .onReceive(NotificationCenter.default.publisher(for: Assistant.statusChanged).receive(on: RunLoop.main)) { _ in
                if phase == .active && info != nil { update { _ in } }
            }
            .onChange(of: phase) { _, value in if value == .active { resume() } }
        }
    }

    private var setup: some View {
        Section("首次连接") {
            Text("电脑打开 Stella → 设置 → 手机同步 → 司法短信，选择 iPhone，显示自动收件码。两台设备连入同一可信无线局域网。")
            Text("只投递 12368 的新司法通知，不读取历史短信。Mac 已从「信息」同步时，无需再配对。")
            if !DataScannerViewController.isSupported {
                Text("本机不支持系统扫码，请使用支持实况文本扫描的 iPhone。")
            } else if camera == .denied {
                Text("相机权限已关闭。只在扫码时使用相机。")
                settings
            } else if camera == .restricted {
                Text("本机限制使用相机，请检查设备限制。")
            } else {
                Button("扫描电脑上的自动收件码") { scan() }
            }
        }
    }

    private var settings: some View {
        Button("打开本机权限设置") {
            if let url = URL(string: UIApplication.openSettingsURLString) { openURL(url) }
        }
    }

    private func scan() {
        problem = ""
        offerSettings = false
        Task { @MainActor in
            let granted = await AVCaptureDevice.requestAccess(for: .video)
            camera = AVCaptureDevice.authorizationStatus(for: .video)
            guard granted else { return }
            guard DataScannerViewController.isAvailable else {
                problem = "相机暂不可用，请关闭占用相机的应用后重试。"
                return
            }
            scanning = true
        }
    }

    private func connection(_ state: InboxState) -> some View {
        Section(state.headline) {
            LabeledContent("已配对电脑", value: state.address)
            if let receipt = state.lastReceipt {
                LabeledContent("最近一次回执", value: receipt.formatted(date: .abbreviated, time: .shortened))
            }
            if state.stopped {
                Text("电脑授权或证书校验失败。请核对原件和待发数量，助手不会改投其他电脑。")
            }
            if state.pending > 0 {
                LabeledContent("本机加密待发", value: "\(state.pending) 条")
                if !state.stopped {
                    Text("回到原网络后可自动重试。电脑开启 Stella 才能接收。")
                    Button("立即重试") { resume() }
                    settings
                }
            }
        }
    }

    private var automation: some View {
        Group {
            Text("首次设置收件").font(.headline)
            Text("在「快捷指令 → 自动化」新建「信息」，发件人选 12368，选「立即运行」。")
            Text("添加「接收 12368 司法短信」。两个参数分别选收到信息的发件人号码和完整正文。若系统没有这两项，请勿填写固定号码或用摘要代替。")
            Button("打开快捷指令") {
                if let url = URL(string: "shortcuts://") {
                    openURL(url) { opened in
                        if !opened { problem = "请在 iPhone 上打开或恢复安装「快捷指令」。" }
                    }
                }
            }
            DisclosureGroup("建议设置回所自动补传") {
                Text("另建「无线局域网」自动化，加入律所 Wi-Fi 时立即运行「补传司法短信」。系统后台刷新时间不固定，打开本助手也会重试。")
            }
            Text("收到下一条司法通知后，在电脑「司法短信」核对。仅配对成功无法验证自动化。").font(.footnote)
        }
    }

    private func resume() {
        camera = AVCaptureDevice.authorizationStatus(for: .video)
        if scanning || invitation != nil { return }
        update { inbox in
            if let state = try inbox.status(), !state.stopped, state.pending > 0 {
                try inbox.process()
            }
        }
    }

    private func update(_ operation: @escaping (Inbox) throws -> Void) {
        guard !busy else { return }
        busy = true
        offerSettings = false
        problem = ""
        Task { @MainActor in
            defer { busy = false }
            do { try await Assistant.run(operation) }
            catch NoticeError.stale {
                problem = "请允许访问本地网络，确认电脑正在运行 Stella，连回同一无线局域网再试。"
                offerSettings = true
            } catch NoticeError.disabled {
                problem = "请检查授权。配对码过期或已使用时，请在电脑刷新并重新扫码。"
            } catch {
                problem = "连接未完成，请核对电脑证书和本机储存状态。"
            }
            do {
                info = try await Assistant.run { try $0.status() }
                if info != nil { invitation = nil }
            } catch {
                problem = "暂时无法读取本机授权，请在解锁后重试。"
            }
        }
    }
}

struct Scanner: UIViewControllerRepresentable {
    var result: (String) -> Void
    final class Coordinator: NSObject, DataScannerViewControllerDelegate {
        var receive: ((String)->Void)?
        init(_ receive:@escaping (String)->Void) { self.receive = receive }
        func dataScanner(_ scanner:DataScannerViewController, didAdd addedItems:[RecognizedItem], allItems:[RecognizedItem]) {
            for item in addedItems {
                if case .barcode(let code) = item, let text = code.payloadStringValue {
                    scanner.stopScanning()
                    receive?(text)
                    receive = nil
                    break
                }
            }
        }
    }
    func makeCoordinator() -> Coordinator { Coordinator(result) }
    func makeUIViewController(context:Context) -> DataScannerViewController {
        let scanner = DataScannerViewController(recognizedDataTypes:[.barcode(symbologies:[.qr])])
        scanner.delegate = context.coordinator
        DispatchQueue.main.async {
            do { try scanner.startScanning() } catch { context.coordinator.receive?("") }
        }
        return scanner
    }
    func updateUIViewController(_ vc:DataScannerViewController, context:Context) {}
}
