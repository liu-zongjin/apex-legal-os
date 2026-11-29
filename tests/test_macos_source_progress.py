"""Exercise the updater's state machine with real Swift on macOS."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == 'darwin' and shutil.which('xcrun'), 'requires macOS Swift')
class SourceUpdateProgressTests(unittest.TestCase):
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
