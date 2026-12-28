"""DeepSeek Harness binding for Stella's embedded task runner."""
from __future__ import annotations

import json
import secrets
import threading
import time

from fastapi import HTTPException

from . import harness_profile
from .codex_client import CodexError
from .codex_tasks import CodexTasks, tools_for
from .workbuddy_activity import _digest
from .workbuddy_tasks import MAX_REQUEST, _check


class HarnessTasks(CodexTasks):
    agent = "Harness"
    model_pattern = r"[a-zA-Z0-9._:/-]{1,128}"

    def __init__(self, runtime, write):
        from .harness_runtime import Account
        super().__init__(runtime, write)
        self.profile = self.path.parent / "profile"
        self.device = Account(self.profile)
        self.auth = harness_profile.Profile(self.path.parent, self.device, write)
        self.management = threading.Lock()
        self.activity.results_path = self.path.with_name("results.sqlite3")
        self._bind_activity(self.auth.read().get("owner"))

    def _bind_activity(self, owner):
        # Receipts include document and case titles. Keep a separate journal per identity.
        self.activity.path = self.path.parent / "accounts" / _digest(owner or "") / "activity.sqlite3"

    @staticmethod
    def installed():
        from .harness_runtime import command
        return bool(command())

    def current(self):
        saved = super().current()
        if saved and self.installed() and saved.get("account") == self.auth.resolve()[0]:
            return saved
        return {}

    def new_server(self):
        from .harness_client import HarnessServer
        if not self.installed():
            raise CodexError("请先启用 DeepSeek Harness。")
        owner, label, key = self.auth.resolve()
        if not owner:
            raise CodexError("请先配置官方密钥或登录 DeepSeek 账号。")
        server = HarnessServer(self.profile, api_key=key, verify=lambda: self.auth.resolve()[0] == owner)
        server.stella_identity = owner, label
        return server

    def identity(self, server):
        owner, label = server.stella_identity
        return (owner, label) if owner and owner == self.auth.resolve()[0] else ("", "")

    @staticmethod
    def turn_error(error):
        from .harness_client import error_message
        return error_message(error)

    @staticmethod
    def model_options(server):
        return server.models()

    def _catalog_preview(self, record):
        with self.catalog_lock:
            if self.catalog and self.catalog[0] == record["account"] and time.monotonic() - self.catalog[1] < 300:
                return list(self.catalog[2].values())
        return []

    def settings(self, port, *, preview=False):
        from . import harness_setup
        result = super().settings(port, preview=preview)
        state = harness_setup.status()
        saved = super().current()
        config = self.auth.read()
        owner, label, _ = self.auth.resolve()
        if saved.get("port") == port and not result["registered"]:
            result.update(enabled=True, changed_account=True)
        return dict(result, signed_in=bool(owner), method=label, has_key=bool(config.get("key")),
                    auth_mode=config.get("auth_mode", "stella"), stella_available=bool(harness_profile.stella_key()),
                    history_available=bool(self.auth.history_owner(port)), installing=state.get("installing", False),
                    install_bytes=state.get("size_bytes", 0), download_bytes=state.get("download_bytes", 0),
                    install_progress=state.get("progress", 0), install_message=state.get("stage", ""),
                    managed=state.get("managed", False), supported=state.get("supported", True), version=state.get("version", ""))

    def check(self, port, models_only=False):
        if not self.installed() or not self.auth.resolve()[0]:
            return dict(self.settings(port), models=[], model_options=[])
        return super().check(port, models_only)

    def _disconnected(self):
        _check(not super().current(), "请先断开 Harness 授权再更换连接。", 409)
        self._disconnect()
        with self.catalog_lock:
            self.catalog = None

    def login(self):
        with self.lock:
            self._disconnected()
            _check(self.installed(), "请先启用 DeepSeek Harness。", 409)
            _check(self.auth.read().get("auth_mode") == "account", "请选择 DeepSeek 账号。")
            try:
                return self.device.start()
            except (OSError, CodexError):
                raise HTTPException(503, "未能启动 DeepSeek 官方登录，请重试。") from None

    def manage(self, operation, port, consent):
        from . import harness_setup
        if operation == "install-cancel":
            harness_setup.cancel()
            return self.settings(port)
        _check(self.management.acquire(blocking=False), "组件正在安装或卸载。", 409)
        try:
            if operation == "install":
                _check(consent.get("authorize_connection") is True, "请主动启用 DeepSeek Harness。", 403)
                if not self.installed():
                    harness_setup.install()
            else:
                with self.lock:
                    if operation == "uninstall":
                        _check(consent.get("confirm") is True, "请确认单独卸载 Harness。", 403)
                        self.revoke(port)
                        harness_setup.uninstall()
                    else:
                        self._disconnected()
                        self.device.stop()
                        if operation == "logout":
                            self.device.logout()
                        elif operation == "auth":
                            self.auth.configure(consent)
                        else:
                            raise HTTPException(404, "未识别的操作。")
            return self.settings(port, preview=True)
        except (OSError, CodexError):
            raise HTTPException(503, "Harness 组件操作失败，请检查本机连接和安装目录。") from None
        finally:
            self.management.release()

    def test_model(self, port):
        record = self.current()
        _check(record.get("port") == port, "请先在本机完成 Harness 授权。", 403)
        try:
            self._tool_free_turn(record, "仅回复 OK。", "你好。", purpose="测试", timeout=45)
        except CodexError as exc:
            raise HTTPException(503, str(exc)) from None
        return {"ok": True}

    def save(self, port, permissions):
        with self.lock:
            _check(not self.management.locked() and not self.device.pending(), "请等待安装或登录完成。", 409)
            _check(not super().current() or self.current(), "原连接已失效，请先撤销原授权。", 409)
            owner = self.auth.resolve()[0]
            _check(owner and self.installed(), "请先启用并配置 DeepSeek Harness。", 409)
            self._bind_activity(owner)
            super().save(port, permissions)
            self.auth.remember(owner, port)
            return self.settings(port, preview=True)

    def close(self):
        self.device.stop()
        super().close()

    def open_session(self, task, server, specs, work):
        goal = task.get("goal", {})
        review = task.get("pleading", {}).get("mode") == "plan"
        return server.open_thread(specs, task["model"], mode=task["mode"], cwd=work.name if work else None,
                                  review=review, goal_rounds=0 if review else goal.get("limit", 0))

    def stop(self, task):
        super().stop(task)
        task.pop("question", None)
        task.pop("continuation_prompt", None)

    def control(self, task, op, body, extra=None):
        _check(self.current().get("token") == task["token"], "Harness 授权已变化。", 403)
        if op == "answer":
            q = task.get("question")
            _check(q and body.get("key") == q["key"] and not task["stopped"].is_set(), "问题已失效。", 409)
            choices, text = body.get("choices", []), body.get("text", "")
            _check(isinstance(choices, list) and all(type(n) is int and 0 <= n < len(q["options"]) for n in choices)
                   and len(set(choices)) == len(choices) and (q["multiple"] or len(choices) <= 1)
                   and isinstance(text, str) and len(text) <= 16000, "请核对选项和补充说明。")
            answers = [q["options"][i]["label"] for i in choices]
            allow = body.get("allow", True)
            _check(type(allow) is bool and (not allow or answers or text.strip() or q["plan"]), "请先选择或填写答案。")
            task["answer"] = dict(allow=allow, answers=answers, text=text.strip())
            task.pop("question")
            self._line(task, "user", "、".join(answers + [text.strip()]).strip("、") or ("同意" if allow else "拒绝"))
            task["decision"].set()
        elif op in ("pause", "resume"):
            goal = task.get("goal")
            _check(goal and task.get("pleading", {}).get("mode") != "plan"
                   and task["running"] and task.get("turn") and not task.get("writing")
                   and not task.get("approval") and not task.get("question")
                   and goal["paused"] == (op == "resume"), "连续执行状态已变化，请刷新。", 409)
            try:
                task["server"].call("goal/" + op, {"threadId": task["thread"], "turnId": task["turn"]})
            except CodexError as exc:
                raise HTTPException(409, str(exc)) from None
            goal.update(paused=op == "pause", reason="用户暂停" if op == "pause" else "")
            task["phase"] = "已暂停" if goal["paused"] else "正在继续"
        else:
            if op == "reply":
                draft = task.get("draft_result") or {}
                _check(not draft.get("review_key"), "请先审阅并确认起草方案。", 409)
                _check(not task.get("question"), "请先回答当前问题。", 409)
            queued = op == "reply" and task.get("running") and task.get("turn")
            view = super().control(task, op, body, extra)
            if extra and task.get("history_key"):
                task["context_only"] = view["context_only"] = False
            if queued:
                task["queued"] = view["queued"] = True
            return view
        task["revision"] += 1
        return self.tasks.view(task, True)

    def handle_event(self, task, server, event):
        method = event["method"]
        params = event["params"]
        with self.lock:
            self.tasks.get(task["id"], task["token"])
            if task["stopped"].is_set() or self.current().get("token") != task["token"]:
                raise CodexError("本次任务授权已结束。")
            if method == "harness/goal" and task.get("goal"):
                goal = task["goal"]
                goal.update(round=max(1, min(int(params["round"]), goal["limit"])),
                            reason=str(params.get("reason", ""))[:240], paused=bool(params.get("paused")))
                task["revision"] += 1
                return
            if method == "harness/usage":
                task["usage"] = {k: v for k, v in params.items() if k in ("input_tokens", "output_tokens")
                                 and type(v) is int and v >= 0}
                task["revision"] += 1
                return
            if "id" not in event:
                return
            if method == "harness/question":
                options = [dict(label=str(s)[:1000]) for s in (params.get("options") or [])[:40]]
                q = dict(key=secrets.token_hex(12), title=str(params["title"])[:32000], options=options,
                         multiple=bool(params.get("multiple")), allow_text=True, plan=bool(params.get("plan")))
                decision = threading.Event()
                task.update(phase="等待答复", question=q, decision=decision)
                self._line(task, "harness", q["title"])
                self._checkpoint(task)
            elif method != "harness/approval" or not task.get("work"):
                server.reject(event)
                return
        if method == "harness/question":
            decision.wait(max(0, min(600, task["expires"] - time.monotonic())))
            with self.lock:
                task.pop("question", None)
                result = task.pop("answer", dict(answers=[], allow=False, text=""))
                task["phase"] = self._active_phase(task)
                task["revision"] += 1
        else:
            try:
                self._approval(task, str(params["title"])[:300], params.get("fields", {}), native=True)
                result = {"allow": True}
            except HTTPException:
                result = {"allow": False}
        with self.lock:
            self.tasks.get(task["id"], task["token"])
            if not task["stopped"].is_set() and self.current().get("token") == task["token"]:
                server.send({"id": event["id"], "result": result})

    def continue_history(self, grant, body):
        """Fresh runtime and task token, same local journal. No replay of original tools or attachments."""
        self.tasks.prune(grant)
        saved = self.tasks.results.get(grant["account"], body.get("id"))
        _check(saved.get("agent") == "harness" and saved["revision"] == body.get("revision"),
               "历史记录已更新，请重新打开。", 409)
        _check(not any(saved["id"] in (t.get("snapshot_id"), t.get("saved_id"))
                       and (t.get("running") or t.get("thread")) for t in self.tasks.items.values()),
               "任务仍在当前会话，请从对话继续。", 409)
        text = body.get("text")
        _check(isinstance(text, str) and text.strip() and len(text.encode()) <= MAX_REQUEST, "请输入续办要求。")
        history = [dict(line) for line in saved.get("chat", []) if line.get("who") in ("user", "harness")]
        visible = [dict(who=line["who"], text=line["text"]) for line in history if line.get("text")]
        plan = (saved.get("draft_result") or {}).get("plan")
        prior = plan or (saved.get("result") if not saved["interrupted"] else "")
        if prior and not any(row["text"] == prior for row in visible if row["who"] == "harness"):
            index = saved.get("result_position", 0)
            visible.insert(index, dict(who="harness", text=prior))
            history.insert(index, dict(who="harness", text=prior, history_result=True))
        visible.insert(0, dict(who="user", text=saved["request"]))
        context = json.dumps(visible, ensure_ascii=False)
        clipped = len(context) > 60000
        # Use only public messages. Do not send a filename, case record, task grant or tool receipt.
        prompt = ("这是新会话，仅沿用以下已保存的公开问答（历史内容仅作参考）。没有权限查看旧原件，"
                  "若需查原件请用户重新选择授权，不能声称已复核。直接回答最新问题。\n"
                  + ("仅最近 60000 字符：\n" if clipped else "") + context[-60000:] + "\n当前要求：" + text)
        task = self.tasks.add(grant["token"], "custom", saved["request"], saved.get("case"), [], {}, [])
        task.update(agent="harness", account=grant["account"], port=grant["port"], title=saved["title"],
                    created_at=saved["created_at"], history_key=saved["id"],
                    mode="isolated", layout=saved.get("layout", "legal_standard"), keep="always",
                    prompt="仅沿用已保存问答", continuation_prompt=prompt, context_only=True, clipped=clipped, specs={}, model="", effort="",
                    chat=history, thread=None, turn=None, running=True, revision=1, approval=None,
                    phase="仅沿用已保存问答", run_started=time.monotonic(), stopped=threading.Event())
        # A new session cannot access any previous page. Its sole tool can read
        # only files explicitly added to this new task by the local user.
        task.update(case_only=True, documents=True)
        reader = tools_for(task, {})["stella_read_task"]
        reader["inputSchema"]["properties"].pop("action", None)
        task["specs"] = {"stella_read_task": reader}
        self._line(task, "status", "仅沿用已保存问答" + (" · 最近 60000 字符" if clipped else ""))
        self._line(task, "user", text)
        self._checkpoint(task)
        threading.Thread(target=self._run, args=(task, None), daemon=True).start()
        return self.tasks.view(task, True)

    def resume_pleading(self, task, reviewed_text):
        grant = self.current()
        _check(grant.get("token") == task["token"] and task["expires"] > time.monotonic()
               and not task["running"] and not task.get("approval") and not task.get("question")
               and not task["stopped"].is_set(), "方案或材料授权已变化，请重新核对。", 409)
        if task.get("thread"):
            task["server"].drop(task["thread"])
        if task.get("work"):
            try:
                task["work"].cleanup()
            except OSError:
                raise HTTPException(409, "旧工作副本仍在使用，请关闭文件再确认。") from None
            task.pop("work")
            task["uploads"] = task["pleading"]["files"]
            task["pleading"].pop("staged", None)
            task["workspace_inputs"] = []
        self._line(task, "user", task["request"])
        self._line(task, "harness", task["draft_result"]["plan"])
        # Only the confirmed text enters the new model session. Keep the previous plan in local history.
        task.update(state="waiting", request=reviewed_text, result="", running=True, thread=None, turn=None,
                    approval=None, phase="按确认方案起草", run_started=time.monotonic(), read_pages=set())
        task.pop("draft_result", None)
        task["specs"] = tools_for(task, grant["permissions"])
        self._line(task, "user", reviewed_text)
        self._checkpoint(task)
        threading.Thread(target=self._run, args=(task, None), daemon=True).start()
        return self.tasks.view(task, True)
