"""Exercise ima cleanup against temporary local results only."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fastapi import HTTPException

from backend.task_result_storage import manage
from backend.task_results import Results
from backend.workbuddy_activity import Activity


IMA = "ima 知识检索"


class ImaStorageTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Results(Activity(Path(tmp.name)))
        self.addCleanup(self.store.close)

    def save(self, key, owner="one", title=IMA, star=False, answer="测试答复"):
        task = dict(id=key, account=owner, state="done", kind="custom", title=title,
                    created_at="2026-12-26 12:00:00", request="仅在腾讯 ima 检索。模拟问题",
                    result=answer, names=[], case=None)
        return self.store.save(task, "always", star)["id"]

    def call(self, op, filters, *, owner="one", token="local", active=(), **params):
        return manage(self.store, owner, token, dict(op=op, filters=filters, **params), set(active))

    def test_summary_scoped_to_owner_and_type(self):
        filters = {"type": IMA}
        self.assertEqual(self.call("summary", filters), (dict(count=0, bytes=0, stars=0), set()))
        self.assertFalse(self.store.path.exists())
        self.save("a")
        self.save("b", star=True)
        self.save("c", title="普通任务", star=True)
        self.save("d", owner="two", star=True)
        with self.store.db() as db:
            size = sum(len(r[0].encode()) for r in db.execute(
                "SELECT document FROM results WHERE owner=? AND title=?", ("one", IMA)))
        self.assertEqual(self.call("summary", filters), (dict(count=2, bytes=size, stars=1), set()))
        self.assertEqual(self.call("summary", {})[0]["count"], 3)

    def test_cleanup_only_selected_eligible_records(self):
        first = self.save("first")
        favorite = self.save("favorite", star=True)
        running = self.save("running")
        ordinary = self.save("ordinary", title="普通任务")
        foreign = self.save("foreign", owner="two")
        unselected = self.save("unselected")
        filters = {"type": IMA, "ids": [first, favorite, running, ordinary, foreign]}
        preview, removed = self.call("preview", filters, active=[running])
        self.assertFalse(removed)
        self.assertEqual((preview["count"], preview["stars"], preview["busy"]), (1, 1, 1))
        result, removed = self.call("clear", filters, active=[running], confirmation=preview["confirmation"])
        self.assertEqual((result["count"], removed), (1, {first}))
        with self.store.db() as db:
            remaining = {r[0] for r in db.execute("SELECT id FROM results")}
        self.assertEqual(remaining, {favorite, running, ordinary, foreign, unselected})

    def test_confirmation_rechecks_changes(self):
        key = self.save("a")
        filters = {"type": IMA, "ids": [key]}
        proof = self.call("preview", filters)[0]["confirmation"]
        for change in (dict(owner="two"), dict(token="changed"), dict(active=[key]),
                       dict(filters={"type": IMA})):
            with self.subTest(change=change), self.assertRaises(HTTPException) as err:
                self.call("clear", confirmation=proof, **{"filters": filters, **change})
            self.assertEqual(err.exception.status_code, 409)
        self.save("a", answer="更新过的答复")
        with self.assertRaises(HTTPException) as err:
            self.call("clear", filters, confirmation=proof)
        self.assertEqual(err.exception.status_code, 409)
        self.assertEqual(self.store.get("one", key)["result"], "更新过的答复")

    def test_reject_invalid_or_unscoped_ids(self):
        ids = [f"{i:064x}" for i in range(100)]
        self.assertEqual(self.call("preview", {"type": IMA, "ids": ids})[0]["count"], 0)
        for op, filters in [
            ("summary", {"type": "普通任务"}), ("summary", {"type": IMA, "ids": ids}),
            ("preview", {"ids": ids}), ("preview", {"type": "普通任务", "ids": ids}),
            *(("preview", {"type": IMA, "ids": value}) for value in
              (None, [], "a" * 64, ids + ["a" * 64], [1], ["A" * 64], ["g" * 64], ["0" * 63])),
        ]:
            with self.subTest(op=op, filters=filters), self.assertRaises(HTTPException) as err:
                self.call(op, filters)
            self.assertEqual(err.exception.status_code, 422)
