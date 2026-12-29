"""Anonymous fixtures for the two shapes of the read-only ima interfaces."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend import ima_client as ima
from backend import ima_credentials


class ImaClientTests(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=home))
        self.enterContext(patch.dict(os.environ))
        for name in ("IMA_OPENAPI_CLIENTID", "IMA_OPENAPI_APIKEY", "IMA_CLIENT_ID", "IMA_API_KEY"):
            os.environ.pop(name, None)
        self.mode = home / "stella" / "ima-openapi.json"
        self.enterContext(patch.object(ima_credentials, "_mode_path", return_value=self.mode))
        self.vault = {}

        def secret(action, value=None):
            if action == "read":
                return self.vault.copy()
            self.vault.clear()
            if action == "write":
                self.vault.update(value)

        self.secret = self.enterContext(patch.object(ima_credentials, "_secret", side_effect=secret))
        self.config = home / ".config" / "ima"
        self.config.mkdir(parents=True)
        (self.config / "client_id").write_text("demo-client\n")
        (self.config / "api_key").write_text("demo-key\n")
        self.connect = self.enterContext(patch.object(ima.http.client, "HTTPSConnection"))
        self.conn = self.connect.return_value
        self.response = self.conn.getresponse.return_value

    def reply(self, data=None, code=0, status=200):
        self.response.status = status
        self.response.read.return_value = json.dumps({
            "code": code, "data": data, "msg": "provider output demo-key",
        }).encode()

    def checked_error(self, expected, function, *args):
        with self.assertRaises(ima.ImaError) as caught:
            function(*args)
        self.assertEqual(caught.exception.code, expected)
        self.assertNotIn("demo-key", str(caught.exception))

    def test_local_status_no_probe_and_no_cross_account_mixing(self):
        self.assertEqual(ima.status(), {"configured": True, "source": "local"})
        self.secret.assert_not_called()
        first = ima.fingerprint()
        self.assertTrue(first)
        self.assertNotIn("demo-key", first)
        os.environ["IMA_OPENAPI_CLIENTID"] = "override"
        self.assertFalse(ima.status()["configured"])
        self.assertEqual(ima.fingerprint(), "")
        self.checked_error("missing", ima.libraries)
        os.environ["IMA_OPENAPI_APIKEY"] = "a\nb"
        self.assertFalse(ima.status()["configured"])
        os.environ["IMA_OPENAPI_APIKEY"] = "rotated"
        self.assertNotEqual(first, ima.fingerprint())
        self.connect.assert_not_called()
        self.reply({"info_list": []})
        ima.libraries()
        headers = self.conn.request.call_args.args[3]
        self.assertEqual(headers["ima-openapi-clientid"], "override")
        self.assertEqual(headers["ima-openapi-apikey"], "rotated")

    def test_existing_authorization_never_mixes_environment_or_local_halves(self):
        os.environ["IMA_CLIENT_ID"] = "second"
        self.assertEqual(ima.status(), dict(configured=False, source="incomplete"))
        os.environ["IMA_API_KEY"] = "key"
        self.assertEqual(ima.status(), dict(configured=True, source="environment"))
        os.environ["IMA_OPENAPI_APIKEY"] = "override"
        self.assertEqual(ima.status(), dict(configured=False, source="incomplete"))
        for name in ("IMA_CLIENT_ID", "IMA_API_KEY", "IMA_OPENAPI_APIKEY"):
            del os.environ[name]
        (self.config / "api_key").unlink()
        self.assertEqual(ima.status(), dict(configured=False, source="incomplete"))
        (self.config / "client_id").unlink()
        self.assertEqual(ima.status(), dict(configured=False, source="missing"))
        self.checked_error("missing", ima.configure, "auto")
        self.connect.assert_not_called()
        self.secret.assert_not_called()

    def test_account_binding_is_local_to_the_request_and_allows_candidate_validation(self):
        self.reply({"info_list": []})
        with ima.bound_account(ima.fingerprint()):
            ima.libraries()
            self.assertEqual(self.conn.request.call_args.args[3]["ima-openapi-clientid"], "demo-client")
            ima.configure("save", "new-client", "new-key")
            self.assertEqual(self.conn.request.call_args.args[3]["ima-openapi-clientid"], "new-client")
            self.checked_error("changed", ima.search, "book", "书名")
        self.assertEqual(self.conn.request.call_count, 2)
        ima.search("book", "书名")
        self.assertEqual(self.conn.request.call_args.args[3]["ima-openapi-clientid"], "new-client")

    def test_explicit_connection_verifies_once_without_switching_active_credentials(self):
        original = ima.fingerprint()
        self.reply({"info_list": [{"kb_id": "private", "kb_name": "不返回资料名"}]})
        before = []
        updated = ima.configure("save", " manual ", "manual-key", before_save=lambda: before.append(ima.fingerprint()))
        self.assertEqual(before, [original])
        self.assertEqual(updated, {"configured": True, "source": "stella"})
        self.assertEqual(self.vault, {"client_id": "manual", "api_key": "manual-key"})
        self.assertEqual(json.loads(self.mode.read_bytes()), {"mode": "stella"})
        self.conn.request.assert_called_once()
        _, url, body, headers = self.conn.request.call_args.args
        self.assertTrue(url.endswith("/search_knowledge_base"))
        self.assertEqual(json.loads(body), {"query": "", "cursor": "", "limit": 20})
        self.assertEqual(headers["ima-openapi-apikey"], "manual-key")
        self.assertNotEqual(ima.fingerprint(), original)
        self.assertEqual(ima.configure("disconnect"), dict(configured=False, source="disabled"))
        self.assertEqual(ima.fingerprint(), "")
        self.assertEqual(self.vault, {})
        self.assertEqual((self.config / "api_key").read_text(), "demo-key\n")
        self.checked_error("missing", ima.libraries)
        self.conn.request.assert_called_once()
        self.assertEqual(ima.configure("auto"), dict(configured=True, source="local"))
        self.assertEqual(ima.fingerprint(), original)
        self.assertEqual(self.conn.request.call_count, 2)
        self.assertEqual(self.conn.request.call_args.args[3]["ima-openapi-apikey"], "demo-key")

    def test_invalid_keys_revoked_access_and_changed_files_preserve_last_verified_choice(self):
        self.reply({"info_list": []})
        ima.configure("save", "manual", "manual-key")
        saved = ima.fingerprint()
        self.conn.request.reset_mock()
        for value in ("", " ", None, [], "line\nbreak", "x" * 4097):
            self.checked_error("query", ima.configure, "save", "candidate", value)
        self.conn.request.assert_not_called()
        self.reply(status=401)
        self.checked_error("auth", ima.configure, "auto")
        self.checked_error("auth", ima.configure, "save", "bad", "bad")
        self.reply({"unexpected": []})
        self.checked_error("protocol", ima.configure, "save", "bad", "bad")
        self.reply({"info_list": []})
        def deny():
            raise PermissionError

        with self.assertRaises(PermissionError):
            ima.configure("save", "valid", "valid", before_save=deny)
        with self.assertRaises(ima.ImaError) as failure:
            ima.configure("auto", before_save=lambda: (self.config / "api_key").write_text("changed"))
        self.assertEqual(failure.exception.code, "auth")
        self.assertEqual(ima.fingerprint(), saved)
        self.assertEqual(ima.configure("auto"), dict(configured=True, source="local"))
        self.assertFalse(self.vault)

    def test_failed_mode_or_secret_change_retains_active_account(self):
        self.reply({"info_list": []})
        ima.configure("save", "manual", "manual-key")
        saved = ima.fingerprint()
        with patch("backend.workbuddy_connector._atomic_write", side_effect=OSError("demo-key")):
            self.checked_error("storage", ima.configure, "auto")
        self.assertEqual(ima.fingerprint(), saved)
        with patch.object(ima_credentials, "_secret", side_effect=OSError("demo-key")):
            self.checked_error("storage", ima.configure, "disconnect")
        self.assertEqual(ima.fingerprint(), saved)

    def test_storage_failures_never_fall_back_to_plaintext_or_another_credential(self):
        self.reply({"info_list": []})
        with patch("backend.workbuddy_connector._atomic_write", side_effect=OSError("demo-key")):
            self.checked_error("storage", ima.configure, "save", "manual", "demo-key")
        self.assertFalse(self.vault)
        self.assertFalse(self.mode.exists())
        self.secret.side_effect = OSError("demo-key")
        self.checked_error("storage", ima.configure, "save", "manual", "demo-key")
        self.assertFalse(self.mode.exists())
        self.mode.write_text('{"mode":"stella"}')
        self.assertFalse(ima.status()["configured"])
        self.checked_error("missing", ima.libraries)
        self.mode.write_text("{")
        self.assertEqual(ima.status(), dict(configured=False, source="incomplete"))
        self.checked_error("missing", ima.libraries)

    def test_private_fields_omitted_and_cursor_normalized(self):
        self.reply({"info_list": [
            {"kb_id": "a", "kb_name": "同名", "base_type": "共享知识库", "creator": "private"},
            {"id": "b", "name": "同名", "cover_url": "private"},
        ], "next_cursor": 42, "is_end": False})
        result = ima.libraries("同名")
        self.connect.assert_called_once_with("ima.qq.com", timeout=12)
        method, path, data, headers = self.conn.request.call_args.args
        self.assertEqual((method, path), ("POST", "/openapi/wiki/v1/search_knowledge_base"))
        self.assertEqual(json.loads(data), {"query": "同名", "limit": 20, "cursor": ""})
        self.assertEqual(headers["ima-openapi-apikey"], "demo-key")
        self.assertEqual(result["cursor"], "42")
        self.assertTrue(result["more"])
        self.assertNotIn("private", str(result))
        self.assertEqual([x["id"] for x in result["items"]], ["a", "b"])
        self.assertEqual(result["items"][0]["base_type"], "共享知识库")
        self.checked_error("protocol", ima.libraries, "同名", "42")
        self.reply({"info_list": [], "next_cursor": "unused", "is_end": True})
        self.assertEqual(ima.libraries(cursor="42"), {"items": [], "cursor": "", "more": False})

    def test_folder_shapes_and_title_only_hit(self):
        rows = [{"media_id": "x", "title": "甲", "media_type": 99, "parent_folder_id": "k"},
                {"folder_id": "y", "name": "乙", "parent_folder_id": "k"},
                {"media_id": "z", "title": "原件.pdf", "media_type": 1, "parent_folder_id": "k"}]
        self.reply({"knowledge_list": rows, "is_end": True})
        entries = ima.browse("k")["items"]
        self.assertNotIn("folder_id", json.loads(self.conn.request.call_args.args[2]))
        self.assertEqual([x["kind"] for x in entries], ["folder", "folder", "file"])
        self.assertEqual([x["id"] for x in entries], ["x", "y", "z"])
        ima.browse("k", "x", "a1")
        self.assertEqual(json.loads(self.conn.request.call_args.args[2]), {
            "cursor": "a1", "limit": 50, "knowledge_base_id": "k", "folder_id": "x",
        })
        self.reply({"info_list": rows + [{
            "media_id": "child", "parent_folder_id": "x", "media_type": "1",
            "title": "<em>甲</em><增订本>.pdf", "highlight_content": "前 <b>字</b> &amp; 后",
        }]})
        result = ima.search("k", "字")
        self.assertFalse(result["more"])
        self.assertEqual(result["items"][2]["snippet"], "")
        hit = result["items"][3]
        self.assertEqual((hit["parent_folder_id"], hit["media_id"]), ("x", "child"))
        self.assertEqual((hit["title"], hit["snippet"]), ("甲<增订本>.pdf", "前 字 & 后"))

    def test_http_and_business_errors_are_distinct_and_redacted(self):
        for status, code, expected in [
            (401, 200002, "auth"), (200, 200002, "auth"), (200, 220030, "restricted"),
            (200, 110030, "restricted"), (403, 0, "restricted"), (429, 0, "rate_limit"),
            (200, 110021, "rate_limit"), (200, 220021, "quota"), (200, 110001, "service"), (302, 0, "service"),
        ]:
            with self.subTest(status=status, code=code):
                self.reply(code=code, status=status)
                self.checked_error(expected, ima.media, "file1")
        self.conn.request.side_effect = TimeoutError("demo-key")
        self.checked_error("network", ima.libraries)
        self.conn.close.assert_called()

    def test_cross_library_query_expands_abbreviation_and_matches_volume_not_year(self):
        rows = [{"media_id": str(i), "title": title, "media_type": 1} for i, title in enumerate((
            "示例建设工程施工合同司法解释（一）第二版 202104.pdf",
            "示例建设工程施工合同司法解释(二) 理解与适用.pdf",
            "示例建设工程施工合同司法解释（２） 资料.pdf",
            "标题无关.pdf",
        ))]
        rows[-1]["highlight_content"] = "建设工程施工合同司法解释（二）"
        rows.append(dict(rows[1], media_id=20, media_type=99))
        candidates = ima._page({"info_list": rows}, "info_list", ima._entry, "")
        with patch.object(ima, "search", return_value=candidates) as search:
            for query in ("建工 解释 二", "建工解释２", "建设工程司法解释（二）", "建工 解释(2) PDF"):
                with self.subTest(query=query):
                    result = ima.find_titles([{"id": "a"}], query)
                    self.assertEqual({x["id"] for x in result["items"]}, {"1", "2"})
                    search.assert_called_with("a", "建设工程")
            result = ima.find_titles([{"id": "a"}], "建设工程施工合同")
            search.assert_called_with("a", "建设工程施工合同")
            self.assertEqual(len(result["items"]), 3)
            self.assertTrue(all(x["kb_id"] == "a" and not x["snippet"] for x in result["items"]))
        self.connect.assert_not_called()

    def test_title_batch_deduplicates_by_library_and_file_and_reports_partial_results(self):
        def search(kb, term):
            if kb == "inaccessible":
                raise ima.ImaError("临时不可用", "network")
            self.assertEqual(term, "示例")
            first = ima._entry({"media_id": "x", "title": "示例 汇编.pdf"})
            second = ima._entry({"media_id": "y", "title": "旧版示例第一期汇编.pdf"})
            return dict(items=[second, first, first], more=kb == "b")

        with patch.object(ima, "search", side_effect=search) as run:
            batch = [{"id": i} for i in ("a", "a", "inaccessible", "b")]
            result = ima.find_titles(batch, "示例 汇编")
            self.assertEqual(run.call_count, 3)
            self.assertEqual([(item["kb_id"], item["id"]) for item in result["items"]],
                             [("a", "x"), ("b", "x"), ("a", "y"), ("b", "y")])
            self.assertEqual(result["failed"], 1)
            self.assertTrue(result["truncated"])
            self.checked_error("network", ima.find_titles, [batch[2]], "示例")

    def test_title_search_allows_case_name_variants_but_keeps_subject_and_volume(self):
        titles = [
            "示例建设工程施工合同司法解释（一）第二版 202104.pdf",
            "示例建设工程施工合同司法解释（二）理解与适用.pdf",
            "示例建设工程施工合同纠纷司法解释答疑.docx",
            "示例建设工程工程款优先受偿权司法解释（二）.pdf",
            "示例买卖合同纠纷司法解释（二）.pdf",
            "示例建设工程施工合同纠纷案例（二）.pdf",
            "示例建设工程施工合同司法解释（二）汇编.pdf",
        ]

        def search(kb, term):
            return dict(items=[ima._entry({"media_id": str(i), "title": title})
                               for i, title in enumerate(titles) if term in title], more=False)

        with patch.object(ima, "search", side_effect=search) as run:
            for query, expected in (
                ("建工合同纠纷司法解释", {"0", "1", "2", "6"}),
                ("建设工程合同纠纷司法解释", {"0", "1", "2", "6"}),
                ("建设工程施工合同纠纷司法解释", {"0", "1", "2", "6"}),
                ("司法解释 建工 合同纠纷 ２", {"1", "6"}),
                ("建工合同纠纷司解一", {"0"}),
                ("司法解释（二）建工合同纠纷", {"1", "6"}),
                ("司法解释２建工合同纠纷", {"1", "6"}),
                ("建工合同纠纷", {"2", "5"}),
                ("合同纠纷司法解释", {"2", "4"}),
                ("建工合同纠纷司法解释 租赁", set()),
            ):
                with self.subTest(query=query):
                    run.reset_mock()
                    result = ima.find_titles([{"id": "k"}], query)
                    self.assertEqual({x["id"] for x in result["items"]}, expected)
                    self.assertEqual(run.call_count, 1)

    def test_title_batch_rejects_invalid_queries_and_stops_on_permission_or_rate_errors(self):
        libraries = [{"id": str(i)} for i in range(ima.TITLE_BATCH)]
        with patch.object(ima, "search") as run:
            self.checked_error("query", ima.find_titles, libraries, "。—！")
            self.checked_error("query", ima.find_titles, libraries + [{"id": "overflow"}], "资料")
            self.checked_error("cancelled", ima.find_titles, libraries, "示例", lambda: True)
            run.assert_not_called()
            for code in ("missing", "auth", "restricted", "rate_limit", "quota"):
                with self.subTest(code=code):
                    run.reset_mock()
                    run.side_effect = ima.ImaError("暂不可用", code)
                    self.checked_error(code, ima.find_titles, libraries, "示例")
                    self.assertLessEqual(run.call_count, ima._TITLE_WORKERS)

    def test_semantic_title_search_uses_one_subject_query_and_only_embeds_titles(self):
        query = "工程款能否优先拿到"
        titles = ["承包人工程款优先受偿权.pdf", query, "其他内容.docx", "未命中的文件.pdf"]
        files = [ima._entry(dict(media_id=f"id-{i}", title=t, highlight_content="正文不可用于匹配"))
                 for i, t in enumerate(titles)]
        page = dict(items=files + [files[0], dict(files[0], kind="folder", id="folder")], more=False)
        vectors = [[1, 0], [0, 1], [0.65, 0.76], [0.65, 0.76], [-1, 0]]
        with patch.object(ima, "search", return_value=page) as search, \
             patch("backend.case_embeddings.local_embeddings", return_value=vectors) as encode:
            libraries = [{"id": "kb"}]
            legacy = ima.find_titles(libraries, query)
            self.assertNotIn("semantic", legacy)
            self.assertNotIn("similarity", legacy["items"][0])
            self.assertEqual(len(legacy["items"]), 1)
            encode.assert_not_called()
            search.assert_called_once_with("kb", query)
            search.reset_mock()
            result = ima.find_titles(libraries, query, semantic=True)
            search.assert_called_once_with("kb", "工程款")
            encode.assert_called_once_with([query, query, "承包人工程款优先受偿权", "其他内容", "未命中的文件"])
            for phrase in ("建设工程款优先偿还", "拖欠工程款怎么办"):
                search.reset_mock()
                ima.find_titles(libraries, phrase, semantic=True)
                search.assert_called_once_with("kb", "工程款")
        self.assertEqual(result["semantic"], "used")
        self.assertEqual([(r["id"], r["score"]) for r in result["items"]], [("id-1", 4), ("id-0", 0)])
        self.assertAlmostEqual(result["items"][1]["similarity"], .65, places=2)
        self.assertTrue(all(not r["snippet"] for r in result["items"]))
        self.connect.assert_not_called()

    def test_semantics_never_relaxes_explicit_title_numbers_or_quoted_phrases(self):
        with patch("backend.case_embeddings.local_embeddings") as encode:
            for query, relevant, other in (
                ("建工 解释 二", "建设工程司法解释（二）", "建设工程司法解释（一）第二版"),
                ("公司法 2024", "公司法 2024", "公司法 2023"),
                ("（2024）示01民终123号", "（2024）示01民终123号", "（2024）示01民终124号"),
                ("第四十条", "第四十条", "第四十一条"),
                ("“建设工程司法解释”", "建设工程司法解释", "建设工程施工合同司法解释"),
                ("《建设工程司法解释》", "建设工程司法解释", "建设工程施工合同司法解释"),
                ("建设工程司法解释.pdf", "建设工程司法解释", "建设工程施工合同司法解释"),
            ):
                with self.subTest(query=query):
                    hits, status = ima.rank_titles(query, [{"title": t + ".pdf"} for t in (other, relevant)])
                    self.assertEqual(status, "skipped")
                    self.assertEqual([r["title"] for r in hits], [relevant + ".pdf"])
            encode.assert_not_called()

    def test_explicit_title_is_not_broadened_by_switching_off_semantics(self):
        rows = [ima._entry(dict(media_id=i, title=title)) for i, title in enumerate((
            "建设工程司法解释.pdf", "建设工程施工合同司法解释.pdf",
        ), 1)]
        with patch.object(ima, "search", return_value=dict(items=rows, more=False)):
            for term in ("《建设工程司法解释》", "建设工程司法解释.pdf"):
                for semantic in (False, True):
                    with self.subTest(query=term, semantic=semantic):
                        result = ima.find_titles([{"id": "a"}], term, semantic=semantic)
                        self.assertEqual([r["id"] for r in result["items"]], ["1"])

    def test_title_ranker_bounds_semantic_work_and_keeps_original_refs(self):
        rows = [dict(ref=str(i), title=f"房屋租赁合同纠纷第{i}辑.pdf")
                for i in range(ima._VECTOR_TITLES + 10)]
        rows.append(dict(ref="exact", title="租房争议"))
        with patch("backend.case_embeddings.local_embeddings",
                   side_effect=lambda texts: [[1, 0]] * len(texts)) as encode:
            hits, status = ima.rank_titles("租房争议", rows)
            self.assertEqual(status, "used")
            self.assertEqual(hits[0]["ref"], "exact")
            self.assertEqual(len(hits), 1 + ima._VECTOR_HITS)
            self.assertTrue(all(r["score"] == 0 for r in hits[1:]))
            self.assertNotIn("score", rows[0])
            self.assertEqual(len(encode.call_args.args[0]), ima._VECTOR_TITLES + 1)
            # High cosine for another interpretation cannot override the subject.
            hits, _ = ima.rank_titles("建工合同纠纷司法解释", [
                dict(title="房屋租赁合同纠纷司法解释"),
                dict(title="建设工程施工合同司法解释（一）"),
                dict(title="建设工程施工合同司法解释（二）"),
            ])
            self.assertEqual([r["title"] for r in hits],
                             ["建设工程施工合同司法解释（一）", "建设工程施工合同司法解释（二）"])

    def test_title_ranker_falls_back_without_downloading_and_honors_cancellation(self):
        rows = [dict(title="买卖合同"), dict(title="出租房屋")]
        with patch("backend.case_embeddings.install_model") as download, \
             patch("backend.case_embeddings.local_embeddings") as encode:
            self.checked_error("cancelled", ima.rank_titles, "买卖合同", rows, lambda: True)
            encode.assert_not_called()
            for bad in ([], [[1, 0], [float("nan"), 1], [1, 0]], FileNotFoundError()):
                with self.subTest(bad=bad):
                    encode.side_effect = [bad]
                    hits, status = ima.rank_titles("买卖合同", rows)
                    self.assertEqual(status, "unavailable")
                    self.assertEqual(hits, [dict(title="买卖合同", score=4, similarity=0.0)])
            download.assert_not_called()
        self.connect.assert_not_called()

    def test_malformed_response_does_not_look_like_no_hits(self):
        for data in (None, {}, {"info_list": [{}]}, {"info_list": [], "is_end": False}):
            self.reply(data)
            self.checked_error("protocol", ima.libraries)
        for body in (b"demo-key", b" " * (ima._MAX_RESPONSE + 1)):
            self.response.read.return_value = body
            self.checked_error("protocol", ima.libraries)

    def test_media_only_permitted_pdf_grants_and_headers(self):
        url = "https://files.ima.myqcloud.com/book.pdf?short=demo"
        self.reply({"media_type": 1, "url_info": {"url": url, "headers": {
            "Authorization": "short", "Cookie": "ignored", "Range": "ignored", "Host": "ignored",
            "X-IMA-Sign": "signed", "X-IMA-Resource-Category": "",
        }}})
        self.assertEqual(ima.media("book"), {
            "url": url, "headers": {"Authorization": "short", "X-IMA-Sign": "signed"},
        })
        for target in ("file:///tmp/ignored", "http://a.ima.qq.com/a", "https://127.0.0.1/",
                       "https://user@a.ima.qq.com/a", "https://a.ima.qq.com:9090/a",
                       "https://a.ima.myqcloud.com.invalid/a"):
            self.reply({"media_type": 1, "url_info": {"url": target}})
            self.checked_error("protocol", ima.media, "book")
        self.reply({"media_type": 1, "url_info": {"url": url, "headers": {"Authorization": "bad\nx"}}})
        self.checked_error("protocol", ima.media, "book")
        self.reply({"media_type": 1})
        self.checked_error("restricted", ima.media, "book")
        self.reply({"media_type": 2, "url_info": {"url": url}})
        self.checked_error("unsupported", ima.media, "book")
