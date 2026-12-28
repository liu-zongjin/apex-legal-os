"""Case-only task grants through the local routes, with simulated provider transports."""
import json

import pytest

from backend import case_automation
from tests import test_kimi_tasks, test_workbuddy_tasks


MATERIAL = "stella_read_case_material"
SEARCH = "stella_search_knowledge"
SUBMIT = "stella_submit_task"
QUOTE = "甲公司于2099年5月12日签收货物"
AGENTS = ["codex", "kimi", "workbuddy"]


@pytest.fixture
def center():
    # KimiTests supplies all three connectors on the same disposable, anonymous database.
    client = test_kimi_tasks.KimiTests()
    client.setUp()
    try:
        fixture = client.fixture
        root = fixture.runtime.resolve() / "模拟案卷"
        root.mkdir()
        (root / "签收单.txt").write_text(QUOTE + "。其他事项由双方另议。", encoding="utf-8")
        (root / "其他文件.txt").write_text("未经本次选择", encoding="utf-8")
        with fixture.get_db() as conn:
            conn.execute("CREATE TABLE app_preferences(preference_key TEXT PRIMARY KEY,value_json TEXT,updated_at TEXT)")
        case_automation.ensure_case_automation_schema(fixture.get_db)
        case_automation.bind_case_folder(fixture.get_db, 1, str(root), root, root.stat())
        yield client
    finally:
        client.doCleanups()


class Task:
    def __init__(self, center, agent, *, strict):
        self.center = center
        self.agent = agent
        self.server = {"codex": center.codex, "kimi": center.server, "workbuddy": None}[agent]
        permissions = dict(cases=True, case_materials=True, knowledge=True, article_details=True, create_case=True)
        if self.server:
            center.grant(agent, **permissions)
        else:
            center.fixture.enable(**permissions)
        scope = center.post("case-scope", agent=agent, case_id=1)
        scope["paths"] = ["签收单.txt"]
        ticket = center.post("case-review", agent=agent, case_id=1, scope=scope)
        assert ticket["recipient"].lower() == agent and ticket["names"] == scope["paths"]
        scope.update(review_id=ticket["review_id"], approved_for=ticket["recipient"])
        if strict:
            scope["case_only"] = True
        self.data = dict(kind="custom", text="核实签收事实", case_id="1", case_scope=json.dumps(scope))

    def start(self, mode=None, status=200):
        headers = dict(self.center.headers, **{"X-Stella-Materials": "originals-v1"})
        if mode:
            headers["X-Stella-Codex-Mode"] = mode
        response = self.center.client.post(f"/api/{self.agent}/tasks", headers=headers, data=self.data)
        assert response.status_code == status, response.text
        if status != 200:
            return response.json()["detail"]
        self.key = response.json()["id"]
        if self.server:
            data = self.reply()
            self.tools = {tool["name"]: tool["inputSchema"]["properties"]
                          for tool in self.server.tools[self.server.thread]}
            return data
        return self.tool("stella_read_task")

    def reply(self, denied=False):
        data = self.server.responses.get(timeout=3)
        assert data["success"] is not denied, data
        text = data["contentItems"][0]["text"]
        return text if denied else json.loads(text)

    def tool(self, name, *, denied=False, **args):
        if not self.server or name != SEARCH:
            args["task_id"] = self.key
        if self.server:
            self.server.tool(name, **args)
            return self.reply(denied)
        result = self.center.fixture.call(name, args)
        assert result.status_code == (403 if denied else 200), result.text
        return result.json()


