"""One-shot local BGE worker launched by WorkBuddy's stdio connector.

Only the original creation receipt selects the document. No tool can specify
a database, a program, an article ID to read, or vectors to insert.
"""
from __future__ import annotations

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys


def index_receipt(directory, request_id, activity_id):
    from backend import knowledge_search
    from backend.workbuddy_activity import _digest

    settings = json.loads((directory / "connection.json").read_bytes())
    if settings["permissions"].get("create_article") is not True:
        return False
    key = _digest([settings["token"], "stella_create_article", request_id])
    history = (directory / "activity.sqlite3").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(history, uri=True)) as receipts:
        row = receipts.execute("SELECT receipt FROM activity WHERE id=? AND request_key=? AND status='success'",
                               (activity_id, key)).fetchone()
    if not row:
        return False
    article_id = json.loads(row[0])["id"]
    config = json.loads((directory / "indexer.json").read_bytes())
    os.environ["STELLA_SEARCH_CACHE_DIR"] = config["cache"]
    os.environ.pop("STELLA_CASE_EMBEDDING_DIR", None)
    if config["model"]:
        os.environ["STELLA_CASE_EMBEDDING_DIR"] = config["model"]
    database = Path(config["database"]).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(database, uri=True)) as conn:
        index = knowledge_search.index_for(conn)
        index.refresh([article_id])
        return knowledge_search.article_vector_states(conn, [article_id]).get(article_id) == "ready"


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    request_id, activity_id = json.load(sys.stdin.buffer)
    success = index_receipt(Path(sys.argv[1]).resolve(), request_id, activity_id)
    sys.exit(0 if success else 1)
