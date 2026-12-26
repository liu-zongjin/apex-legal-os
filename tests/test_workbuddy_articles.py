"""Exercise the WorkBuddy article grant, actual reader and disposable local index together."""
from contextlib import closing, ExitStack
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import case_embeddings, knowledge_search, workbuddy_stdio
from backend.knowledge_center import _knowledge_claim_rows
from backend.workbuddy_actions import perform_action
from backend.workbuddy_connector import create_router


TITLE = "合同纠纷裁判案例的材料核验"
QUOTE = "样例明确要求同时核验移交清单和签收记录"
BODY = ("本篇为材料交接培训所用的虚构案例，讨论如何核对交付材料的时间和范围。\n\n"
        + QUOTE + "，不能只看单方制作的目录。\n"
        "遇到目录与实际接收的材料不一致的情况，应将差异逐项列明，回查原件。")
SUMMARY = ("核对移交材料时应结合清单与签收记录。\n"
           "1. **核验范围**：同时核对清单和签收记录，避免仅依赖单方目录。\n"
           "2. **差异处理**：将目录与实际接收材料逐项对照，列明差异并回查原件。")
LONG_SUMMARY = ("核验材料交接时间和范围，应结合移交清单与签收记录，并回查存在差异的原件。\n"
                "1. **交付时间和范围**：案例关注材料何时交付、具体交付了哪些内容。核验时应将移交清单与接收方的签收记录相互对照。\n"
                "2. **单方目录的局限**：单方制作的材料目录所列内容可能与实际接收范围不一致，不能仅凭目录认定已经收到所列全部材料。\n"
                "3. **差异处理**：发现目录与实际收到的材料存在不同之处时，应按项目逐一列明具体差异，再针对有差异的项目回查原件。")
CLAIM = {"issue_title": "如何核对交付材料", "statement": "应同时核验清单和签收记录，不能只看单方目录。",
         "claim_type": "practice", "evidence": [{"quote": QUOTE}]}
ANALYSIS = {"summary": SUMMARY, "claims": [CLAIM]}
ARTICLE = {"title": TITLE, "author": "李明", "content": BODY, **ANALYSIS}
LINK = "https://example.org/article"


class CodexArticleApprovalTests(unittest.TestCase):
    def test_only_cached_article_pages_skip_approval(self):
        from tests.test_codex_tasks import CodexTests
        codex = CodexTests()
        self.addCleanup(codex.doCleanups)
        codex.setUp()
        codex.grant(create_article=True)
        codex.start("save_article")
        text = BODY * 210
        action = codex.fixture.action
        action.side_effect = [
            dict(analysis_required=True, title=TITLE, content=text, url=LINK, intent="explicit",
                 author="", heading_hints=[], article_source={}),
            action.return_value,
        ]

        def submit(**fields):
            codex.server.tool("stella_create_article", request_id=codex.key, **fields)

        def decide(allow):
            approval = codex.wait(lambda task: task["approval"])["approval"]
            codex.post("approve", key=approval["key"], allow=allow)
            return codex.tool_result(allow)

        submit(url=LINK, intent="explicit")
        page = decide(True)
        source = page["source_id"]
        submit(source_id="unknown", offset=page["next_offset"])
        codex.tool_result(False)
        submit(source_id=source, offset=page["next_offset"] + 1)
        codex.tool_result(False)
        content = page["content"]
        while page["next_offset"]:
            submit(source_id=source, offset=page["next_offset"])
            page = codex.tool_result()
            self.assertFalse(page["saved"])
            content += page["content"]
        self.assertEqual(content, text)
        submit(source_id=source)
        self.assertEqual(codex.tool_result()["offset"], 0)
        submit(source_id=source, offset=0, url=LINK)
        decide(False)
        submit(source_id=source, **ANALYSIS)
        decide(False)
        self.assertEqual(action.call_count, 1)
        submit(source_id=source, **ANALYSIS)
        self.assertEqual(decide(True)["id"], action.return_value["id"])
        self.assertEqual(action.call_count, 2)


