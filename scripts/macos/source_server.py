"""macOS source client backend, using a separate user profile and lifecycle lock."""
import argparse
import fcntl
import datetime
import json
import os
from pathlib import Path
import sys
import uuid

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.python_dependency_locks import check_python
from scripts.windows.source_server import mark_source_ready, prepare_runtime
from scripts.macos.source_check import checkout, CheckoutProblem


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--runtime', type=Path, required=True)
    parser.add_argument('--ready-token', required=True)
    parser.add_argument('--port', type=int, default=18866)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error('port must be between 1024 and 65535')
    token = str(uuid.UUID(args.ready_token))
    try:
        check_python(venv=True)
    except ValueError as exc:
        parser.error(str(exc))
    runtime = args.runtime.expanduser().resolve()
    runtime.mkdir(parents=True, exist_ok=True)
    with (runtime / 'source.lock').open('a+b') as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit('此资料目录正在使用中。请等待备份或切换结束，或退出使用同一资料的 Stella，再重新打开。')
        try:
            _, revision, _ = checkout(ROOT)
        except CheckoutProblem as exc:
            # Keep the existing backup-on-unknown-version behavior and allow
            # access to the user's work even when updates cannot be performed.
            revision = None
            print(json.dumps({'event': 'source_git_check', 'reason': exc.title}, ensure_ascii=False), flush=True)
        print(json.dumps({'event': 'source_server_start',
                          'time': datetime.datetime.now(datetime.timezone.utc).isoformat(),
                          'revision': revision, 'runtime': str(runtime), 'port': args.port},
                         ensure_ascii=False), flush=True)
        prepare_runtime(runtime, args.port, revision)
        if os.environ.get('STELLA_SOURCE_TEST_DISABLE_STATISTICS') == '1':
            os.environ['STELLA_SOURCE_STATISTICS'] = '0'
            if os.environ.get('STELLA_SOURCE_TEST_AUTO_QUIT') and os.environ.get('STELLA_SOURCE_RUNTIME'):
                os.environ.update(STELLA_SOURCE_ISOLATED_VERIFY='1',
                                  COURT_ONLINE_SCHEDULER_DISABLED='1', STELLA_DISABLE_CALENDAR_BRIDGE='1',
                                  JUDICIAL_SMS_SCHEDULER_DISABLED='1', RADAR_SCHEDULER_DISABLED='1')
        os.environ['LEGAL_KB_CORS_ORIGINS'] = f'http://localhost:{args.port},http://127.0.0.1:{args.port}'
        os.chdir(ROOT)
        import uvicorn
        from backend.main import app
        from backend.phone_sync import install_phone_sync
        install_phone_sync(app, runtime, args.port)
        ready = runtime / ('server-ready-' + token)
        class Server(uvicorn.Server):
            async def startup(self, sockets=None):
                await super().startup(sockets=sockets)
                if self.started:
                    mark_source_ready(runtime, revision)
                    print(json.dumps({'event': 'source_ready_marker', 'revision': revision,
                                      'written': bool(revision)}, ensure_ascii=False), flush=True)
                    ready.touch()
        try:
            Server(uvicorn.Config(app, host='127.0.0.1', port=args.port,
                                  access_log=False, log_level='warning')).run()
        finally:
            ready.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
