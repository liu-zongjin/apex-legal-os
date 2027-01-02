import hashlib
import base64
import gzip
import importlib.util
import sys
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import time
from types import SimpleNamespace
import unittest
import zipfile
from unittest.mock import patch, Mock

from scripts import source_browser_install as assets, source_routes as routes, source_checkout as checkout
from scripts import source_captcha, source_jieba, source_wheels, source_download as download
from tests.source_record_fixture import fixture_record
from scripts.windows import court_components as components


def git(*args):
    return subprocess.check_output(['git', *map(str, args)], text=True, stderr=subprocess.PIPE).strip()


class RouteTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('openssl'), 'OpenSSL CLI')
    def test_manifest_is_signed_scoped_and_expires(self):
        with tempfile.TemporaryDirectory() as tmp:
            key, pub = Path(tmp)/'private', Path(tmp)/'public'
            subprocess.run(['openssl', 'genrsa', '-out', str(key), '2048'], check=True, stderr=subprocess.PIPE)
            subprocess.run(['openssl', 'rsa', '-in', str(key), '-pubout', '-out', str(pub)], check=True, stderr=subprocess.PIPE)
            now = int(time.time())
            def make(issued, sequence=1):
                return fixture_record(key, 'b'*40, sequence, dict.fromkeys(routes.INPUTS,'a'*64), issued)
            envelope = make(now)
            self.assertEqual(routes.signed_target(envelope, pub, 'openssl')['revision'], 'b'*40)
            forged = json.loads(envelope)
            forged['payload'] = json.loads(make(now, 2))['payload']
            with self.assertRaises(subprocess.CalledProcessError):
                routes.signed_target(json.dumps(forged), pub, 'openssl')
            for invalid in (make(now + 120), make(now - 8 * 86400), make(now, 0)):
                with self.assertRaises(ValueError):
                    routes.signed_target(invalid, pub, 'openssl')
            with patch.object(routes, 'STABLE', 'refs/heads/main'), self.assertRaises(ValueError):
                routes.signed_target(envelope, pub, 'openssl')

    @unittest.skipUnless(shutil.which('openssl'), 'OpenSSL CLI')
    def test_real_signed_git_only_bootstrap_windows_and_mac_checks_and_two_updates(self):
        """Only the local repository is reachable. No mocks for signature, discovery, fetch or checkout."""
        from scripts.windows.source_worker import check_source_update
        with tempfile.TemporaryDirectory(prefix='stella-git-only-') as path:
            base = Path(path).resolve()
            repository = base / 'source'
            client = base / 'Stella 客户端'
            versions = base / 'versions'
            versions.mkdir()
            key = base / 'temporary.key'
            public = base / 'source-release.pub'
            config = base / '.gitconfig'
            trace = base / 'git-trace'
            git('config', '--file', config, 'url.' + repository.as_uri() + '.insteadOf', routes.GITEE)
            metadata = base / 'announcements.git'
            git('init', '--bare', metadata)
            git('config', '--file', config, 'url.' + metadata.as_uri() + '.insteadOf', routes.METADATA)
            self.enterContext(patch.dict(os.environ, GIT_CONFIG_GLOBAL=str(config), GIT_CONFIG_NOSYSTEM='1',
                                         HOME=str(base), GIT_ALLOW_PROTOCOL='file', GIT_TRACE=str(trace)))
            self.enterContext(patch.object(routes, 'KEY', public))
            subprocess.run(['openssl','genrsa','-out',key,'2048'], check=True, stderr=subprocess.PIPE)
            subprocess.run(['openssl','rsa','-in',key,'-pubout','-out',public], check=True, stderr=subprocess.PIPE)
            git('init', repository)
            def author(*args):
                return git('-C', repository, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', *args)
            author('checkout', '-b', 'stella-stable')
            for name in routes.INPUTS:
                item = repository/name
                item.parent.mkdir(parents=True, exist_ok=True)
                item.write_bytes(public.read_bytes() if item.suffix=='.pub' else b'locked\n')
            helper = repository/'scripts/source_routes.py'
            shutil.copyfile(routes.__file__, helper)
            def release(number, invalid=False):
                (repository/'version').write_text(str(number))
                author('add', '.')
                author('commit', '-qm', str(number))
                revision = author('rev-parse', 'HEAD')
                inputs = routes.locked_inputs(repository)
                if invalid:
                    inputs[routes.INPUTS[0]] = '0'*64
                envelope = fixture_record(key, revision, number, inputs, int(time.time()),
                                          delegated=number in (1, 3))
                def announce(*args, data=b''):
                    return subprocess.check_output(['git', '-C', metadata, '-c', 'user.name=Test',
                        '-c', 'user.email=test@example.invalid', *args], input=data).decode().strip()
                blob = announce('hash-object','-w','--stdin',data=envelope)
                tree = announce('mktree',data=f'100644 blob {blob}\t{routes.DOCUMENT}\n'.encode())
                announce('update-ref', routes.RELEASES, announce('commit-tree', tree, '-m', 'signed'))
                return revision
            def menu(*args):
                return subprocess.check_output([sys.executable, '-I', '-B', '-S', base/'source_routes.py',
                                                *args],text=True).strip()
            initial = release(1)
            advertised = routes.probe(base, 'git', routes.GITEE)
            self.assertEqual(advertised.get(routes.STABLE), initial, trace.read_text()[-800:])
            self.assertNotIn(routes.RELEASES, advertised)
            doc = routes.read_document('git', base)
            self.assertEqual(routes.signed_target(doc, public, 'openssl')['revision'], initial)
            shutil.copyfile(helper, base/'source_routes.py')
            self.assertEqual(menu('--bootstrap',client), initial)
            trace.write_text('')
            self.assertEqual(menu('--bootstrap',client,'--resume-revision',initial),initial)
            self.assertNotIn('fetch --no-tags --depth=1 '+routes.GITEE,trace.read_text())
            (client/'version').write_text('modified')
            with self.assertRaises(routes.Unavailable):
                routes.bootstrap(client,'git',resume_revision=initial)
            self.assertEqual((client/'version').read_text(),'modified')
            (client/'version').write_text('1')
            with self.assertRaises(routes.Unavailable):
                routes.bootstrap(client,'git',resume_revision='f'*40)
            self.assertFalse(check_source_update(client)['available'])
            self.assertEqual(menu(client,shutil.which('git')),initial)
            with self.assertRaises(routes.Unavailable):
                routes.bootstrap(client, 'git')
            # Simulate an old GitHub-origin installation. Changing its origin is not required.
            git('-C',client,'remote','set-url','origin',routes.GITHUB)
            trace.write_text('')
            current = client
            before = initial
            for number in [2, 3]:
                expected = release(number)
                self.assertEqual(menu(current,shutil.which('git')),expected)
                notice = check_source_update(current)
                self.assertTrue(notice['available'])
                self.assertEqual(notice['build'],expected)
                candidate = checkout.prepare(versions,current,before,expected,independent=True)
                self.assertEqual(git('-C',current,'rev-parse','HEAD'),before)
                self.assertEqual(git('-C',candidate,'rev-parse','HEAD'),expected)
                self.assertFalse(check_source_update(candidate)['available'])
                current, before = candidate, expected
            wrong = release(4, invalid=True)
            with self.assertRaises(checkout.CheckoutError):
                checkout.prepare(versions,current,before,wrong,independent=True)
            with self.assertRaises(ValueError):
                routes.bootstrap(base/'invalid', 'git')
            self.assertFalse((base/'invalid'/'version').exists())
            self.assertIn(routes.GITEE,trace.read_text())
            self.assertIn(routes.METADATA,trace.read_text())
            self.assertNotIn(routes.GITHUB,trace.read_text())
            self.assertEqual(git('-C',client,'remote','get-url','origin'),routes.GITHUB)
            self.assertEqual(git('-C',client,'rev-parse','HEAD'),initial)

    def test_stale_and_unsigned_mirror_cannot_attest_a_tip(self):
        a,b='a'*40,'b'*40
        with patch.object(routes,'mirror_authority',return_value=None):
            probe=Mock(side_effect=[{routes.STABLE:a},{routes.STABLE:b}])
            with patch.object(routes,'probe',probe):
                self.assertEqual(routes.discover('.', 'git')[routes.STABLE], b)
            self.assertEqual([c.args[2] for c in probe.call_args_list], [routes.GITEE, routes.GITHUB])
            with patch.object(routes,'probe',side_effect=[{routes.STABLE:a},{}]), self.assertRaises(routes.Unavailable):
                routes.discover('.', 'git')
            with patch.object(routes,'probe',side_effect=[{routes.STABLE:a},{routes.STABLE:b}]), self.assertRaises(routes.Unavailable):
                routes.transports('.', 'git', a)

    def test_both_original_remotes_and_one_reachable_route_two_upgrades(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp).resolve()
            repo=base/'author'
            git('init', repo)
            git('-C',repo,'checkout','-b','stella-stable')
            for name in routes.INPUTS:
                path=repo/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(routes.KEY.read_bytes() if name.endswith('.pub') else b'locked\n')
            git('-C',repo,'add','.')
            revisions=[]
            for i in range(3):
                git('-C',repo,'-c','user.email=ci@example.invalid','-c','user.name=CI',
                    'commit','--allow-empty','-m',str(i))
                revisions.append(git('-C',repo,'rev-parse','HEAD'))
            for i,(origin,domestic) in enumerate([(o,d) for o in (routes.GITHUB,routes.GITEE) for d in (True,False)]):
                with self.subTest(origin=origin, domestic=domestic):
                    old=base/f'old{i}'
                    versions=base/f'versions{i}'
                    versions.mkdir()
                    git('clone',repo,old)
                    git('-C',old,'checkout','--detach',revisions[0])
                    git('-C',old,'remote','set-url','origin',origin)
                    unreachable=(base/'absent.git').as_uri()
                    with patch.object(routes,'GITHUB',unreachable if domestic else repo.as_uri()), \
                         patch.object(routes,'GITEE',repo.as_uri() if domestic else unreachable):
                        current=old
                        for previous,revision in zip(revisions,revisions[1:]):
                            git('-C',repo,'update-ref',routes.STABLE,revision)
                            signed=dict(revision=revision,inputs=routes.locked_inputs(repo),expires=int(time.time())+300) if domestic else None
                            with patch.object(routes,'mirror_authority',return_value=signed):
                                self.assertEqual(routes.discover(current,'git')[routes.STABLE],revision)
                                candidate=checkout.prepare(versions,current,previous,revision,
                                    official=routes.GITHUB,independent=True)
                            self.assertEqual(git('-C',candidate,'rev-parse','HEAD'),revision)
                            self.assertEqual(git('-C',current,'rev-parse','HEAD'),previous)
                            current=candidate
                        self.assertEqual(git('-C',old,'remote','get-url','origin'),origin)

    def test_slow_transfer_switches_at_the_verified_offset_and_reuses_cache(self):
        data=b'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
        digest=hashlib.sha256(data).hexdigest()
        calls=[]
        class Measured(io.BytesIO):
            status=206
            def read1(self,n):
                return self.read(1)
        def stream(url,start,end,timeout):
            calls.append((url,start,end))
            response=Measured(data[start:])
            response.headers={'Content-Range':f'bytes {start}-{end}/{len(data)}'}
            return response
        clock=iter(range(0,500,6))
        with tempfile.TemporaryDirectory() as tmp, patch.object(download,'stream',stream), \
                patch.object(download,'rank',return_value=(['a','b'],{'a':100,'b':80})), \
                patch.object(download.time,'monotonic',side_effect=lambda:next(clock)):
            path=download.download(['a','b'],len(data),digest,Path(tmp))
            self.assertEqual(path.read_bytes(),data)
            self.assertEqual(calls[0],('a',0,25))
            self.assertEqual(calls[1],('b',2,25))
            before=list(calls)
            self.assertEqual(download.download(['a','b'],len(data),digest,Path(tmp)),path)
            self.assertEqual(calls,before)

    def test_bad_range_cannot_append_and_a_failed_attempt_keeps_partial(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path=Path(folder.name)
        digest=hashlib.sha256(b'good').hexdigest()
        partial=path/(digest+'.part')
        partial.write_bytes(b'go')
        with patch.object(download,'stream',side_effect=[self.response(b'good'),OSError()]):
            with self.assertRaises(ValueError):
                download.download(['mirror'],4,digest,path)
        self.assertEqual(partial.read_bytes(),b'go')
        rest=self.response(b'od')
        rest.headers['Content-Range']='bytes 2-3/4'
        with patch.object(download,'stream',return_value=rest) as request:
            self.assertEqual(download.download(['mirror'],4,digest,path).read_bytes(),b'good')
            request.assert_called_once_with('mirror',2,3,15)
        for url in ['http://mirrors.aliyun.com/','https://aliyun.com.invalid/','https://example.invalid/']:
            with self.assertRaises(ValueError):
                download.check_url(url)

    def test_model_range_resume_cannot_append_a_full_or_wrong_response(self):
        digest = hashlib.sha256(b'good').hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            partial = folder/(digest+'.part')
            partial.write_bytes(b'go')
            ignored = self.response(b'good')
            ignored.status, ignored.headers = 200, {'Content-Length': '4'}
            wrong = self.response(b'od')
            wrong.headers = {'Content-Range': 'bytes 2-3/4'}
            with patch.object(download, 'stream', side_effect=[ignored,wrong]), self.assertRaises(ValueError):
                download.download(['mirror'], 4, digest, folder, offset=30, total=35)
            self.assertEqual(partial.read_bytes(), b'go')
            right = self.response(b'od')
            right.headers = {'Content-Range': 'bytes 32-33/35'}
            with patch.object(download, 'stream', return_value=right) as request:
                for _ in range(2):
                    result = download.download(['mirror'], 4, digest, folder, offset=30, total=35)
                    self.assertEqual(result.read_bytes(), b'good')
                request.assert_called_once_with('mirror', 32, 33, 15)
            with self.assertRaises(ValueError):
                download.download(['mirror'], 4, digest, folder, offset=32, total=35)

    def test_full_response_can_supply_only_a_fresh_verified_prefix(self):
        def full(data=b'goodtail', **headers):
            response = self.response(data)
            response.status = 200
            response.headers = {'Content-Length': '8', **headers}
            response.read1 = Mock(wraps=response.read1)
            return response
        digest = hashlib.sha256(b'good').hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for kwargs in ({'Content-Length':'9'}, {'Content-Range':'bytes 1-4/8'},
                           {'Content-Encoding':'gzip'}, {'data':b'badtail!'}):
                with self.subTest(kwargs=kwargs), patch.object(download, 'stream',
                        side_effect=lambda *args: full(**kwargs)), self.assertRaises(ValueError):
                    download.download(['mirror'],4,digest,folder,total=8)
                self.assertFalse((folder/digest).exists())
            partial = folder/(digest+'.part')
            partial.write_bytes(b'go')
            with patch.object(download,'stream',side_effect=lambda *args: full()), self.assertRaises(ValueError):
                download.download(['mirror'],4,digest,folder,total=8)
            self.assertEqual(partial.read_bytes(), b'go')
            partial.unlink()
            response = full()
            with patch.object(download,'stream',return_value=response):
                self.assertEqual(download.download(['mirror'],4,digest,folder,total=8).read_bytes(),b'good')
                response.read1.assert_called_once_with(4)

    def test_trickling_download_stops_and_preserves_progress_for_next_click(self):
        digest = hashlib.sha256(b'good').hexdigest()
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder)
            stalled = self.response(b'go')
            with patch.object(download, 'stream', return_value=stalled), \
                    patch.object(download.time, 'monotonic', side_effect=[0,0,0,0,901,901]):
                with self.assertRaises(TimeoutError):
                    download.download(['slow'],4,digest,cache,deadline=900)
            self.assertEqual((cache/(digest+'.part')).read_bytes(),b'go')
            end = self.response(b'od')
            end.headers = {'Content-Range':'bytes 2-3/4'}
            with patch.object(download,'stream',return_value=end) as request:
                self.assertEqual(download.download(['new'],4,digest,cache).read_bytes(),b'good')
                request.assert_called_once_with('new',2,3,15)

    def test_busy_cache_fails_promptly_without_touching_the_owner_or_its_partial_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            digest = hashlib.sha256(b'good').hexdigest()
            partial = folder/(digest+'.part')
            partial.write_bytes(b'go')
            with download.exclusive(folder/(digest+'.lock')), patch.object(download,'stream') as stream, \
                    patch.object(download, 'LOCK_WAIT', 0), self.assertRaisesRegex(TimeoutError,'另一项安装'):
                download.download(['mirror'], 4, digest, folder)
            stream.assert_not_called()
            self.assertEqual(partial.read_bytes(), b'go')
            # Either a previous completed download or an interrupted rename can
            # be used offline, even when a different file exhausted the budget.
            partial.write_bytes(b'good')
            with patch.object(download,'stream',side_effect=AssertionError('unexpected network')):
                for _ in range(2):
                    self.assertEqual(download.download(['mirror'],4,digest,folder,deadline=0).read_bytes(), b'good')

    def test_standalone_download_stops_on_a_trickling_second_pass(self):
        digest = hashlib.sha256(b'good').hexdigest()
        with tempfile.TemporaryDirectory() as tmp, patch.object(download.time,'monotonic',return_value=0) as clock:
            response = self.response(b'go')
            def chunk(n):
                clock.return_value = download.DEFAULT_SECONDS + 1
                return response.read(n)
            response.read1 = chunk
            with patch.object(download,'stream',side_effect=[OSError(),response]) as stream, \
                    self.assertRaises(TimeoutError):
                download.download(['mirror'],4,digest,Path(tmp))
            self.assertEqual(stream.call_count,2)
            self.assertEqual((Path(tmp)/(digest+'.part')).read_bytes(),b'go')

    def test_locked_batches_have_one_finite_budget_and_ranking_for_all_files(self):
        root = source_wheels.MANIFEST.parents[1]
        with tempfile.TemporaryDirectory() as tmp, patch.object(download,'cache_dir',return_value=Path(tmp)), \
                patch.object(download.time,'monotonic',return_value=50):
            local = Path(tmp)/'fixture'
            local.write_bytes(b'file')
            items = list(json.loads(source_wheels.MANIFEST.read_bytes())['build'].values())
            for name,group in source_wheels.LOCKS.items():
                folder = {'bootstrap':'scripts','ocr':'scripts/windows'}.get(group,'requirements/locks')
                expected = {'bootstrap':90,'ocr':300}.get(group,900)
                with self.subTest(lock=name), patch.object(source_wheels,'plan',return_value=items), \
                        patch.object(download,'download',return_value=local) as fetch, \
                        source_wheels.local_links(root/folder/name):
                    self.assertEqual(fetch.call_count,2)
                    first, second = fetch.call_args_list
                    self.assertEqual(first.kwargs['deadline'],50+expected)
                    self.assertEqual(first.kwargs['deadline'],second.kwargs['deadline'])
                    self.assertIsInstance(first.kwargs['batch'], download.MirrorBatch)
                    self.assertIs(first.kwargs['batch'],second.kwargs['batch'])

    def test_batch_shares_speed_tests_and_moves_broken_mirror_to_the_end(self):
        batch = download.MirrorBatch()
        a, b, c = source_wheels.MIRRORS
        urls = [base+'first' for base in (a, b, c)]
        size = 3 * 1024 * 1024
        speeds = dict(zip(urls, (0, 1000000, 800000)))
        with patch.object(download, 'rank', return_value=(urls, speeds)) as probe, \
                patch.object(download.time, 'monotonic', return_value=10) as clock:
            self.assertEqual(batch.order(urls, size, 0, size)[0], [urls[1], urls[2], urls[0]])
            second = [base+'second' for base in (a, b, c)]
            self.assertEqual(batch.order(second, size, 0, size)[1][second[1]], 1000000)
            with tempfile.TemporaryDirectory() as tmp, \
                    patch.object(download,'stream',side_effect=[OSError(),self.response(b'good')]) as stream:
                for _ in range(2):
                    download.download(second,4,hashlib.sha256(b'good').hexdigest(),Path(tmp),batch=batch)
                self.assertEqual([call.args[0] for call in stream.call_args_list], [second[1],second[2]])
            self.assertEqual(batch.order(urls, size, 0, size)[0], [urls[2], urls[0], urls[1]])
            probe.assert_called_once()
            clock.return_value = 71
            self.assertEqual(batch.order(urls, size, 0, size)[0][0], urls[1])
            self.assertEqual(probe.call_count, 2)

    def test_legacy_mac_locks_keep_source_and_build_tools_without_compact_hashes(self):
        locks = source_wheels.MANIFEST.parents[1]/'requirements/locks'
        manifest = json.loads(source_wheels.MANIFEST.read_bytes())
        with tempfile.TemporaryDirectory() as tmp:
            for name in ('macos-arm64.txt','macos-x64.txt'):
                lock = Path(tmp)/name
                current = (locks/name).read_text(encoding='utf-8')
                legacy = current
                for module in (source_captcha, source_jieba):
                    legacy = legacy.replace('--hash=sha256:'+module.COMPACT,'')
                    self.assertFalse(source_wheels.allows_compact(lock, legacy, module))
                    self.assertFalse(source_wheels.allows_compact(locks/'linux-x64.txt',current,module))
                    self.assertFalse(source_wheels.allows_compact(lock,current.replace(module.UPSTREAM,''),module))
                lock.write_text(legacy,encoding='utf-8')
                planned = list(source_wheels.plan(lock))
                for entry in manifest['build'].values():
                    self.assertIn(entry, planned)
                for module in (source_captcha,source_jieba):
                    self.assertIn(module.UPSTREAM,[entry[2] for entry in planned])

    def test_desktop_jieba_uses_wheel_only_after_success_and_keeps_full_offline_fallback(self):
        locks = source_wheels.MANIFEST.parents[1]/'requirements/locks'
        win = locks/'windows-x64.txt'
        manifest = json.loads(source_wheels.MANIFEST.read_bytes())
        item = manifest['windows-x64']['jieba==0.42.1']
        self.assertEqual(item[2], source_jieba.UPSTREAM)
        self.assertIn(source_jieba.COMPACT, win.read_text())
        for name in ('windows-x64.txt','macos-arm64.txt','macos-x64.txt'):
            lock = locks/name
            self.assertFalse(source_wheels.allows_compact(lock, lock.read_text()+'\npaddlepaddle==1',source_jieba))
            for build in manifest['build'].values():
                self.assertNotIn(build, source_wheels.plan(lock))
            with self.subTest(lock=name):
                self.check_jieba_install(item, manifest, lock)

    def check_jieba_install(self, item, manifest, lock):
        pip = ['--require-hashes','--only-binary=:all:','--no-binary=jieba','-r',str(lock)]
        with tempfile.TemporaryDirectory() as tmp, patch.object(download,'cache_dir',return_value=Path(tmp)), \
                patch.object(source_wheels, 'plan',return_value=[item]):
            full = Path(tmp)/'full'
            full.write_bytes(b'upstream')
            def prepare(_, urls, size, folder, dest, **options):
                (dest/source_jieba.WHEEL).write_bytes(b'wheel')
            with patch.object(source_jieba,'prepare',side_effect=prepare), \
                    patch.object(download,'download',side_effect=AssertionError('unexpected network')), \
                    source_wheels.local_links(lock, pip) as args:
                self.assertEqual(args[3:], [arg for arg in pip if arg != '--no-binary=jieba'])
            with patch.object(source_jieba,'prepare',side_effect=tarfile.ReadError()), \
                    patch.object(download,'download',return_value=full) as get, \
                    source_wheels.local_links(lock, pip) as args:
                self.assertEqual(args[3:], pip)
                expected = [item, *manifest['build'].values()]
                self.assertCountEqual([call.args[2] for call in get.call_args_list], [e[2] for e in expected])
                self.assertEqual({p.name for p in Path(args[2]).iterdir()}, {Path(e[0]).name for e in expected})

    def test_jieba_keeps_the_complete_non_paddle_tree_and_rejects_unpinned_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder/'source'
            with tarfile.open(source, mode='w:gz') as archive:
                for path in ('PKG-INFO','jieba/dict.txt','jieba/posseg/prob.py','jieba/lac_small',
                             'jieba/lac_small/model'):
                    info = tarfile.TarInfo('jieba-0.42.1/'+path)
                    if path.endswith('lac_small'):
                        info.type = tarfile.DIRTYPE
                    archive.addfile(info)
            source_jieba.build(source, folder/'built')
            with zipfile.ZipFile(folder/'built') as wheel:
                self.assertEqual([p for p in wheel.namelist() if p.startswith('jieba/')],
                                 ['jieba/dict.txt','jieba/posseg/prob.py'])
            with patch.object(download,'download',return_value=source) as get, self.assertRaises(ValueError):
                source_jieba.prepare(download,['mirror'],19214172,folder,folder)
            get.assert_called_once_with(['mirror'],7208960,source_jieba.PREFIX,folder,total=19214172)
            self.assertFalse((folder/source_jieba.WHEEL).exists())

    def test_desktop_uses_compact_model_and_unsupported_range_falls_back(self):
        locks = source_wheels.MANIFEST.parents[1]/'requirements/locks'
        win = locks/'windows-x64.txt'
        manifest = json.loads(source_wheels.MANIFEST.read_bytes())
        item = manifest['windows-x64']['ddddocr==1.5.6']
        self.assertEqual(item[2], source_captcha.UPSTREAM)
        self.assertIn(source_captcha.COMPACT, win.read_text())
        self.assertEqual(sum(part[1] for part in source_captcha.PARTS), 6890580)
        self.assertEqual(sum(part[1] for part in components.LANG_PARTS.values()), 4661248)
        self.assertNotIn(source_captcha.COMPACT, (locks/'linux-x64.txt').read_text())
        with tempfile.TemporaryDirectory() as tmp, patch.object(download, 'cache_dir', return_value=Path(tmp)), \
                patch.object(source_wheels, 'plan', return_value=[item]), \
                patch.object(source_captcha,'prepare',side_effect=ValueError('range not available')) as compact:
            full = Path(tmp)/'upstream'
            full.write_bytes(b'upstream')
            with patch.object(download, 'download',return_value=full) as get:
                for lock in (win, locks/'macos-arm64.txt',locks/'macos-x64.txt'):
                    with source_wheels.local_links(lock) as args:
                        self.assertEqual((Path(args[-1])/Path(item[0]).name).read_bytes(), b'upstream')
                self.assertEqual(compact.call_count,3)
                self.assertEqual(get.call_count,3)
                self.assertEqual(get.call_args.args[1:3], (item[1], source_captcha.UPSTREAM))
                with patch.object(download, 'verified',return_value=True), source_wheels.local_links(win):
                    self.assertEqual(compact.call_count,3)
            with patch.object(download, 'download',return_value=full), self.assertRaises(ValueError):
                source_captcha.prepare(download,['mirror'],item[1],Path(tmp),Path(tmp))

    def test_language_first_member_matches_full_package_and_tampering_is_rejected(self):
        table = io.BytesIO()
        original = b'Chinese-English fixture'
        packed = gzip.compress(original)
        with tarfile.open(fileobj=table, mode='w:gz') as archive:
            for name, data in [('4.0.0_best_int/eng.traineddata.gz',packed), ('other',os.urandom(4096))]:
                info = tarfile.TarInfo('package/'+name)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
        full = table.getvalue()
        prefix = full[:1024]
        integrity = base64.b64encode(hashlib.sha512(full).digest()).decode()
        with patch.dict(components.LANGS, eng=(integrity,hashlib.sha256(original).hexdigest())), \
                patch.dict(components.LANG_PARTS, eng=(len(full),len(prefix),hashlib.sha256(prefix).hexdigest())):
            self.assertEqual(components.unpack_language('eng',prefix,prefix=True), original)
            self.assertEqual(components.unpack_language('eng',full), original)
            with self.assertRaises(ValueError):
                components.unpack_language('eng',b'X'+prefix[1:],prefix=True)
            with tempfile.TemporaryDirectory() as tmp, patch.object(download,'cache_dir',return_value=Path(tmp)):
                path = Path(tmp)/'full'
                path.write_bytes(full)
                with patch.object(download,'download',side_effect=[OSError('range'),path]) as fetch:
                    self.assertEqual(components.download_language('eng'), original)
                    self.assertEqual(fetch.call_count, 2)

    def test_slow_probes_do_not_pin_a_large_file_or_abandon_all_slow_links(self):
        data = b'0123456789abcdef' * (256 * 1024)
        calls = []
        def stream(url, start, end, timeout):
            calls.append((url, start))
            response = self.response(data[start:])
            response.headers = {'Content-Range': f'bytes {start}-{end}/{len(data)}'}
            return response
        clock = iter(range(0, 1000, 6))
        with tempfile.TemporaryDirectory() as folder, patch.object(download, 'stream', stream), \
                patch.object(download, 'rank', return_value=(['a', 'b'], {'a': 40000, 'b': 39000})), \
                patch.object(download.time, 'monotonic', side_effect=lambda: next(clock)):
            # 128 KiB per six seconds is more than half of either probe.
            result = download.download(['a','b'], len(data), hashlib.sha256(data).hexdigest(), Path(folder))
            self.assertEqual(result.read_bytes(), data)
            self.assertEqual(calls, [('a', 0), ('b', 256 * 1024), ('a', 512 * 1024)])

    def test_browser_budget_is_shared_and_only_verified_files_are_served(self):
        first, second = '/builds/cft/good.zip','/builds/cft/bad.zip'
        digest = hashlib.sha256(b'good').hexdigest()
        lock = {first:[4,digest], second:[4,hashlib.sha256(b'next').hexdigest()]}
        with tempfile.TemporaryDirectory() as tmp, patch.object(download,'cache_dir',return_value=Path(tmp)), \
                patch.object(assets,'LOCK') as manifest, patch.object(assets.http.server,'HTTPServer') as http, \
                patch.object(assets,'run_installer',return_value=0) as cli, \
                patch.object(assets.time,'monotonic',return_value=10):
            manifest.read_text.return_value = json.dumps(lock)
            http.return_value.__enter__.return_value.server_port = 10000
            self.assertEqual(assets.install(full_only=True),0)
            command,env,_,stop = cli.call_args.args
            self.assertEqual(command,['install','--no-shell','chromium'])
            self.assertEqual(stop,10+assets.DOWNLOAD_SECONDS+assets.FINISH_SECONDS)
            prefix = env['PLAYWRIGHT_DOWNLOAD_HOST'].removeprefix('http://127.0.0.1:10000')
            handler = http.call_args.args[1]
            def request(path):
                conn = Mock()
                conn.makefile.return_value = io.BytesIO(f'GET {path} HTTP/1.0\r\n\r\n'.encode())
                handler(conn,('127.0.0.1',12345),Mock())
                return b''.join(call.args[0] for call in conn.sendall.call_args_list)
            (Path(tmp)/digest).write_bytes(b'good')
            with patch.object(assets.time,'monotonic',return_value=stop-1), \
                    patch.object(download,'stream',side_effect=AssertionError('unexpected network')):
                self.assertIn(b'404',request('/not-allowed'+first))
                self.assertTrue(request(prefix+first).endswith(b'\r\n\r\ngood'))
                self.assertIn(b'502',request(prefix+second))
                self.assertIn(b'404',request(prefix+second))

    @unittest.skipUnless(importlib.util.find_spec('playwright'), 'Desktop source dependencies required')
    def test_browser_timeout_reaps_only_the_driver_launched_for_this_attempt(self):
        with patch.object(assets.subprocess,'Popen') as start, \
                patch.object(assets.time,'monotonic',side_effect=[99,101]):
            child = start.return_value.__enter__.return_value
            child.poll.return_value = None
            server = Mock()
            self.assertEqual(assets.run_installer(['install','chromium'],{},server,100),1)
            server.handle_request.assert_called_once()
            child.kill.assert_called_once()
            start.return_value.__exit__.assert_called_once()
            server.shutdown.assert_not_called()

    @unittest.skipUnless(importlib.util.find_spec('playwright'), 'Desktop source dependencies required')
    def test_domestic_manifest_covers_playwright_requests_on_every_platform(self):
        # Dry-run uses the pinned driver. It does not install or start a browser.
        manifest = json.loads(assets.LOCK.read_text(encoding='utf-8'))
        prefix = 'http://127.0.0.1:1/test'
        for platform, folder in [('mac14', 'mac-x64'), ('mac14-arm64', 'mac-arm64'), ('win64', 'win64')]:
            with self.subTest(platform=platform):
                env = dict(os.environ, PLAYWRIGHT_HOST_PLATFORM_OVERRIDE=platform,
                           PLAYWRIGHT_CHROMIUM_DOWNLOAD_HOST=prefix, PLAYWRIGHT_DOWNLOAD_HOST=prefix)
                env.pop('PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD', None)
                result = subprocess.check_output([sys.executable, '-m', 'playwright', 'install',
                                                  '--dry-run', 'chromium'], env=env, text=True, timeout=30)
                requests = {line.split(prefix, 1)[1].strip() for line in result.splitlines() if prefix in line}
                self.assertTrue(any('/ffmpeg/' in path for path in requests))
                for name in ('chrome', 'chrome-headless-shell'):
                    self.assertTrue(any(path.endswith(f'/{folder}/{name}-{folder}.zip') for path in requests))
                self.assertEqual(requests - set(manifest), set())

    def test_all_platform_files_are_locked_and_launch_has_no_deep_check(self):
        root=Path(__file__).resolve().parents[1]
        for lock,group in source_wheels.LOCKS.items():
            directory={'ocr':'scripts/windows','bootstrap':'scripts'}.get(group,'requirements/locks')
            self.assertTrue(source_wheels.plan(root/directory/lock))
        for platform in ('macos','windows'):
            server=(root/'scripts'/platform/'source_server.py').read_text()
            for text in ('court_components','source_download','source_browser_install','source_wheels','inventory('):
                self.assertNotIn(text,server)
        ps=(root/'scripts/windows/source-install.ps1').read_text(encoding='utf-8-sig')
        self.assertLess(ps.index('source_server.py'),ps.index('$componentScript --repair'))

    @staticmethod
    def response(data):
        result = io.BytesIO(data)
        result.status = 206
        result.headers = {'Content-Range':'bytes 0-3/4'}
        return result

    def test_browser_origin_is_independent_scoped_and_never_a_redirect(self):
        manifest = json.loads(assets.LOCK.read_text(encoding='utf-8'))
        with patch.object(download.urllib.request,'build_opener') as opener:
            for path in manifest:
                with self.subTest(path=path):
                    primary = assets.mirror_url(path)
                    official = assets.mirror_url(path,official=True)
                    self.assertTrue(primary.startswith('https://cdn.npmmirror.com/'))
                    expected = ('https://storage.googleapis.com/chrome-for-testing-public/'
                                + path.removeprefix('/builds/cft/') if path.startswith('/builds/cft/') else
                                'https://playwright.download.prss.microsoft.com/dbazure/download/playwright'+path)
                    self.assertEqual(official,expected)
                    download.stream(official,1,3,15,browser_origin=True)
                    self.assertEqual(opener.return_value.open.call_args.args[0].full_url,official)
                    with self.assertRaises(ValueError):
                        download.stream(official,1,3,15)
                    for old,new in ((primary,official),(official,primary)):
                        with self.assertRaises(ValueError):
                            download.Redirects().redirect_request(
                                download.urllib.request.Request(old),None,302,'',{},new)
                    for bad in (official.replace('https:', 'http:'), official.replace('https://', 'https://u@'),
                                official.replace('.com/', '.com.evil.invalid/'), official.replace('.com/', '.com:81/'),
                                official.replace('.com/', '.com/other/'), official+'?redirect=1'):
                        with self.assertRaises(ValueError):
                            download.stream(bad,1,3,15,browser_origin=True)
            self.assertEqual(opener.return_value.open.call_count,len(manifest))

    def test_browser_healthy_primary_never_probes_origin_and_offline_cache_is_reused(self):
        path = '/builds/cft/156.0.8078.4/win64/chrome-win64.zip'
        data = b'a'*(2*1024*1024)
        lock = {path:[len(data),hashlib.sha256(data).hexdigest()]}
        response = self.response(data)
        response.headers['Content-Range'] = f'bytes 0-{len(data)-1}/{len(data)}'
        with tempfile.TemporaryDirectory() as tmp, patch.object(download,'stream',return_value=response) as stream, \
                patch.object(download,'rank',side_effect=AssertionError('unexpected speed probe')):
            target = assets.verified_download(path,lock,Path(tmp))
            self.assertEqual(target.read_bytes(),data)
            self.assertEqual(assets.verified_download(path,lock,Path(tmp),deadline=0),target)
            stream.assert_called_once_with(assets.mirror_url(path),0,len(data)-1,15)

    def test_browser_outage_resumes_at_official_source_with_the_same_digest_and_budget(self):
        path = '/builds/ffmpeg/1013/ffmpeg-mac.zip'
        lock = {path:[4,hashlib.sha256(b'good').hexdigest()]}
        rest = self.response(b'od')
        rest.headers['Content-Range'] = 'bytes 2-3/4'
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(download,'stream',side_effect=[self.response(b'go'),rest]) as stream:
            target = assets.verified_download(path,lock,Path(tmp))
            self.assertEqual(target.read_bytes(),b'good')
            self.assertEqual(stream.call_count,2)
            self.assertEqual(stream.call_args_list[0].args,(assets.mirror_url(path),0,3,15))
            stream.assert_called_with(assets.mirror_url(path,official=True),2,3,15,browser_origin=True)
        with tempfile.TemporaryDirectory() as tmp, patch.object(download,'stream',side_effect=TimeoutError) as stream, \
                patch.object(download.time,'monotonic',side_effect=[0,1,2,3]):
            with self.assertRaises(TimeoutError):
                assets.verified_download(path,lock,Path(tmp),deadline=3)
            stream.assert_called_once_with(assets.mirror_url(path),0,3,15)

    def test_download_cache_rejects_tampering_and_browser_uses_verified_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            path='/builds/cft/156.0.8078.4/mac-arm64/chrome-mac-arm64.zip'
            digest=hashlib.sha256(b'good').hexdigest()
            def get(data):
                with patch.object(assets.source_download,'stream',side_effect=lambda *args,**kw: self.response(data)):
                    return assets.verified_download(path,{path:[4,digest]},folder)
            with self.assertRaises(ValueError):
                get(b'bad!')
            self.assertFalse((folder/digest).exists())
            self.assertEqual(get(b'good').read_bytes(),b'good')
            (folder/digest).write_bytes(b'fake')
            with self.assertRaises(ValueError):
                get(b'too long')
            edge,chrome=folder/'edge',folder/'chrome'
            edge.touch();chrome.touch()
            driver=SimpleNamespace(chromium=SimpleNamespace(executable_path=str(folder/'bundled')))
            exercise=Mock(side_effect=[RuntimeError(),None])
            with patch.object(components.components,'system_browsers',return_value=[('edge',edge),('chrome',chrome)]), \
                 patch.object(assets,'install') as install:
                self.assertEqual(components.choose_browser(driver,True,exercise_fn=exercise),'chrome')
                install.assert_not_called()
            with patch.object(components.components,'system_browsers',return_value=[]), \
                 patch.object(assets,'install',return_value=0) as install:
                self.assertEqual(components.choose_browser(driver,True,exercise_fn=Mock()),'chromium')
                install.assert_called_once_with(full_only=True)
            with self.assertRaises(ValueError):
                components.unpack_language('chi_sim',b'bad')
