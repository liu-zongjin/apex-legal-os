import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend import article_question_routes as routes
from backend.database import connect_database
from backend.migrations import _add_article_questions


A = "/api/articles/1/questions"
B = "/api/articles/2/questions"
MODEL = "deepseek-flash"
REPLY = {
    "answer": "仅供测试", "model_used": MODEL, "reasoning_effort": "fast",
    "web_status": "native", "web_search_warning": "",
    "external_sources": [{"title": "示例", "url": "https://example.org/reference"}],
}


class ArticleQuestionRoutesTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(directory) / "articles.db"
        self.get_db = lambda: connect_database(path, close_on_exit=True)
        # Intentionally no notes, global conversations, memories or case tables.
        with self.get_db() as db:
            db.execute("CREATE TABLE articles(id INTEGER PRIMARY KEY, title TEXT, content TEXT)")
            db.executemany("INSERT INTO articles VALUES (?, ?, ?)", [
                (1, "示例文章", "前段\n选文\n后段"), (2, "另一篇", "其他内容\n选文"),
            ])
            _add_article_questions(db)
        self.enterContext(patch.object(routes.ai_config, "effective_default_model", return_value=MODEL))
        self.answer = self.enterContext(patch.object(routes.article_questions, "answer_article_question",
                                                     new=AsyncMock(return_value=REPLY)))
        app = FastAPI()
        self.call_ai = AsyncMock()
        app.include_router(routes.create_router(self.get_db, call_ai=self.call_ai))
        self.client = self.enterContext(TestClient(app))

    def set_text(self, content):
        with self.get_db() as db:
            db.execute("UPDATE articles SET content=? WHERE id=1", (content,))

    def ask(self, url=A, **args):
        payload = {"question": "第一问", **args}
        if "thread_id" not in payload:
            payload.setdefault("selected_text", "选文")
        response = self.client.post(url, json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        return response.json()

    def test_verified_passage_default_model_and_private_roundtrip(self):
        self.set_text("<p>前文</p><p>第 <b>一</b>&nbsp;条&#x3000;适用</p><p>后文</p>"
                      "<script>不要发送</script><img src='data:image/png;base64,IGNORE'>")
        anchor = {"start": 2, "end": 7, "block_index": 1, "quote": "第一条适用"}
        turn = self.ask(selected_text="第一条 适用", selection_anchor=anchor,
                        history=[{"question": "别处的历史"}], before="伪造上文", after="伪造下文")
        self.answer.assert_awaited_once_with(
            title="示例文章", quote="第一条 适用", before="前文\n\n", after="\n\n后文",
            question="第一问", history=[], model=MODEL, web=True, call_ai=self.call_ai,
        )
        self.assertEqual(turn["external_sources"], REPLY["external_sources"])
        self.assertEqual(turn["web_status"], "native")
        self.assertEqual(turn["model_label"], routes.ai_config.ask_model_label(MODEL))
        self.assertNotIn("article_id", turn)
        result = self.client.get(A + "/" + turn["thread_id"])
        self.assertEqual(result.headers["cache-control"], "no-store")
        self.assertEqual(result.json(), {"selected_text": "第一条 适用", "selection_anchor": anchor,
                                         "thread_id": turn["thread_id"], "items": [turn], "has_more": False})

    def test_markdown_word_and_pdf_context(self):
        for content in (
            "# 前文\n- **选**[文](https://example.org)\n> 后文",
            "| 前文 | 选 |\n| --- | --- |\n| 文 | 后文 |",
            '<p class="word">前文<span>选</span><br>文</p><p>后文</p>',
            '<div class="pdf-page-gallery"><figure class="pdf-page"><img src="page-1.jpg"></figure></div>'
            '<p class="pdf-page-toc-entry" style="display:none">页面1：选文</p>'
            '<p class="pdf-source-text" style="display:none">前文选</p>'
            '<p class="pdf-source-text" style="display:none">文后文</p>',
        ):
            with self.subTest(content=content):
                self.set_text(content)
                self.ask()
                args = self.answer.await_args.kwargs
                self.assertEqual(args["before"].strip(), "前文")
                self.assertEqual(args["after"].strip(), "后文")

    def test_repeated_selection_context_and_utf16_offsets(self):
        self.set_text("😀甲选文乙\n丙选文丁")
        self.ask(selection_anchor={"start": 3, "end": 5, "prefix": "丙", "suffix": "丁"})
        self.assertEqual(self.answer.await_args.kwargs["after"], "丁")
        self.ask(selection_anchor={"start": 7, "end": 9})
        self.assertEqual(self.answer.await_args.kwargs["before"], "😀甲选文乙\n丙")
        for anchor in ({}, {"start": 5, "end": 7}, {"start": 3, "end": 5, "prefix": "错"}):
            result = self.client.post(A, json={"question": "哪段", "selected_text": "选文",
                                               "selection_anchor": anchor})
            self.assertEqual(result.status_code, 409)
        self.assertEqual(self.answer.await_count, 2)

    def test_validates_before_call_and_bounds_context(self):
        for payload, status in (
            ({"question": " ", "selected_text": "选文"}, 400),
            ({"question": "问题", "selected_text": " \u200b"}, 400),
            ({"question": "问题", "selected_text": "其他内容"}, 409),
            ({"question": "问题", "selected_text": "选文", "selection_anchor": {"quote": "不同段落"}}, 409),
            ({"question": "问题", "selected_text": "选文", "model": "imaginary"}, 400),
            ({"question": "问题", "selected_text": "长" * 8001}, 422),
        ):
            result = self.client.post(A, json=payload)
            self.assertEqual(result.status_code, status)
            self.assertEqual(result.headers["cache-control"], "no-store")
            self.assertNotIn("长" * 100, result.text)
        self.answer.assert_not_awaited()
        self.set_text("开头" + "前" * 3000 + "选文" + "后" * 3000 + "结尾")
        self.ask(model="deepseek-v4-flash", web=False)
        args = self.answer.await_args.kwargs
        self.assertEqual((args["before"], args["after"]), ("前" * 1200, "后" * 1200))
        self.assertFalse(args["web"])
        self.assertEqual(args["model"], MODEL)

    def test_article_and_thread_isolation_on_read_followup_and_remove(self):
        thread = self.ask()["thread_id"]
        other = self.ask(B)["thread_id"]
        self.ask(question="另一个问题")
        self.assertEqual(self.client.get(B + "/" + thread).status_code, 404)
        self.assertEqual(self.client.delete(B + "/" + thread).status_code, 404)
        self.assertEqual(self.client.post(B, json={"question": "越界", "thread_id": thread}).status_code, 404)
        self.assertEqual(self.answer.await_count, 3)
        for number in range(1, 11):
            self.ask(thread_id=thread, selected_text="伪造选文", question=f"追问{number}",
                     history=[{"question": "不可信"}])
        args = self.answer.await_args.kwargs
        self.assertEqual(args["quote"], "选文")
        self.assertEqual(args["history"], [{"question": f"追问{n}", "answer": "仅供测试"} for n in (7, 8, 9)])
        url = A + "/" + thread
        recent = self.client.get(url).json()
        self.assertTrue(recent["has_more"])
        self.assertEqual([i["question"] for i in recent["items"]], [f"追问{n}" for n in range(3, 11)])
        earlier = self.client.get(url, params={"before": recent["items"][0]["id"]}).json()
        self.assertFalse(earlier["has_more"])
        self.assertEqual([i["question"] for i in earlier["items"]], ["第一问", "追问1", "追问2"])
        self.assertEqual(self.client.delete(url).headers["cache-control"], "no-store")
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(len(self.client.get(A).json()["items"]), 1)
        self.assertEqual(self.client.get(B).json()["items"][0]["thread_id"], other)

    def test_page_by_last_activity_never_includes_older_turn_of_same_thread(self):
        threads = [self.ask(question=f"问题{n}")["thread_id"] for n in range(17)]
        turn = self.ask(question="追问", thread_id=threads[0])
        result = self.client.get(A)
        self.assertEqual(result.headers["cache-control"], "no-store")
        first = result.json()
        self.assertTrue(first["has_more"])
        self.assertEqual(len(first["items"]), 15)
        self.assertEqual(first["items"][0], {
            "id": turn["id"], "thread_id": threads[0], "selected_text": "选文",
            "question": "问题0", "created_at": turn["created_at"], "turn_count": 2,
        })
        second = self.client.get(A, params={"before": first["items"][-1]["id"]}).json()
        self.assertFalse(second["has_more"])
        self.assertEqual([i["thread_id"] for i in second["items"]], [threads[2], threads[1]])

    def test_failed_model_and_stale_responses_never_save(self):
        self.answer.side_effect = HTTPException(502, "连接失败")
        payload = {"selected_text": "选文", "question": "请解释"}
        self.assertEqual(self.client.post(A, json=payload).status_code, 502)
        self.assertEqual(self.client.get(A).json()["items"], [])

        def change_body(**kwargs):
            self.set_text("修改后的选文")
            return REPLY

        self.answer.side_effect = change_body
        self.assertEqual(self.client.post(A, json=payload).status_code, 409)
        self.assertEqual(self.client.get(A).json()["items"], [])

    def test_delete_during_generation_cannot_resurrect_history(self):
        for table in ("article_questions", "articles"):
            self.answer.side_effect = None
            thread = self.ask()["thread_id"]

            def remove(**kwargs):
                with self.get_db() as db:
                    db.execute(f"DELETE FROM {table}")
                return REPLY

            self.answer.side_effect = remove
            response = self.client.post(A, json={"question": "追问", "thread_id": thread})
            self.assertEqual(response.status_code, 409)
            with self.get_db() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM article_questions").fetchone()[0], 0)

    def test_two_followups_based_on_same_history_cannot_interleave(self):
        thread = self.ask()["thread_id"]

        def faster_response(**kwargs):
            with self.get_db() as db:
                db.execute("""
                    INSERT INTO article_questions (
                        article_id, thread_id, selected_text, selection_anchor, question, answer,
                        model_used, web_status, created_at
                    ) VALUES (1, ?, '选文', '{}', '另一追问', '先完成', ?, 'off', '2026-01-01')
                """, (thread, MODEL))
            return REPLY

        self.answer.side_effect = faster_response
        response = self.client.post(A, json={"question": "后完成", "thread_id": thread})
        self.assertEqual(response.status_code, 409)
        turns = self.client.get(A + "/" + thread).json()["items"]
        self.assertEqual([turn["question"] for turn in turns], ["第一问", "另一追问"])
