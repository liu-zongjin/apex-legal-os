"""Finder first install. Keep the verified checkout outside the download folder."""
import fcntl
import os
from pathlib import Path
import re
import signal
import ssl
import subprocess
import sys
import tempfile
import time

ROUTES = Path(__file__).resolve().parents[1] / 'source_routes.py'
SYSTEM_APP = Path('/Applications/Stella Source.app')
STEPS = {
    'check': '正在检查电脑和可用工具',
    'install': '正在下载并安装所需文件，连接中断会自动重试',
    'diagnose': '正在检查文件是否齐全',
    'client': '正在创建 Stella 应用，这一步需要几分钟',
    'verify': '正在后台用空白资料试开工作台，完成后会自动退出',
}
DIALOG = '''on run args
  activate
  set labelText to item 2 of args
  if labelText is "" then
    display dialog (item 1 of args) with title "安装 Stella" buttons {"知道了"} default button 1
  else
    display dialog (item 1 of args) with title "安装 Stella" buttons {"关闭", labelText} default button labelText cancel button "关闭"
  end if
end run'''


def prompt(message, action=''):
    print('\n' + message, flush=True)
    return subprocess.run(['/usr/bin/osascript', '-', message, action], input=DIALOG, text=True,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def environment():
    env = {k: v for k, v in os.environ.items() if not k.startswith('STELLA_')}
    env.update(STELLA_DOWNLOAD_REGION='cn', STELLA_PYTHON=sys.executable, PYTHONUTF8='1',
               PYTHONUNBUFFERED='1', GIT_TERMINAL_PROMPT='0')
    # The python.org installer may not have set up its default CA bundle yet.
    if (not env.get('SSL_CERT_FILE') and not ssl.get_default_verify_paths().cafile
            and Path('/etc/ssl/cert.pem').is_file()):
        env['SSL_CERT_FILE'] = '/etc/ssl/cert.pem'
    return env


def run_stage(args, env, title, timeout):
    """Show only stage names, never raw logs, local paths or proxy settings."""
    started = time.monotonic()
    previous = None
    answer = None
    message = title
    with tempfile.TemporaryFile() as log, tempfile.TemporaryFile() as revision:
        output = revision if '--bootstrap' in args else log
        child = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=output, stderr=log,
                                 env=env, start_new_session=True)
        try:
            while True:
                size = os.fstat(log.fileno()).st_size
                tail = os.pread(log.fileno(), min(8192, size), max(0, size-8192)).decode('utf-8', 'replace')
                stages = re.findall(r'^正在执行 (\w+)\s*$', tail, re.M)
                if stages:
                    message = STEPS.get(stages[-1], message)
                if output is revision and '秒后自动重试' in tail:
                    message = '网络不稳定，正在自动重连并核对版本'
                if '下载未完成' in tail and message == STEPS['install']:
                    message = '正在更换下载线路，已保留进度'
                if '依赖取件和校验完成' in tail and message in (STEPS['install'], '正在更换下载线路，已保留进度'):
                    message = '正在安装运行工具并准备浏览器'
                elapsed = int(time.monotonic() - started)
                state = (message, elapsed // 10)
                if state != previous:
                    print(f'{message}（已用 {elapsed} 秒）', flush=True)
                    previous = state
                if child.poll() is not None:
                    if child.returncode == 0:
                        answer = os.pread(output.fileno(), 128, 0).strip()
                    return answer, message
                if elapsed >= timeout:
                    return None, message + '，等待超时'
                time.sleep(.5)
        finally:
            if child.poll() is None:
                try:
                    os.killpg(child.pid, signal.SIGTERM)
                    child.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    os.killpg(child.pid, signal.SIGKILL)
                    child.wait()
                except ProcessLookupError:
                    pass


def install(home, storage):
    app = home / 'Applications/Stella Source.app'
    env = environment()
    root = revision = None
    while True:
        if any(os.path.lexists(path) for path in (app, SYSTEM_APP,
                                                   home/'Library/Application Support/StellaSource')):
            prompt('检测到已有应用或资料。已停止安装，请从原来的图标打开并检查更新。')
            return 1
        if root is None:
            root = Path(tempfile.mkdtemp(prefix='first-', dir=storage)) / 'source'
        args = [sys.executable, '-I', '-B', '-S', str(ROUTES), '--bootstrap', str(root)]
        if revision:
            args.extend(['--resume-revision', revision])
        verified, _ = run_stage(args, env, '正在从国内下载并核实 Stella', 900)
        if not verified or not re.fullmatch(rb'[0-9a-f]{40}', verified):
            if not prompt('暂时无法确认下载的版本。请检查网络和系统时间，原有文件已保留。', '重新获取'):
                return 1
            root = revision = None
            continue
        revision = verified.decode('ascii')
        result, stage = run_stage(['/bin/bash', str(root/'scripts/macos/source-install.sh'), 'quick'],
                                  env, STEPS['check'], 2700)
        if result is not None and app.is_dir() and not app.is_symlink():
            if prompt('安装完成。以后可以从“应用程序”打开 Stella Source。', '打开 Stella'):
                if subprocess.run(['/usr/bin/open', str(app)]).returncode:
                    prompt('已安装成功，请在访达的“应用程序”中双击 Stella Source。')
            return 0
        if os.path.lexists(app):
            prompt('已保留同名应用，未重新安装。请检查原来的 Stella 入口。')
            return 1
        if stage.startswith(STEPS['verify']):
            help_text = '试开应用未通过，尚未放入“应用程序”。请重试，若仍失败请联系维护者。'
        elif stage.startswith(STEPS['client']):
            help_text = '未能创建应用。请检查“应用程序”文件夹的可用空间和写入权限。'
        elif stage.startswith(STEPS['check']):
            help_text = '请确认 Apple 开发工具和 Python 已安装完成，再试一次。'
        else:
            help_text = '请检查网络和可用空间。重试会复用已核验的下载。'
        if not prompt(f'安装未完成。上一步为“{stage}”。{help_text}', '重试'):
            return 1
        venv = root/'.venv'
        if os.path.lexists(venv) and (venv.is_symlink() or not (venv/'.stella-source-managed').is_file()):
            root = revision = None


def main():
    home = Path.home()
    storage = home/'Library/Application Support/StellaSourceCode'
    try:
        storage.mkdir(mode=0o700, parents=True, exist_ok=True)
        if storage.is_symlink():
            raise OSError('linked install folder')
        with os.fdopen(os.open(storage/'.install.lock', os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600), 'wb') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                prompt('另一个窗口正在安装 Stella。请返回原来的窗口，无需重复打开。')
                return 1
            return install(home, storage)
    except OSError:
        prompt('无法继续安装。请检查电脑是否有足够空间，以及能否在个人文件夹中保存文件。')
        return 1


if __name__ == '__main__':
    signal.signal(signal.SIGHUP, lambda *_: sys.exit(1))
    sys.exit(main())
