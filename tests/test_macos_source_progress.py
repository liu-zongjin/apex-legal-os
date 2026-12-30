"""Exercise the updater's state machine with real Swift on macOS."""
import hashlib
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == 'darwin' and shutil.which('xcrun'), 'requires macOS Swift')
class SourceUpdateProgressTests(unittest.TestCase):
    def test_native_menu_runs_its_bundled_checker_before_network(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            main = base / 'main.swift'
            app = base / 'Check.app/Contents'
            binary = app / 'MacOS/Check'
            binary.parent.mkdir(parents=True)
            (app / 'Resources').mkdir()
            (app / 'Info.plist').write_bytes(plistlib.dumps({
                'CFBundleExecutable': 'Check', 'CFBundleIdentifier': 'invalid.example.check',
                'CFBundlePackageType': 'APPL'}))
            shutil.copy(ROOT / 'scripts/macos/source_check.py', app / 'Resources')
            source = ROOT / 'native-shell/Sources/SourceApplicationUpdates.swift'
            main.write_text(source.read_text() + '''
extension ApplicationUpdates {
    static func exercise() {
        let root = CommandLine.arguments[1]
        let result = CommandLine.arguments.count > 2 ? repairAndCheck(root: root) : checkSource(root: root, managed: true)
        print(result.title, result.canRepair, result.detail)
    }
}
ApplicationUpdates.exercise()
''')
            subprocess.run(['xcrun', 'swiftc', '-framework', 'Cocoa', str(main), '-o', str(binary)], check=True)
            root = base / 'anonymous source'
            python = root / '.venv/bin/python'
            python.parent.mkdir(parents=True)
            python.symlink_to(sys.executable)
            env = dict(HOME=str(base), PATH='/usr/bin:/bin', GIT_CONFIG_NOSYSTEM='1',
                       GIT_ALLOW_PROTOCOL='file', GIT_TERMINAL_PROMPT='0')

            def git(*args):
                return subprocess.check_output(['/usr/bin/git', '-C', root, *args], env=env, text=True).strip()

            def check(*args):
                return subprocess.check_output([binary, root, *args], cwd=base, text=True, timeout=20,
                                               env=dict(env, GIT_DIR=str(base / 'unrelated'))).strip()

            self.assertIn('缺少 Git 仓库信息', check())
            git('init', '-q')
            self.assertIn('无法读取本地提交号', check())
            (root / 'scripts/macos').mkdir(parents=True)
            for name in ('source-update.py', 'source_server.py'):
                (root / 'scripts/macos' / name).touch()
            (root / '.gitignore').write_text('.venv/\n')
            git('add', '.')
            git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'fixture')
            git('branch', 'stella-stable')
            remote = base / 'remote.git'
            git('clone', '-q', '--bare', str(root), str(remote))
            git('config', '--global', 'url.' + remote.as_uri() + '.insteadOf',
                'https://github.com/liu-zongjin/apex-legal-os.git')
            self.assertIn('已是最新稳定版本', check())
            (root / 'change').write_text('local edit')
            self.assertIn('本地源码包含修改', check())
            from scripts.macos.source_repair import CATALOG, write_catalog
            revision = git('rev-parse', 'HEAD')
            info = plistlib.loads((app / 'Info.plist').read_bytes())
            info.update(CFBundleIdentifier='com.stella.source.native', StellaManagedSourceUpdate=True,
                        StellaSourceRoot=str(root), StellaSourceRevision=revision)
            (app / 'Info.plist').write_bytes(plistlib.dumps(info))
            (app / 'MacOS/SourceUpdateHelper').touch(mode=0o700)
            shutil.copy(ROOT / 'scripts/macos/source_repair.py', app / 'Resources')
            catalog = app / 'Resources' / CATALOG
            write_catalog(catalog, root, '/usr/bin/git', [revision])
            (root / '.git').rename(base / 'original')
            self.assertIn('缺少 Git 仓库信息 true', check())
            self.assertFalse((root / '.git').exists())
            self.assertIn('版本清单校验失败', check('repair'))
            self.assertFalse((root / '.git').exists())
            info['StellaSourceCatalogDigest'] = hashlib.sha256(catalog.read_bytes()).hexdigest()
            (app / 'Info.plist').write_bytes(plistlib.dumps(info))
            self.assertIn('额外文件', check('repair'))
            (root / 'change').unlink()
            self.assertIn('已恢复本地版本记录', check('repair'))
            self.assertEqual(git('rev-parse', 'HEAD'), revision)
            self.assertIn('已是最新稳定版本', check())
            info['StellaSourceRevision'] = '0' * 40
            (app / 'Info.plist').write_bytes(plistlib.dumps(info))
            self.assertIn('应用构建版本与本地源码不一致', check())

    def test_stage_exit_and_pipe_completion_order(self):
        with tempfile.TemporaryDirectory() as folder:
            main = Path(folder) / 'main.swift'
            binary = Path(folder) / 'test-progress'
            main.write_text('''
import Foundation

// An ERROR may arrive after the process exit notification.
var failed = SourceUpdateProgress()
failed.consume("STATUS 正在获取源码…")
failed.consume("STAGE 2 8 正在获取源码…")
precondition(failed.step == 2 && failed.total == 8)
failed.didExit(1)
precondition(failed.finish() == nil)
failed.consume("ERROR 稳定版本早于本机源码")
failed.didCloseStream()
let failure = failed.finish()!
precondition(!failure.success && failure.message == "稳定版本早于本机源码")
failed.consume("STATUS 正在获取源码…")
precondition(failed.finish() == nil && failed.finished)

// EOF can also precede process exit; no incomplete result is shown as success.
var succeeded = SourceUpdateProgress()
succeeded.consume("STAGE 1 8 等待退出")
succeeded.consume("STAGE 0 8 无效")
precondition(succeeded.step == 1)
succeeded.consume("STAGE 3 8 准备依赖")
succeeded.consume("STAGE 2 8 不得后退")
precondition(succeeded.step == 3 && succeeded.message == "准备依赖")
succeeded.didCloseStream()
precondition(succeeded.finish() == nil)
succeeded.didExit(0)
precondition(succeeded.finish()!.success)

// An inherited open pipe cannot leave an exited process displaying a status.
var incomplete = SourceUpdateProgress()
incomplete.consume("STATUS 正在获取源码…")
incomplete.didExit(0)
let result = incomplete.finish(allowIncompleteStream: true)!
precondition(!result.success && result.message.contains("尚未确认"))
var unexpected = SourceUpdateProgress()
unexpected.consume("STATUS 正在获取源码…")
unexpected.didExit(9)
unexpected.didCloseStream()
let ended = unexpected.finish()!
precondition(!ended.success && ended.message.contains("未完成"))
''', encoding='utf-8')
            subprocess.run(['xcrun', 'swiftc', str(ROOT / 'native-shell/Sources/SourceUpdateProgress.swift'),
                            str(main), '-o', str(binary)], check=True, capture_output=True)
            subprocess.run([str(binary)], check=True, capture_output=True)


if __name__ == '__main__':
    unittest.main()
