"""Anonymous DOCX imports, revisions and optional conversion into reading notes."""
from base64 import b64decode, b64encode
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt
from fastapi import HTTPException

from backend import article_document_import, article_store, article_trash, article_word
from backend import article_paragraphs, article_question_routes, search_index
from tests.test_article_ai_layout import layout_fixture


def document(pending, size=14):
    doc = Document()
    doc.add_paragraph("核对稿")
    p = doc.add_paragraph()
    p.add_run("履行期限").font.size = Pt(size)
    if not pending:
        p.add_run("九日以内")
    else:
        for i, (action, label) in enumerate((("del", "七日以内"), ("ins", "九日以内"))):
            change = OxmlElement("w:" + action)
            change.set(qn("w:id"), str(i))
            change.set(qn("w:author"), "校阅人")
            run = OxmlElement("w:r")
            text = OxmlElement("w:delText" if not i else "w:t")
            text.text = label
            run.append(text)
            change.append(run)
            p._p.append(change)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def comments():
    from backend.article_editor import article_editor_docx_bytes
    quotes = ["材料第%d项" % i for i in range(1, 9)]
    return article_editor_docx_bytes("示例清单", "".join("<p>%s</p>" % q for q in quotes),
                                     [{"content": "请核查" + q, "selected_text": q} for q in quotes])


class ArticleWordTests(unittest.TestCase):
    def check_confirmed_body(self, connect, aid, visible, hidden):
        with connect() as conn:
            article_paragraphs.rebuild_article_paragraphs(conn, aid)
            indexed = "".join(row[0] for row in conn.execute(
                "SELECT text FROM article_paragraphs WHERE article_id=?", (aid,)))
            self.assertIn(visible, indexed)
            self.assertNotIn(hidden, indexed)
            self.assertIn(aid, search_index.search_article_ids(conn, visible, columns=["content"]))
            self.assertNotIn(aid, search_index.search_article_ids(conn, hidden, columns=["content"]))

        def context(quote):
            request = article_question_routes.ArticleQuestion(question="核对期限", selected_text=quote)
            return article_question_routes._prepare(connect, aid, request)

        self.assertIn(visible, context("履行期限").after)
        self.assertNotIn(hidden, context("履行期限").after)
        with self.assertRaises(HTTPException) as error:
            context(hidden)
        self.assertEqual(error.exception.status_code, 409)

    def test_native_import_confirmed_index_conflicts_and_recovery(self):
        with layout_fixture() as (api, connect, model, rebuild), TemporaryDirectory() as temp, \
                patch.object(article_store.knowledge_search, "after_article_commit"), \
                patch.object(article_store, "is_knowledge_article", return_value=False):
            with connect() as conn:
                conn.executescript("""
                    ALTER TABLE articles ADD COLUMN source_type TEXT DEFAULT 'file';
                    ALTER TABLE articles ADD COLUMN source_localpath TEXT;
                    ALTER TABLE articles ADD COLUMN source_filename TEXT;
                    ALTER TABLE articles ADD COLUMN source_url TEXT;
                    ALTER TABLE articles ADD COLUMN source_hash TEXT;
                    CREATE TABLE app_preferences(preference_key TEXT PRIMARY KEY,value_json TEXT,updated_at TEXT);
                    CREATE TABLE article_paragraphs(article_id INTEGER, paragraph_index INTEGER, text TEXT,
                        char_start INTEGER, char_end INTEGER, heading TEXT, created_at TEXT);
                    CREATE TABLE article_trash(id INTEGER PRIMARY KEY,article_id INTEGER,title TEXT,source_type TEXT,
                        deleted_at TEXT,expires_at TEXT,snapshot_json TEXT);
                """)
                self.assertTrue(search_index.ensure_articles_fts(conn))
            original = document(True)
            filename = Path(temp) / "sample.docx"
            filename.write_bytes(original)
            data = article_document_import.parse_docx(str(filename))
            aid = article_store.save_article(data["title"], data["content"], "", [], "file", get_db=connect,
                notify=lambda: None, rebuild_article_paragraphs=rebuild, word_source=data["word_source"])
            path = f"/api/articles/{aid}"
            self.check_confirmed_body(connect, aid, "七日以内", "九日以内")
            self.assertIn("七日", rebuild.call_args.args[2])
            self.assertNotIn("九日", rebuild.call_args.args[2])
            with patch("backend.article_catalog.article_subcategory_labels", return_value={aid: []}):
                article = api.get(path).json()
                self.assertIn("九日", article["word_reading_html"])
                self.assertNotIn("七日", article["word_reading_html"])
                self.assertNotIn("word_package", article)
                self.assertEqual(article["content"], data["content"])
                layout = api.get(path + "/editor-layout").json()
                self.assertEqual(b64decode(layout["word_package"]), original)
                self.assertTrue(layout["pending_changes"])
                self.assertEqual(api.put(path + "/content", json={"content": "误覆盖"}).status_code, 409)
                body = dict(title=article["title"], base_title=article["title"], content="来自阅读页的内容",
                            base_content=data["content"], margins=layout["margins"], base_word_revision=layout["word_revision"])
                save = path + "/editor"
                self.assertEqual(api.put(save, json=body).status_code, 409)
                self.assertEqual(api.put(save, json=dict(body, word_package="invalid")).status_code, 422)
                body["word_package"] = b64encode(document(True, 16)).decode()
                response = api.put(save, json=body)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["content"], data["content"])
                self.check_confirmed_body(connect, aid, "七日以内", "九日以内")
                self.assertEqual(api.put(save, json=body).status_code, 409)
                self.assertEqual(rebuild.call_count, 1)
                body["base_word_revision"] = response.json()["word_revision"]
                accepted = document(False)
                body["word_package"] = b64encode(accepted).decode()
                result = api.put(save, json=body).json()
                self.assertIsNone(result["word_reading_html"])
                self.check_confirmed_body(connect, aid, "九日以内", "七日以内")
                self.assertIn("九日", rebuild.call_args.args[2])
                self.assertNotIn("七日", rebuild.call_args.args[2])
                self.assertNotIn("word_reading_html", api.get(path).json())
            with connect() as conn:
                conn.execute("PRAGMA foreign_keys=ON")
                article_trash.move_articles(conn, [aid])
                self.assertFalse(conn.execute("SELECT 1 FROM article_word_documents").fetchone())
                article_trash.restore_articles(conn, [1])
                self.assertEqual(conn.execute("SELECT docx FROM article_word_originals").fetchone()[0], original)
                self.assertEqual(conn.execute("SELECT docx FROM article_word_documents").fetchone()[0], accepted)
            model.assert_not_called()

    def test_collect_only_on_request_and_no_repeat(self):
        with layout_fixture() as (api, connect, _, _):
            raw = comments()
            with ZipFile(BytesIO(raw)) as package:
                self.assertIn("word/comments.xml", package.namelist())
            with connect() as conn:
                article_word.store(conn, 1, raw, conn.execute("SELECT content FROM articles").fetchone()[0], None, True)
            count = lambda: len(api.get("/api/notes/1").json())
            self.assertEqual(count(), 2)
            def collect(i):
                return api.post("/api/notes", data={"article_id": 1, "content": "相同文字",
                    "selection_anchor": json.dumps({"version": 1, "word_comment": str(i)})}).json()
            first = collect(0)
            self.assertEqual(count(), 3)
            self.assertEqual(collect(0), {"id": first["id"], "already_collected": True})
            for _ in range(2):
                for i in range(8):
                    collect(i)
            self.assertEqual(count(), 10)
