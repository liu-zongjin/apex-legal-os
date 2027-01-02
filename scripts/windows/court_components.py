"""Windows court component preflight. Never open a user's accounts."""
import base64
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import time
import zlib

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backend import windows_components as components
from scripts import source_browser_install, source_download
from scripts.python_dependency_locks import check_python
from scripts.windows import source_vc_runtime

# npm package integrity values and SHA-256 of the uncompressed LSTM data.
LANGS = {
    'chi_sim': ('iuErURkPbECDUazgsLn/r3c+tU2y5o5S/w14d0A/YiagfsjYyZKgTo75RUpsGJ311qtu0dIX4hqnXAAjmqf2CA==',
                '9784f7c917c546424b690fcde708ce1f604a4393d08bb51ddab146d7d7c794e6'),
    'eng': ('mbTumm6KQPUHyzTPQaF3ObXYnx0SqqfV2nabqFVQBwD6Kl7PhGSLSzOlfFTWy0P3BjghaSKA2W9GB19Jk+ZcTg==',
            '5dc5d8d640a212c9d6184921ba103b186f50e0fed9ee716c53e6b312b400d747'),
}

# Both pinned npm archives start with the exact traineddata variant used
# by Stella. Only fetch enough of each stream to read that first tar member.
LANG_PARTS = {
    'chi_sim': (21809859, 1712128, '264211b3028db0776a18fa9bc5c03603cc73d5a370eac77e4618a9c481114436'),
    'eng': (13839644, 2949120, '97e02ac65205623cef6c15297e7a3b7c0b6b34fdff347f530be6ed626ab18cd6'),
}


def unpack_language(name, data, *, prefix=False):
    integrity, digest = LANGS[name]
    if prefix:
        _, length, expected = LANG_PARTS[name]
        if len(data) != length or hashlib.sha256(data).hexdigest() != expected:
            raise ValueError('语言分段校验失败')
        data = zlib.decompressobj(31).decompress(data, 4 * 1024 * 1024)
    elif hashlib.sha512(data).digest() != base64.b64decode(integrity):
        raise ValueError('语言包来源校验失败')
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:' if prefix else 'r:gz') as archive:
        path = f'package/4.0.0_best_int/{name}.traineddata.gz'
        member = archive.next() if prefix else archive.getmember(path)
        if not member or member.name != path or not member.isfile():
            raise ValueError('语言包无效')
        raw = gzip.decompress(archive.extractfile(member).read())
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError('语言文件校验失败')
    return raw


def atomic_write(path, raw):
    path.parent.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(raw)
    Path(temp.name).replace(path)


def download_language(name):
    suffix = f'@tesseract.js-data/{name}/-/{name}-1.0.0.tgz'
    urls = [base + suffix for base in ('https://registry.npmmirror.com/',
            'https://repo.huaweicloud.com/repository/npm/', 'https://mirrors.tencent.com/npm/')]
    size, length, part_digest = LANG_PARTS[name]
    full_digest = base64.b64decode(LANGS[name][0]).hex()
    folder = source_download.cache_dir()
    if not source_download.verified(folder / full_digest, size, full_digest):
        try:
            archive = source_download.download(urls, length, part_digest, folder, total=size)
            return unpack_language(name, archive.read_bytes(), prefix=True)
        except (OSError, ValueError, tarfile.TarError, zlib.error, EOFError):
            print('改用完整语言包。', flush=True)
    archive = source_download.download(urls, size, full_digest, folder)
    return unpack_language(name, archive.read_bytes())


def language(name, repair):
    target = components.TESSDATA / (name + '.traineddata')
    digest = LANGS[name][1]
    cache = source_download.cache_dir() / digest
    for path in (target, cache):
        if path.is_file() and not path.is_symlink() and path.stat().st_size < 16 * 1024 * 1024:
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() == digest:
                if path == target:
                    return
                break
    else:
        if not repair:
            raise FileNotFoundError(name)
        raw = download_language(name)
        atomic_write(cache, raw)
    if not repair:
        raise FileNotFoundError(name)
    atomic_write(target, raw)


