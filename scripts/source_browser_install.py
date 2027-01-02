"""Install pinned Playwright assets from China first, then their official origins."""
import argparse
import http.server
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
if __package__:
    from . import source_download
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import source_download

LOCK = Path(__file__).with_name('source-browser-files.json')
DOWNLOAD_SECONDS = 900
FINISH_SECONDS = 60


def mirror_url(path, *, official=False):
    if path.startswith('/builds/cft/'):
        base = ('https://storage.googleapis.com/chrome-for-testing-public/' if official
                else 'https://cdn.npmmirror.com/binaries/chrome-for-testing/')
        return base + path[len('/builds/cft/'):]
    if path.startswith(('/builds/ffmpeg/', '/builds/winldd/')):
        base = ('https://playwright.download.prss.microsoft.com/dbazure/download/playwright' if official
                else 'https://cdn.npmmirror.com/binaries/playwright')
        return base + path
    raise ValueError('未登记的浏览器资源')


def verified_download(path, lock, folder, *, deadline=None):
    size, digest = lock[path]
    # npmmirror.com/mirrors redirects to the primary CDN. Keep the independent
    # origin out of mirror probes, and reuse the same verified partial file.
    return source_download.download([mirror_url(path)], size, digest, folder, deadline=deadline,
                                    browser_fallback=mirror_url(path, official=True))


def run_installer(command, env, server, stop):
    # Launch the pinned Playwright CLI directly, just as python -m playwright
    # does. This way the timeout controls our own driver, not a Python wrapper.
    from playwright._impl._driver import compute_driver_executable, get_driver_env
    driver = [*compute_driver_executable(), *command]
    with subprocess.Popen(driver, env={**get_driver_env(), **env}, stdin=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as process:
        try:
            while process.poll() is None:
                remaining = stop - time.monotonic()
                if remaining <= 0:
                    print('浏览器准备超时，已保留下载进度。请稍后重试。', file=sys.stderr, flush=True)
                    return 1
                server.timeout = min(remaining, .25)
                server.handle_request()
            return process.returncode
        finally:
            if process.poll() is None:
                process.kill()


def install(*, full_only=False, domestic=True):
    command = ['install']
    if full_only:
        command.append('--no-shell')
    command.append('chromium')
    env = dict(os.environ, PLAYWRIGHT_SKIP_BROWSER_GC='1')
    if not domestic:
        return subprocess.run([sys.executable, '-m', 'playwright', *command], env=env, check=False,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).returncode
    # Playwright decides which files are actually missing. Only immutable,
    # allowlisted, verified files can be served to this invocation.
    lock = json.loads(LOCK.read_text(encoding='utf-8'))
    folder = source_download.cache_dir()
    prefix = '/' + secrets.token_hex(24)
    failures = set()
    deadline = time.monotonic() + DOWNLOAD_SECONDS
    stop = deadline + FINISH_SECONDS

    class Assets(http.server.BaseHTTPRequestHandler):
        timeout = 10

        def log_message(self, *args):
            pass

        def do_GET(self):
            path = self.path[len(prefix):]
            if not self.path.startswith(prefix + '/') or path not in lock or path in failures:
                self.send_error(404)
                return
            try:
                local = verified_download(path, lock, folder, deadline=deadline)
            except (OSError, ValueError) as exc:
                failures.add(path)
                print(f'浏览器文件下载未完成：{path} ({type(exc).__name__})', file=sys.stderr, flush=True)
                self.send_error(502)
                return
            with local.open('rb') as stream:
                self.send_response(200)
                self.send_header('Content-Length', str(lock[path][0]))
                self.end_headers()
                while block := stream.read(256 * 1024):
                    if time.monotonic() >= stop:
                        return
                    self.wfile.write(block)

    with http.server.HTTPServer(('127.0.0.1', 0), Assets) as server:
        host = f'http://127.0.0.1:{server.server_port}{prefix}'
        env.pop('PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD', None)
        env.update(PLAYWRIGHT_DOWNLOAD_HOST=host, PLAYWRIGHT_CHROMIUM_DOWNLOAD_HOST=host,
                   PLAYWRIGHT_DOWNLOAD_CONNECTION_TIMEOUT=str((DOWNLOAD_SECONDS + FINISH_SECONDS) * 1000),
                   NO_PROXY='127.0.0.1,localhost', no_proxy='127.0.0.1,localhost')
        # Serve on the calling thread so a failed CLI cannot leave a background
        # downloader running or wait forever for HTTPServer.shutdown().
        return run_installer(command, env, server, stop)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--full-only', action='store_true')
    args = parser.parse_args()
    sys.exit(install(full_only=args.full_only))