class WorkBuddyArticleTests(unittest.TestCase):
    def setUp(self):
        from backend import main
        self.main = main
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        stack.enter_context(patch.object(main, "DB_PATH", self.root / "business.db"))
        stack.enter_context(patch.dict(os.environ, STELLA_SEARCH_CACHE_DIR=str(self.root / "index"),
                                      STELLA_CASE_EMBEDDING_DIR=str(self.root / "missing")))
        os.environ.pop("STELLA_SEARCH_INDEX_DISABLED", None)
        stack.enter_context(patch.object(knowledge_search, "_MANAGERS", {}))
        stack.callback(lambda: [manager.close() for manager in knowledge_search._MANAGERS.values()])
        self.ai = stack.enter_context(patch.object(main, "_call_ai_with_fallback", side_effect=AssertionError))
        self.jobs = stack.enter_context(patch.object(main._knowledge_jobs, "notify", side_effect=AssertionError))
        main.init_db()
        self.app = FastAPI()
        self.app.include_router(create_router(
            self.root, main.get_db, None, None, workbuddy_config=self.root / "fixture.json", database_path=main.DB_PATH,
            action=lambda name, args, **options: perform_action(
                name, args, get_db=main.get_db, case_services=None, save_article=main.save_article, **options),
        ))
        self.origin = "http://127.0.0.1:17650"
        self.headers = {"Origin": self.origin}
        self.client = TestClient(self.app, base_url=self.origin, client=("127.0.0.1", 48000))
        stack.callback(self.client.close)
        self.pairing = self.root / "data/workbuddy-connector/connection.json"
        self.enable()

    def enable(self, grant=True):
        result = self.client.put("/api/workbuddy/settings", headers=self.headers,
                                 json={"knowledge": not grant, "create_article": grant})
        self.assertEqual(result.status_code, 200, result.text)

    def call(self, rid="article-1", status=200, **args):
        token = json.loads(self.pairing.read_bytes())["token"]
        result = self.client.post("/api/workbuddy/call", headers={"Authorization": "Bearer " + token},
                                  json={"name": "stella_create_article", "arguments": {"request_id": rid, **args}})
        self.assertEqual(result.status_code, status, result.text[:300])
        return result.json()

    def wait_index(self):
        with self.main.get_db() as conn:
            index = knowledge_search.index_for(conn, create=False)
        self.assertIsNotNone(index)
        thread = index.thread
        if thread:
            thread.join(15)
        self.assertIsNone(index.thread)
        self.assertFalse(index.error)
        return index

    def stdio(self, **args):
        # Route only the launcher's localhost HTTP hop through the temporary
        # ASGI application. Its indexing subprocess is real.
        with patch("http.client.HTTPConnection") as connection:
            def send(method, path, body, headers):
                response = self.client.request(method, path, content=body, headers=headers)
                result = connection.return_value.getresponse.return_value
                result.status = response.status_code
                result.read.return_value = response.content

            connection.return_value.request.side_effect = send
            return workbuddy_stdio.call_stella(self.pairing, "stella_create_article",
                                               {"request_id": "via-connector", **args})

    def test_url_round_trip_uses_native_html_and_validated_outline_without_rewriting_the_source(self):
        from tests.test_web_article_fidelity import FIXTURE, URL, import_fixture

        markup = FIXTURE.read_text().replace('<div id="js_content"', '<a id="js_name">示例法研社</a><div id="js_content"')
        native = import_fixture(html=markup)
        quote = "审查回购条款时，应分别核对合同约定与履行条件。重点审查价款"
        analysis = {"summary": LONG_SUMMARY, "claims": [dict(CLAIM, evidence=[{"quote": quote}])]}
        toc = [{"text": text, "level": level} for text, level in (
            ("一回购安排的审查要点", 1), ("1. 区分请求权基础", 2), ("二、资本维持与交易安排", 1))]
        response = httpx.Response(200, html=markup, request=httpx.Request("GET", URL))
        with patch("backend.workbuddy_share._public_page", return_value=response) as fetch:
            page = self.stdio(url=URL, title="截断的卡片", content=BODY, intent="explicit")
            self.assertTrue(page["analysis_required"])
            self.assertIn(quote, page["content"])
            self.assertIn("二、资本维持与交易安排", page["heading_hints"])
            self.assertNotIn("web_html", json.dumps(page))
            self.assertNotIn("<div", page["content"])
            submit = dict(analysis, source_id=page["source_id"])
            for change in ({}, {"toc": toc[::-1]}, {"toc": [{"text": "不存在的标题"}]},
                           {"toc": [{"text": "标题", "level": 5}]}, {"toc": toc, "web_html": "<h2>替换正文</h2>"}):
                with self.assertRaises(ValueError):
                    self.stdio(**submit, **change)
            saved = self.stdio(**submit, toc=toc, author="王明")
            self.assertTrue(self.stdio(**submit, toc=toc, author="王明")["replayed"])
            fetch.assert_awaited_once()
        self.assertEqual(saved["saved_fields"]["网页原格式"], 1)
        self.assertEqual(saved["saved_fields"]["智能目录"], 3)
        self.assertEqual(saved["saved_fields"]["原文依据"], 1)
        self.assertEqual(saved["vector_status"], "model_required")
        self.ai.assert_not_called()
        self.jobs.assert_not_called()
        path = "/api/articles/" + str(saved["id"])
        reader = TestClient(self.main.app)
        self.addCleanup(reader.close)
        article = reader.get(path).json()
        self.assertEqual(article["content"], native["content"])
        self.assertEqual(article["title"], native["title"])
        self.assertIn("作者:" + native["author"], article["tags"])
        self.assertEqual([pos[1] for pos in article["toc_positions"]], [1, 2, 1])
        offline = reader.get("/api/articles/offline-snapshot").json()["articles"]
        self.assertEqual(offline[0]["toc_positions"], article["toc_positions"])
        with self.assertRaises(ValueError):
            self.main.save_article(title=TITLE, content=native["content"], summary="", domains=[], source_type="url")
        with self.main.get_db() as conn:
            conn.execute("UPDATE articles SET content='<p>正文已更新</p>' WHERE id=?", (saved["id"],))
            conn.commit()
        self.assertNotIn("toc_positions", reader.get(path).json())

    def test_failed_public_fetch_reports_plain_text_and_cannot_inject_markup(self):
        with patch("backend.workbuddy_share._public_page", side_effect=httpx.ReadTimeout("fixture")):
            saved = self.stdio(**dict(ARTICLE, url=LINK, content=BODY + "\n\n\n<script>不能运行</script>", toc=[]))
        self.assertEqual(saved["saved_fields"]["纯文本"], 1)
        with self.main.get_db() as conn:
            content = conn.execute("SELECT content FROM articles").fetchone()[0]
        self.assertIn("&lt;script&gt;", content)
        self.assertNotIn("<p><br></p>", content)

    @unittest.skipUnless(case_embeddings.model_files_present(), "optional local BGE encoder not installed")
    def test_managed_stdio_worker_encodes_exact_receipt_and_retries_without_another_insert(self):
        os.environ.pop("STELLA_CASE_EMBEDDING_DIR")
        self.enable()
        path = "/api/workbuddy/tasks"
        headers = {**self.headers, "X-Stella-Tasks": "1"}
        task = self.client.post(path, data={"kind": "save_article", "text": BODY}, headers=headers).json()
        auth = {"Authorization": "Bearer " + json.loads(self.pairing.read_bytes())["token"]}
        read = self.client.post("/api/workbuddy/call", headers=auth,
                                json={"name": "stella_read_task", "arguments": {"task_id": task["id"]}})
        self.assertIn("toc", read.json()["instruction"])
        article = dict(ARTICLE, toc=[], request_id=task["id"])
        with patch.object(knowledge_search, "after_article_commit", side_effect=AssertionError), \
                patch.object(knowledge_search.CorpusIndex, "refresh", side_effect=AssertionError):
            with patch("subprocess.run", side_effect=OSError):
                failed = self.stdio(**article)
            self.assertEqual(failed["vector_status"], "unavailable")
            receipt = self.stdio(**article)
            self.assertTrue(receipt["replayed"])
            self.assertEqual(receipt["vector_status"], "ready")
            self.assertIn("WorkBuddy", receipt["vector_message"])
            with patch("subprocess.run", side_effect=AssertionError):
                self.assertEqual(self.stdio(**article)["vector_status"], "ready")
        index = self.wait_index()
        with closing(index.connect()) as cache:
            fields = {(kind, field): size for kind, field, size in cache.execute(
                "SELECT kind,field,length(vector) FROM chunks")}
            for field in (("article", "content"), ("article", "summary"), ("claim", "statement")):
                self.assertEqual(fields[field], 512 * 4)
        with self.main.get_db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0], 1)
        self.assertIn("本机向量化完成", self.client.get("/api/workbuddy/activity").text)
        row, = self.client.get("/api/workbuddy/activity?category=article&kind=write&status=success").json()["items"]
        self.assertEqual(row["subject"], TITLE)
        self.assertEqual(row["details"]["向量索引"], "本机向量化完成")
        self.assertIn("关联知识 1 条", row["details"]["保存内容"])
        for private in (QUOTE, SUMMARY, task["id"], "receipt"):
            self.assertNotIn(private, str(row))
        details = self.client.post(path + "/details", headers=headers, json={"id": task["id"]}).json()
        self.assertEqual(details["receipt"]["vector_status"], "ready")
        self.assertEqual(self.client.get(path, headers=headers).json()["items"][0]["receipt"]["vector_status"], "ready")
        from backend.workbuddy_index import index_receipt
        self.assertFalse(index_receipt(self.pairing.parent, "other-request", receipt["activity_id"]))
        self.enable(False)
        self.assertFalse(index_receipt(self.pairing.parent, task["id"], receipt["activity_id"]))

    def test_reader_uses_workbuddy_analysis_with_or_without_a_provider(self):
        # This reader skips app startup. Refresh its source sample even after a long preceding suite.
        self.main._SOURCE_MONITOR.refresh()
        reader = TestClient(self.main.app)
        self.addCleanup(reader.close)
        for i, provider in enumerate(("", "configured-provider")):
            with self.subTest(provider=provider), patch.object(
                    self.main.ai_config_module, "effective_purpose_model", return_value=provider) as lookup:
                data = {**ARTICLE, "content": BODY + str(i)}
                receipt = self.call(str(i), **data)
                self.assertEqual(receipt["saved_fields"]["关联知识"], 1)
                self.assertEqual(receipt["saved_fields"]["原文依据"], 1)
                self.assertEqual(receipt["vector_status"], "model_required")
                path = "/api/articles/" + str(receipt["id"])
                self.assertEqual(reader.get(path + "/summary").json(), {"summary": SUMMARY, "author": "李明"})
                knowledge = reader.get(path + "/knowledge").json()
                self.assertFalse(knowledge["outdated"])
                job = knowledge["job"]
                self.assertEqual((job["status"], job["trigger_type"], job["model"], job["extracted_claims"]),
                                 ("completed", "workbuddy", "WorkBuddy", 1))
                claim, = knowledge["claims"]
                self.assertEqual(claim["review_status"], "pending")
                self.assertEqual(claim["statement"], CLAIM["statement"])
                self.assertEqual(claim["evidence"][0]["paragraph_index"], 2)
                self.assertIn(QUOTE, claim["evidence"][0]["quote"])
                # The domain trigger runs separately after the upload. Even a
                # rule miss must not send the source to a configured provider.
                proposal = {"needs_ai": True, "unresolved": [], "suggestions": [], "domains": [],
                            "subcategories": []}
                with patch.object(self.main, "_rule_domain_proposal", return_value=proposal):
                    asyncio.run(self.main._classify_queued_article(receipt["id"]))
                with self.main.get_db() as conn:
                    status = conn.execute("SELECT status FROM domain_classification_jobs WHERE article_id=?",
                                          (receipt["id"],)).fetchone()[0]
                    self.assertEqual(status, "needs_review")
                lookup.assert_not_called()
        self.ai.assert_not_called()
        self.jobs.assert_not_called()
        with self.main.get_db() as conn:
            self.assertFalse(_knowledge_claim_rows(conn))
        self.assertNotIn(QUOTE, self.client.get("/api/workbuddy/activity").text)

    def test_agent_summary_and_claim_count_follow_source_not_panel_outline(self):
        from backend.article_text import clean_ai_summary
        sentences = [f"虚构材料第{i}项需要核实对应的签收凭据和签收日期。" for i in range(13)]
        summary = "该文分别说明各项材料的查验范围。" + "".join(
            f"第{i}组以签收记录核对实际数量，发现差异时应查找交接时的原始记录。" for i in range(13))
        self.assertGreater(len(summary), 320)
        self.assertIsNone(clean_ai_summary(summary))
        claims = [dict(CLAIM, issue_title=f"第{i}项查验", statement=sentence, evidence=[dict(quote=sentence)])
                  for i, sentence in enumerate(sentences)]
        receipt = self.call(title=TITLE, content="\\n".join(sentences), summary=summary, claims=claims)
        self.assertEqual(receipt["saved_fields"]["关联知识"], 13)
        with self.main.get_db() as conn:
            saved = conn.execute("SELECT summary FROM articles WHERE id=?", (receipt["id"],)).fetchone()
            self.assertEqual(saved[0], summary)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM knowledge_claims WHERE review_status='pending'").fetchone()[0],13)

    def test_partial_or_invalid_analysis_rolls_back_and_can_be_corrected_once(self):
        for change in ({"summary": ""}, {"summary": "无编号。" * 20}, {"content": SUMMARY},
                       {"claims": []}, {"claims": [dict(CLAIM, review_status="approved")]},
                       {"claims": [dict(CLAIM, confidence=1)]}, {"claims": [CLAIM, CLAIM]},
                       {"claims": [dict(CLAIM, evidence=[{"quote": QUOTE}, {"quote": "这不是文章中的原文引文"}])]},
                       {"content": BODY + "\n" + QUOTE}):
            self.call(status=422, **{**ARTICLE, **change})
        self.call(status=422, title=TITLE, content=BODY, summary=SUMMARY)
        with self.main.get_db() as conn:
            for table in ("articles", "article_paragraphs", "knowledge_claims", "knowledge_claim_evidence",
                          "knowledge_issues", "knowledge_extraction_jobs"):
                self.assertEqual(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0, table)
        self.assertFalse(knowledge_search._MANAGERS)
        saved = self.call(**ARTICLE)
        again = self.call(**ARTICLE)
        self.assertTrue(again["replayed"])
        self.assertEqual(again["id"], saved["id"])
        self.call(status=409, **dict(ARTICLE, title="修改标题"))
        self.call("other", status=409, **ARTICLE)
        with self.main.get_db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0], 1)

    def test_long_link_read_to_end_only_in_current_grant_before_saving(self):
        text = ("本段为额外的案例背景文字，展示前后页的上下文。\n" * 850) + BODY
        with patch("backend.workbuddy_share._read_page", return_value=(TITLE, text, {"byline": "李明"})) as read:
            page = self.call(url=LINK)
            self.assertTrue(page["analysis_required"])
            self.assertFalse(page["saved"])
            self.assertEqual(self.client.get("/api/workbuddy/activity?kind=write").json()["items"], [])
            source = page["source_id"]
            self.assertEqual(self.call(url=LINK)["source_id"], source)
            self.call(status=422, url=LINK, title=TITLE, content=page["content"], **ANALYSIS)
            self.call(status=422, source_id=source, **ANALYSIS)
            self.call(status=422, source_id=source, offset=page["next_offset"]+1)
            self.call("another", status=422, source_id=source)
            content = page["content"]
            while page["next_offset"]:
                page = self.call(source_id=source, offset=page["next_offset"])
                content += page["content"]
            self.assertEqual(content, text)
            self.call(status=422, source_id=source, content=BODY, **ANALYSIS)
            self.call(status=422, source_id=source, **dict(ANALYSIS, summary=""))
            # The length of the source must not force a minimum summary length.
            prepared = dict(ANALYSIS, source_id=source)
            saved = self.call(**prepared)
            self.assertEqual(saved["saved_fields"]["作者"], 1)
            self.assertTrue(self.call(**prepared)["replayed"])
            read.assert_called_once_with(LINK)
        with self.main.get_db() as conn:
            row = conn.execute("SELECT title,content,source_url FROM articles").fetchone()
            self.assertEqual((row["title"], row["source_url"]), (TITLE, LINK))
            self.assertIn(QUOTE, row["content"])
        log = self.client.get("/api/workbuddy/activity").text
        for private in (QUOTE, LINK, source):
            self.assertNotIn(private, log)

    def test_revoke_drops_sources_and_blocks_further_web_requests(self):
        with patch("backend.workbuddy_share._read_page", return_value=(TITLE, BODY, {})) as read:
            page = self.call(url=LINK)
            self.enable(False)
            self.call(status=403, url=LINK)
            read.assert_called_once()
            self.enable()
            self.call(status=422, source_id=page["source_id"], **ANALYSIS)
            page = self.call(url=LINK)
            self.client.delete("/api/workbuddy/settings", headers=self.headers)
            self.enable()
            self.call(status=422, source_id=page["source_id"], **ANALYSIS)

    def test_missing_model_requires_explicit_local_setup_then_backfills(self):
        path = "/api/workbuddy/embedding-model"
        with patch.object(case_embeddings, "install_model", side_effect=RuntimeError) as installer:
            saved = self.call(**ARTICLE)
            index = self.wait_index()
            self.assertEqual(saved["vector_status"], "model_required")
            self.assertEqual(index.vector_error, "FileNotFoundError")
            self.assertIn("待安装", self.client.get("/api/workbuddy/activity").text)
            self.assertEqual(self.client.post(path, headers={"Origin": "https://outside.invalid"}).status_code, 403)
            installer.assert_not_called()
            self.assertEqual(self.client.post(path, headers=self.headers).status_code, 502)
        with patch.object(case_embeddings, "install_model"), patch.object(case_embeddings, "model_files_present", return_value=True), \
                patch.object(case_embeddings, "local_embeddings", return_value=[[1, 0]]), \
                patch.object(index, "encoder", side_effect=lambda texts: [[1, 0]] * len(texts)):
            self.assertEqual(self.client.post(path, headers=self.headers).json()["embedding_model"], "installed")
            self.wait_index()
            self.assertEqual(self.call(**ARTICLE)["vector_status"], "ready")
            self.assertIn("本机向量化完成", self.client.get("/api/workbuddy/activity").text)

    def test_explicit_setup_checks_pinned_files_and_repairs_only_bad_files(self):
        directory = case_embeddings.model_directory(for_install=True)
        data = {"vocab.txt": b"example-vocab", "model_quantized.onnx": b"example-model"}
        client = httpx.Client
        requests = []

        def fetch(request):
            self.assertEqual(request.method, "GET")
            self.assertFalse(request.content or request.url.query)
            self.assertIn(case_embeddings.MODEL_REVISION, request.url.path)
            name = Path(request.url.path).name
            requests.append(name)
            return httpx.Response(200, content=data[name])

        def transport(**kwargs):
            return client(transport=httpx.MockTransport(fetch), **kwargs)

        with patch.object(httpx, "Client", side_effect=transport):
            with self.assertRaises(RuntimeError):
                case_embeddings.install_model()
            self.assertFalse(any(directory.iterdir()))
            with patch.object(case_embeddings, "VOCAB_SHA256", hashlib.sha256(data["vocab.txt"]).hexdigest()), \
                    patch.object(case_embeddings, "MODEL_SHA256", hashlib.sha256(data["model_quantized.onnx"]).hexdigest()):
                case_embeddings.install_model()
                self.assertTrue(case_embeddings.model_files_present())
                requests.clear()
                (directory / "vocab.txt").write_bytes(b"broken")
                self.assertFalse(case_embeddings.model_files_present())
                case_embeddings.install_model()
                self.assertEqual(requests, ["vocab.txt"])
                self.assertTrue(case_embeddings.model_files_present())

    @unittest.skipUnless(case_embeddings.model_files_present(), "optional local BGE encoder not installed")
    def test_real_encoder_embeds_body_summary_and_unreviewed_claim_in_disposable_index(self):
        os.environ.pop("STELLA_CASE_EMBEDDING_DIR")
        with patch.object(case_embeddings, "_ENCODER", None):
            saved = self.call(**ARTICLE)
            index = self.wait_index()
            self.assertFalse(index.vector_error)
            with closing(index.connect()) as cache:
                sizes = {(r[0], r[1]): r[2] for r in cache.execute("SELECT kind,field,length(vector) FROM chunks")}
            for field in (("article", "content"), ("article", "summary"), ("claim", "statement")):
                self.assertEqual(sizes[field], 512 * 4)
            with self.main.get_db() as conn:
                self.assertEqual(knowledge_search.article_vector_states(conn, [saved["id"]]), {saved["id"]: "ready"})
                self.assertFalse(_knowledge_claim_rows(conn))

    def test_upgrade_managed_launcher_retains_permissions_and_advertises_analysis_on_both_drafts(self):
        launcher = self.pairing.with_name("stdio.py")
        installed = launcher.read_bytes()
        grant = self.pairing.read_bytes()
        launcher.write_bytes(installed.splitlines()[0] + b"\n")
        with TestClient(self.app):
            self.assertEqual(launcher.read_bytes(), installed)
        self.assertEqual(self.pairing.read_bytes(), grant)
        config = self.client.get("/api/workbuddy/settings").json()
        for key in ("save_article", "phone"):
            draft = next(s for s in config["shortcuts"] if s["id"] == key)
            self.assertLess(len(draft["prompt"]), 80)
            self.assertNotIn("request_id", draft["prompt"])
        init = workbuddy_stdio.respond({"id": 1, "jsonrpc": "2.0", "method": "initialize"}, self.pairing)
        self.assertIn(workbuddy_stdio.ARTICLE_LINK, init["result"]["instructions"])
        result = workbuddy_stdio.respond({"id": 1, "jsonrpc": "2.0", "method": "tools/list"}, self.pairing)
        tool = next(t for t in result["result"]["tools"] if t["name"] == "stella_create_article")
        fields = tool["inputSchema"]["properties"]
        self.assertTrue({"source_id", "offset", "summary", "claims", "no_claims_reason"} <= fields.keys())
        self.assertIn("evidence", fields["claims"]["items"]["required"])
        self.assertIn("无论 Stella 是否配置", tool["description"])
