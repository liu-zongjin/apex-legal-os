import base64
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import ExitStack, contextmanager
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

# Direct script execution must bootstrap the temporary profile before main imports.
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import tests

from fastapi.testclient import TestClient
from PIL import Image

from backend import article_catalog, article_editor, main


ARTICLE = ('<h2>第一部分</h2><p>本段被错误</p><p>切开。'
           '<span style="background-color:#fff2a8">重复条款。重复条款。</span></p>'
           '<table><tbody><tr><td>原表格</td></tr></tbody></table><p>结语。</p>')
QUOTE = '重复条款。'
START = len('第一部分本段被错误切开。重复条款。')


def choice(groups):
    return ({"choices": [{"message": {"content": json.dumps({"groups": groups})},
                           "finish_reason": "stop"}]}, "test-model")


@contextmanager
def layout_fixture():
    with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
        database = Path(directory) / 'layout.db'

        def connect():
            conn = sqlite3.connect(database)
            conn.row_factory = sqlite3.Row
            return conn

        with connect() as conn:
            conn.executescript('''
                CREATE TABLE articles(id INTEGER PRIMARY KEY,title TEXT,content TEXT,summary TEXT,domains TEXT,excluded_auto_domains TEXT,tags TEXT,created_at TEXT);
                CREATE TABLE domain_classification_jobs(article_id INTEGER,status TEXT);
                CREATE TABLE knowledge_claim_evidence(article_id INTEGER);
                CREATE TABLE notes(id INTEGER PRIMARY KEY,article_id INTEGER,content TEXT,selected_text TEXT,selection_anchor TEXT,created_at TEXT);
            ''')
            conn.execute("INSERT INTO articles VALUES(1,'匿名排版示例',?,'','[]','[]','[]','2026-01-01')", (ARTICLE,))
            anchor = json.dumps({"version": 1, "start": START, "end": START + len(QUOTE), "quote": QUOTE})
            conn.execute("INSERT INTO notes VALUES(1,1,'第二处的笔记',?,?,'2026-01-01')", (QUOTE, anchor))
            conn.execute("INSERT INTO notes VALUES(2,1,'跨段旧笔记','本段被错误切开。',NULL,'2026-01-02')")

        stack.enter_context(patch.object(main, 'get_db', connect))
        # TestClient does not start the production runtime monitor in this fixture.
        stack.enter_context(patch.object(main, 'runtime_source_status', return_value={'restart_required': False}))
        stack.enter_context(patch.object(article_catalog, 'article_subcategory_labels', return_value={1: []}))
        stack.enter_context(patch.object(article_editor, 'mark_article_claims_needs_review', return_value=[]))
        stack.enter_context(patch.object(article_editor, 'is_knowledge_article', return_value=False))
        rebuild = stack.enter_context(patch.object(main, 'rebuild_article_paragraphs'))
        model = stack.enter_context(patch.object(main, '_call_ai_with_fallback'))
        yield TestClient(main.app), connect, model, rebuild


