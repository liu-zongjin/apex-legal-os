import asyncio
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import legal_knowledge as lk
from backend import main
from backend.article_catalog import ARTICLE_OFFLINE_MAX_CONTENT_BYTES
from backend.knowledge_jobs import KnowledgeJobs


class LegalKnowledgeModuleTests(unittest.TestCase):
    def make_conn(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.executescript(
            """
            CREATE TABLE articles (
              id INTEGER PRIMARY KEY, title TEXT, content TEXT, summary TEXT, domains TEXT
            );
            CREATE TABLE article_paragraphs (
              id INTEGER PRIMARY KEY, article_id INTEGER, paragraph_index INTEGER,
              text TEXT, char_start INTEGER, char_end INTEGER, heading TEXT
            );
            """
        )
        return conn

    def test_schema_is_idempotent_and_preserves_articles(self):
        conn = self.make_conn()
        conn.execute(
            "INSERT INTO articles VALUES (1,'原始资料','正文','摘要','[]')"
        )
        lk.ensure_schema(conn)
        lk.ensure_schema(conn)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0], 1)
        tables = {row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'knowledge_%'"
        ).fetchall()}
        self.assertIn("knowledge_extraction_exclusions", tables)
        self.assertIn("knowledge_categories", tables)
        self.assertIn("knowledge_issue_merge_suggestions", tables)
        self.assertIn("knowledge_organization_jobs", tables)
        self.assertIn("knowledge_audit_logs", tables)

    def test_ai_organization_assigns_categories_but_only_suggests_merges(self):
        conn = self.make_conn()
        lk.ensure_schema(conn)
        now = "2026-01-01T00:00:00"
        for title in ("案外人提出执行异议的期限", "案外人执行异议提出期限"):
            conn.execute(
                """INSERT INTO knowledge_issues
                   (title,normalized_title,domain,status,created_at,updated_at)
                   VALUES (?,?,?,'active',?,?)""",
                (title, lk.normalize_text(title), "执行异议", now, now),
            )
        issue_ids = [row[0] for row in conn.execute("SELECT id FROM knowledge_issues ORDER BY id")]
        taxonomy = [{
            "name": "异议程序", "description": "提出和审查程序",
            "children": [{"name": "提出期限", "description": "提出异议的时间要求"}],
        }]
        paths = lk.save_category_taxonomy(conn, "执行异议", taxonomy)
        assigned, suggested, warnings = lk.save_issue_organization_batch(
            conn,
            "执行异议",
            {
                "assignments": [
                    {"issue_id": issue_ids[0], "category_path": ["异议程序", "提出期限"], "confidence": .96},
                    {"issue_id": issue_ids[1], "category_path": ["异议程序", "提出期限"], "confidence": .94},
                ],
                "merge_groups": [{
                    "issue_ids": issue_ids, "recommended_title": "案外人异议的提出期限",
                    "reason": "对象、程序与核心问题相同", "confidence": .93,
                }],
            },
            paths,
            set(issue_ids),
            "test-model",
        )
        self.assertEqual((assigned, suggested, warnings), (2, 1, []))
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM knowledge_issue_categories").fetchone()[0], 2)
        self.assertEqual(conn.execute("SELECT status FROM knowledge_issues ORDER BY id").fetchall()[0][0], "active")
        self.assertEqual(
            conn.execute("SELECT status FROM knowledge_issue_merge_suggestions").fetchone()[0], "pending"
        )
        conn.execute("UPDATE knowledge_issue_merge_suggestions SET status='accepted'")
        lk.save_issue_organization_batch(
            conn,
            "执行异议",
            {
                "assignments": [],
                "merge_groups": [{
                    "issue_ids": issue_ids, "recommended_title": "案外人异议的提出期限",
                    "reason": "再次整理仍认为相似", "confidence": .94,
                }],
            },
            paths,
            set(issue_ids),
            "test-model",
        )
        self.assertEqual(
            conn.execute("SELECT status FROM knowledge_issue_merge_suggestions").fetchone()[0], "accepted"
        )

    def test_verified_citation_is_saved_and_fabricated_quote_is_rejected(self):
        conn = self.make_conn()
        lk.ensure_schema(conn)
        text = "案外人对执行标的享有足以排除强制执行的民事权益时，可以提起执行异议之诉。"
        conn.execute("INSERT INTO articles VALUES (1,'执行异议资料',?,'','[\"执行异议与复议\"]')", (text,))
        conn.execute(
            "INSERT INTO article_paragraphs VALUES (1,1,1,?,0,?, '')", (text, len(text))
        )
        job_id, _ = lk.create_extraction_job(conn, 1, force=True)
        payload = {
            "claims": [
                {
                    "issue_title": "案外人何时可以排除强制执行",
                    "statement": "案外人享有足以排除强制执行的民事权益时可以提起执行异议之诉。",
                    "claim_type": "rule",
                    "confidence": 0.9,
                    "evidence": [{"paragraph_index": 1, "stance": "supports", "quote": "享有足以排除强制执行的民事权益"}],
                },
                {
                    "issue_title": "虚构问题",
                    "statement": "这是一条没有任何原文依据的虚构法律结论。",
                    "evidence": [{"paragraph_index": 1, "stance": "supports", "quote": "原文中根本不存在的引文内容"}],
                },
            ]
        }
        count, warnings = lk.save_extraction_batch(conn, job_id, 1, payload, "test-model")
        self.assertEqual(count, 1)
        self.assertTrue(warnings)
        evidence = conn.execute("SELECT * FROM knowledge_claim_evidence").fetchall()
        self.assertEqual(len(evidence), 1)
        self.assertEqual(evidence[0]["quote"], text)
        self.assertEqual(evidence[0]["verified"], 1)

    def test_model_json_tolerates_code_fence_but_rejects_truncation(self):
        self.assertEqual(lk.parse_model_json('```json\n{"claims": []}\n```')["claims"], [])
        with self.assertRaises(ValueError):
            lk.parse_model_json('{"claims": [')

    def test_batch_job_deduplicates_same_content_but_requeues_changed_content(self):
        conn = self.make_conn()
        lk.ensure_schema(conn)
        conn.execute("INSERT INTO articles VALUES (1,'合同资料','第一版正文内容足够长。','','[\"合同法\"]')")

        first_id, first_created = lk.create_extraction_job(conn, 1, trigger_type="library_batch")
        active_id, active_created = lk.create_extraction_job(conn, 1, trigger_type="library_batch")
        self.assertTrue(first_created)
        self.assertEqual((active_id, active_created), (first_id, False))

        conn.execute("UPDATE knowledge_extraction_jobs SET status='completed' WHERE id=?", (first_id,))
        completed_id, completed_created = lk.create_extraction_job(conn, 1, trigger_type="library_batch")
        self.assertEqual((completed_id, completed_created), (first_id, False))

        conn.execute("UPDATE articles SET content='第二版正文已经发生实质修改。' WHERE id=1")
        changed_id, changed_created = lk.create_extraction_job(conn, 1, trigger_type="library_batch")
        self.assertTrue(changed_created)
        self.assertNotEqual(changed_id, first_id)

    def test_persistently_excluded_article_is_not_a_batch_candidate(self):
        conn = self.make_conn()
        lk.ensure_schema(conn)
        conn.execute("INSERT INTO articles VALUES (1,'合同资料','可供提取的合同法律正文。','','[\"合同法\"]')")
        now = "2026-01-01T00:00:00"
        conn.execute(
            "INSERT INTO knowledge_extraction_exclusions VALUES (1,'用户跳过',?,?)", (now, now)
        )
        self.assertEqual(lk.knowledge_candidate_ids(conn), [])
        self.assertEqual(lk.knowledge_candidate_ids(conn, include_excluded=True), [1])

    def test_non_execution_article_uses_its_existing_professional_domain(self):
        conn = self.make_conn()
        lk.ensure_schema(conn)
        text = "公司股东不得滥用公司法人独立地位和股东有限责任损害公司债权人的利益。"
        conn.execute("INSERT INTO articles VALUES (1,'公司法资料',?,'','[\"公司法\"]')", (text,))
        conn.execute("INSERT INTO article_paragraphs VALUES (1,1,1,?,0,?, '')", (text, len(text)))
        job_id, _ = lk.create_extraction_job(conn, 1, force=True)
        payload = {"claims": [{
            "domain": "公司法",
            "issue_title": "股东滥用法人独立地位的责任",
            "statement": "股东不得滥用公司法人独立地位和有限责任损害公司债权人利益。",
            "evidence": [{"paragraph_index": 1, "stance": "supports", "quote": "不得滥用公司法人独立地位"}],
        }]}
        count, warnings = lk.save_extraction_batch(conn, job_id, 1, payload, "test-model")
        self.assertEqual((count, warnings), (1, []))
        issue = conn.execute("SELECT domain FROM knowledge_issues").fetchone()
        self.assertEqual(issue["domain"], "公司法")
        self.assertEqual(lk.knowledge_candidate_ids(conn, "公司法"), [1])

    def test_exact_100_percent_confidence_auto_approves_with_verified_evidence(self):
        conn = self.make_conn()
        lk.ensure_schema(conn)
        text = "当事人应当依照约定全面履行自己的义务，并遵循诚信原则。"
        conn.execute("INSERT INTO articles VALUES (1,'合同法资料',?,'','[\"合同法\"]')", (text,))
        conn.execute("INSERT INTO article_paragraphs VALUES (1,1,1,?,0,?, '')", (text, len(text)))
        job_id, _ = lk.create_extraction_job(conn, 1, force=True)
        payload = {"claims": [{
            "domain": "合同法",
            "issue_title": "合同义务如何履行",
            "statement": "当事人应当依照约定全面履行自己的合同义务。",
            "confidence": 1.0,
            "evidence": [{"paragraph_index": 1, "stance": "supports", "quote": "依照约定全面履行自己的义务"}],
        }]}
        count, warnings = lk.save_extraction_batch(conn, job_id, 1, payload, "test-model")
        self.assertEqual((count, warnings), (1, []))
        claim = conn.execute("SELECT review_status,reviewer_note FROM knowledge_claims").fetchone()
        self.assertEqual(claim["review_status"], "approved")
        self.assertIn("系统自动通过", claim["reviewer_note"])
        audit = conn.execute("SELECT action,actor FROM knowledge_audit_logs").fetchone()
        self.assertEqual((audit["action"], audit["actor"]), ("auto_approve_confidence", "system"))

    def test_provision_numbers_match_arabic_and_chinese_forms(self):
        self.assertEqual(main._legal_provision_numbers("公司法第100条原文是什么"), [100])
        self.assertEqual(main._legal_provision_numbers("公司法第一百零一条如何规定"), [101])
        self.assertEqual(
            main._legal_provision_locators("公司法第100条原文是什么"),
            ["第100条", "第一百条"],
        )

    def test_fetch_webpage_extracts_legacy_gov_cn_ucap_content(self):
        html = """
        <!doctype html>
        <html><head><title>国务院办公厅关于加强中小企业回款难问题治理有关工作的通知_其他_中国政府网</title></head>
        <body class="XXGK_GWYWJ">
          <div class="header"><a href="/">首页</a><form><input value="政府网搜索"></form></div>
        </body></html>
        <!-- 旧版政府网模板将正文放在关闭 body/html 标签之后 -->
          <div class="wrap mxxgkwrap mxxgkwrap_gwywj">
            <table class="pages_content"><tr><td>
              <div class="b12c pages_content" id="UCAP-CONTENT">
                <div class="trs_editor_view TRS_UEDITOR trs_paper_default trs_web">
                  <p><strong>国务院办公厅关于加强中小企业回款难问题治理有关工作的通知</strong></p>
                  <p>各省、自治区、直辖市人民政府，国务院各部委、各直属机构：</p>
                  <p>为加强中小企业账款拖欠治理，保障企业合法权益，现提出以下工作要求。各地区各部门应当依法履行职责，建立健全长效机制，持续优化营商环境。</p>
                  <p>有关部门应当加强源头治理和分类监管，完善账款支付保障制度，推动政府机关、事业单位和大型企业及时履行付款义务，维护中小企业正常生产经营秩序。</p>
                  <p>各地区应当建立协调推进、投诉处理和跟踪督办机制，依法处理拖欠账款行为，并及时公开有关工作进展，确保相关政策措施落地见效。</p>
                </div>
              </div>
            </td></tr></table>
          </div>
        """
        response = Mock(
            content=html.encode("utf-8"),
            text=html,
            headers={"content-type": "text/html; charset=utf-8"},
            apparent_encoding="utf-8",
        )
        response.raise_for_status = Mock()
        with patch.object(main.requests, "get", return_value=response):
            result = main.fetch_webpage("https://www.gov.cn/zhengce/content/202609/content_7080627.htm")

        self.assertIn("加强中小企业回款难问题治理", result["title"])
        self.assertIn("为加强中小企业账款拖欠治理", result["content"])
        self.assertNotIn("政府网搜索", result["content"])

    def test_exact_provision_extraction_includes_list_items_only_until_next_article(self):
        content = """
        <p>第九十九条 前一条。</p>
        <p><strong>第一百条</strong> 本条首款：</p>
        <p>（一）第一项；</p><p>（二）第二项。</p>
        <p>第一百零一条 后一条。</p>
        """
        extracted = main._extract_provision_from_text(content, 100)
        self.assertIn("第一百条", extracted)
        self.assertIn("（一）第一项", extracted)
        self.assertIn("（二）第二项", extracted)
        self.assertNotIn("第一百零一条", extracted)

    def test_exact_provision_prefers_primary_law_over_commentary(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.executescript(
            """
            CREATE TABLE articles (
              id INTEGER PRIMARY KEY, title TEXT, content TEXT, summary TEXT,
              source_url TEXT, source_filename TEXT
            );
            CREATE TABLE article_paragraphs (
              id INTEGER PRIMARY KEY, article_id INTEGER, paragraph_index INTEGER,
              text TEXT, char_start INTEGER, char_end INTEGER, heading TEXT
            );
            """
        )
        primary = "第九十九条 前条。\n\n第一百条\n\u3000准确原文。\n\n第一百零一条 后条。"
        commentary = "第一百条\n\u3000评论文章中的转述。\n\n第一百零一条 其他内容。"
        conn.execute("INSERT INTO articles VALUES (1,'中华人民共和国公司法',?,'','','')", (primary,))
        conn.execute("INSERT INTO articles VALUES (2,'公司法第一百条实务解读',?,'','','')", (commentary,))
        conn.execute(
            "INSERT INTO article_paragraphs VALUES (1,1,1,'第一百条 准确原文。',0,10,'第一百条')"
        )
        match = main._find_exact_provisions("公司法第100条原文是什么", conn)
        self.assertIsNotNone(match)
        self.assertEqual(match["id"], 1)
        self.assertIn("准确原文", match["provisions"][0]["text"])
        conn.close()


class LegalKnowledgeApiTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.old_db_path = main.DB_PATH
        main.DB_PATH = Path(self.tempdir.name) / "test.db"
        main.init_db()
        # This client does not enter lifespan. Refresh the source sample as
        # startup would, even if an earlier test took longer than its lifetime.
        main._SOURCE_MONITOR.refresh()
        self.client = TestClient(main.app)
        self.article_text = "案外人对执行标的享有足以排除强制执行的民事权益时，可以提起执行异议之诉。"
        with main.get_db() as conn:
            cur = conn.execute(
                """INSERT INTO articles
                   (title,content,summary,domains,source_type,source_hash,created_at,tags)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (
                    "执行异议测试资料", self.article_text, "执行异议之诉规则",
                    json.dumps(["执行异议与复议"], ensure_ascii=False), "file", "test-hash",
                    "2026-01-01T00:00:00", "[]",
                ),
            )
            self.article_id = cur.lastrowid
            main.rebuild_article_paragraphs(conn, self.article_id, self.article_text)
            job_id, _ = lk.create_extraction_job(conn, self.article_id, force=True)
            payload = {
                "claims": [{
                    "issue_title": "案外人何时可以排除强制执行",
                    "statement": "案外人享有足以排除强制执行的民事权益时可以提起执行异议之诉。",
                    "claim_type": "rule",
                    "confidence": 0.95,
                    "evidence": [{
                        "paragraph_index": 1, "stance": "supports",
                        "quote": "享有足以排除强制执行的民事权益",
                    }],
                }]
            }
            lk.save_extraction_batch(conn, job_id, self.article_id, payload, "test-model")
            conn.commit()
            self.claim_id = conn.execute("SELECT id FROM knowledge_claims").fetchone()[0]

    def tearDown(self):
        main.DB_PATH = self.old_db_path
        self.tempdir.cleanup()

    def extraction_fixture(self):
        paragraphs = [self.article_text, "当事人应当提交书面申请并附上相应的证明材料。"]
        html = "".join(f"<p>{text}</p>" for text in paragraphs)
        with main.get_db() as conn:
            conn.execute("UPDATE articles SET content=? WHERE id=?", (html, self.article_id))
            main.rebuild_article_paragraphs(conn, self.article_id, html)
            snapshot = lk.article_knowledge(conn, self.article_id)
            self.assertTrue(snapshot["outdated"])
            self.assertEqual(snapshot["claims"], [])
            conn.commit()
        ai = AsyncMock()
        jobs = KnowledgeJobs(
            main.get_db, default_model=lambda: "test", fallback_model=lambda: "backup",
            call_ai=ai, rebuild_article_paragraphs=main.rebuild_article_paragraphs,
        )
        job, _ = jobs.enqueue(self.article_id, "manual", force=True)
        answers = [(json.dumps({"claims": [{
            "issue_title": f"测试规则{idx}", "statement": text, "confidence": 0.91,
            "evidence": [{"paragraph_index": idx, "quote": text[:12]}],
        }]}), "", "test") for idx, text in enumerate(paragraphs, 1)]
        return jobs, job, ai, answers

    def test_partial_batch_resume_keeps_current_evidence_and_ignores_manual_rejection(self):
        jobs, job, ai, answers = self.extraction_fixture()
        ai.side_effect = [answers[0], HTTPException(402, "余额不足"), answers[1]]
        self.assertEqual(jobs.enqueue(self.article_id, "manual", force=True), (job, False))
        with patch("backend.knowledge_jobs.split_paragraph_batches", lambda rows: [[dict(r)] for r in rows]):
            asyncio.run(jobs._run_extraction(job))
            with main.get_db() as conn:
                snapshot = lk.article_knowledge(conn, self.article_id)
                self.assertEqual(snapshot["job"]["status"], "failed", snapshot["job"]["error"])
                self.assertEqual(snapshot["job"]["processed_batches"], 1, snapshot["job"]["error"])
                self.assertEqual([c["review_status"] for c in snapshot["claims"]], ["pending"])
                # Simulate a legacy automatic failure marker, plus a manual rejection.
                another = json.loads(answers[0][0])
                another["claims"][0]["statement"] += "（另一项结论）"
                lk.save_extraction_batch(conn, job, self.article_id, another, "test")
                conn.execute("""UPDATE knowledge_claims SET review_status='rejected',
                    reviewer_note='提取任务未完整完成，等待重新提取',
                    reviewed_at=CASE WHEN id=? THEN NULL ELSE '2026-01-01' END
                    WHERE extraction_job_id=?""", (snapshot["claims"][0]["id"], job))
                self.assertEqual(lk.article_knowledge(conn, self.article_id)["claims"], [])
                conn.commit()
            self.assertEqual(jobs.enqueue(self.article_id, "manual", force=True), (job, True))
            asyncio.run(jobs._run_extraction(job))
        self.assertEqual(ai.await_count, 3)
        self.assertNotIn("[段落 1]", ai.await_args.args[1][-1]["content"])
        with main.get_db() as conn:
            snapshot = lk.article_knowledge(conn, self.article_id)
            self.assertEqual(snapshot["job"]["status"], "completed", snapshot["job"]["error"])
            self.assertEqual(sorted(c["evidence"][0]["paragraph_index"] for c in snapshot["claims"]), [1, 2])
            self.assertEqual(lk.save_extraction_batch(conn, job, self.article_id, another, "test")[0], 0)

    def test_json_length_recovery_splits_and_verifies_before_advancing(self):
        jobs, job, ai, answers = self.extraction_fixture()
        ai.side_effect = [HTTPException(502, "模型输出仍因长度限制中断"), answers[0],
                          ('{"claims":[', "", "test"), answers[1]]
        asyncio.run(jobs._run_extraction(job))
        with main.get_db() as conn:
            result = lk.article_knowledge(conn, self.article_id)
        self.assertEqual(result["job"]["status"], "completed", result["job"]["error"])
        self.assertEqual(len(result["claims"]), 2)
        self.assertEqual(ai.await_count, 4)
        self.assertEqual(ai.await_args.args[0], "backup")
        self.assertTrue(all(not call.kwargs["recover_blank"] and call.kwargs["max_continuations"] == 0
                            for call in ai.await_args_list))

    def test_failed_refresh_or_inflight_edit_cannot_replace_verified_claims(self):
        jobs, job, ai, answers = self.extraction_fixture()
        ai.return_value = answers[0]
        asyncio.run(jobs._run_extraction(job))
        ai.side_effect = HTTPException(503, "连接中断")
        retry, _ = jobs.enqueue(self.article_id, "manual", force=True)
        asyncio.run(jobs._run_extraction(retry))
        with main.get_db() as conn:
            result = lk.article_knowledge(conn, self.article_id)
            self.assertEqual(result["job"]["status"], "failed")
            self.assertEqual(len(result["claims"]), 1)

        def edit(*args, **kwargs):
            with main.get_db() as conn:
                conn.execute("UPDATE articles SET content='新版本'")
                conn.commit()
            return answers[1]
        ai.side_effect = edit
        retry, _ = jobs.enqueue(self.article_id, "manual", force=True)
        asyncio.run(jobs._run_extraction(retry))
        with main.get_db() as conn:
            result = lk.article_knowledge(conn, self.article_id)
            self.assertTrue(result["outdated"])
            self.assertEqual(result["claims"], [])
            self.assertEqual(result["job"]["processed_batches"], 0)

    def test_worker_started_on_server_loop_wakes_for_a_sync_request(self):
        jobs = KnowledgeJobs(
            main.get_db, default_model=lambda: "test-model", fallback_model=lambda: "test-model",
            call_ai=AsyncMock(), rebuild_article_paragraphs=main.rebuild_article_paragraphs,
        )
        with main.get_db() as conn:
            conn.execute("UPDATE knowledge_extraction_jobs SET status='completed'")
            conn.commit()

        async def exercise():
            processed = asyncio.Event()

            async def finish_job(job_id):
                with main.get_db() as conn:
                    conn.execute("UPDATE knowledge_extraction_jobs SET status='completed' WHERE id=?", (job_id,))
                    conn.commit()
                processed.set()

            with patch.object(jobs, "_run_extraction", side_effect=finish_job) as run_job:
                await jobs.start()
                try:
                    await asyncio.sleep(0)
                    job_id, created = await asyncio.get_running_loop().run_in_executor(
                        None, jobs.enqueue, self.article_id, "manual", True
                    )
                    self.assertTrue(created)
                    await asyncio.wait_for(processed.wait(), timeout=2)
                    run_job.assert_awaited_once_with(job_id)
                finally:
                    await jobs.stop()

        asyncio.run(exercise())

    def test_only_approved_claims_enter_qa_context_and_content_change_invalidates(self):
        with main.get_db() as conn:
            context, _ = lk.approved_knowledge_context(conn, "案外人如何排除强制执行")
        self.assertEqual(context, "")

        response = self.client.post(
            f"/api/legal-knowledge/claims/{self.claim_id}/review",
            json={"action": "approve", "note": "人工核验通过"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        with main.get_db() as conn:
            context, citations = lk.approved_knowledge_context(conn, "案外人如何排除强制执行")
        self.assertIn("已审核知识", context)
        self.assertEqual(citations[0]["article_id"], self.article_id)

        response = self.client.put(
            f"/api/articles/{self.article_id}/content",
            json={"content": self.article_text + "\n\n正文发生更新。"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        with main.get_db() as conn:
            status = conn.execute("SELECT review_status FROM knowledge_claims WHERE id=?", (self.claim_id,)).fetchone()[0]
            context, _ = lk.approved_knowledge_context(conn, "案外人如何排除强制执行")
        self.assertEqual(status, "needs_review")
        self.assertEqual(context, "")

    def test_article_knowledge_includes_verified_source_location(self):
        response = self.client.get(f"/api/articles/{self.article_id}/knowledge")
        self.assertEqual(response.status_code, 200, response.text)
        claims = response.json()["claims"]
        self.assertEqual(len(claims), 1)
        evidence = claims[0]["evidence"]
        self.assertEqual(len(evidence), 1)
        self.assertEqual(evidence[0]["article_id"], self.article_id)
        self.assertEqual(evidence[0]["paragraph_index"], 1)
        self.assertEqual(evidence[0]["char_start"], 0)
        self.assertIn("足以排除强制执行", evidence[0]["quote"])

    def test_offline_snapshot_excludes_content_over_800_kb_without_deleting_article(self):
        exact_limit = "a" * ARTICLE_OFFLINE_MAX_CONTENT_BYTES
        over_limit = exact_limit + "b"
        with main.get_db() as conn:
            included_id = conn.execute(
                """INSERT INTO articles
                   (title,content,summary,domains,source_type,source_hash,created_at,tags)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (
                    "离线缓存边界文章", exact_limit, "", "[]", "file",
                    "offline-limit-included", "2026-01-03T00:00:00", "[]",
                ),
            ).lastrowid
            excluded_id = conn.execute(
                """INSERT INTO articles
                   (title,content,summary,domains,source_type,source_hash,created_at,tags)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (
                    "超大正文文章", over_limit, "", "[]", "file",
                    "offline-limit-excluded", "2026-01-04T00:00:00", "[]",
                ),
            ).lastrowid
            conn.commit()

        response = self.client.get("/api/articles/offline-snapshot?limit=200")
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        snapshot_ids = {article["id"] for article in payload["articles"]}
        self.assertIn(included_id, snapshot_ids)
        self.assertNotIn(excluded_id, snapshot_ids)
        self.assertEqual(payload["max_content_bytes"], 800 * 1024)
        self.assertGreaterEqual(payload["excluded_oversized"], 1)
        with main.get_db() as conn:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM articles WHERE id=?", (excluded_id,)).fetchone()[0],
                1,
            )

    def test_server_status_reports_source_version_alignment(self):
        response = self.client.get("/api/server-status")
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["source_status"], "current")
        self.assertFalse(payload["restart_required"])
        self.assertEqual(payload["runtime_source_version"], payload["disk_source_version"])

    def test_business_requests_are_blocked_when_runtime_source_is_stale(self):
        original_version = main.RUNTIME_SOURCE_VERSION
        main.RUNTIME_SOURCE_VERSION = "old-runtime-version"
        try:
            response = self.client.get("/api/stats")
            page_response = self.client.get("/", headers={"Accept": "text/html"})
        finally:
            main.RUNTIME_SOURCE_VERSION = original_version
        self.assertEqual(response.status_code, 503, response.text)
        payload = response.json()
        self.assertEqual(payload["source_status"], "stale")
        self.assertTrue(payload["restart_required"])
        self.assertEqual(page_response.status_code, 503)
        self.assertIn("Stella 正在更新", page_response.text)
        self.assertIn("/api/server-status", page_response.text)

    def test_word_export_shares_the_bounded_image_proxy(self):
        from io import BytesIO
        from docx import Document
        from PIL import Image
        from fastapi import Response

        picture = BytesIO()
        Image.new("RGB", (2, 2), "blue").save(picture, format="PNG")
        url = "https://example.test/illustration.png"
        with patch("backend.article_proxy_routes._proxy_image_sync",
                   return_value=Response(picture.getvalue(), media_type="image/png")) as fetch:
            response = self.client.post(f"/api/articles/{self.article_id}/export.docx",
                                        json={"content": f'<p><img src="{url}"></p>'})
        self.assertEqual(response.status_code, 200)
        fetch.assert_called_once_with(url)
        self.assertEqual(len(Document(BytesIO(response.content)).inline_shapes), 1)

    def test_url_import_returns_fallback_summary_while_ai_runs_in_background(self):
        content = "\n\n".join([
            "融资租赁合同的所有权安排具有担保功能，应当结合交易结构判断其效力。",
            "当事人应当依法完成相应登记，以便在法律规定的范围内对抗善意第三人。",
            "人民法院应当结合租赁物性质、价值、租金构成以及合同权利义务进行实质审查。",
        ])
        fallback_summary = main.extract_summary(content)
        ai_summary = "## 裁判摘要\n" + "融资租赁中的所有权可以发挥担保功能，但应当完成法定公示。" * 2

        with patch.object(
            main,
            "fetch_webpage",
            return_value={"title": "后台摘要测试文章", "content": content, "author": "测试作者"},
        ), patch.object(
            main,
            "generate_ai_summary",
            new=AsyncMock(return_value=ai_summary),
        ) as generate_mock:
            response = self.client.post(
                "/api/submit/url",
                data={"url": "https://example.com/background-summary-test"},
            )

        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["summary"], fallback_summary)
        self.assertFalse(payload["ai_summary"])
        self.assertTrue(payload["ai_summary_pending"])
        generate_mock.assert_awaited_once()
        with main.get_db() as conn:
            stored_summary = conn.execute(
                "SELECT summary FROM articles WHERE id=?", (payload["id"],)
            ).fetchone()[0]
        self.assertEqual(stored_summary, ai_summary)

    def test_url_stream_reports_wechat_fallback_before_saving(self):
        article = {"title": "网页进度测试", "content": "匿名测试正文用于验证实际收录阶段与返回结果。" * 8, "author": ""}
        with patch.object(main, "fetch_weixin_article_async", new=AsyncMock(side_effect=RuntimeError("dynamic failed"))), \
             patch.object(main, "fetch_webpage", return_value=article) as fetch, \
             patch.object(main, "_generate_and_store_ai_summary", new=AsyncMock()) as summary:
            response = self.client.post("/api/submit/url",
                                        data={"url": "https://mp.weixin.qq.com/s/anonymous-progress"},
                                        headers={"Accept": "application/x-ndjson"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("application/x-ndjson"))
        events = [json.loads(line) for line in response.text.splitlines()]
        self.assertEqual([event["phase"] for event in events[:-1]],
                         ["wechat", "wechat_fallback", "check_content", "prepare", "save"])
        self.assertTrue(events[-1]["result"]["success"])
        self.assertTrue(events[-1]["result"]["ai_summary_pending"])
        fetch.assert_called_once()
        summary.assert_awaited_once()

    def test_url_stream_does_not_report_save_on_fetch_failure(self):
        with patch.object(main, "fetch_webpage", side_effect=ValueError("example unavailable")), \
             patch.object(main, "save_article") as save:
            response = self.client.post("/api/submit/url",
                                        data={"url": "https://example.com/example-unavailable"},
                                        headers={"Accept": "application/x-ndjson"})
        events = [json.loads(line) for line in response.text.splitlines()]
        self.assertEqual(events[0], {"phase": "web"})
        self.assertIn("example unavailable", events[1]["error"])
        self.assertEqual(len(events), 2)
        save.assert_not_called()

    def test_feishu_retry_awaits_summary_for_the_original_article(self):
        url = "https://example.test/feishu-retry"
        page = {"title": "匿名检索资料", "content": self.article_text * 5}
        summary = "重新生成的匿名摘要"
        with patch.object(main, "fetch_webpage", return_value=page), \
                patch.object(main, "generate_ai_summary", new=AsyncMock(side_effect=[None, summary])) as generate:
            first = asyncio.run(main._import_feishu_article_url(url))
            retry = asyncio.run(main._import_feishu_article_url(url))
        self.assertTrue(first["ai_summary_pending"])
        self.assertTrue(retry["duplicate"])
        self.assertEqual(retry["id"], first["id"])
        self.assertTrue(retry["ai_summary"])
        self.assertFalse(retry["ai_summary_pending"])
        self.assertEqual(retry["summary"], summary)
        self.assertEqual(generate.await_count, 2)

    def test_missing_local_article_does_not_import_similarly_named_file(self):
        directory = Path(self.tempdir.name)
        (directory / "匿名材料附件.txt").write_text(self.article_text, encoding="utf-8")
        other = directory / "匿名案10"
        other.mkdir()
        (other / "合同.txt").write_text(self.article_text, encoding="utf-8")
        with patch.object(main, "require_remote_management_enabled"), patch.object(main, "save_article") as save, \
             patch("backend.article_import_routes._open_article_file") as opener:
            for missing in ("匿名材料.txt", "匿名案1/合同.txt", "匿名 案10/合同附件.txt", "匿名 案10/合同.pdf"):
                path = str(directory / missing)
                with self.subTest(path=missing):
                    response = self.client.post("/api/submit/localpath", data={"path": path})
                    self.assertEqual(response.status_code, 404, response.text)
                    self.assertIn("文件不存在", response.json()["detail"])
                    self.assertEqual(self.client.get("/api/files/open_localpath", params={"path": path}).status_code, 404)
        save.assert_not_called()
        opener.assert_not_called()

    def test_local_article_requires_unambiguous_folder_and_file(self):
        directory = Path(self.tempdir.name)
        for folder in ("匿名 案1", "匿 名案1"):
            location = directory / folder
            location.mkdir()
            (location / "合同.txt").write_text(self.article_text, encoding="utf-8")
        for name in ("材料.txt", "材料.pdf", "副 本.txt", "副  本.txt"):
            (directory / name).write_text(self.article_text, encoding="utf-8")
        with patch.object(main, "require_remote_management_enabled"), patch.object(main, "save_article") as save, \
             patch("backend.article_import_routes._open_article_file") as opener:
            for missing in ("匿名案1/合同.txt", "材料", "副本.txt"):
                path = str(directory / missing)
                with self.subTest(path=missing):
                    response = self.client.post("/api/submit/localpath", data={"path": path})
                    self.assertEqual(response.status_code, 409, response.text)
                    self.assertEqual(self.client.get("/api/files/open_localpath", params={"path": path}).status_code, 409)
        save.assert_not_called()
        opener.assert_not_called()

    def test_local_article_import_and_open_resolve_omitted_extension(self):
        directory = Path(self.tempdir.name)
        (directory / "匿名 案1").mkdir()
        (directory / "指定 材料.txt").write_text("其他内容", encoding="utf-8")
        for requested, filename in (
            ("匿名材料", "匿名材料.txt"),
            ("匿名案1/材料12.26", "匿名 案1/材 料12.26.TXT"),
            ("指定材料.txt", "指定材料.txt"),
        ):
            source = directory / filename
            source.write_text(self.article_text * 3, encoding="utf-8")
            path = str(directory / requested)
            with self.subTest(path=requested), patch.object(main, "require_remote_management_enabled"), \
                 patch.object(main, "_generate_and_store_ai_summary", new=AsyncMock()) as summary, \
                 patch.object(main, "save_article", return_value=42) as save, \
                 patch("backend.article_import_routes._open_article_file") as opener:
                imported = self.client.post("/api/submit/localpath", data={"path": path})
                self.assertEqual(imported.status_code, 200, imported.text)
                self.assertEqual(save.call_args.kwargs["source_localpath"], str(source))
                summary.assert_awaited_once()
                opened = self.client.get("/api/files/open_localpath", params={"path": path})
                self.assertEqual(opened.status_code, 200, opened.text)
                self.assertEqual(opened.json()["message"], "已打开：" + source.name)
                opener.assert_called_once_with(source)

    def test_article_file_actions_check_management_access_before_filesystem(self):
        path = str(Path(self.tempdir.name) / "missing.txt")
        with patch.object(main, "require_remote_management_enabled", side_effect=HTTPException(403, "管理受限")):
            for response in (
                self.client.get("/api/files/open", params={"filename": "missing.txt"}),
                self.client.post("/api/submit/localpath", data={"path": path}),
                self.client.get("/api/files/open_localpath", params={"path": path}),
            ):
                self.assertEqual(response.status_code, 403, response.text)
                self.assertEqual(response.json()["detail"], "管理受限")

    def test_background_summary_does_not_overwrite_manual_edit(self):
        fallback_summary = "入库时的规则摘要"
        manual_summary = "用户已经手工修改的摘要"
        with main.get_db() as conn:
            conn.execute(
                "UPDATE articles SET summary=? WHERE id=?",
                (manual_summary, self.article_id),
            )
            conn.commit()

        generated_summary = "后台生成的 AI 摘要内容足够长，但不应覆盖用户的手工修改。"
        with patch.object(
            main,
            "generate_ai_summary",
            new=AsyncMock(return_value=generated_summary),
        ):
            asyncio.run(main._generate_and_store_ai_summary(
                self.article_id,
                "执行异议测试资料",
                self.article_text,
                fallback_summary,
            ))

        with main.get_db() as conn:
            stored_summary = conn.execute(
                "SELECT summary FROM articles WHERE id=?", (self.article_id,)
            ).fetchone()[0]
        self.assertEqual(stored_summary, manual_summary)

    def summary_response(self, name="王明", kind="person", evidence="本文由示例大学王明教授撰写"):
        payload = {
            "summary": "本篇讨论合同履行争议的审查要点和相关举证要求。\n\n1. **基本规则**：结合交易背景及约定，核对履行的时间、地点与凭据。",
            "author": {"name": name, "kind": kind, "evidence": evidence},
        }
        return {"choices": [{"message": {"content": json.dumps(payload)}, "finish_reason": "stop"}]}, "test"

    def test_same_summary_request_promotes_imported_profile_and_preserves_source(self):
        page = {"title": "某合同实务分析", "content": "<p>本文由示例大学王明教授撰写</p><p>" + self.article_text * 5 + "</p>",
                "author": "实务研究号", "account": "实务研究号"}
        with patch.object(main, "fetch_weixin_article_async", new=AsyncMock(return_value=page)), \
                patch.object(main, "_call_ai_with_fallback", new=AsyncMock(return_value=self.summary_response())) as ai:
            response = self.client.post("/api/submit/url", json={
                "url": "https://mp.weixin.qq.com/s/example", "source": "测试来源",
            })
        self.assertEqual(response.status_code, 200, response.text)
        ai.assert_awaited_once()
        self.assertIn('"author"', ai.await_args.args[1][-1]["content"])
        article_id = response.json()["id"]
        article = self.client.get(f"/api/articles/{article_id}").json()
        self.assertEqual(article["tags"], ["作者:王明", "来源:测试来源"])
        self.assertEqual(article["content"], page["content"])
        self.assertTrue(article["summary"].startswith("本篇讨论"))
        self.assertNotIn("author", article["summary"])
        self.assertEqual(self.client.get(f"/api/articles/{article_id}/summary").json(),
                         {"summary": article["summary"], "author": "王明"})
        self.assertIn({"author": "王明", "count": 1}, self.client.get("/api/authors").json())
        self.assertEqual(self.client.get("/api/articles?author=王明").json()["total"], 1)

    def test_regenerate_fills_old_unknown_but_respects_human_author_and_other_edits(self):
        path = f"/api/articles/{self.article_id}"
        with main.get_db() as conn:
            conn.execute("UPDATE articles SET content=?,tags=? WHERE id=?", (
                self.article_text * 4 + "\n本文由示例大学王明教授撰写",
                json.dumps(["作者:未知？", "保留标签"]), self.article_id))
        with patch.object(main, "_call_ai_with_fallback", new=AsyncMock(return_value=self.summary_response())):
            result = self.client.post(path + "/summary/regenerate")
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()["author"], "王明")
            self.assertEqual(self.client.get(path).json()["tags"], ["作者:王明", "保留标签"])
            self.client.put(path + "/author", data={"author": "手工署名"}).raise_for_status()
            self.assertEqual(self.client.post(path + "/summary/regenerate").json()["author"], "手工署名")

        async def concurrent_edit(*args, **kwargs):
            with main.get_db() as conn:
                conn.execute("UPDATE articles SET tags=? WHERE id=?",
                             (json.dumps(["新标签", "作者:用户修改"]), self.article_id))
            return self.summary_response()

        with main.get_db() as conn:
            conn.execute("UPDATE articles SET tags='[]' WHERE id=?", (self.article_id,))
        with patch.object(main, "_call_ai_with_fallback", side_effect=concurrent_edit):
            self.assertEqual(self.client.post(path + "/summary/regenerate").json()["author"], "用户修改")
        self.assertEqual(self.client.get(path).json()["tags"], ["新标签", "作者:用户修改"])

    def test_author_and_summary_reject_stale_body(self):
        with main.get_db() as conn:
            conn.execute("UPDATE articles SET content=? WHERE id=?",
                         (self.article_text * 4 + "\n本文由示例大学王明教授撰写", self.article_id))

        async def edit_body(*args, **kwargs):
            with main.get_db() as conn:
                conn.execute("UPDATE articles SET content='新的文章内容' WHERE id=?", (self.article_id,))
            return self.summary_response()

        with patch.object(main, "_call_ai_with_fallback", side_effect=edit_body):
            response = self.client.post(f"/api/articles/{self.article_id}/summary/regenerate")
        self.assertEqual(response.status_code, 409)
        with main.get_db() as conn:
            row = conn.execute("SELECT summary,tags FROM articles WHERE id=?", (self.article_id,)).fetchone()
        self.assertEqual(tuple(row), ("执行异议之诉规则", "[]"))

    def test_author_directory_matches_full_tag_while_search_finds_each_coauthor(self):
        for author in ("未知", "未知？", "王明", "王明、李平"):
            main.save_article("测试署名", "示例内容" + author, "", [], "file", tags=["作者:" + author])
        for author in ("未知", "王明"):
            filtered = self.client.get("/api/articles", params={"author": author}).json()
            self.assertEqual([item["tags"] for item in filtered["articles"]], [["作者:" + author]])
            self.assertEqual(main.get_articles_list_internal({"author": author})["total"], 1)
        for name, count in (("王明", 2), ("李平", 1)):
            search = self.client.get("/api/articles", params={"q": name, "search_scope": "author"}).json()
            self.assertEqual(search["total"], count)

    def test_manual_confirmation_of_automatic_account_prevents_replacement(self):
        text = self.article_text * 4 + "\n本文由示例大学王明教授撰写"
        url = "https://mp.weixin.qq.com/s/test"
        profile = main.article_authors.identify_author("讨论", text, url, account="实务研究号")
        added = main.save_article("讨论", text, "", [], "url", source_url=url, auto_author=profile)
        path = f"/api/articles/{added}"
        self.client.put(path + "/author", data={"author": profile.name}).raise_for_status()
        with patch.object(main, "_call_ai_with_fallback", new=AsyncMock(return_value=self.summary_response())):
            result = self.client.post(path + "/summary/regenerate")
        self.assertEqual(result.json()["author"], "实务研究号")

    def test_knowledge_first_batch_uses_footer_and_keeps_claims_separate(self):
        jobs, job, ai, answers = self.extraction_fixture()
        # A long article has its signature outside the first extraction batch.
        footer = "本资料由示例市司法局发布"
        with main.get_db() as conn:
            html = conn.execute("SELECT content FROM articles WHERE id=?", (self.article_id,)).fetchone()[0]
            html += "<p>" + footer + "</p>"
            conn.execute("UPDATE articles SET content=?,tags=? WHERE id=?",
                         (html, json.dumps(["来源:测试", "作者:未知"]), self.article_id))
            main.rebuild_article_paragraphs(conn, self.article_id, html)
        job, _ = jobs.enqueue(self.article_id, "manual", force=True)
        data = json.loads(answers[0][0])
        data["author"] = {"kind": "institution", "name": "示例市司法局", "evidence": footer}
        ai.side_effect = [(json.dumps(data), "", "test"), answers[1]]
        with patch("backend.knowledge_jobs.split_paragraph_batches",
                   lambda rows: [[dict(rows[0])], [dict(r) for r in rows[1:]]]):
            asyncio.run(jobs._run_extraction(job))
        self.assertEqual(ai.await_count, 2)
        first, second = [call.args[1][-1]["content"] for call in ai.await_args_list]
        self.assertIn(footer, first)
        self.assertIn('"author"', first)
        self.assertNotIn('"author"', second)
        result = self.client.get(f"/api/articles/{self.article_id}/knowledge").json()
        self.assertEqual(result["job"]["status"], "completed", result["job"])
        self.assertEqual(result["author"], "示例市司法局")
        self.assertEqual(len(result["claims"]), 2)
        self.assertEqual(self.client.get(f"/api/articles/{self.article_id}").json()["tags"],
                         ["作者:示例市司法局", "来源:测试"])

    def test_ai_summary_quality_check_rejects_repeated_markdown_noise(self):
        broken = (
            "## 核心结论\n建设工程竣工验收合格后，发包人主张质量问题应当举证。\n"
            + "\n".join(["1", "**", "`", "1", "”", "1"] * 12)
        )
        self.assertIsNone(main._clean_ai_summary(broken))

    def test_ai_summary_quality_check_accepts_normal_markdown(self):
        summary = """## 核心结论

建设工程竣工验收合格后，发包人仍可主张质量责任，但应对质量缺陷、损失及因果关系承担举证责任。

1. **验收证明力**：竣工验收合格对验收时的工程质量具有较强证明力。
2. **举证责任**：发包人应提交能够证明施工原因的有效证据。
3. **因果关系**：房屋已装修或使用时，还需排除第三人行为等其他原因。"""
        self.assertEqual(main._clean_ai_summary(summary), summary)

    def test_ai_summary_uses_current_purpose_model_through_shared_caller(self):
        summary = """短文的核心裁判规则应当根据权利义务与决定性理由准确提炼。

1. **适用条件**：当事人具备法定要件时，可以依法提出相应请求。
2. **法律后果**：法院应结合证据与具体事实判断请求能否成立。"""
        response = {
            "choices": [{
                "message": {"content": summary},
                "finish_reason": "stop",
            }],
        }
        with patch.object(
            main.ai_config_module,
            "effective_purpose_model",
            return_value="opencode:deepseek-flash",
        ), patch.object(
            main,
            "_call_ai_with_fallback",
            new=AsyncMock(return_value=(response, "opencode:deepseek-flash")),
        ) as call_mock:
            generated = asyncio.run(main.generate_ai_summary("短文标题", "这是用于生成摘要的法律文章正文。" * 20))

        self.assertEqual(generated, summary)
        self.assertEqual(call_mock.await_args.args[0], "opencode:deepseek-flash")
        self.assertEqual(call_mock.await_args.kwargs["max_tokens"], 1200)

    def test_ai_summary_quality_check_rejects_prompt_echo(self):
        leaked = """摘要
西部陆海新通道典型案例突出涉外法律适用与运输规则。

user
请为以下法律文章生成简洁、专业的 Markdown 摘要。
【文章标题】最高人民法院发布典型案例
【正文节选】人民法院依法审理各类案件，不断优化制度机制。"""
        self.assertIsNone(main._clean_ai_summary(leaked))

    def test_ai_summary_quality_check_rejects_truncated_list(self):
        truncated = (
            "最高人民法院发布典型案例，明确涉外合同的法律适用与运输责任规则。\n\n"
            "1. **准据法区分适用**：主合同与保证合同约定不同准据法时，依各自约定"
        )
        self.assertIsNone(main._clean_ai_summary(truncated))

    def test_summary_source_excerpt_keeps_each_case_in_long_collection(self):
        content = "发布说明\n" + "背景" * 1000
        for number in ("一", "二", "三", "四"):
            content += f"\n案例{number} 标题\n" + f"案例{number}核心裁判规则。" * 1000
        excerpt = main._summary_source_excerpt(content, max_chars=8000)
        for number in ("一", "二", "三", "四"):
            self.assertIn(f"案例{number}核心裁判规则", excerpt)

    def test_ai_summary_quality_check_accepts_single_rule_article(self):
        summary = (
            "本文回答了竣工验收后质量索赔的举证责任问题。\n\n"
            "1. **举证责任**：发包人应证明质量缺陷、施工原因与损失之间的因果关系。"
        )
        self.assertEqual(main._clean_ai_summary(summary), summary)

    def test_merge_and_unmerge_are_reversible_and_audited(self):
        with main.get_db() as conn:
            row = conn.execute("SELECT * FROM knowledge_claims WHERE id=?", (self.claim_id,)).fetchone()
            now = "2026-01-01T00:00:00"
            cur = conn.execute(
                """INSERT INTO knowledge_claims
                   (statement,normalized_statement,claim_type,review_status,created_at,updated_at)
                   VALUES (?,?,?,?,?,?)""",
                ("另一条执行异议结论用于合并测试。", lk.normalize_text("另一条执行异议结论用于合并测试。"), "rule", "pending", now, now),
            )
            target_id = cur.lastrowid
            issue_id = conn.execute("SELECT issue_id FROM knowledge_claim_issues WHERE claim_id=?", (self.claim_id,)).fetchone()[0]
            conn.execute("INSERT INTO knowledge_claim_issues VALUES (?,?,1)", (target_id, issue_id))
            conn.commit()

        merged = self.client.post(
            f"/api/legal-knowledge/claims/{self.claim_id}/merge", json={"target_id": target_id}
        )
        self.assertEqual(merged.status_code, 200, merged.text)
        self.assertEqual(merged.json()["claim"]["review_status"], "merged")
        unmerged = self.client.post(
            f"/api/legal-knowledge/claims/{self.claim_id}/merge", json={"undo": True}
        )
        self.assertEqual(unmerged.status_code, 200, unmerged.text)
        self.assertEqual(unmerged.json()["claim"]["review_status"], "pending")
        with main.get_db() as conn:
            actions = [row[0] for row in conn.execute(
                "SELECT action FROM knowledge_audit_logs WHERE object_type='claim' AND object_id=? ORDER BY id",
                (self.claim_id,),
            ).fetchall()]
        self.assertEqual(actions[-2:], ["merge", "unmerge"])

    def test_issue_merge_consolidates_exact_claims_and_undo_restores_links(self):
        with main.get_db() as conn:
            source_issue_id = conn.execute(
                "SELECT issue_id FROM knowledge_claim_issues WHERE claim_id=?", (self.claim_id,)
            ).fetchone()[0]
            source_claim = conn.execute(
                "SELECT * FROM knowledge_claims WHERE id=?", (self.claim_id,)
            ).fetchone()
            now = "2026-01-01T00:00:00"
            target_issue_id = conn.execute(
                """INSERT INTO knowledge_issues
                   (title,normalized_title,domain,status,created_at,updated_at)
                   VALUES (?,?,?,'active',?,?)""",
                (
                    "案外人排除执行的条件", lk.normalize_text("案外人排除执行的条件"),
                    "执行异议", now, now,
                ),
            ).lastrowid
            target_claim_id = conn.execute(
                """INSERT INTO knowledge_claims
                   (statement,normalized_statement,claim_type,review_status,created_at,updated_at)
                   VALUES (?,?,?,?,?,?)""",
                (
                    source_claim["statement"], source_claim["normalized_statement"], "rule",
                    "approved", now, now,
                ),
            ).lastrowid
            conn.execute(
                "INSERT INTO knowledge_claim_issues(claim_id,issue_id,is_primary) VALUES (?,?,1)",
                (target_claim_id, target_issue_id),
            )
            distinct_claim_id = conn.execute(
                """INSERT INTO knowledge_claims
                   (statement,normalized_statement,claim_type,review_status,created_at,updated_at)
                   VALUES (?,?,?,?,?,?)""",
                (
                    "案外人应当在法定期限内提出执行异议。",
                    lk.normalize_text("案外人应当在法定期限内提出执行异议。"),
                    "procedure", "pending", now, now,
                ),
            ).lastrowid
            conn.execute(
                "INSERT INTO knowledge_claim_issues(claim_id,issue_id,is_primary) VALUES (?,?,1)",
                (distinct_claim_id, source_issue_id),
            )
            conn.commit()

        merged = self.client.post(
            f"/api/legal-knowledge/issues/{source_issue_id}/merge",
            json={"target_id": target_issue_id},
        )
        self.assertEqual(merged.status_code, 200, merged.text)
        detail = self.client.get(f"/api/legal-knowledge/issues/{target_issue_id}").json()
        self.assertEqual({row["id"] for row in detail["claims"]}, {target_claim_id, distinct_claim_id})
        self.assertGreaterEqual(
            len(self.client.get(f"/api/legal-knowledge/claims/{target_claim_id}").json()["evidence"]),
            1,
        )
        all_claims = self.client.get(
            "/api/legal-knowledge/claims?status=all&domain=执行异议&limit=100"
        ).json()["claims"]
        self.assertNotIn(self.claim_id, {row["id"] for row in all_claims})
        with main.get_db() as conn:
            self.assertEqual(
                conn.execute(
                    "SELECT review_status FROM knowledge_claims WHERE id=?", (self.claim_id,)
                ).fetchone()[0],
                "merged",
            )
            self.assertTrue(conn.execute(
                "SELECT 1 FROM knowledge_claim_issues WHERE claim_id=? AND issue_id=?",
                (distinct_claim_id, target_issue_id),
            ).fetchone())

        undone = self.client.post(
            f"/api/legal-knowledge/issues/{source_issue_id}/merge", json={"undo": True}
        )
        self.assertEqual(undone.status_code, 200, undone.text)
        with main.get_db() as conn:
            self.assertEqual(
                conn.execute(
                    "SELECT review_status FROM knowledge_claims WHERE id=?", (self.claim_id,)
                ).fetchone()[0],
                "pending",
            )
            self.assertFalse(conn.execute(
                "SELECT 1 FROM knowledge_claim_issues WHERE claim_id=? AND issue_id=?",
                (distinct_claim_id, target_issue_id),
            ).fetchone())

    def test_cancel_stops_only_queued_extractions_and_keeps_running_one(self):
        with main.get_db() as conn:
            conn.execute(
                "UPDATE knowledge_extraction_jobs SET status='running' WHERE article_id=?",
                (self.article_id,),
            )
            conn.execute(
                """INSERT INTO knowledge_extraction_jobs
                   (article_id,content_hash,trigger_type,status,created_at,updated_at)
                   VALUES (?,?,?,?,?,?)""",
                (self.article_id, "another-version", "library_batch", "queued",
                 "2026-01-01T00:00:00", "2026-01-01T00:00:00"),
            )
            conn.commit()

        response = self.client.post("/api/legal-knowledge/extractions/cancel")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["cancelled_count"], 1)
        self.assertEqual(response.json()["running_count"], 1)
        with main.get_db() as conn:
            statuses = [row[0] for row in conn.execute(
                "SELECT status FROM knowledge_extraction_jobs ORDER BY id"
            ).fetchall()]
        self.assertEqual(statuses, ["running", "cancelled"])

    def test_selected_running_article_can_be_stopped(self):
        with main.get_db() as conn:
            conn.execute(
                "UPDATE knowledge_extraction_jobs SET status='running' WHERE article_id=?",
                (self.article_id,),
            )
            conn.commit()
        response = self.client.post(
            "/api/legal-knowledge/extractions/stop", json={"article_ids": [self.article_id]}
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["running_stopped"], 1)
        with main.get_db() as conn:
            status = conn.execute(
                "SELECT status FROM knowledge_extraction_jobs WHERE article_id=? ORDER BY id DESC LIMIT 1",
                (self.article_id,),
            ).fetchone()[0]
        self.assertEqual(status, "cancelled")

    def test_skipped_article_stays_out_of_batch_until_resumed(self):
        skipped = self.client.post(
            "/api/legal-knowledge/extractions/skip", json={"article_ids": [self.article_id]}
        )
        self.assertEqual(skipped.status_code, 200, skipped.text)
        batch = self.client.post(
            "/api/legal-knowledge/extractions/batch", json={"force": False, "domain": ""}
        )
        self.assertEqual(batch.status_code, 200, batch.text)
        self.assertEqual(batch.json()["candidate_count"], 0)

        resumed = self.client.post(
            "/api/legal-knowledge/extractions/resume", json={"article_ids": [self.article_id]}
        )
        self.assertEqual(resumed.status_code, 200, resumed.text)
        with main.get_db() as conn:
            self.assertEqual(lk.knowledge_candidate_ids(conn), [self.article_id])

    def test_category_filter_and_merge_suggestion_review(self):
        with main.get_db() as conn:
            issue_id = conn.execute("SELECT id FROM knowledge_issues").fetchone()[0]
            now = "2026-01-01T00:00:00"
            cur = conn.execute(
                """INSERT INTO knowledge_issues
                   (title,normalized_title,domain,status,created_at,updated_at)
                   VALUES (?,?,?,'active',?,?)""",
                (
                    "案外人执行异议的提出条件", lk.normalize_text("案外人执行异议的提出条件"),
                    "执行异议", now, now,
                ),
            )
            target_id = cur.lastrowid
            paths = lk.save_category_taxonomy(conn, "执行异议", [{
                "name": "异议程序", "children": [{"name": "提出与受理"}],
            }])
            category_id = paths[("异议程序", "提出与受理")]
            for value in (issue_id, target_id):
                conn.execute(
                    """INSERT INTO knowledge_issue_categories
                       (issue_id,category_id,confidence,assignment_source,reviewed,created_at,updated_at)
                       VALUES (?,?,.9,'ai',0,?,?)""", (value, category_id, now, now),
                )
            conn.execute(
                """INSERT INTO knowledge_issue_merge_suggestions
                   (source_issue_id,target_issue_id,recommended_title,similarity,reason,source,status,
                    model,created_at,updated_at)
                   VALUES (?,?,?,.9,'测试建议','ai','pending','test',?,?)""",
                (issue_id, target_id, "案外人执行异议的提出条件", now, now),
            )
            suggestion_id = conn.execute(
                "SELECT id FROM knowledge_issue_merge_suggestions"
            ).fetchone()[0]
            conn.commit()

        listing = self.client.get(
            f"/api/legal-knowledge/issues?domain=执行异议&category_id={category_id}"
        )
        self.assertEqual(listing.status_code, 200, listing.text)
        self.assertEqual(len(listing.json()["issues"]), 2)
        accepted = self.client.post(
            f"/api/legal-knowledge/merge-suggestions/{suggestion_id}/review",
            json={"action": "accept"},
        )
        self.assertEqual(accepted.status_code, 200, accepted.text)
        with main.get_db() as conn:
            self.assertEqual(
                conn.execute("SELECT status FROM knowledge_issues WHERE id=?", (issue_id,)).fetchone()[0],
                "merged",
            )
            self.assertEqual(
                conn.execute(
                    "SELECT status FROM knowledge_issue_merge_suggestions WHERE id=?", (suggestion_id,)
                ).fetchone()[0],
                "accepted",
            )

    def test_knowledge_center_search_home_and_learning_schedule(self):
        pending_home = self.client.get("/api/legal-knowledge/home")
        self.assertEqual(pending_home.status_code, 200, pending_home.text)
        self.assertEqual(pending_home.json()["stats"]["approved"], 0)

        approved = self.client.post(
            f"/api/legal-knowledge/claims/{self.claim_id}/review",
            json={"action": "approve", "note": "已核验"},
        )
        self.assertEqual(approved.status_code, 200, approved.text)
        search = self.client.get("/api/legal-knowledge/search?q=案外人排除强制执行")
        self.assertEqual(search.status_code, 200, search.text)
        self.assertEqual([item["id"] for item in search.json()["results"]], [self.claim_id])

        favorite = self.client.put(
            f"/api/legal-knowledge/claims/{self.claim_id}/personal-state",
            json={"is_favorite": True},
        )
        self.assertEqual(favorite.status_code, 200, favorite.text)
        home = self.client.get("/api/legal-knowledge/home")
        self.assertEqual(home.status_code, 200, home.text)
        self.assertEqual(home.json()["stats"]["approved"], 1)
        self.assertEqual(home.json()["favorites"][0]["id"], self.claim_id)

        review = self.client.get("/api/legal-knowledge/review/queue")
        self.assertEqual(review.status_code, 200, review.text)
        self.assertEqual(review.json()["cards"][0]["id"], self.claim_id)
        graded = self.client.post(
            f"/api/legal-knowledge/review/{self.claim_id}",
            json={"grade": "mastered"},
        )
        self.assertEqual(graded.status_code, 200, graded.text)
        self.assertEqual(graded.json()["learning"]["interval_days"], 7)

    def test_search_requires_text_match_even_with_case_and_favorite_boost(self):
        self.client.post(f"/api/legal-knowledge/claims/{self.claim_id}/review", json={"action": "approve"})
        self.client.put(
            f"/api/legal-knowledge/claims/{self.claim_id}/personal-state",
            json={"is_favorite": True},
        )
        with main.get_db() as conn:
            conn.execute(
                """INSERT INTO case_manager_cases
                   (title,case_type,memo,created_at,updated_at) VALUES (?,?,?,?,?)""",
                ("执行异议测试案件", "执行异议", "案外人排除执行", "2026-01-01", "2026-01-01"),
            )
            case_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
            conn.commit()
        response = self.client.get(
            "/api/legal-knowledge/search", params={"q": "婚姻", "case_id": case_id}
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["total"], 0)
        self.assertEqual(response.json()["results"], [])

    def test_reextraction_reuses_identical_claim_from_same_article(self):
        with main.get_db() as conn:
            job_id, _ = lk.create_extraction_job(conn, self.article_id, force=True)
            payload = {"claims": [{
                "issue_title": "案外人何时可以排除强制执行",
                "statement": "案外人享有足以排除强制执行的民事权益时可以提起执行异议之诉。",
                "claim_type": "rule", "confidence": 0.95,
                "evidence": [{"paragraph_index": 1, "stance": "supports",
                              "quote": "享有足以排除强制执行的民事权益"}],
            }]}
            created, warnings = lk.save_extraction_batch(
                conn, job_id, self.article_id, payload, "test-model"
            )
            self.assertEqual(created, 0, warnings)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM knowledge_claims").fetchone()[0], 1)

    def test_search_collapses_exact_duplicates_paginates_and_excludes_expired(self):
        self.client.post(f"/api/legal-knowledge/claims/{self.claim_id}/review", json={"action": "approve"})
        with main.get_db() as conn:
            claim = conn.execute(
                "SELECT * FROM knowledge_claims WHERE id=?", (self.claim_id,)
            ).fetchone()
            issue_id = conn.execute(
                "SELECT issue_id FROM knowledge_claim_issues WHERE claim_id=?", (self.claim_id,)
            ).fetchone()[0]
            duplicate = conn.execute(
                """INSERT INTO knowledge_claims
                   (statement,normalized_statement,claim_type,conditions_text,exceptions_text,
                    review_status,created_at,updated_at)
                   VALUES (?,?,?,?,?,'approved',?,?)""",
                (claim["statement"], claim["normalized_statement"], claim["claim_type"],
                 claim["conditions_text"], claim["exceptions_text"], "2026-01-01", "2026-01-02"),
            ).lastrowid
            conn.execute(
                "INSERT INTO knowledge_claim_issues(claim_id,issue_id,is_primary) VALUES (?,?,1)",
                (duplicate, issue_id),
            )
            conn.execute(
                """INSERT INTO knowledge_claim_evidence
                   (claim_id,article_id,paragraph_index,quote,verified,created_at)
                   VALUES (?,?,?,?,1,?)""",
                (duplicate, self.article_id, 1, self.article_text, "2026-01-02"),
            )
            second = conn.execute(
                """INSERT INTO knowledge_claims
                   (statement,normalized_statement,review_status,created_at,updated_at)
                   VALUES (?,?,'approved',?,?)""",
                ("案外人可以申请法院排除执行。", "案外人可以申请法院排除执行", "2026-01-01", "2026-01-03"),
            ).lastrowid
            conn.execute(
                "INSERT INTO knowledge_claim_issues(claim_id,issue_id,is_primary) VALUES (?,?,1)",
                (second, issue_id),
            )
            conn.execute(
                """INSERT INTO knowledge_claim_evidence
                   (claim_id,article_id,paragraph_index,quote,verified,created_at)
                   VALUES (?,?,?,?,1,?)""",
                (second, self.article_id, 1, self.article_text, "2026-01-03"),
            )
            conn.commit()
        first = self.client.get("/api/legal-knowledge/search", params={"q": "案外人", "limit": 1}).json()
        self.assertEqual(first["total"], 2)
        self.assertEqual(len(first["results"]), 1)
        next_page = self.client.get(
            "/api/legal-knowledge/search", params={"q": "案外人", "limit": 1, "offset": 1}
        ).json()
        self.assertEqual(next_page["total"], 2)
        self.assertNotEqual(first["results"][0]["id"], next_page["results"][0]["id"])
        with main.get_db() as conn:
            conn.execute("UPDATE knowledge_claims SET valid_to='2020-01-01' WHERE id=?", (second,))
            conn.commit()
        current = self.client.get("/api/legal-knowledge/search", params={"q": "案外人"}).json()
        self.assertEqual(current["total"], 1)
        self.assertIn(current["results"][0]["id"], {self.claim_id, duplicate})
        blocked = self.client.post(
            f"/api/legal-knowledge/claims/{second}/use", json={"action": "copy"}
        )
        self.assertEqual(blocked.status_code, 400)

    def test_adding_claim_to_case_refreshes_existing_memo(self):
        self.client.post(f"/api/legal-knowledge/claims/{self.claim_id}/review", json={"action": "approve"})
        with main.get_db() as conn:
            conn.execute(
                """INSERT INTO case_manager_cases
                   (title,case_type,memo,created_at,updated_at) VALUES (?,?,?,?,?)""",
                ("执行异议测试案件", "执行异议", "", "2026-01-01", "2026-01-01"),
            )
            case_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
            conn.commit()
        url = f"/api/legal-knowledge/claims/{self.claim_id}/use"
        first = self.client.post(url, json={"action": "add_to_case", "case_id": case_id})
        self.assertEqual(first.status_code, 200, first.text)
        memo_id = first.json()["memo_id"]
        revised = "案外人有充分民事权益时，可以提起执行异议之诉。"
        update = self.client.put(
            f"/api/legal-knowledge/claims/{self.claim_id}", json={"statement": revised}
        )
        self.assertEqual(update.status_code, 200, update.text)
        again = self.client.post(url, json={"action": "add_to_case", "case_id": case_id})
        self.assertEqual(again.status_code, 200, again.text)
        self.assertEqual(again.json()["memo_id"], memo_id)
        with main.get_db() as conn:
            content = conn.execute(
                "SELECT content FROM research_case_memo_entries WHERE id=?", (memo_id,)
            ).fetchone()[0]
        self.assertIn(revised, content)

    def test_review_queue_accepts_multiple_domains(self):
        approved = self.client.post(
            f"/api/legal-knowledge/claims/{self.claim_id}/review",
            json={"action": "approve"},
        )
        self.assertEqual(approved.status_code, 200, approved.text)
        now = "2026-01-01T00:00:00"
        with main.get_db() as conn:
            issue_cursor = conn.execute(
                """INSERT INTO knowledge_issues
                   (title,normalized_title,domain,status,created_at,updated_at)
                   VALUES (?,?,?,'active',?,?)""",
                ("股东责任范围", lk.normalize_text("股东责任范围"), "公司法", now, now),
            )
            issue_id = int(issue_cursor.lastrowid)
            claim_cursor = conn.execute(
                """INSERT INTO knowledge_claims
                   (statement,normalized_statement,claim_type,review_status,confidence,created_at,updated_at)
                   VALUES (?,?,?,'approved',?,?,?)""",
                (
                    "股东不得滥用公司法人独立地位损害债权人利益。",
                    lk.normalize_text("股东不得滥用公司法人独立地位损害债权人利益。"),
                    "rule", 0.95, now, now,
                ),
            )
            other_claim_id = int(claim_cursor.lastrowid)
            conn.execute(
                "INSERT INTO knowledge_claim_issues(claim_id,issue_id,is_primary) VALUES (?,?,1)",
                (other_claim_id, issue_id),
            )
            conn.execute(
                """INSERT INTO knowledge_claim_evidence
                   (claim_id,article_id,paragraph_index,stance,quote,source_hash,verified,created_at)
                   VALUES (?,?,?,?,?,?,1,?)""",
                (other_claim_id, self.article_id, 1, "supports", self.article_text, "test-hash", now),
            )
            conn.commit()

        execution_only = self.client.get(
            "/api/legal-knowledge/review/queue?domains=%E6%89%A7%E8%A1%8C%E5%BC%82%E8%AE%AE&limit=8"
        )
        self.assertEqual(execution_only.status_code, 200, execution_only.text)
        self.assertEqual([item["id"] for item in execution_only.json()["cards"]], [self.claim_id])

        multi_domain = self.client.get(
            "/api/legal-knowledge/review/queue?domains=%E5%85%AC%E5%8F%B8%E6%B3%95&domains=%E6%89%A7%E8%A1%8C%E5%BC%82%E8%AE%AE&limit=8"
        )
        self.assertEqual(multi_domain.status_code, 200, multi_domain.text)
        self.assertEqual(
            {item["id"] for item in multi_domain.json()["cards"]},
            {self.claim_id, other_claim_id},
        )
        self.assertEqual(multi_domain.json()["domains"], ["公司法", "执行异议"])

    def test_knowledge_center_add_to_case_is_idempotent(self):
        self.client.post(
            f"/api/legal-knowledge/claims/{self.claim_id}/review",
            json={"action": "approve", "note": "已核验"},
        )
        with main.get_db() as conn:
            now = "2026-01-01T00:00:00"
            cur = conn.execute(
                """INSERT INTO case_manager_cases
                   (title,case_type,memo,created_at,updated_at) VALUES (?,?,?,?,?)""",
                ("知识中心测试案件", "建设工程", "执行异议争点", now, now),
            )
            case_id = int(cur.lastrowid)
            conn.commit()

        first = self.client.post(
            f"/api/legal-knowledge/claims/{self.claim_id}/use",
            json={"action": "add_to_case", "case_id": case_id},
        )
        second = self.client.post(
            f"/api/legal-knowledge/claims/{self.claim_id}/use",
            json={"action": "add_to_case", "case_id": case_id},
        )
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(second.status_code, 200, second.text)
        self.assertEqual(first.json()["memo_id"], second.json()["memo_id"])
        with main.get_db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM research_case_memo_entries").fetchone()[0], 1)

    def test_case_related_recommendations_keep_legal_context_separate(self):
        """案件类型相同的宽泛词不能把行政语境的结论混入执行案件。"""
        with main.get_db() as conn:
            article_text = "行政机关没有强制执行权时，应当申请人民法院强制执行。"
            cur = conn.execute(
                """INSERT INTO articles
                   (title,content,summary,domains,source_type,source_hash,created_at,tags)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (
                    "行政强制执行测试资料", article_text, "行政机关申请法院执行",
                    json.dumps(["行政法"], ensure_ascii=False), "file", "admin-context-hash",
                    "2026-01-01T00:00:00", "[]",
                ),
            )
            article_id = cur.lastrowid
            main.rebuild_article_paragraphs(conn, article_id, article_text)
            job_id, _ = lk.create_extraction_job(conn, article_id, force=True)
            lk.save_extraction_batch(conn, job_id, article_id, {
                "claims": [{
                    "issue_title": "行政机关申请法院强制执行的条件",
                    "statement": "没有强制执行权的行政机关应当申请人民法院强制执行。",
                    "claim_type": "rule", "confidence": 0.95,
                    "evidence": [{"paragraph_index": 1, "stance": "supports", "quote": article_text}],
                }],
            }, "test-model")
            conn.execute(
                """INSERT INTO case_manager_cases
                   (title,case_type,memo,created_at,updated_at) VALUES (?,?,?,?,?)""",
                ("示七某与李四执行案", "强制执行", "申请恢复执行并拍卖案涉房产。", "2026-01-01", "2026-01-01"),
            )
            case_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
            conn.commit()
            admin_claim_id = int(conn.execute(
                "SELECT c.id FROM knowledge_claims c JOIN knowledge_claim_issues ci ON ci.claim_id=c.id JOIN knowledge_issues i ON i.id=ci.issue_id WHERE i.title=?",
                ("行政机关申请法院强制执行的条件",),
            ).fetchone()[0])
        self.client.post(f"/api/legal-knowledge/claims/{self.claim_id}/review", json={"action": "approve"})
        self.client.post(f"/api/legal-knowledge/claims/{admin_claim_id}/review", json={"action": "approve"})
        response = self.client.get(f"/api/legal-knowledge/home?case_id={case_id}")
        self.assertEqual(response.status_code, 200, response.text)
        related = response.json()["case_related"]
        self.assertIn(self.claim_id, {item["id"] for item in related})
        self.assertNotIn(admin_claim_id, {item["id"] for item in related})
        self.assertTrue(all(item["case_match_score"] >= 22 for item in related))

    def test_starred_feature_is_not_exposed(self):
        detail = self.client.get(f"/api/articles/{self.article_id}")
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertNotIn("starred", detail.json())

        listing = self.client.get("/api/articles?page=1&page_size=5")
        self.assertEqual(listing.status_code, 200, listing.text)
        self.assertTrue(listing.json()["articles"])
        self.assertNotIn("starred", listing.json()["articles"][0])

        stats = self.client.get("/api/stats")
        self.assertEqual(stats.status_code, 200, stats.text)
        self.assertNotIn("starred_count", stats.json())

        openapi_paths = self.client.get("/openapi.json").json()["paths"]
        self.assertNotIn("/api/articles/{article_id}/starred", openapi_paths)
        self.assertNotIn("/api/articles/starred", openapi_paths)


if __name__ == "__main__":
    unittest.main()
