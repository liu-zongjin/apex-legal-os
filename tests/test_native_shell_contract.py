from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class NativeShellContractTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires macOS Swift")
    def test_download_failure_preserves_existing_document(self):
        source = (Path(__file__).parents[1] / "native-shell/Sources/main.swift").read_text()
        snippet = source[source.index("private struct PendingReplacement"):source.index("@available", source.index("private struct PendingReplacement"))]
        script = "import Foundation\nimport Darwin\n" + snippet + """
func checkReplacement() throws {
    let url = URL(fileURLWithPath: FileManager.default.currentDirectoryPath).appendingPathComponent("排版 检查.pdf")
    let old = Data("original".utf8), updated = Data("updated".utf8)
    try old.write(to: url)
    let cancelled = PendingReplacement(url)
    try Data("partial".utf8).write(to: cancelled.temporary)
    cancelled.discard()
    precondition((try? Data(contentsOf: url)) == old)
    precondition(!FileManager.default.fileExists(atPath: cancelled.temporary.path))
    precondition((try? cancelled.finish()) == nil)
    precondition((try? Data(contentsOf: url)) == old)
    let success = PendingReplacement(url)
    try updated.write(to: success.temporary)
    try success.finish()
    precondition((try? Data(contentsOf: url)) == updated)
}
try checkReplacement()
"""
        with tempfile.TemporaryDirectory() as folder:
            result = subprocess.run(
                ["xcrun", "swift", "-module-cache-path", str(Path(folder) / "module-cache"), "-"],
                input=script, cwd=folder, text=True, capture_output=True, timeout=90)
            self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires macOS Swift")
    def test_frontend_refresh_follows_verified_content_across_atomic_switches(self):
        # Exercise the actual file monitor and controller callbacks without a WebView.
        source = (Path(__file__).parents[1] / "native-shell/Sources/main.swift").read_text()
        monitor = source[source.index("final class DirectoryMonitor"):source.index("private let shortcutModifierMask")]
        activation = source[source.index("func applicationDidBecomeActive()"):source.index("func applicationDidResignActive()")]
        refresh = source[source.index("private func configureFrontendMonitor()"):source.index("private func showWaitingForBackend()")]
        script = "import Foundation\nimport Darwin\n" + monitor + """
let root = URL(fileURLWithPath: FileManager.default.currentDirectoryPath)
let frontend = root.appendingPathComponent("frontend")
let store = root.appendingPathComponent(".private/verified-service")
let active = store.appendingPathComponent("active")
final class Window {
    let frontendPath: String? = frontend.path
    var frontendFingerprint: String?
    var frontendMonitors: [DirectoryMonitor] = []
    var frontendReloadWork: DispatchWorkItem?
    var monitoringVerifiedFrontend = false
    var automaticFrontendRefresh = true
    var isWaitingForBackend = false
    var reloads = 0
    func reloadApplication() { reloads += 1 }
    init() { configureFrontendMonitor() }
""" + activation + refresh + """
}
func publish(_ release: String, _ revision: String) throws {
    let folder = store.appendingPathComponent(release)
    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    try revision.write(to: folder.appendingPathComponent("frontend-revision"), atomically: true, encoding: .ascii)
    try release.write(to: active, atomically: true, encoding: .ascii)
}
try FileManager.default.createDirectory(at: frontend, withIntermediateDirectories: true)
let index = frontend.appendingPathComponent("index.html")
try "old".write(to: index, atomically: true, encoding: .ascii)
let window = Window()
print(window.monitoringVerifiedFrontend)
try publish("r-0000000000000001", "aaaaaaaaaaaaaaaa")
window.applicationDidBecomeActive()
try "unfinished".write(to: index, atomically: true, encoding: .ascii)
window.applicationDidBecomeActive()
try publish("r-0000000000000002", "aaaaaaaaaaaaaaaa")
window.applicationDidBecomeActive()
print(window.reloads)
try publish("r-0000000000000003", "bbbbbbbbbbbbbbbb")
let deadline = Date().addingTimeInterval(4)
while window.reloads == 0 && Date() < deadline {
    RunLoop.current.run(until: Date().addingTimeInterval(0.1))
}
print(window.reloads)
window.automaticFrontendRefresh = false
try publish("r-0000000000000004", "cccccccccccccccc")
window.applicationDidBecomeActive()
window.automaticFrontendRefresh = true
window.applicationDidBecomeActive()
print(window.reloads)
try publish("r-0000000000000005", "dddddddddddddddd")
window.applicationDidBecomeActive()
window.applicationDidBecomeActive()
print(window.reloads)
"""
        with tempfile.TemporaryDirectory() as folder:
            result = subprocess.run(
                ["xcrun", "swift", "-module-cache-path", str(Path(folder) / "module-cache"), "-"],
                input=script, cwd=folder, capture_output=True, text=True, timeout=90,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.splitlines(), ["false", "0", "1", "1", "2"])

    def test_native_shell_recovers_webkit_content_process(self):
        source = (Path(__file__).parents[1] / "native-shell" / "Sources" / "main.swift").read_text()
        self.assertIn("webViewWebContentProcessDidTerminate", source)
        self.assertIn("webContentRecoveryTimes.count <= 3", source)
        self.assertIn("loadFreshApplicationDocument", source)

    def test_native_shell_exposes_web_editing_undo_and_redo(self):
        source = (Path(__file__).parents[1] / "native-shell" / "Sources" / "main.swift").read_text()
        self.assertIn('NSMenuItem(title: "撤销", action: #selector(performUndo(_:)), keyEquivalent: "z")', source)
        self.assertIn('NSMenuItem(title: "重做", action: #selector(performRedo(_:)), keyEquivalent: "z")', source)
        self.assertIn("activeUndoManager()?.undo()", source)
        self.assertIn("activeUndoManager()?.redo()", source)
        self.assertIn("redoItem.keyEquivalentModifierMask = [.command, .shift]", source)


if __name__ == "__main__":
    unittest.main()