class ArticleLayoutTest(unittest.TestCase):
    def test_one_photo_review_is_bounded_and_never_writes_or_falls_back(self):
        def thumbnail(width):
            stream = BytesIO()
            Image.new('RGB', (width, 160), 'teal').save(stream, 'JPEG')
            return 'data:image/jpeg;base64,' + base64.b64encode(stream.getvalue()).decode('ascii')

        with layout_fixture() as (client, _, model, rebuild), \
                patch.object(article_editor.ai_config_module, 'effective_purpose_model', return_value='test-model'), \
                patch.object(article_editor.ai_capabilities, 'resolve_image_input', return_value=False) as vision:
            url = '/api/articles/1/layout/preview'
            photo = dict(thumbnail=thumbnail(240), before='案例分析。', after='一、摘要')
            for invalid in (None, dict(photo, thumbnail='https://example.org/photo.jpg'),
                            dict(photo, thumbnail=thumbnail(513)), dict(photo, before='字' * 121),
                            dict(photo, thumbnail='data:image/jpeg;base64,AAAA'), dict(photo, src='extra')):
                self.assertEqual(client.post(url, json={'photo': invalid}).status_code, 400)
            vision.assert_not_awaited()
            self.assertEqual(client.post(url, json={'photo': photo}).status_code, 422)
            model.assert_not_awaited()
            vision.return_value = True
            for role in ('content', 'uncertain', 'decorative'):
                model.return_value = ({'choices': [{'message': {'content': json.dumps({'role': role})},
                                                     'finish_reason': 'stop'}]}, 'test-model')
                self.assertEqual(client.post(url, json={'photo': photo}).json(), {'photo_role': role})
            messages = model.call_args.args[1]
            self.assertTrue(model.call_args.kwargs['single_attempt'])
            parts = messages[1]['content']
            self.assertEqual(len(parts), 2)
            self.assertEqual(json.loads(parts[0]['text']), {'title':'匿名排版示例', 'before':'案例分析。', 'after':'一、摘要'})
            self.assertTrue(parts[1]['image_url']['url'].startswith('data:image/jpeg;base64,'))
            for result, finish in (({'role':'decorative'}, 'length'), ({'role':'decorative'}, ''),
                                   ({'role':'delete'}, 'stop'),
                                   ({'role':'decorative', 'html':'<img>'}, 'stop')):
                model.return_value = ({'choices': [{'message': {'content': json.dumps(result)},
                                                     'finish_reason': finish}]}, 'test-model')
                self.assertEqual(client.post(url, json={'photo': photo}).status_code, 502)
            model.side_effect = TimeoutError()
            self.assertEqual(client.post(url, json={'photo': photo}).status_code, 502)
            self.assertEqual(model.await_count, 8)
            rebuild.assert_not_called()
            self.assertEqual(client.get('/api/articles/1').json()['content'], ARTICLE)

    def test_layout_hints_are_bounded_and_never_replace_source_text(self):
        with layout_fixture() as (client, _, model, rebuild):
            path = '/api/articles/1/layout/preview'
            runs = [['问题一：何时送达？', '答：核对记录。', '保存凭证。'], ['附录']]
            groups = [[1, 'h3'], [2, 'p'], [4, 'h2']]
            hints = [[1, 'question'], [2, 'answer'], [4, 'h2']]
            model.return_value = choice(groups)
            self.assertEqual(client.post(path, json=dict(runs=runs, hints=hints)).json(), {'groups': groups})
            payload = json.loads(model.call_args.args[1][1]['content'])
            self.assertEqual(payload, [[[1, runs[0][0], 'question'], [2, runs[0][1], 'answer'],
                                       [3, runs[0][2]]], [[4, '附录', 'h2']]])
            for invalid in (True, [[0, 'item']], [[5, 'block']], [[1, 'p'], [1, 'line']],
                            [[1, 'line'], [1, 'block']], [[1, '<img>']], [[True, 'block']], [[1]]):
                self.assertEqual(client.post(path, json=dict(runs=runs, hints=invalid)).status_code, 400)
            self.assertEqual(client.post(path, json={'runs': [['字' * 36001]]}).status_code, 413)
            self.assertEqual(client.post(path, json={'runs': [['句。'] * 801]}).status_code, 413)
            self.assertEqual(model.await_count, 1)
            rebuild.assert_not_called()

    def test_preview_validates_boundaries_and_is_read_only(self):
        with layout_fixture() as (client, _, model, rebuild):
            url = '/api/articles/1/layout/preview'
            payload = {'runs': [['标题', '正文'], ['下一段']]}
            groups = [[1, 'h2'], [2, 'p'], [3, 'p']]
            model.return_value = choice(groups)
            self.assertEqual(client.post(url, json=payload).json(), {'groups': groups})
            self.assertEqual(json.loads(model.call_args.args[1][1]['content']), [[[1, '标题'], [2, '正文']], [[3, '下一段']]])
            for invalid in ([[1, 'p']], [[1, 'script'], [3, 'p']], [[0, 'p'], [1, 'p'], [3, 'p']], [[1, 'p'], [3, 'p'], [4, 'p']]):
                model.return_value = choice(invalid)
                self.assertEqual(client.post(url, json=payload).status_code, 502)
            self.assertEqual(client.get('/api/articles/1').json()['content'], ARTICLE)
            rebuild.assert_not_called()

    def test_confirm_conflict_and_note_records(self):
        with layout_fixture() as (client, _, _, rebuild):
            notes = client.get('/api/notes/1').json()
            path = '/api/articles/1/content'
            content = ARTICLE.replace('<h2>', '<h2 class="body-ai-layout">')
            self.assertEqual(client.put(path, json={'content': content, 'base_content': '旧版本'}).status_code, 409)
            rebuild.assert_not_called()
            self.assertEqual(client.put(path, json={'content': content, 'base_content': ARTICLE}).status_code, 200)
            self.assertEqual(client.get('/api/articles/1').json()['content'], content)
            self.assertEqual(client.get('/api/notes/1').json(), notes)
            rebuild.assert_called_once()


if __name__ == "__main__":
    unittest.main()
