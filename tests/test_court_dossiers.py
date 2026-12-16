import asyncio
import datetime as dt
import json
import sqlite3
import tempfile
import threading
import types
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import httpx
from backend import court_dossiers as dossier
from backend.court_online_service import _validate_download_url
from backend.migrations import migrate_database


def valid_pdf(padding=0):
    import fitz
    doc = fitz.open()
    doc.new_page()
    data = doc.tobytes()
    doc.close()
    if padding:
        data = data.replace(b'startxref', b'%' + b'x' * padding + b'\nstartxref', 1)
    return data


class FakeApp:
    def __init__(self): self.routes = {}; self.events = {}; self.state = types.SimpleNamespace()
    def route(self, path):
        def register(fn): self.routes[path] = fn; return fn
        return register
    get = post = route
    def on_event(self, event):
        def register(callback):
            self.events[event] = callback
            return callback
        return register


class ChunkStream(httpx.AsyncByteStream):
    def __init__(self, body, delay=0): self.body = body; self.delay = delay
    async def __aiter__(self):
        for index in range(0, len(self.body), 65536):
            await asyncio.sleep(self.delay)
            yield self.body[index:index+65536]


class DossierTests(unittest.TestCase):
    def test_direct_invalid_pdf_is_not_published_as_complete_document(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            relative = '民事一审案件/正卷/正卷一/申请材料/文书.pdf'
            original = root / '原始文件' / relative
            original.parent.mkdir(parents=True)
            original.write_bytes(b'%PDF-not-a-valid-document')
            member = {'name': original.name, 'relative_path': relative, 'state': 'completed',
                      'error': '', 'size_bytes': original.stat().st_size}
            with self.assertRaises((ValueError, RuntimeError)):
                dossier.publish_document(root, [member], threading.Event())
            self.assertFalse((root / '整理后文件/按文书' / relative).exists())

    def test_cancel_while_writing_organized_document_removes_partial_zip(self):
        import fitz
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            relative = '民事一审案件/正卷/正卷一/申请材料/文书/第1页.pdf'
            original = root / '原始文件' / relative
            original.parent.mkdir(parents=True)
            doc = fitz.open()
            doc.new_page()
            doc.save(original)
            doc.close()
            member = {'name': original.name, 'relative_path': relative, 'state': 'completed',
                      'error': '', 'size_bytes': original.stat().st_size}
            stop = threading.Event()
            dossier.publish_document(root, [member], stop)
            zip_open = zipfile.ZipFile.open
            class StoppingWriter:
                def __init__(self, stream): self.stream = stream
                def __enter__(self): self.stream.__enter__(); return self
                def __exit__(self, *args): return self.stream.__exit__(*args)
                def write(self, data):
                    self.stream.write(data)
                    stop.set()
            def open_with_stop(archive, name, mode='r', *args, **kwargs):
                stream = zip_open(archive, name, mode, *args, **kwargs)
                return StoppingWriter(stream) if mode == 'w' and str(name).startswith('按文书/') else stream
            with patch.object(zipfile.ZipFile, 'open', new=open_with_stop):
                with self.assertRaises(InterruptedError):
                    dossier.build_zip(root, [member], 'cancel', 'dossier', stop)
            self.assertFalse((root / 'cancel.zip').exists())
            self.assertFalse((root / 'cancel.zip.part').exists())

    def test_category_output_conflict_keeps_existing_and_reports_actual_zip(self):
        import fitz
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            category = '民事一审案件/正卷/正卷一/申请材料'
            relative = category + '/申请书/第1页.pdf'
            original = root / '原始文件' / relative
            original.parent.mkdir(parents=True)
            doc = fitz.open()
            doc.new_page()
            doc.save(original)
            doc.close()
            existing = root / '整理后文件/按类别' / (category + '.pdf')
            existing.parent.mkdir(parents=True)
            existing.write_bytes(b'user content')
            files = [{'name': original.name, 'relative_path': relative, 'state': 'completed',
                      'error': '', 'size_bytes': original.stat().st_size}]
            archive = dossier.build_zip(root, files, 'conflict', 'dossier', threading.Event())
            self.assertEqual(existing.read_bytes(), b'user content')
            with zipfile.ZipFile(archive) as zipped:
                self.assertIn('原始文件/' + relative, zipped.namelist())
                self.assertNotIn('原始文件/' + category + '.pdf', zipped.namelist())
                notes = json.loads(zipped.read('文件清单.json'))['类别处理']
                self.assertEqual(len(notes), 1)
                self.assertEqual(notes[0]['结果'], '保留原文件')
                self.assertIn('冲突', notes[0]['原因'])

    def test_category_direct_files_are_published_individually_without_overwrite(self):
        import fitz
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            base = '民事一审案件/正卷/正卷一/主体资格材料'
            files = []
            for filename, label in [('委托书.pdf', 'one'), ('执业证.pdf', 'two')]:
                relative = base + '/' + filename
                path = root / '原始文件' / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                doc = fitz.open()
                doc.new_page().insert_text((72, 72), label)
                doc.save(path)
                doc.close()
                file = {'name': filename, 'relative_path': relative, 'state': 'completed',
                        'error': '', 'size_bytes': path.stat().st_size}
                files.append(file)
                self.assertEqual(dossier.dossier_document(relative), tuple(relative.split('/')))
                dossier.publish_document(root, [file], threading.Event())
                self.assertEqual((root / '整理后文件/按文书' / relative).read_bytes(), path.read_bytes())
            archive = dossier.build_zip(root, files, 'direct', 'dossier', threading.Event())
            with zipfile.ZipFile(archive) as zipped:
                for file in files:
                    relative = file['relative_path']
                    self.assertEqual(zipped.read('按文书/' + relative), (root / '原始文件' / relative).read_bytes())
            existing = root / '整理后文件/按文书' / files[0]['relative_path']
            existing.write_bytes(b'user content')
            with self.assertRaises(FileExistsError):
                dossier.publish_document(root, files[:1], threading.Event())
            self.assertEqual(existing.read_bytes(), b'user content')

    def test_publish_complete_document_preserves_directory_order(self):
        import fitz
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            base = '民事一审案件/正卷/正卷一/申请材料/保全申请书'
            files = []
            # Directory order is authoritative even when filenames sort differently.
            for index, filename in enumerate(['第2页.pdf', '第1页.pdf', '第3页.pdf', '第4页.pdf'], 1):
                relative = base + '/' + filename
                target = root / '原始文件' / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                doc = fitz.open()
                doc.new_page().insert_text((72, 72), str(index))
                doc.save(target)
                doc.close()
                files.append({'name': filename, 'relative_path': relative, 'state': 'completed',
                              'error': '', 'size_bytes': target.stat().st_size})
            self.assertEqual(dossier.dossier_document(files[0]['relative_path']), tuple(base.split('/')))
            dossier.publish_document(root, files, threading.Event())
            output = root / '整理后文件' / '按文书' / '民事一审案件/正卷/正卷一/申请材料/保全申请书.pdf'
            with fitz.open(output) as doc:
                self.assertEqual([page.get_text().strip() for page in doc], ['1', '2', '3', '4'])
            # Resume is idempotent; a different existing file must not be overwritten.
            before = output.read_bytes()
            dossier.publish_document(root, files, threading.Event())
            self.assertEqual(output.read_bytes(), before)
            output.write_bytes(b'existing user file')
            with self.assertRaises(FileExistsError):
                dossier.publish_document(root, files, threading.Event())
            self.assertEqual(output.read_bytes(), b'existing user file')
            # An incomplete document must never appear as a complete output.
            output.unlink()
            files[2]['state'] = 'failed'
            dossier.publish_document(root, files, threading.Event())
            self.assertFalse(output.exists())

    def test_publish_document_includes_multipage_fragments(self):
        import fitz
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            base = '民事一审案件/正卷/正卷一/申请材料/保全申请书'
            files = []
            for index, page_labels in enumerate([['1', '2'], ['3'], ['4', '5']], 1):
                relative = base + f'/片段{index}.pdf'
                target = root / '原始文件' / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                doc = fitz.open()
                for label in page_labels:
                    doc.new_page().insert_text((72, 72), label)
                doc.save(target)
                doc.close()
                files.append({'name': target.name, 'relative_path': relative, 'state': 'completed',
                              'error': '', 'size_bytes': target.stat().st_size})
            dossier.publish_document(root, files, threading.Event())
            output = root / '整理后文件' / '按文书' / '民事一审案件/正卷/正卷一/申请材料/保全申请书.pdf'
            with fitz.open(output) as doc:
                self.assertEqual([page.get_text().strip() for page in doc], ['1', '2', '3', '4', '5'])

    def test_dossier_category_merge_and_incomplete_fallback(self):
        import fitz
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            paths = ['民事一审案件/正卷/正卷一/申请材料/子项/第2页.pdf',
                     '民事一审案件/正卷/正卷一/申请材料/子项/第1页.pdf',
                     '民事一审案件/正卷/正卷一/资格材料/a.pdf',
                     '民事一审案件/正卷/正卷一/资格材料/b.pdf',
                     '民事一审案件/正卷/正卷一/封面.pdf']
            files = []
            for index, name in enumerate(paths):
                dest = root / '原始文件' / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                doc = fitz.open()
                page = doc.new_page()
                page.insert_text((72, 72), str(index + 1))
                if index == 2: doc.new_page()
                doc.save(dest)
                doc.close()
                files.append({'name': dest.name, 'relative_path': name, 'size_bytes': dest.stat().st_size,
                              'state': 'completed', 'error': ''})
            dossier.publish_document(root, files[:2], threading.Event())
            archive = dossier.build_zip(root, files, 'test', 'dossier', threading.Event())
            with zipfile.ZipFile(archive) as zipped:
                merged = '原始文件/民事一审案件/正卷/正卷一/申请材料.pdf'
                self.assertIn(merged, zipped.namelist())
                with fitz.open(stream=zipped.read(merged), filetype='pdf') as doc:
                    self.assertEqual([p.get_text().strip() for p in doc], ['1', '2'])
                organized = root / '整理后文件/按类别/民事一审案件/正卷/正卷一/申请材料.pdf'
                self.assertEqual(organized.read_bytes(), zipped.read(merged))
                document = '按文书/民事一审案件/正卷/正卷一/申请材料/子项.pdf'
                self.assertEqual((root / '整理后文件' / document).read_bytes(), zipped.read(document))
                self.assertIn('原始文件/' + paths[2], zipped.namelist())
                self.assertIn('原始文件/' + paths[3], zipped.namelist())
                self.assertIn('原始文件/' + paths[4], zipped.namelist())
                notes = json.loads(zipped.read('文件清单.json'))['类别处理']
                self.assertEqual([n['结果'] for n in notes], ['已合并', '保留原文件'])
                self.assertEqual(notes[1]['原因'], '存在非单页 PDF')
            files[1]['state'] = 'failed'
            archive = dossier.build_zip(root, files, 'incomplete', 'dossier', threading.Event())
            with zipfile.ZipFile(archive) as zipped:
                self.assertNotIn(merged, zipped.namelist())
                self.assertIn('原始文件/' + paths[0], zipped.namelist())
                notes = json.loads(zipped.read('文件清单.json'))['类别处理']
                self.assertEqual(notes[0]['原因'], '存在未完成的文件')
            organized.unlink()
            for source, expected in [('dossier-category', merged), ('dossier-single', '原始文件/' + paths[0])]:
                archive = dossier.build_zip(root, files[:1], source, source, threading.Event())
                with zipfile.ZipFile(archive) as zipped:
                    self.assertIn(expected, zipped.namelist())

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.database = self.root / 'test.db'
        migrate_database(self.database)
        self.owner = 'anonymous'
        self.app = FakeApp()
        self.payload = valid_pdf(1024 * 1024)
        self.mode = 'good'
        self.delay = 0
        self.calls = []
        self.max_transfers = 0
        self.active_transfers = 0
        self.material_count = 2
        with self.db() as conn:
            conn.execute('CREATE TABLE case_manager_cases(id INTEGER PRIMARY KEY,title TEXT)')
            conn.execute("INSERT INTO case_manager_cases VALUES(1,'匿名案件')")
            conn.execute('INSERT INTO court_readings(id,account_id,remote_id,case_number,court_name,status,valid_from,valid_until,case_remote_id,case_type,online,updated_at) VALUES(1,?,?,?,?,?,?,?,?,?,?,?)', ('anonymous','reading','（2026）测试1号','测试法院','11800006-3','2026-01-01 00:00:00','2099-12-31 00:00:00','case','civil',1,dossier.stamp()))
        async def headers(): return {'Authorization': 'anonymous-test-token'}
        self.account_lookups = []
        def account_id():
            self.account_lookups.append(threading.get_ident())
            return self.owner
        dossier.register_dossier_routes(self.app, self.db, account_id=account_id,
            session_headers=headers, download_directory=lambda: self.root / 'downloads',
            validate_url=_validate_download_url, court_origin='https://zxfw.court.gov.cn', frontend_dir=self.root)
        client_class = httpx.AsyncClient
        self.client_patch = patch.object(dossier.httpx, 'AsyncClient', side_effect=lambda **kwargs: client_class(transport=httpx.MockTransport(self.respond), **kwargs))
        self.client_patch.start()

    def tearDown(self): self.client_patch.stop(); self.temp.cleanup()

    def test_case_panel_filters_the_active_reading_cache_before_pagination(self):
        with self.db() as conn:
            conn.executemany("""INSERT INTO court_readings(account_id,remote_id,case_number,court_name,status,updated_at)
                VALUES (?,?,?,'测试法院','11800006-2',?)""",
                [('anonymous', str(i), f'（2026）测试{i}号', dossier.stamp()) for i in range(2, 12)]
                + [('other', 'same-number', '（2026）测试1号', dossier.stamp())])
        async def exercise():
            listing = self.app.routes[dossier.PREFIX + '/readings']
            recent = await listing(cache_only=True, page_size=10)
            self.assertEqual(recent['total'], 11)
            self.assertNotIn(1, [r['id'] for r in recent['items']])
            matching = await listing(cache_only=True, case_no="(2026) 测试１号", page_size=10)
            self.assertEqual([r['id'] for r in matching['items']], [1])
            self.assertEqual(self.calls, [])
        asyncio.run(exercise())

    def test_home_reads_only_the_active_accounts_local_reading_cache(self):
        async def exercise():
            listing = self.app.routes[dossier.PREFIX + '/readings']
            rows = await listing(cache_only=True)
            self.assertEqual(len(self.account_lookups), 1)
            self.assertNotEqual(self.account_lookups[0], threading.get_ident())
            self.assertEqual([item['id'] for item in rows['items']], [1])
            self.owner = 'other'
            self.assertEqual((await listing(cache_only=True, refresh=True))['items'], [])
            self.assertEqual(len(self.account_lookups), 2)
            self.assertEqual(self.calls, [])
            self.owner = 'anonymous'
            await listing()
            self.assertTrue(self.calls)
        asyncio.run(exercise())

    def db(self):
        conn = sqlite3.connect(self.database); conn.row_factory = sqlite3.Row; return conn

    async def respond(self, request):
        path = request.url.path
        self.calls.append((path, dict(request.headers)))
        if '/wsyjxq/' in path:
            return httpx.Response(200, json={'code': 200, 'data': {'zt': '11800006-3', 'yjfs': 1,
                'yjyxqKssj': '2026-01-01 00:00:00', 'yjyxqJssj': '2099-12-31 00:00:00',
                'wsyjCls': [{'id': str(i), 'name': '介绍信.pdf' if i == 0 else '执业证.pdf', 'url': f'https://test.oss.aliyuncs.com/{i}.pdf'} for i in range(self.material_count)]}})
        if path.endswith('/wsyj/aj/reading'):
            return httpx.Response(200, json={'code': 200, 'data': [{'entityId': 'case'}]})
        if path.endswith('/aj/jzml'):
            return httpx.Response(200, json={'code': 200, 'data': {'name': '卷一', 'children': [
                {'id': '0', 'name': '证据.pdf', 'url': 'https://test.oss.aliyuncs.com/0.pdf'},
                {'id': '1', 'name': '证据.pdf', 'url': 'https://test.oss.aliyuncs.com/1.pdf'},
                {'id': 'denied', 'name': '受限.pdf', 'url': 'https://test.oss.aliyuncs.com/2.pdf', 'canDownload': False}]}})
        if path.endswith('/wsyj'):
            return httpx.Response(200, json={'code': 200, 'data': {'records': [], 'total': 0}})
        if request.url.host == 'test.oss.aliyuncs.com':
            self.assertNotIn('authorization', request.headers)
            if self.mode == 'denied': return httpx.Response(403)
            if self.mode == 'expired-once' and sum(p == path for p, h in self.calls) == 1: return httpx.Response(403)
            if self.mode == 'partial' and path == '/1.pdf': return httpx.Response(500)
            if self.mode == 'html': return httpx.Response(200, headers={'content-type':'text/html'}, content=b'<html>login</html>')
            headers = {'content-type':'application/pdf', 'etag':'"fixture-v1"'}
            body = self.payload
            status = 200
            if 'range' in request.headers and self.mode != 'ignore-range':
                offset = int(request.headers['range'].split('=')[1].split('-')[0])
                body = body[offset:]; status = 206
                headers['content-range'] = f'bytes {offset}-{len(self.payload)-1}/{len(self.payload)}'
            if self.mode != 'unknown-size': headers['content-length'] = str(len(body))
            return httpx.Response(status, headers=headers, stream=ChunkStream(body, self.delay))
        raise AssertionError('unexpected request ' + path)

    async def create(self, source='application-test', ids=None):
        body = {'source': source}
        if ids is not None: body['file_ids'] = ids
        return await self.app.routes[dossier.PREFIX+'/readings/{reading_id}/downloads'](1, body)

    async def wait_done(self, identity):
        for _ in range(500):
            item = await self.app.routes[dossier.PREFIX+'/downloads/{job_id}'](identity)
            if item['state'] in dossier.TERMINAL or item['state'] == 'paused': return item
            await asyncio.sleep(.01)
        self.fail('job did not finish')

    async def control(self, identity, action):
        return await self.app.routes[dossier.PREFIX+'/downloads/{job_id}/{action}'](identity, action)

    def test_real_stream_and_zip_directory_order_and_manifest(self):
        async def exercise():
            created = await self.create('dossier')
            item = await self.wait_done(created['id'])
            self.assertEqual(item['state'], 'completed')
            self.assertEqual(item['file_count'], 2)
            with zipfile.ZipFile(item['zip_path']) as archive:
                self.assertIsNone(archive.testzip())
                self.assertEqual(archive.namelist()[:2], ['原始文件/卷一/证据.pdf','原始文件/卷一/证据-0002.pdf'])
                self.assertEqual(archive.read(archive.namelist()[0]), self.payload)
                self.assertEqual(json.loads(archive.read('文件清单.json'))['来源'], '法院开放卷宗')
            with self.db() as conn:
                stored = str(conn.execute('SELECT * FROM court_download_files').fetchall())
                self.assertNotIn('https://', stored)
        asyncio.run(exercise())

    def test_category_download_selects_complete_category_and_names_single_pdf(self):
        import fitz
        doc = fitz.open()
        doc.new_page().insert_text((72, 72), 'page')
        self.payload = doc.tobytes()
        doc.close()
        original = self.respond
        async def official(request):
            if request.url.path.endswith('/aj/jzml'):
                return httpx.Response(200, json={'code': 200, 'data': {'name': '正卷一', 'children': [
                    {'name': '申请材料', 'children': [{'id': '0', 'name': '原文件.pdf', 'url': 'https://test.oss.aliyuncs.com/0.pdf'}]},
                    {'name': '其他材料', 'children': [{'id': '1', 'name': '其他.pdf', 'url': 'https://test.oss.aliyuncs.com/1.pdf'}]}]}})
            return await original(request)
        self.respond = official
        async def exercise():
            directory = await self.app.routes[dossier.PREFIX+'/readings/{reading_id}/directory'](1)
            self.assertEqual(directory['files'][0]['category_path'], '正卷一/申请材料')
            created = await self.app.routes[dossier.PREFIX+'/readings/{reading_id}/downloads'](1,
                {'source': 'dossier', 'category_path': '正卷一/申请材料'})
            item = await self.wait_done(created['id'])
            self.assertEqual(item['source'], 'dossier-category')
            self.assertEqual(item['file_count'], 1)
            self.assertEqual(item['state'], 'completed')
            with zipfile.ZipFile(item['zip_path']) as archive:
                self.assertIn('原始文件/正卷一/申请材料.pdf', archive.namelist())
                self.assertNotIn('原始文件/正卷一/申请材料/原文件.pdf', archive.namelist())
        asyncio.run(exercise())

    def test_completed_document_is_rebuilt_on_resume_without_redownload(self):
        import fitz
        doc = fitz.open()
        doc.new_page().insert_text((72, 72), 'page')
        self.payload = doc.tobytes()
        doc.close()
        original = self.respond
        async def official(request):
            if request.url.path.endswith('/aj/jzml'):
                return httpx.Response(200, json={'code': 200, 'data': {'name': '正卷一', 'children': [
                    {'name': '申请材料', 'children': [{'name': '申请书', 'children': [
                        {'id': str(i), 'name': f'第{i}.pdf', 'url': f'https://test.oss.aliyuncs.com/{i}.pdf'}
                        for i in range(2)]}]}]}})
            return await original(request)
        self.respond = official
        async def exercise():
            created = await self.create('dossier')
            item = await self.wait_done(created['id'])
            self.assertEqual(item['state'], 'completed')
            output = Path(item['directory']) / '整理后文件/按文书/正卷一/申请材料/申请书.pdf'
            with fitz.open(output) as result: self.assertEqual(len(result), 2)
            output.unlink()
            with self.db() as conn:
                conn.execute("UPDATE court_download_jobs SET state='paused' WHERE id=?", (created['id'],))
            await self.control(created['id'], 'resume')
            item = await self.wait_done(created['id'])
            self.assertEqual(item['state'], 'completed')
            with fitz.open(output) as result: self.assertEqual(len(result), 2)
            self.assertEqual(sum(p == '/0.pdf' for p, _ in self.calls), 1)
            self.assertEqual(sum(p == '/1.pdf' for p, _ in self.calls), 1)
        asyncio.run(exercise())

    def test_category_merge_error_is_visible_and_retains_downloaded_files(self):
        import fitz
        original = self.respond
        async def official(request):
            if request.url.path.endswith('/aj/jzml'):
                return httpx.Response(200, json={'code': 200, 'data': {'name': '正卷一', 'children': [
                    {'name': '申请材料', 'children': [
                        {'id': str(i), 'name': str(i) + '.pdf', 'url': f'https://test.oss.aliyuncs.com/{i}.pdf'} for i in range(2)]}]}})
            return await original(request)
        self.respond = official
        async def exercise():
            created = await self.app.routes[dossier.PREFIX+'/readings/{reading_id}/downloads'](1,
                {'source': 'dossier', 'category_path': '正卷一/申请材料'})
            item = await self.wait_done(created['id'])
            self.assertEqual(item['state'], 'partial')
            self.assertIn('未合并', item['error'])
            with zipfile.ZipFile(item['zip_path']) as archive:
                self.assertIn('原始文件/正卷一/申请材料/0.pdf', archive.namelist())
                self.assertIn('原始文件/正卷一/申请材料/1.pdf', archive.namelist())
        original_open = fitz.open
        def failing_input(*args, **kwargs):
            if args:
                raise RuntimeError('测试合并失败')
            return original_open(*args, **kwargs)
        with patch.object(fitz, 'open', side_effect=failing_input):
            asyncio.run(exercise())

    def test_official_directory_requires_case_lookup_and_file_conversion(self):
        original = self.respond
        requests = []
        with self.db() as conn:
            conn.execute('UPDATE court_readings SET case_remote_id=NULL,case_type=NULL WHERE id=1')

        async def official(request):
            path = request.url.path
            params = dict(request.url.params)
            if path.endswith('/wsyj/aj/reading'):
                requests.append(('case', params))
                return httpx.Response(200, json={'code': 200, 'data': [{'entityId': 'anonymous-case'}]})
            if path.endswith('/wsyj/aj/jzml'):
                requests.append(('directory', params))
                return httpx.Response(200, json={'code': 200, 'data': [
                    {'type': 'directory', 'name': '第一卷', 'children': [
                        {'type': 'material', 'id': 'material-1', 'name': '匿名证据.pdf',
                         'extname': 'pdf', 'pdf': 'private/anonymous.pdf', 'pdfUrl': None}]}]})
            if path.endswith('/api/v1/file2Pdf'):
                requests.append(('convert', params))
                return httpx.Response(200, json={'code': 200, 'data': 'https://test.oss.aliyuncs.com/0.pdf'})
            return await original(request)

        self.respond = official

        async def exercise():
            directory = await self.app.routes[dossier.PREFIX+'/readings/{reading_id}/directory'](1)
            self.assertEqual(len(directory['files']), 1)
            self.assertNotIn('private/anonymous.pdf', str(directory))
            self.assertNotIn('https://', str(directory))
            created = await self.create('dossier')
            item = await self.wait_done(created['id'])
            self.assertEqual(item['state'], 'completed', item.get('error'))
            with zipfile.ZipFile(item['zip_path']) as archive:
                pdfs = [name for name in archive.namelist() if name.endswith('.pdf')]
                self.assertEqual(len(pdfs), 1)
                self.assertEqual(archive.read(pdfs[0]), self.payload)
            with self.db() as conn:
                stored = str([tuple(r) for r in conn.execute('SELECT * FROM court_download_files')])
                self.assertNotIn('private/anonymous.pdf', stored)
                self.assertNotIn('https://', stored)
            self.assertTrue(any(p.get('ajbh') == 'anonymous-case' and p.get('id') == 'reading'
                                and p.get('ajcx') == 'sp' for kind, p in requests if kind == 'directory'))
            self.assertTrue(any(p.get('path') == 'private/anonymous.pdf' and p.get('ywlx') == 'wsyj'
                                and p.get('ywbh') == 'reading' and p.get('waterMark') == 'true'
                                for kind, p in requests if kind == 'convert'))

        asyncio.run(exercise())

    def test_application_materials_are_explicit_test_source(self):
        async def exercise():
            item = await self.wait_done((await self.create())['id'])
            self.assertIn('申请材料打包测试', item['title'])
            with zipfile.ZipFile(item['zip_path']) as archive:
                self.assertEqual(json.loads(archive.read('文件清单.json'))['来源'], '申请材料打包测试')
        asyncio.run(exercise())

    def test_pause_then_verified_range_resume(self):
        self.delay = .005
        async def exercise():
            created = await self.create(ids=['0'])
            await asyncio.sleep(.04)
            paused = await self.control(created['id'], 'pause')
            self.assertEqual(paused['state'], 'paused')
            self.assertGreater(paused['downloaded_bytes'], 0)
            await self.control(created['id'], 'resume')
            item = await self.wait_done(created['id'])
            self.assertEqual(item['state'], 'completed')
            self.assertTrue(any('range' in h for p,h in self.calls))
            with zipfile.ZipFile(item['zip_path']) as archive: self.assertEqual(archive.read(archive.namelist()[0]), self.payload)
        asyncio.run(exercise())

    def test_server_ignoring_range_restarts_file(self):
        self.mode = 'ignore-range'; self.delay = .005
        async def exercise():
            created = await self.create(ids=['0']); await asyncio.sleep(.04)
            await self.control(created['id'], 'pause'); await self.control(created['id'], 'resume')
            item = await self.wait_done(created['id'])
            self.assertEqual(item['downloaded_bytes'], len(self.payload))
            with zipfile.ZipFile(item['zip_path']) as archive: self.assertEqual(archive.read(archive.namelist()[0]), self.payload)
        asyncio.run(exercise())

    def test_partial_failure_and_retry_reuses_successful_file(self):
        self.mode = 'partial'
        async def exercise():
            created = await self.create(); item = await self.wait_done(created['id'])
            self.assertEqual(item['state'], 'partial'); self.assertEqual(item['failed_count'], 1)
            with zipfile.ZipFile(item['zip_path']) as archive:
                manifest = json.loads(archive.read('文件清单.json'))['文件']
                self.assertEqual(manifest[1]['状态'], 'failed')
            self.mode = 'good'; await self.control(created['id'], 'retry')
            item = await self.wait_done(created['id']); self.assertEqual(item['state'], 'completed')
            self.assertEqual(sum(p == '/0.pdf' for p,h in self.calls), 1)
        asyncio.run(exercise())

    def test_html_and_invalid_pdf_never_complete_or_create_empty_zip(self):
        for mode in ['html','broken','good']:
            self.mode = mode
            if mode == 'good': self.payload = b'not a pdf'
            if mode == 'broken': self.payload = b'%PDF-1.4\nbroken\n%%EOF'
            async def exercise():
                item = await self.wait_done((await self.create(ids=['0']))['id'])
                self.assertEqual(item['state'], 'failed'); self.assertIsNone(item['zip_path'])
            asyncio.run(exercise())

    def test_unknown_size_is_honest_and_final_size_is_resolved(self):
        self.mode = 'unknown-size'; self.delay = .006
        async def exercise():
            created = await self.create(ids=['0']); await asyncio.sleep(.02)
            progress = await self.app.routes[dossier.PREFIX+'/downloads/{job_id}'](created['id'])
            self.assertIsNone(progress['total_bytes']); self.assertIsNone(progress['download_percent'])
            item = await self.wait_done(created['id']); self.assertEqual(item['total_bytes'],len(self.payload))
        asyncio.run(exercise())

    def test_access_failure_pauses_instead_of_empty_zip(self):
        self.mode='denied'
        async def exercise():
            item=await self.wait_done((await self.create(ids=['0']))['id'])
            self.assertEqual(item['state'],'paused');self.assertIsNone(item['zip_path'])
        asyncio.run(exercise())

    def test_expired_link_is_refreshed_once(self):
        self.mode='expired-once'
        async def exercise():
            item=await self.wait_done((await self.create(ids=['0']))['id'])
            self.assertEqual(item['state'],'completed')
            self.assertEqual(sum('/wsyjxq/' in p for p,h in self.calls), 3)
        asyncio.run(exercise())

    def test_current_account_cannot_read_another_accounts_job(self):
        async def exercise():
            created=await self.create();await self.wait_done(created['id']);self.owner='different'
            with self.assertRaises(Exception) as caught: await self.app.routes[dossier.PREFIX+'/downloads/{job_id}'](created['id'])
            self.assertEqual(caught.exception.status_code,404)
        asyncio.run(exercise())

    def test_duplicate_click_and_cancel(self):
        self.delay=.01
        async def exercise():
            first=await self.create(ids=['0']); second=await self.create(ids=['0'])
            self.assertEqual(first['id'],second['id'])
            await asyncio.sleep(.03);item=await self.control(first['id'],'cancel')
            self.assertEqual(item['state'],'cancelled');self.assertIsNone(item['zip_path'])
        asyncio.run(exercise())

    def test_restart_recovers_as_paused_and_retains_completed_files(self):
        async def exercise():
            created=await self.create();await self.wait_done(created['id'])
            with self.db() as conn:conn.execute("UPDATE court_download_jobs SET state='downloading' WHERE id=?",(created['id'],))
            await self.app.events['startup']()
            item=await self.app.routes[dossier.PREFIX+'/downloads/{job_id}'](created['id'])
            self.assertEqual(item['state'],'paused');self.assertEqual(item['completed_count'],2)
            await self.control(created['id'],'resume');self.assertEqual((await self.wait_done(created['id']))['state'],'completed')
        asyncio.run(exercise())

    def test_many_files_and_big_chunked_file(self):
        self.material_count=120;self.payload=valid_pdf(4096)
        async def exercise():
            item=await self.wait_done((await self.create())['id'])
            self.assertEqual(item['state'],'completed');self.assertEqual(item['file_count'],120)
            with zipfile.ZipFile(item['zip_path']) as archive:self.assertEqual(len(archive.namelist()),121)
        asyncio.run(exercise())

    def test_file_larger_than_old_delivery_limit_is_streamed(self):
        payload = valid_pdf(64 * 1024 * 1024)
        class LargeStream(httpx.AsyncByteStream):
            async def __aiter__(self):
                for index in range(0, len(payload), 65536): yield payload[index:index+65536]
        original = self.respond
        async def large(request):
            if request.url.host == 'test.oss.aliyuncs.com':
                return httpx.Response(200, headers={'content-type':'application/pdf','content-length':str(len(payload))}, stream=LargeStream())
            return await original(request)
        self.respond = large
        async def exercise():
            item=await self.wait_done((await self.create(ids=['0']))['id'])
            self.assertEqual(item['state'],'completed')
            self.assertEqual(item['downloaded_bytes'],len(payload))
            with zipfile.ZipFile(item['zip_path']) as archive: self.assertIsNone(archive.testzip())
        asyncio.run(exercise())

    def test_account_switch_hook_pauses_running_and_queued_jobs(self):
        self.delay=.01
        async def exercise():
            first=await self.create(ids=['0']);second=await self.create(ids=['1'])
            await asyncio.sleep(.02)
            await self.app.state.pause_court_dossier_jobs()
            for item in [first,second]:
                state=await self.app.routes[dossier.PREFIX+'/downloads/{job_id}'](item['id'])
                self.assertEqual(state['state'],'paused')
        asyncio.run(exercise())

    def test_packing_pause_is_cooperative_and_resume_does_not_redownload(self):
        import threading,time
        entered=threading.Event()
        original=dossier.build_zip
        def slow_pack(directory,files,title,source,stop,document_errors=None):
            entered.set()
            for _ in range(100):
                if stop.is_set():raise InterruptedError()
                time.sleep(.002)
            return original(directory,files,title,source,stop,document_errors)
        async def exercise():
            with patch.object(dossier,'build_zip',side_effect=slow_pack):
                created=await self.create()
                for _ in range(1000):
                    if entered.is_set(): break
                    await asyncio.sleep(.005)
                self.assertTrue(entered.is_set(), 'packaging did not start')
                paused=await self.control(created['id'],'pause')
                self.assertEqual(paused['state'],'paused');self.assertIsNone(paused['zip_path'])
                self.assertEqual(paused['completed_count'],2)
                await self.control(created['id'],'resume')
                done=await self.wait_done(created['id']);self.assertEqual(done['state'],'completed')
                self.assertEqual(sum(p=='/0.pdf' for p,h in self.calls),1)
        asyncio.run(exercise())

    def test_missing_successful_original_is_downloaded_again_before_repack(self):
        async def exercise():
            created=await self.create();done=await self.wait_done(created['id'])
            (Path(done['directory'])/'原始文件'/done['files'][0]['relative_path']).unlink()
            with self.db() as conn:conn.execute("UPDATE court_download_jobs SET state='paused' WHERE id=?",(created['id'],))
            await self.control(created['id'],'resume')
            done=await self.wait_done(created['id'])
            self.assertEqual(done['state'],'completed')
            self.assertEqual(sum(p=='/0.pdf' for p,h in self.calls),2)
        asyncio.run(exercise())

    def test_validity_requires_approved_online_and_effective_dates(self):
        row={'status':'11800006-3','online':1,'valid_from':'2026-01-01 00:00:00','valid_until':'2099-01-01 00:00:00'}
        self.assertTrue(dossier.is_open(row))
        for change in [{'online':0},{'status':'11800006-2'},{'valid_until':'2020-01-01 00:00:00'},{'valid_from':None}]:self.assertFalse(dossier.is_open({**row,**change}))

    def test_court_fractional_dates_and_validity_boundaries(self):
        class FixedDateTime(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2026, 12, 4, 0, 0, 0, tzinfo=tz)

        row = {'status': '11800006-3', 'online': 1,
               'valid_from': '2026-12-04 00:00:00.0', 'valid_until': '2026-12-19 23:59:59.0'}
        with patch.object(dossier.dt, 'datetime', FixedDateTime):
            self.assertTrue(dossier.is_open(row))
            self.assertTrue(dossier.is_open({**row, 'valid_until': '2026-12-04 00:00:00.0'}))
            self.assertFalse(dossier.is_open({**row, 'valid_from': '2026-12-04 00:00:00.1'}))
            self.assertFalse(dossier.is_open({**row, 'valid_until': '2026-12-03 23:59:59.9'}))
            self.assertTrue(dossier.is_open({**row, 'valid_from': '2026-12-03T16:00:00.00+00:00'}))
            self.assertFalse(dossier.is_open({**row, 'valid_from': 'invalid'}))

    def test_path_traversal_and_download_denial(self):
        files=dossier.flatten_directory({'name':'../卷','children':[{'id':'a','name':'../../x.pdf','url':'https://test.oss.aliyuncs.com/x.pdf'},{'id':'b','name':'denied.pdf','url':'https://test.oss.aliyuncs.com/y.pdf','canDownload':False}]})
        self.assertEqual(len(files),1)
        self.assertNotIn('..',Path(files[0]['relative_path']).parts)
        with self.assertRaises(Exception):_validate_download_url('http://localhost/private.pdf')
