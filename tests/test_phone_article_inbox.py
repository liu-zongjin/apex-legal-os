"""A disposable desktop library with no network, AI provider or user storage."""
import asyncio
from contextlib import ExitStack
from functools import partial
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

import httpx
from fastapi import HTTPException

from backend import article_paragraphs, article_store, database, database_bootstrap
from backend import phone_article_inbox as inbox


KEY = 'a' * 64
URL = 'https://news.example.org/article/17'
PUBLIC_DNS = [(2, 1, 6, '', ('93.184.216.34', 443))]
TEXT = '本篇为模拟合同履行争议的案例分析，供知识库测试使用。第一条，依据书面材料整理交付日期。第二条，逐项核对相应证据。'
HTML = f'''<html><head><title>模拟案例分析</title></head><body><article>
<h1>模拟案例分析</h1><p>{TEXT}</p><h2>第二部分</h2><p>{TEXT}</p>
<script>untrusted()</script><img src="http://127.0.0.1/private"></article></body></html>'''


class PhoneArticleInboxTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        stack = self.enterContext(ExitStack())
        path = Path(stack.enter_context(tempfile.TemporaryDirectory())) / 'test.db'
        self.connect = partial(database.connect_database, path, close_on_exit=True)
        database_bootstrap.init_db(path, self.connect)
        self.notify = Mock()
        save = partial(article_store.save_article, get_db=self.connect, notify=self.notify,
                       rebuild_article_paragraphs=article_paragraphs.rebuild_article_paragraphs)
        stack.enter_context(patch.object(inbox, '_runtime', return_value=(self.connect, save, self.notify)))
        self.index = stack.enter_context(patch.object(article_store.knowledge_search, 'after_article_commit'))
        self.lookup = stack.enter_context(patch('socket.getaddrinfo', return_value=PUBLIC_DNS))
        self.send = stack.enter_context(patch('httpx.AsyncHTTPTransport.handle_async_request',
                                              return_value=httpx.Response(200, html=HTML)))

    def rows(self, table):
        with self.connect() as conn:
            return conn.execute('SELECT * FROM ' + table).fetchall()

    async def expect_error(self, status, kind, data, key=KEY):
        with self.assertRaises(HTTPException) as caught:
            await inbox.apply_article_item(key, kind, data)
        self.assertEqual(caught.exception.status_code, status)

    async def test_paste_persists_paragraphs_processing_and_receipt_together(self):
        data = {'title': '合同履行证据', 'content': TEXT + '\n<script>仅文字</script>'}
        result = await inbox.apply_article_item(KEY, 'article', data)
        row, = self.rows('articles')
        self.assertEqual((row['id'], row['source_type'], row['title']), (result['id'], 'manual', data['title']))
        self.assertTrue(row['summary'])
        self.assertIn('&lt;script&gt;', row['content'])
        self.assertNotIn('<script>', row['content'])
        self.assertTrue(self.rows('article_paragraphs'))
        job, = self.rows('knowledge_extraction_jobs')
        self.assertEqual((job['article_id'], job['trigger_type'], job['status']), (row['id'], 'import', 'queued'))
        # A lost acknowledgement after a desktop edit must not create a second copy.
        with self.connect() as conn:
            conn.execute("UPDATE articles SET title='电脑端修改',content='新正文' WHERE id=?", (row['id'],))
        self.assertEqual(await inbox.apply_article_item(KEY, 'article', data),
                         {'id': row['id'], 'duplicate': True})
        await self.expect_error(409, 'article', {**data, 'title': '不同请求'})
        self.assertEqual([r['title'] for r in self.rows('articles')], ['电脑端修改'])
        self.index.assert_called_once()
        self.notify.assert_called_once()
        self.send.assert_not_awaited()

    async def test_concurrent_retries_and_prefix_collisions(self):
        data = {'content': TEXT * 40 + '结论一'}
        results = await asyncio.gather(*(inbox.apply_article_item(KEY, 'article', data) for _ in range(4)))
        self.assertEqual(len({r['id'] for r in results}), 1)
        self.assertEqual(sum(not r['duplicate'] for r in results), 1)
        other = await inbox.apply_article_item('b' * 64, 'article', data)
        self.assertTrue(other['duplicate'])
        await self.expect_error(409, 'article', {'content': TEXT * 40 + '结论二'}, 'c' * 64)
        self.assertEqual(len(self.rows('articles')), 1)
        self.notify.assert_called_once()

    async def test_failed_queue_write_rolls_back_and_can_retry(self):
        data = {'content': TEXT}
        with patch.object(inbox, 'create_extraction_job', side_effect=sqlite3.OperationalError('busy')):
            await self.expect_error(503, 'article', data)
        self.assertFalse(self.rows('articles'))
        self.assertFalse(self.rows('article_paragraphs'))
        self.assertFalse((await inbox.apply_article_item(KEY, 'article', data))['duplicate'])

    async def test_link_retries_without_storing_error_pages_or_refetching_successes(self):
        data = {'url': URL}
        self.send.side_effect = [httpx.ConnectError('offline'), httpx.Response(503),
                                 httpx.Response(200, html='<p>请登录后重试</p>'),
                                 httpx.Response(200, html=HTML)]
        for status in (503, 503, 422):
            await self.expect_error(status, 'link', data)
            self.assertFalse(self.rows('articles'))
        result = await inbox.apply_article_item(KEY, 'link', data)
        request = self.send.await_args.args[0]
        self.assertEqual(request.url.host, '93.184.216.34')
        self.assertEqual(request.extensions['sni_hostname'], 'news.example.org')
        row, = self.rows('articles')
        self.assertEqual((row['source_type'], row['source_url']), ('url', URL))
        self.assertIn(TEXT, row['content'])
        self.assertIn('第二部分', row['content'])
        self.assertNotIn('untrusted()', row['content'])
        self.assertNotIn('127.0.0.1', row['content'])
        for key in (KEY, 'b' * 64):
            self.assertEqual(await inbox.apply_article_item(key, 'link', data), {'id': result['id'], 'duplicate': True})
        self.assertEqual(self.send.await_count, 4)

    async def test_only_public_article_inputs_and_redirects(self):
        for url in ['file:///private/path', 'http://127.0.0.1', 'https://[::1]', 'http://10.0.0.2',
                    'https://user:pass@example.org', 'http://desktop.local', 'https://example.org:18865']:
            await self.expect_error(422, 'link', {'url': url})
        for data in [{'content': '   '}, {'content': []}, {'content': '文' * 200001},
                     {'content': TEXT, 'source_localpath': '/private/path'}]:
            await self.expect_error(422, 'article', data)
        await self.expect_error(422, 'link', {'url': URL, 'fetch_url': 'https://example.org'})
        self.send.assert_not_awaited()
        self.send.side_effect = [
            httpx.Response(302, headers={'Location': 'http://192.168.1.12/tool'}),
            httpx.Response(200, html='<meta http-equiv="refresh" content="0;url=http://localhost/private">'),
            httpx.Response(302, headers={'Location': 'https://another.example.org/'}),
        ]
        self.lookup.side_effect = [PUBLIC_DNS] * 3 + [[(2, 1, 6, '', ('192.168.0.1', 443))]]
        for _ in range(3):
            await self.expect_error(422, 'link', {'url': URL})
        self.assertEqual(self.send.await_count, 3)
        self.assertFalse(self.rows('articles'))
