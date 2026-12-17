"""Exercise the real Mac update transaction using only disposable CI paths."""
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import tempfile
import time
from contextlib import redirect_stdout
from unittest.mock import patch
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
RUNNER = Path(os.environ['RUNNER_TEMP']).resolve(strict=True)
APP = Path(os.environ['STELLA_SOURCE_APP_DIR']).resolve(strict=True)
if RUNNER not in ROOT.parents or RUNNER not in APP.parents:
    raise RuntimeError('This integration test only operates on a checkout and app under RUNNER_TEMP')

spec = importlib.util.spec_from_file_location('one_click_update', ROOT / 'scripts/macos/source-update.py')
update = importlib.util.module_from_spec(spec)
spec.loader.exec_module(update)


def git(*args):
    return subprocess.check_output(['/usr/bin/git', *map(str, args)], text=True, stderr=subprocess.DEVNULL).strip()


def wait_home(port, child, timeout=120):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and child.poll() is None:
        try:
            with update.local_request(f'http://127.0.0.1:{port}/', timeout=2) as response:
                if response.status == 200 and b'<html' in response.read(8192).lower():
                    return
        except (OSError, urllib.error.URLError):
            time.sleep(.5)
    raise RuntimeError('Disposable client did not start')


def request(port, path, data=None):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(f'http://127.0.0.1:{port}' + path, data=body,
                                 headers={'Content-Type': 'application/json'} if body else {})
    with update.local_request(req, timeout=30) as response:
        return response.read()


class DiagnosticTemporaryDirectory(tempfile.TemporaryDirectory):
    def __exit__(self, kind, value, trace):
        if kind is not None:
            for path in list(Path(self.name).rglob('*.log'))[:5]:
                print('Disposable test log:', path, flush=True)
                print(path.read_text(encoding='utf-8', errors='replace')[-16000:], flush=True)
        return super().__exit__(kind, value, trace)