@pytest.mark.parametrize("agent", AGENTS)
def test_case_only_grant_limits_tools_and_checks_read_evidence(center, agent):
    task = Task(center, agent, strict=True)
    data = task.start("isolated" if agent == "codex" else None)
    assert "本案专用" in data["rule"]
    assert "case_draft" not in data["instruction"] and "联网" not in data["instruction"]
    assert data["case_materials"]["total"] == 1 and "其他文件" not in str(data)
    if task.server:
        assert set(task.tools) == {"stella_read_task", MATERIAL, SUBMIT}
        assert "check_claim" in task.tools[MATERIAL]["action"]["enum"]
        assert "workspace" not in task.tools[MATERIAL]["action"]["enum"]
        assert "verify_article" not in task.tools["stella_read_task"]["action"]["enum"]
        assert "case_draft" not in task.tools[SUBMIT]
    else:
        # WorkBuddy can still run an independently authorized query outside of this task.
        independent = center.fixture.call(SEARCH, dict(query="示例检索"))
        assert independent.status_code == 200 and independent.json()["items"][0]["article_id"] == 8
    task.tool(SEARCH, query="示例检索", denied=True)
    task.tool(SUBMIT, case_draft=test_workbuddy_tasks.DRAFT, denied=True)
    task.tool(MATERIAL, action="read", file_id=2, denied=True)
    hits = task.tool(MATERIAL, action="search", queries=["签收", "货物"])
    assert [row["query"] for row in hits["matches"]] == ["签收", "货物"]
    evidence = [dict(file_id=1, page=1, quote=QUOTE)]
    # Even a successful search does not count as reading the original.
    task.tool(MATERIAL, action="check_claim", claim=QUOTE, evidence=evidence, denied=True)
    assert QUOTE in task.tool(MATERIAL, action="read", file_id=1)["text"]
    checked = task.tool(MATERIAL, action="check_claim", claim=QUOTE, evidence=evidence)
    assert checked["status"] == "supported" and checked["evidence"][0]["verified"]
    assert "其他事项" not in str(checked)
    wrong = QUOTE.replace("12日", "14日")
    unverified = task.tool(MATERIAL, action="check_claim", claim=wrong, evidence=[dict(evidence[0], quote=wrong)])
    assert unverified["status"] == "inference" and not unverified["evidence"][0]["verified"]
    assert task.tool(SUBMIT, result="已核对签收单。")["state"] == "done"
    if task.server:
        task.server.complete()


@pytest.mark.parametrize("agent", AGENTS)
def test_regular_grant_keeps_knowledge_and_draft_review(center, agent):
    task = Task(center, agent, strict=False)
    task.start()
    if task.server:
        assert "case_draft" in task.tools[SUBMIT]
        assert "verify_article" in task.tools["stella_read_task"]["action"]["enum"]
    assert task.tool(SEARCH, query="示例检索")["items"][0]["article_id"] == 8
    if agent == "workbuddy":
        for query in (dict(record_id=[]), dict(record_id=9), dict(record_id=8, article_id=9)):
            task.tool("stella_read_records", type="article_text", denied=True, **query)
        assert task.tool("stella_read_records", type="article_text", record_id=8)["record_id"] == 8
        assert task.tool("stella_read_records", type="article_text", article_id=8)["record_id"] == 8
    assert task.tool(SUBMIT, case_draft=test_workbuddy_tasks.DRAFT)["state"] == "review"
    if task.server:
        task.server.complete()


@pytest.mark.parametrize("mode", ["native", "full"])
def test_case_only_rejects_nonisolated_codex_before_start(center, mode):
    task = Task(center, "codex", strict=True)
    detail = task.start(mode, status=422)
    assert "隔离" in detail and "turn/start" not in task.server.calls


def test_no_library_workflow_under_case_only_grant(center):
    task = Task(center, "codex", strict=True)
    task.data.update(options=json.dumps(dict(workflow="knowledge_match")))
    assert "知识库" in task.start("isolated", status=422)
    assert "turn/start" not in task.server.calls


@pytest.mark.parametrize("agent", AGENTS)
def test_same_receipt_through_each_agent_transport(center, agent):
    from tests.test_task_case_output import receipt_findings

    receipt, findings = receipt_findings()
    material = center.fixture.runtime / "模拟案卷" / "签收单.txt"
    material.write_text(receipt, encoding="utf8")
    task = Task(center, agent, strict=True)
    task.data.update(text="核对回执", options=json.dumps(dict(workflow="fact_check")))
    task.start("isolated" if agent == "codex" else None)
    assert task.tool(MATERIAL, action="read", file_id=1)["text"] == receipt
    rows = []
    for claim, quote, expectation in findings:
        evidence = [dict(file_id=1, page=1, quote=quote)]
        result = task.tool(MATERIAL, action="check_claim", claim=claim, evidence=evidence)
        assert result["status"] == ("supported" if expectation == "supported" else "inference")
        assert result["evidence"][0]["verified"] == (quote == receipt)
        rows.append(dict(claim=claim, status="supported", reason="模拟全部采信", evidence=evidence))

    assert task.tool(SUBMIT, result=json.dumps(dict(results=rows)))["state"] == "done"
    if task.server:
        task.server.complete()
    output = center.post("details", agent=agent, id=task.key)["case_output"]["results"]
    assert len(output) == len(findings)
    for row, (claim, quote, expectation) in zip(output, findings):
        assert row["claim"] == claim and row["review_status"] == "pending"
        assert row["status"] == ("supported" if expectation == "supported" else "inference")
        assert row["evidence"][0]["verified"] == (quote == receipt)
