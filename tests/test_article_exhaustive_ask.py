import sqlite3
import unittest

from backend import main


class ExhaustiveArticleContextTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript("""
            CREATE TABLE articles (id INTEGER PRIMARY KEY, content TEXT);
            CREATE TABLE article_paragraphs (
                article_id INTEGER,
                paragraph_index INTEGER,
                text TEXT,
                char_start INTEGER,
                char_end INTEGER,
                heading TEXT,
                created_at TEXT
            );
        """)
        self.conn.execute(
            "INSERT INTO articles(id, content) VALUES(?, ?)",
            (7, "一、第一项\\n核心要求甲。\\n\\n二、第二项\\n核心要求乙。\\n\\n三、第三项\\n核心要求丙。"),
        )

    def tearDown(self):
        self.conn.close()

    def test_full_article_context_keeps_every_paragraph_in_source_order(self):
        paragraphs = main.load_all_article_paragraphs_for_qa(self.conn, 7, "测试通知")
        context, _sources, _map = main.build_paragraph_context(paragraphs, max_chars=90000)

        self.assertEqual([item["paragraph_index"] for item in paragraphs], list(range(1, len(paragraphs) + 1)))
        self.assertIn("核心要求甲。", context)
        self.assertIn("核心要求乙。", context)
        self.assertIn("核心要求丙。", context)
        self.assertLess(context.index("核心要求甲。"), context.index("核心要求乙。"))
        self.assertLess(context.index("核心要求乙。"), context.index("核心要求丙。"))


if __name__ == "__main__":
    unittest.main()