with DiagnosticTemporaryDirectory(prefix='stella-real-update-', dir=RUNNER) as folder:
    base = Path(folder)
    runtime = base / 'runtime'
    runtime.mkdir()
    (runtime / 'uploads').mkdir()
    (runtime / 'uploads/fixture.txt').write_text('anonymous attachment', encoding='utf-8')
    port = update.free_port()
    environment = dict(os.environ, STELLA_SOURCE_RUNTIME=str(runtime), STELLA_SOURCE_TEST_PORT=str(port),
                       STELLA_SOURCE_TEST_AUTO_QUIT='20', STELLA_SOURCE_TEST_DISABLE_STATISTICS='1')
    initial = subprocess.Popen([str(APP / 'Contents/MacOS/Stella')], env=environment,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_home(port, initial)
        request(port, '/api/case-manager/cases', {'title': 'Anonymous one-click update case', 'require_new_case': True})
        if initial.wait(timeout=150) != 0:
            raise RuntimeError('Disposable original app did not exit normally')
    finally:
        if initial.poll() is None:
            initial.terminate()
            initial.wait(timeout=30)

    court_profile = runtime / 'data/court_online_service/browser-profiles/acct_0123456789abcdef'
    court_profile.mkdir(parents=True, exist_ok=True)
    locks = {
        'RunningChromeVersion': '1.0.0.0:1',
        'SingletonCookie': '1234',
        'SingletonLock': socket.gethostname() + '-99999999',
        'SingletonSocket': str(base / 'unused-test-socket'),
    }
    for name, target in locks.items():
        (court_profile / name).symlink_to(target)

    bare, author = base / 'remote.git', base / 'author'
    git('clone', '--bare', str(ROOT), str(bare))
    git('clone', str(bare), str(author))
    git('-C', author, '-c', 'user.name=CI', '-c', 'user.email=ci@example.invalid',
        'commit', '--allow-empty', '-qm', 'one-click update fixture')
    target = git('-C', author, 'rev-parse', 'HEAD')
    git('-C', author, 'push', str(bare), 'HEAD:' + update.STABLE_REF)

    def build_using_test_environment(candidate, candidate_app, managed, log, current_root):
        # Reuse the fixture's existing dependencies only inside this disposable
        # integration test. Production builds its own independent environment.
        venv = candidate / '.venv'
        venv.mkdir()
        for entry in (ROOT / '.venv').iterdir():
            if entry.name == '.stella-source-managed':
                shutil.copyfile(entry, venv / entry.name)
            else:
                (venv / entry.name).symlink_to(entry.resolve(), target_is_directory=entry.is_dir())
        env = dict(os.environ, STELLA_SOURCE_APP_DIR=str(candidate_app))
        update.run_step(['/bin/bash', str(candidate / 'scripts/macos/source-install.sh'), 'client'], env, log, 1800)

    real_popen, real_request, real_launch = subprocess.Popen, update.local_request, update.launch_updated
    launched = []
    new_port = update.free_port()

    def patched_popen(*args, **kwargs):
        child_env = kwargs.get('env')
        if child_env and child_env.get('STELLA_SOURCE_UPDATE_CHECK_TOKEN'):
            child_env.update(STELLA_SOURCE_TEST_PORT=str(new_port), STELLA_SOURCE_TEST_AUTO_QUIT='20',
                             STELLA_SOURCE_TEST_DISABLE_STATISTICS='1')
        child = real_popen(*args, **kwargs)
        if child_env and child_env.get('STELLA_SOURCE_UPDATE_CHECK_TOKEN'):
            launched.append(child)
        return child

    def patched_request(url, timeout):
        if isinstance(url, str) and url.startswith('http://127.0.0.1:18866/'):
            url = url.replace('127.0.0.1:18866', f'127.0.0.1:{new_port}', 1)
        return real_request(url, timeout)

    def launch_and_verify(app, profile, revision):
        with patch.object(update.subprocess, 'Popen', side_effect=patched_popen), \
             patch.object(update, 'local_request', side_effect=patched_request):
            if not real_launch(app, profile, revision):
                return False
        cases = json.loads(request(new_port, '/api/case-manager/cases'))['items']
        assert any(row['title'] == 'Anonymous one-click update case' for row in cases)
        assert launched and launched[0].poll() is None
        return True

    # The production cleanup probes the fixed live port; route that probe to
    # this disposable test client's isolated port without touching a real app.
    original_opener = urllib.request.build_opener
    class TestOpener:
        def __init__(self, *handlers):
            self.wrapped = original_opener(*handlers)
        def open(self, url, *args, **kwargs):
            if isinstance(url, str):
                url = url.replace('127.0.0.1:18866', f'127.0.0.1:{new_port}')
            return self.wrapped.open(url, *args, **kwargs)

    arguments = ['source-update.py', '--root', str(ROOT), '--app', str(APP), '--runtime', str(runtime),
                 '--revision', target, '--parent-pid', '99999999']
    output = io.StringIO()
    with patch.object(update, 'OFFICIAL', bare.as_uri()), patch('sys.argv', arguments), \
         patch.object(update, 'build_candidate', side_effect=build_using_test_environment), \
         patch.object(update, 'launch_updated', side_effect=launch_and_verify), \
         patch.object(urllib.request, 'build_opener', side_effect=TestOpener), redirect_stdout(output):
        if update.main() != 0:
            raise RuntimeError('Update transaction failed')
    previous = Path(next(line[9:] for line in output.getvalue().splitlines() if line.startswith('PREVIOUS ')))
    backup = Path(next(line[7:] for line in output.getvalue().splitlines() if line.startswith('BACKUP ')))
    assert not previous.exists() and not backup.exists() and APP.is_dir()
    assert (runtime / 'uploads/fixture.txt').read_text() == 'anonymous attachment'
    assert all((court_profile / name).is_symlink() and os.readlink(court_profile / name) == target
               for name, target in locks.items())
    with sqlite3.connect(runtime / 'legal_kb.db') as database:
        assert database.execute("SELECT count(*) FROM case_manager_cases WHERE title=?",
                                ('Anonymous one-click update case',)).fetchone()[0] == 1
    assert 'CLEANUP ' in output.getvalue()
    assert launched[0].wait(timeout=150) == 0
    print('One-click transaction preserved data and removed the verified backup and previous app.')