def packages(path):
    # -I ignores PYTHONUTF8. Keep redirected progress readable on non-Chinese Windows.
    subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', str(ROOT / 'scripts/source_pip_install.py'),
                    '--python', sys.executable, '--', '--only-binary=:all:', '--no-binary=jieba',
                    '--require-hashes', '-r', str(path)], env=dict(os.environ, STELLA_DOWNLOAD_REGION='cn'),
                   check=True, timeout=900, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def ocr(repair, progress=lambda text: None):
    try:
        import tesserocr
    except ImportError:
        if not repair:
            raise
        progress('正在准备扫描件识别。')
        packages(Path(__file__).with_name('requirements-ocr.txt'))
    for name in LANGS:
        progress('正在准备中文识别。' if name == 'chi_sim' else '正在准备英文识别。')
        language(name, repair)
    # Use identical pixels on every Windows language edition, including Server.
    sample = Path(__file__).with_name('ocr-sample.png').read_bytes()
    try:
        text = ''.join(components.local_text(sample).split())
    except RuntimeError:
        print('OCR 引擎无法加载语言文件或读取内置样张。', flush=True)
        raise
    if not all(word in text for word in ('法院', 'Stella', '73025')):
        print('OCR 内置样张未能同时识别中文、英文和数字。', flush=True)
        raise RuntimeError('本地样例识别失败')
    return '中英文扫描件识别正常'