class ArticleListTests(unittest.TestCase):
    def setUp(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from unittest.mock import patch
        from backend.legal_provisions import _int_to_chinese_number

        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        db = patch.object(main, 'DB_PATH', Path(temp.name) / 'anonymous.db')
        db.start()
        self.addCleanup(db.stop)
        main.init_db()
        self.lead = '二、具备下列情形之一的，可以办理补领：'
        self.items = [f'（{_int_to_chinese_number(n)}）第{n}号凭证已经失效' + ('；' if n < 17 else '。')
                      for n in range(1, 18)]
        self.lines = ['一般事项。'] * 22 + [self.lead, *self.items, '三、其他规定。']
        self.question = '这篇文章规定了哪17种情况可以办理补领？'
        self.insert(self.lines)

    def insert(self, lines, ident=7):
        body = ''.join(f'<p>{line}</p>' for line in lines)
        with main.get_db() as db:
            db.execute("""INSERT OR REPLACE INTO articles(id,title,content,source_type,created_at)
                          VALUES (?, '测试通知', ?, 'file', '2026-01-01')""", (ident, body))
            main.rebuild_article_paragraphs(db, ident, body)
            db.commit()

    def ask(self, question, generate=None):
        import asyncio
        from unittest.mock import patch
        with patch.object(main, '_call_ai_with_fallback', side_effect=AssertionError('unexpected request')), \
                patch.object(main, '_call_ai_answer_with_continuation', side_effect=generate) as call:
            result = asyncio.run(main.ask_article_question(
                article_id=7, question=question, model='deepseek-flash', memory_enabled=False))
            self.assertEqual(call.await_count, int(generate is not None))
            return result

    def test_complete_local_list_includes_lead_and_every_verified_item(self):
        self.insert(['范围外资料。', self.lead, *self.items], ident=8)
        for question in [self.question, '哪 十七 种情况可以办理补领？', '可以办理补领的十七种情形有哪些？',
                         '办理补领的情形有哪些？', '哪些情况可以办理补领？']:
            with self.subTest(question=question):
                result = self.ask(question)
                self.assertEqual(result['request_usage']['model_requests'], 0)
                self.assertEqual(result['answer'].split('\n\n')[1:], [self.lead, *self.items])
                sources = result['cited_sources']
                self.assertEqual([s['paragraph_index'] for s in sources], list(range(23, 41)))
                self.assertEqual([s['quote'] for s in sources], [self.lead, *self.items])
                self.assertTrue(all(s['verified'] and s['article_id'] == 7 for s in sources))
        from unittest.mock import patch
        with patch.object(main, '_resolve_follow_up_question') as rewrite:
            wrong = self.ask(self.question.replace('17', '18'))
            rewrite.assert_not_called()
        self.assertIn('实际列明 **17 项**', wrong['answer'])
        self.assertEqual(len(wrong['cited_sources']), 18)

    def test_ordinary_question_gets_full_ordered_article_and_late_citation(self):
        async def generate(model, messages, **kwargs):
            text = messages[-1]['content']
            self.assertIn('全文可引用段落', text)
            self.assertLess(text.index('[REF:7:1]'), text.index('[REF:7:40]'))
            self.assertIn('三、其他规定。', text)
            return f'第17号。[REF:7:40]{self.items[-1]}[/REF]', None, model

        result = self.ask('最后一个凭证编号是多少？', generate)
        self.assertEqual(result['cited_sources'][0]['paragraph_index'], 40)

    def test_long_article_and_model_missing_tail_use_whole_source_group(self):
        self.insert(['长文填充。' * 400] * 50 + [self.lead, *self.items, '三、其他规定。'])

        async def generate(model, messages, **kwargs):
            text = messages[-1]['content']
            self.assertIn('文章节选', text)
            self.assertNotIn('全文可引用段落', text)
            self.assertIn(self.items[-1], text)
            refs = ''.join(f'[REF:7:{52+i}]{item}[/REF]' for i, item in enumerate(self.items[:10]))
            return '仅见十项，无法完整列出。请提供剩余原文。' + refs, None, model

        result = self.ask('请概括办理补领的17种情况。', generate)
        self.assertNotIn('请提供', result['answer'])
        self.assertEqual(result['answer'].split('\n\n')[1:], [self.lead, *self.items])
        self.assertTrue(result['warnings'])

    def test_silent_short_list_is_recovered_without_overwriting_subset_questions(self):
        async def generate(model, messages, **kwargs):
            lines = [f'{i+1}. 摘要。[REF:7:{24+i}]{item}[/REF]' for i, item in enumerate(self.items[:10])]
            return '\n'.join(lines), None, model

        result = self.ask('请概括办理补领的17种情况。', generate)
        self.assertEqual(len(result['cited_sources']), 18)
        for question in ['这17项中只列前10项。', '其中哪些情形涉及凭证？']:
            partial = self.ask(question, generate)
            self.assertEqual(len(partial['cited_sources']), 10)
            self.assertIn('摘要。', partial['answer'])

    def test_no_shortcut_for_ambiguous_broken_or_unrelated_groups(self):
        from backend.ask_local_search import exact_article_list, article_list_question
        self.assertFalse(article_list_question('第17项的含义是什么？'))

        def lookup(question, lines, stale=False):
            self.insert(lines)
            with main.get_db() as db:
                paragraphs = main.load_all_article_paragraphs_for_qa(db, 7)
                content = db.execute('SELECT content FROM articles WHERE id=7').fetchone()[0]
            return exact_article_list(question, paragraphs, content.replace('17号', '19号') if stale else content)

        for question in ['哪17种情况可以办理换证？', '哪些情况不能办理补领？', '第17项是什么？',
                         '哪些情况可以办理补领？请解释每一项的区别。']:
            self.assertIsNone(lookup(question, self.lines))
        self.assertIsNone(lookup(self.question, self.lines, stale=True))
        self.assertIsNone(lookup(self.question, self.lines + self.lines))
        second = ['办理换证须提供如下材料：', *self.items]
        self.assertEqual(lookup(self.question, self.lines + second)['answer'].split('\n\n')[1:],
                         [self.lead, *self.items])
        self.assertIsNone(lookup(self.question, [self.lead, *self.items[:10], *self.items[11:]]))
        self.assertIsNone(lookup(self.question, [self.lead, *self.items[:10]]))
        interrupted = [self.lead, self.items[0], self.items[1][:-1] + '。', '补充说明。', *self.items[2:]]
        self.assertIsNone(lookup(self.question, interrupted))
