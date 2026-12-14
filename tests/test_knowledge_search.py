import json
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from backend import knowledge_search as search
from backend import main
from backend.article_catalog import LAW_DIRECTORY_ORDER_KEY


def encoder(texts):
    """Test-only paraphrase oracle; production has no synonym/topic dictionary."""
    vectors = []
    for text in texts:
        if any(s in text for s in ('打卡', '劳动关系', '职工')):
            vectors.append([1., 0., 0.])
        elif any(s in text for s in ('专利', '发明', '技术方案')):
            vectors.append([0., 1., 0.])
        else:
            vectors.append([0., 0., 1.])
    return np.array(vectors, dtype=np.float32)


class CorpusIndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / 'source.db'
        self.conn = sqlite3.connect(self.db)
        self.conn.row_factory = sqlite3.Row
        self.addCleanup(self.conn.close)
        self.conn.execute('CREATE TABLE articles(id INTEGER PRIMARY KEY,title,summary,content)')
        self.conn.executemany('INSERT INTO articles VALUES (?,?,?,?)', [
            (1, '日常记录', '', '劳动关系需要综合实际用工管理情况判断。'),
            (2, '发明申请', '', '专利保护范围以权利要求为准。'),
            (3, '专利阅读', '', '职工受到实际用工管理时可能成立劳动关系。'),
        ])
        self.conn.commit()
        self.index = search.CorpusIndex(self.db, Path(self.tmp.name) / 'cache', encoder)
        self.addCleanup(self.index.close)
        self.schedule = patch.object(self.index, 'schedule')
        self.schedule.start(); self.addCleanup(self.schedule.stop)
        self.index.refresh()

    def test_vector_channel_finds_document_with_zero_lexical_overlap(self):
        hits, info = self.index.search('打卡', 'article', [1, 2], ['content'])
        self.assertEqual([h['id'] for h in hits], [1])
        self.assertEqual(hits[0]['channels'], ['semantic'])
        self.assertEqual(info['method'], 'bm25+dense_rrf')
        self.assertIn(hits[0]['text'], self.conn.execute('SELECT content FROM articles WHERE id=1').fetchone()[0])

    def test_scope_and_eligibility_are_applied_before_vector_selection(self):
        hits, _ = self.index.search('打卡', 'article', [3], ['title'])
        self.assertEqual(hits, [])
        hits, _ = self.index.search('打卡', 'article', [3], ['content'])
        self.assertEqual([h['id'] for h in hits], [3])
        hits, _ = self.index.search('打卡', 'article', [2], ['content'])
        self.assertEqual(hits, [])

    def test_incremental_refresh_reuses_vectors_and_tracks_edit_delete(self):
        calls = []
        def track(texts):
            calls.extend(texts); return encoder(texts)
        self.index.encoder = track
        self.index.refresh()
        self.assertEqual(calls, [])
        self.conn.execute("UPDATE articles SET content='发明的新技术方案' WHERE id=1")
        self.conn.execute('DELETE FROM articles WHERE id=2'); self.conn.commit()
        self.index.refresh()
        self.assertIn('发明的新技术方案', calls)
        hits, _ = self.index.search('打卡', 'article', [1, 2], ['content'])
        self.assertEqual(hits, [])
        with self.index.connect() as cache:
            self.assertIsNone(cache.execute("SELECT 1 FROM documents WHERE kind='article' AND id=2").fetchone())

    def test_article_committed_during_an_existing_sweep_gets_a_follow_up(self):
        self.conn.execute('PRAGMA journal_mode=WAL')
        self.conn.execute("UPDATE articles SET title='触发重新编码' WHERE id=1")
        self.conn.commit()
        started = threading.Event()
        release = threading.Event()

        def gated_encoder(texts):
            if '触发重新编码' in texts:
                started.set()
                release.wait(5)
            return encoder(texts)

        self.index.encoder = gated_encoder
        search.CorpusIndex.schedule(self.index)
        try:
            self.assertTrue(started.wait(5))
            worker = self.index.thread
            self.conn.execute("UPDATE articles SET title='保存后自动向量化' WHERE id=2")
            self.conn.execute('DELETE FROM articles WHERE id=3')
            self.conn.commit()
            self.index.articles_changed([2, 3])
        finally:
            release.set()
        worker.join(5)
        self.assertFalse(worker.is_alive())
        with closing(self.index.connect()) as cache:
            saved = cache.execute(
                "SELECT vector FROM chunks WHERE kind='article' AND doc_id=2 AND text='保存后自动向量化'"
            ).fetchone()
            deleted = cache.execute("SELECT 1 FROM documents WHERE kind='article' AND id=3").fetchone()
            self.assertIsNotNone(saved)
            self.assertIsNotNone(saved['vector'])
            self.assertIsNone(deleted)

    def test_reopened_index_is_persistent_and_source_is_unchanged(self):
        before = self.conn.execute("SELECT sql FROM sqlite_master WHERE type='table'").fetchall()
        reopened = search.CorpusIndex(self.db, self.index.path.parent, encoder)
        with patch.object(reopened, 'schedule'):
            hits, _ = reopened.search('打卡', 'article', [1], ['content'])
        self.assertEqual(hits[0]['id'], 1)
        self.assertEqual(before, self.conn.execute("SELECT sql FROM sqlite_master WHERE type='table'").fetchall())

    def test_model_failure_falls_back_without_claiming_vectors(self):
        def broken(_): raise FileNotFoundError('not installed')
        self.index.encoder = broken
        hits, info = self.index.search('劳动关系', 'article', [1], ['content'])
        self.assertEqual(hits[0]['id'], 1)
        self.assertEqual(info['method'], 'bm25')
        self.assertIn('关键词', info['notice'])

    def test_separate_relevance_review_rejects_vector_only_false_positive(self):
        self.index.reranker = lambda query, texts: [-9.] * len(texts)
        hits, info = self.index.search('每日打卡', 'article', [1], ['content'])
        self.assertEqual(hits, [])
        self.assertEqual(info['relevance_review'], 'local_cross_encoder')

    def test_relevance_review_failure_preserves_text_and_does_not_promote_vectors(self):
        def broken(query, texts): raise RuntimeError('unavailable')
        self.index.reranker = broken
        hits, info = self.index.search('每日打卡', 'article', [1], ['content'])
        self.assertEqual(hits, [])
        self.assertIn('复核暂不可用', info['notice'])
        hits, _ = self.index.search('劳动关系', 'article', [1], ['content'])
        self.assertEqual([h['id'] for h in hits], [1])
        self.assertEqual(hits[0]['channels'], ['keyword'])
        self.assertIsNone(hits[0]['cosine'])

    def test_article_review_keeps_full_terms_but_not_incidental_bigrams(self):
        self.conn.executemany('INSERT INTO articles VALUES (?,?,?,?)', [
            (4, '中华人民共和国民法典', '', '智能家居'),
            (5, '中华人民共和国立法法', '', '中国人民解放军各战区'),
            (6, '智能家居', '', '人工辅助'),
        ])
        self.conn.commit()
        self.index.refresh()

        def unavailable(query, texts):
            raise RuntimeError('unavailable')

        for review in (lambda q, texts: [-9.] * len(texts), unavailable):
            self.index.reranker = review
            for query in ('中国人民解放军', '中国人民 各战区'):
                with self.subTest(query=query, review=review):
                    hits, _ = self.index.search(query, 'article', [4, 5, 6])
                    self.assertEqual([h['id'] for h in hits], [5])
                    self.assertEqual(hits[0]['channels'], ['keyword'])
                    self.assertEqual(hits[0]['field'], 'content')
                    self.assertIn('中国人民解放军', hits[0]['text'])
            hits, _ = self.index.search('人工智能', 'article', [4, 5, 6])
            self.assertEqual(hits, [])
            hits, _ = self.index.search('中国人民解放军', 'article', [4, 5, 6], ['title'])
            self.assertEqual(hits, [])

    def test_article_review_limit_drops_partial_tail_without_losing_semantic_matches(self):
        self.conn.executemany('INSERT INTO articles VALUES (?,?,?,?)', [
            (i, '中华人民共和国法律' + str(i), '', '') for i in range(4, 60)
        ])
        self.conn.commit()
        self.index.refresh()
        def reviewer(query, texts):
            return [-9.] * len(texts)
        self.index.reranker = reviewer
        hits, info = self.index.search('中国人民解放军', 'article', range(4, 60))
        self.assertEqual(info['relevance_review'], 'local_cross_encoder')
        self.assertEqual(hits, [])
        self.index.reranker = lambda q, texts: [3.] * len(texts)
        hits, _ = self.index.search('每日打卡', 'article', [1], ['content'])
        self.assertEqual(hits[0]['channels'], ['semantic'])

    def test_recommendation_fallback_keeps_only_strong_unreviewed_vectors(self):
        self.conn.execute("INSERT INTO articles VALUES(4,'办案札记','','考勤案例')")
        self.conn.commit()

        def encode_with_weak_match(texts):
            return np.array([[.6, .8, 0.] if text == '考勤案例' else encoder([text])[0] for text in texts])

        def broken(query, texts):
            raise FileNotFoundError('not installed')

        self.index.encoder = encode_with_weak_match
        self.index.refresh([4])
        self.index.reranker = broken
        hits, info = self.index.search('每日打卡', 'article', [1, 4], ['content'], allow_unreranked_dense=True)
        self.assertEqual([h['id'] for h in hits], [1])
        self.assertEqual(info['relevance_review'], 'vector_score_threshold')
        self.assertIn('高相似度', info['notice'])

    def test_relevance_review_cannot_see_content_outside_title_scope(self):
        received = []
        def reviewer(query, texts):
            received.extend(texts); return [3.] * len(texts)
        self.index.reranker = reviewer
        self.index.search('发明', 'article', [2], ['title'])
        self.assertTrue(received)
        self.assertFalse(any('权利要求' in text for text in received))

    def test_freshness_check_rejects_stale_vectors_before_returning(self):
        self.conn.execute("UPDATE articles SET content='技术方案' WHERE id=1"); self.conn.commit()
        with patch.object(search, 'index_for', return_value=self.index):
            hits, info = search.retrieve(self.conn, '打卡', 'article', [1], 'content')
        self.assertEqual(hits, [])
        self.assertIn('刷新', info['notice'])

    def test_chunking_covers_middle_of_long_article_and_strips_hidden_markup(self):
        fields = search.document_fields({'content': '<script>隐藏噪音</script><p>' + '前文' * 400 + '关键原文' + '后文' * 400 + '</p>'}, 'article')
        windows = list(search.passages(fields))
        self.assertGreater(len(windows), 6)
        self.assertTrue(any('关键原文' in w[2] for w in windows))
        self.assertFalse(any('隐藏噪音' in w[2] for w in windows))

    def test_specific_identifiers_do_not_enter_semantic_channel(self):
        for query in ('（2024）甲01民终123号', '某法第十五条', '“精确词组”', '专利'):
            self.assertFalse(search.supports_semantics(query))
        self.assertTrue(search.supports_semantics('一方没有按约付款还能要求对方履行吗'))


class SearchApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / 'test.db'
        self.patch = patch.object(main, 'DB_PATH', self.db); self.patch.start(); self.addCleanup(self.patch.stop)
        main.init_db()
        self.client = TestClient(main.app)
        with main.get_db() as conn:
            for i, (title, content, domain) in enumerate([
                ('日常记录', '实际劳动关系需要结合管理情况认定。', '劳动法'),
                ('发明申请', '专利范围以权利要求为准。', '知识产权'),
                ('专利阅读', '劳动关系需要结合实际管理认定。', '知识产权'),
            ], 1):
                conn.execute('INSERT INTO articles(id,title,content,summary,domains,source_type,source_hash,created_at,tags) VALUES (?,?,?,?,?,?,?,?,?)', (i, title, content, '', json.dumps([domain]), 'file', str(i), '2026-01-01', '[]'))
            conn.commit()
        self.index = search.CorpusIndex(self.db, Path(self.tmp.name) / 'cache', encoder)
        self.addCleanup(self.index.close)
        self.schedule = patch.object(self.index, 'schedule'); self.schedule.start(); self.addCleanup(self.schedule.stop)
        self.index.refresh()
        self.index_patch = patch.object(search, 'index_for', return_value=self.index)
        self.index_patch.start(); self.addCleanup(self.index_patch.stop)

    def test_law_directory_groups_local_files_and_official_sources_without_reclassifying_articles(self):
        rows = [
            ('中华人民共和国宪法 - 中国人大网', '', '宪法及宪法相关法'),
            ('中华人民共和国民法典（全文）', '', '民法商法'),
            ('最高人民法院关于审理行政协议案件若干问题的规定', '', '行政法'),
            ('扫描文档', '中华人民共和国预算法（2018年修正）.pdf', '经济法'),
            ('劳动合同法', '', '社会法'),
            ('中华人民共和国刑法修正案（十一）', '', '刑法'),
            ('广州仲裁委员会仲裁规则（2026年版）', '', '仲裁规则'),
            ('规则扫描件', '佛山仲裁委员会仲裁规则_2024-01-01.pdf', '仲裁规则'),
            ('示例仲裁委员会仲裁规则（2024.1.1施行）', '', '仲裁规则'),
            ('上海国际经济贸易仲裁委员会（上海国际仲裁中心）仲裁规则', '', '仲裁规则'),
            ('仲裁规则 | 上海国际经济贸易仲裁委员会（上海国际仲裁中心）', '', '仲裁规则'),
            ('中国国际经济贸易仲裁委员会仲裁规则（自2024年1月1日起施行）', '', '仲裁规则'),
            ('《深圳国际仲裁院仲裁规则》（2024年修正）', '', '仲裁规则'),
            ('扫描件', 'CIETAC Arbitration Rules (2024 Edition).pdf', '仲裁规则'),
            ('英文版', 'HKIAC_Administered_Arbitration_Rules_2024.pdf', '仲裁规则'),
            ('香港国际仲裁中心机构仲裁规则（2024版）', '', '仲裁规则'),
            ('中华人民共和国仲裁法', '', '诉讼与非诉讼程序法'),
            ('最高人民法院关于适用《中华人民共和国仲裁法》若干问题的解释', '', '诉讼与非诉讼程序法'),
            ('劳动人事争议仲裁办案规则', '', '诉讼与非诉讼程序法'),
            ('解读《上海仲裁委员会仲裁规则》', '上海仲裁委员会仲裁规则.pdf', ''),
            ('仲裁规则新旧对比', '广州仲裁委员会仲裁规则.pdf', ''),
            ('中国国际经济贸易仲裁委员会仲裁规则（征求意见稿）', '', ''),
            ('研究国际商事仲裁规则', '', ''),
            ('怎样适用仲裁规则', '', ''),
            ('仲裁规则适用笔记', '', ''),
            ('中华人民共和国刑事诉讼法', '', '诉讼与非诉讼程序法'),
            ('公司法司法解释（二）', '', '民法商法'),
            ('最高人民法院关于适用《中华人民共和国民事诉讼法》的解释', '', '诉讼与非诉讼程序法'),
            ('最高人民法院关于审理建设工程施工合同纠纷案件适用法律问题的解释（一）', '', '民法商法'),
            ('中华人民共和国民营经济促进法', '', '经济法'),
            ('中华人民共和国国家安全法', '', '宪法及宪法相关法'),
            ('中华人民共和国生态环境法典', '', '生态环境法'),
            ('中华人民共和国人民法院组织法', '', '宪法及宪法相关法'),
            ('中华人民共和国职业教育法', '', '行政法'),
            ('中华人民共和国海关法', '', '行政法'),
            ('农民专业合作社法', '', '民法商法'),
            ('公司法解释二', '', '民法商法'),
            ('扫描件', '建设工程司法解释（一）（2020年修正）.pdf', '民法商法'),
            ('关于民事诉讼证据若干问题的解释', '', '诉讼与非诉讼程序法'),
            ('解读《中华人民共和国民法典》', '民法典.docx', ''),
            ('公司法', '公司法培训.PPTX', ''),
            ('民法典（修订草案）', '', ''),
            ('法律检索方法', '', ''),
            ('谈谈公司法', '', ''),
            ('如何理解公司法', '', ''),
            ('我的想法', '', ''),
            ('公司法实务', '', ''),
        ]
        with main.get_db() as conn:
            conn.executemany("""INSERT INTO articles(id,title,source_filename,content,source_type,created_at)
                VALUES(?,?,?,'第一条 示例','file','2026-01-01')""",
                [(i, title, filename) for i, (title, filename, _) in enumerate(rows, 4)])
            conn.execute("""INSERT INTO national_law_articles
                (article_id,bbbs,official_title,normalized_title,created_at,updated_at)
                VALUES(2,'sample-id','中华人民共和国专利法','中华人民共和国专利法','2026-01-01','2026-01-01')""")
        items = self.client.get('/api/national-laws/directory').json()['items']
        expected = {i: branch for i, (_, _, branch) in enumerate(rows, 4) if branch}
        expected[2] = '民法商法'
        self.assertEqual({item['id']: item['branch'] for item in items}, expected)
        self.assertEqual(items[0]['branch'], '宪法及宪法相关法')
        self.assertEqual(next(item['bbbs'] for item in items if item['id'] == 2), 'sample-id')
        snapshot = self.client.get('/api/articles/offline-snapshot').json()['articles']
        self.assertEqual({a['id']: a['law_branch'] for a in snapshot if a['law_branch']}, expected)
        self.assertEqual(next(a['law_official_title'] for a in snapshot if a['id'] == 2), '中华人民共和国专利法')
        self.assertEqual(self.client.get('/api/articles').json()['total'], len(rows) + 3)
        page = self.client.get('/api/articles?law_branch=all&page_size=1').json()
        self.assertEqual((page['total'], len(page['articles'])), (len(expected), 1))
        for branch, query, scope, title in [('民法商法', '公司法司法解释', 'title', '公司法司法解释（二）'),
                                             ('民法商法', '专利法', 'all', '发明申请'),
                                             ('仲裁规则', 'CIETAC', 'title', '扫描件'),
                                             ('仲裁规则', '佛山仲裁', 'title', '规则扫描件'),
                                             ('仲裁规则', '广州仲裁', 'all', '广州仲裁委员会仲裁规则（2026年版）'),
                                             ('经济法', '预算法', 'title', '扫描文档')]:
            params = {'law_branch': branch, 'q': query, 'search_scope': scope}
            found = self.client.get('/api/articles', params=params).json()
            self.assertEqual([a['title'] for a in found['articles']], [title])
        self.assertEqual(self.client.get('/api/articles?q=预算法&search_scope=title').json()['total'], 0)

    def test_law_directory_order_includes_empty_branches_and_survives_reload_and_reset(self):
        path = '/api/national-laws/directory'
        directory = self.client.get(path).json()
        default = directory['default_order']
        self.assertEqual(directory['items'], [])
        self.assertEqual(directory['branch_order'], default)
        self.assertEqual(default, ['宪法及宪法相关法', '民法商法', '行政法', '经济法', '社会法', '生态环境法',
                                   '刑法', '诉讼与非诉讼程序法', '仲裁规则', '其他规范性文件'])
        order = ['仲裁规则'] + [name for name in default if name != '仲裁规则']
        saved = self.client.put(path + '/order', json={'order': order, 'previous_order': default})
        self.assertEqual(saved.json(), {'branch_order': order, 'default_order': default})
        with main.get_db() as conn:
            conn.execute("UPDATE articles SET title='中华人民共和国宪法' WHERE id=1")
            conn.execute("UPDATE articles SET title='广州仲裁委员会仲裁规则' WHERE id=2")
            conn.execute("UPDATE articles SET title='上海仲裁委员会仲裁规则' WHERE id=3")
        client = TestClient(main.app)
        reloaded = client.get(path).json()
        self.assertEqual(reloaded['branch_order'], order)
        self.assertEqual([item['id'] for item in reloaded['items']], [3, 2, 1])
        for stale in (default, []):
            response = self.client.put(path + '/order', json={'order': stale, 'previous_order': default})
            self.assertEqual(response.status_code, 409)
        self.assertEqual(client.get(path).json(), reloaded)
        reset = client.put(path + '/order', json={'order': [], 'previous_order': order})
        self.assertEqual(reset.json(), {'branch_order': default, 'default_order': default})
        self.assertEqual([item['id'] for item in self.client.get(path).json()['items']], [1, 3, 2])
        with main.get_db() as conn:
            self.assertIsNone(conn.execute("SELECT 1 FROM app_preferences WHERE preference_key=?",
                                           (LAW_DIRECTORY_ORDER_KEY,)).fetchone())

    def test_law_directory_recovers_previous_versions_and_rejects_invalid_writes(self):
        path = '/api/national-laws/directory'
        default = self.client.get(path).json()['default_order']
        saved = ['经济法', '旧分类', '民法商法', '经济法']
        with main.get_db() as conn:
            conn.execute("INSERT INTO app_preferences(preference_key, value_json, updated_at) VALUES(?,?,?)",
                         (LAW_DIRECTORY_ORDER_KEY, json.dumps(saved), '2026-01-01'))
        order = self.client.get(path).json()['branch_order']
        self.assertEqual(order, ['经济法', '民法商法'] + [name for name in default if name not in saved])
        for bad in (order[:-1], order[:-1] + [order[0]], order[:-1] + ['不明分类']):
            result = self.client.put(path + '/order', json={'order': bad, 'previous_order': order})
            self.assertEqual(result.status_code, 400)
        for body in ({'order': []}, {'previous_order': order}, {'order': '仲裁规则', 'previous_order': order}):
            self.assertEqual(self.client.put(path + '/order', json=body).status_code, 422)
        self.assertEqual(self.client.get(path).json()['branch_order'], order)
        for value in ('{', '{}'):
            with main.get_db() as conn:
                conn.execute("UPDATE app_preferences SET value_json=? WHERE preference_key=?",
                             (value, LAW_DIRECTORY_ORDER_KEY))
            self.assertEqual(self.client.get(path).json()['branch_order'], default)

    def test_law_filter_limits_semantic_recall_and_tracks_title_changes(self):
        self.assertEqual(self.client.get('/api/articles?law_branch=all').json()['total'], 0)
        with main.get_db() as conn:
            conn.execute("UPDATE articles SET title='中华人民共和国劳动合同法' WHERE id=1")
        self.index.refresh()
        params = {'q': '每日打卡', 'semantic': 'true', 'law_branch': '社会法'}
        result = self.client.get('/api/articles', params=params).json()
        self.assertEqual([a['id'] for a in result['articles']], [1])
        self.assertEqual(result['articles'][0]['domains'], ['劳动法'])
        self.assertEqual(self.client.get('/api/articles', params=dict(params, law_branch='刑法')).json()['total'], 0)
        with main.get_db() as conn:
            conn.execute("UPDATE articles SET title='劳动合同法学习笔记' WHERE id=1")
        self.assertEqual(self.client.get('/api/national-laws/directory').json()['items'], [])

    def test_law_search_fallback_respects_title_scope_and_reports_only_text_evidence(self):
        with main.get_db() as conn:
            conn.execute("UPDATE articles SET title='中华人民共和国民法典' WHERE id=1")
            conn.execute("UPDATE articles SET title='中华人民共和国立法法', content='中国人民解放军各战区' WHERE id=2")
        self.index.refresh()
        def unavailable(query, texts):
            raise RuntimeError('unavailable')
        self.index.reranker = unavailable
        params = {'q': '中国人民解放军', 'semantic': 'true', 'law_branch': 'all'}
        title_only = self.client.get('/api/articles', params=dict(params, search_scope='title')).json()
        self.assertEqual(title_only['total'], 0)
        result = self.client.get('/api/articles', params=dict(params, search_scope='all')).json()
        self.assertEqual([a['id'] for a in result['articles']], [2])
        self.assertEqual(result['search_info']['method'], 'bm25')
        match = result['articles'][0]['search_match']
        self.assertEqual((match['channels'], match['field']), (['keyword'], 'content'))

    def test_article_add_edit_delete_and_restore_automatically_refresh_the_index(self):
        def indexed_title(article_id):
            worker = self.index.thread
            if worker:
                worker.join(5)
                self.assertFalse(worker.is_alive())
            with closing(self.index.connect(initialize=False)) as cache:
                row = cache.execute(
                    "SELECT text,vector FROM chunks WHERE kind='article' AND doc_id=? AND field='title'",
                    (article_id,),
                ).fetchone()
                if row:
                    self.assertIsNotNone(row['vector'])
                    return row['text']

        created = self.client.post('/api/articles/blank', json={'title': '自动入库文章'})
        self.assertEqual(created.status_code, 200)
        article_id = created.json()['id']
        self.assertEqual(indexed_title(article_id), '自动入库文章')
        edited = self.client.put(f'/api/articles/{article_id}/title', data={'title': '修改后自动入库'})
        self.assertEqual(edited.status_code, 200)
        self.assertEqual(indexed_title(article_id), '修改后自动入库')
        moved = self.client.delete(f'/api/articles/{article_id}')
        self.assertEqual(moved.status_code, 200)
        self.assertIsNone(indexed_title(article_id))
        restored = self.client.post('/api/articles/trash/restore', json={'trash_ids': [moved.json()['items'][0]['id']]})
        self.assertEqual(restored.status_code, 200)
        self.assertEqual(indexed_title(article_id), '修改后自动入库')

    def test_article_api_can_recall_without_keyword_match_and_preserves_filters(self):
        result = self.client.get('/api/articles', params={'q': '每日打卡', 'semantic': 'true', 'domain': '劳动法'}).json()
        self.assertEqual([a['id'] for a in result['articles']], [1])
        self.assertEqual(result['articles'][0]['search_match']['channels'], ['semantic'])
        result = self.client.get('/api/articles', params={'q': '每日打卡', 'semantic': 'true', 'search_scope': 'title'}).json()
        self.assertEqual(result['articles'], [])
        result = self.client.get('/api/articles', params={'q': '每日打卡', 'semantic': 'true', 'fuzzy': 'false'}).json()
        self.assertEqual(result['articles'], [])

    def test_exact_phrase_has_priority_and_pagination_is_consistent(self):
        with main.get_db() as conn:
            conn.execute("UPDATE articles SET title='每日打卡' WHERE id=3"); conn.commit()
        self.index.refresh()
        params = {'q': '每日打卡', 'semantic': 'true', 'page_size': 1}
        first = self.client.get('/api/articles', params=params).json()
        second = self.client.get('/api/articles', params=dict(params, page=2)).json()
        self.assertEqual(first['articles'][0]['id'], 3)
        self.assertNotEqual(first['articles'][0]['id'], second['articles'][0]['id'])
        self.assertEqual(first['total'], second['total'])

    def test_knowledge_api_filters_governance_validity_and_domain_before_recall(self):
        with main.get_db() as conn:
            for i, status, valid, verified, domain in [(1, 'approved', '', 1, '劳动法'), (2, 'pending', '', 1, '劳动法'), (3, 'approved', '2000-01-01', 1, '劳动法'), (4, 'approved', '', 0, '劳动法'), (5, 'approved', '', 1, '知识产权')]:
                statement = '实际劳动关系需综合管理情况认定。' + str(i)
                conn.execute("INSERT INTO knowledge_issues(id,title,normalized_title,domain,status,created_at,updated_at) VALUES (?,?,?,?, 'active','2026-01-01','2026-01-01')", (i, '用工认定' + str(i), str(i), domain))
                conn.execute("INSERT INTO knowledge_claims(id,statement,normalized_statement,conditions_text,exceptions_text,review_status,valid_to,created_at,updated_at) VALUES (?,?,?,'存在实际用工管理','须核对具体事实',?,?,'2026-01-01','2026-01-01')", (i, statement, statement, status, valid))
                conn.execute('INSERT INTO knowledge_claim_issues(claim_id,issue_id) VALUES (?,?)', (i, i))
                conn.execute("INSERT INTO knowledge_claim_evidence(claim_id,article_id,paragraph_index,quote,verified,created_at) VALUES (?,1,1,'原文',?,'2026-01-01')", (i, verified))
            conn.commit()
        self.index.refresh()
        result = self.client.get('/api/legal-knowledge/search', params={'q': '每日打卡', 'semantic': 'true', 'domain': '劳动法'}).json()
        self.assertEqual([r['id'] for r in result['results']], [1])
        self.assertEqual(result['results'][0]['search_match']['channels'], ['semantic'])
        self.assertIn('conditions_text', result['results'][0])


if __name__ == '__main__':
    unittest.main()