def exercise(driver, path):
    background = os.environ.get('STELLA_BACKGROUND_COMPONENTS') == '1'
    with tempfile.TemporaryDirectory(prefix='stella-browser-', ignore_cleanup_errors=True) as directory:
        child = subprocess.Popen([str(path), '--user-data-dir=' + directory,
                                  *(['--start-minimized'] if background else []),
                                  '--remote-debugging-port=0', '--remote-debugging-address=127.0.0.1',
                                  '--no-first-run', '--no-default-browser-check', '--disable-background-networking',
                                  'about:blank'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            port_file = Path(directory) / 'DevToolsActivePort'
            for _ in range(100):
                if port_file.is_file() or child.poll() is not None:
                    break
                time.sleep(.1)
            port, socket = port_file.read_text().splitlines()[:2]
            if not port.isdecimal() or not socket.startswith('/devtools/browser/'):
                raise RuntimeError('无法核实浏览器连接')
            visible = driver.chromium.connect_over_cdp(f'ws://127.0.0.1:{int(port)}{socket}', timeout=8000)
            try:
                context = visible.contexts[0]
                page = context.pages[0] if background and context.pages else context.new_page()
                page.set_content('<input aria-label="模拟案号">', timeout=5000)
                page.fill('input', '73025', timeout=3000)
                if page.input_value('input', timeout=3000) != '73025':
                    raise RuntimeError('表单回读失败')
                if not background:
                    page.bring_to_front()
            finally:
                visible.close()
        finally:
            if child.poll() is None:
                child.terminate()
            try:
                child.wait(5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
    browser = driver.chromium.launch(executable_path=str(path), headless=True, timeout=12000)
    try:
        page = browser.new_page(offline=True)
        page.set_content('<title>Stella</title>', timeout=5000)
        if page.title() != 'Stella':
            raise RuntimeError('后台浏览器不可用')
    finally:
        browser.close()


def choose_browser(driver, repair, *, exercise_fn=exercise, progress=lambda text: None):
    bundled = Path(driver.chromium.executable_path)
    for name, path in [('chromium', bundled), *components.system_browsers()]:
        if not path.is_file():
            continue
        try:
            exercise_fn(driver, path)
            return name
        except Exception as exc:
            print(f'{name} 自检失败：{type(exc).__name__}', flush=True)
    if not repair:
        raise RuntimeError('缺少可用的受控浏览器')
    progress('正在下载法院服务所需的浏览器，工作台可以继续使用。')
    if source_browser_install.install(full_only=True):
        raise RuntimeError('未能补齐 Chromium')
    exercise_fn(driver, bundled)
    return 'chromium'


def previous_check():
    path = os.environ.get('STELLA_PREVIOUS_COMPONENTS')
    try:
        if path and Path(path).is_file() and not Path(path).is_symlink():
            old = json.loads(Path(path).read_text(encoding='utf-8'))
            if isinstance(old,dict) and old.get('ready') is True:
                return old
    except (ValueError,OSError):
        pass
    return {}


def browser_identity(path):
    import importlib.metadata
    st = path.stat()
    return [str(path.resolve()),st.st_size,st.st_mtime_ns,importlib.metadata.version('playwright'),
            hashlib.sha256(Path(__file__).read_bytes()).hexdigest()]


def check(repair=False):
    check_python(venv=True)
    if sys.platform != 'win32':
        raise RuntimeError('仅支持 Windows 源码版')
    started = time.monotonic()
    checks = {}
    previous = previous_check() if repair else {}
    identities = {}

    def progress(text):
        if repair:
            try:
                components.save(components.PROGRESS, text)
            except OSError:
                pass  # A busy progress file must not break either check.

    def measure(name, fn, failed):
        t = time.monotonic()
        try:
            info = fn()
            result = {'ok': True, 'detail': info}
        except source_vc_runtime.RepairError as exc:
            result = {'ok': False, 'detail': str(exc), 'error': type(exc).__name__}
        except Exception as exc:
            result = {'ok': False, 'detail': failed, 'error': type(exc).__name__}
        result['seconds'] = round(time.monotonic() - t, 2)
        reason = '' if result['ok'] else f" [{result['error']}]"
        print(f"{name} · {result['detail']}{reason} ({result['seconds']}s)", flush=True)
        return result

    def runtime():
        return source_vc_runtime.ensure(repair, progress)

    def driver():
        try:
            from playwright import sync_api
        except ImportError:
            if not repair:
                raise
            packages(ROOT / 'requirements/locks/windows-x64.txt')
            from playwright import sync_api
        return 'Playwright 已加载'

    def verify_browser():
        from playwright.sync_api import sync_playwright
        with sync_playwright() as driver:
            paths = dict(components.system_browsers(),chromium=Path(driver.chromium.executable_path))
            old = previous.get('browser')
            current = paths.get(old)
            if (current and current.is_file() and previous.get('identity',{}).get('browser')==browser_identity(current)):
                identities['browser'] = browser_identity(current)
                print('受控浏览器及驱动版本未变，沿用上次实测结果。',flush=True)
                return old
            progress('正在检查本机浏览器，可能短暂出现空白测试窗口。')
            result = choose_browser(driver, repair, progress=progress)
            identities['browser'] = browser_identity(paths[result])
            return result

    def openssl():
        from backend.phone_sync_material import _openssl
        subprocess.run([str(_openssl()), 'version'], check=True, timeout=5,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return '手机局域网证书工具可用'

    progress('正在检查手机连接和本地识别。')
    checks['tls'] = measure('局域网',openssl,'请修复 Git for Windows 自带的 OpenSSL')
    checks['runtime'] = measure('ONNX', runtime, '一张网识别没有通过检查。请点「检查并修复」，仍有问题请联系支持人员')
    checks['driver'] = measure('Playwright', driver, 'Playwright 组件缺失或加载失败')
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(2) as pool:
        scan = pool.submit(measure, 'OCR', lambda: ocr(repair, progress), '本地识别引擎或语言包未通过检查')
        checks['browser'] = measure('浏览器', verify_browser, '受控浏览器连接失败，请检查网络或单位管理策略')
        if not scan.done():
            progress('正在完成扫描件识别测试。')
        checks['ocr'] = scan.result()
    problems = [item['detail'] for item in checks.values() if not item['ok']]
    result = {'ready': not problems, 'checks': checks, 'identity': identities, 'seconds': round(time.monotonic() - started, 2),
              'browser': checks['browser']['detail'] if checks['browser']['ok'] else '',
              'message': '。'.join(problems) or '一张网本机自检通过。登录及本人验证需在官网完成。'}
    if repair:
        components.save(components.STATUS, result)
    return result


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--repair', action='store_true')
    action.add_argument('--queue', action='store_true')
    args = parser.parse_args()
    if args.queue:
        check_python(venv=True)
        components.queue_first_install()
        sys.exit(0)
    if args.repair:
        from scripts.windows.bootstrap_engine import exclusive_lock
        with exclusive_lock(components.ENV / '.stella-components.lock'):
            report = check(True)
    else:
        report = check()
    print(report['message'], flush=True)
    sys.exit(0 if report['ready'] else 2)
