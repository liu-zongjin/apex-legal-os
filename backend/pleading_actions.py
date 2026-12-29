"""Shared local actions for the independently authorized task pools."""
from __future__ import annotations

from base64 import b64decode
from binascii import Error
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
import traceback

from fastapi import HTTPException

from . import pleading_tasks as intake
from .pleading_delivery import Delivery, _child, _reference_ids, download, view
from .workbuddy_tasks import MAX_SUBMISSION, _check

LOG = logging.getLogger(__name__)


def _selected_document(info, kind):
    """Keep one file and the checks that belong only to it, never sibling drafts or exhibits."""
    row = info["documents"][kind]
    record = {k: info[k] for k in ("case_id", "binding", "output", "date", "identity", "stage", "agent")}
    evidence = [{k: v for k, v in item.items() if k not in ("file", "sha")}
                for item in info["evidence"]] if kind == "list" else []
    # Local checks start with the title. Ambiguous title prefixes and the model's
    # free-form batch review cannot be safely assigned to an individual document.
    siblings = tuple(doc["title"] for key, doc in info["documents"].items() if key != kind)
    checks = {group: [line for line in lines if line.startswith(row["title"]) and not line.startswith(siblings)]
              for group, lines in info.get("checks", {}).items()}
    more = info["review"] or info["changes"] or checks != info.get("checks", {})
    record.update(id=intake.key("case-document:" + info["id"] + ":" + kind)[:32],
                  series=info["series"] + "-" + kind, version=1, saved=False, destination="",
                  documents={kind: dict(row, refs=[])}, folder=False, evidence=evidence,
                  missing=[], changes=[], checks=checks, review=["其余待核事项请在原任务中查看。"] if more else [])
    refs = _reference_ids(record)
    record["reference_names"] = {k: v for k, v in info.get("reference_names", {}).items() if k in refs}
    return record


def _case_document(delivery, info, folder, kind, verify):
    """Resolve an existing document or publish just the chosen temporary Word file."""
    case_id = info["case_id"]
    _check(isinstance(kind, str) and kind in info["documents"], "请选择本次交回的文稿。", 404)
    row = info["documents"][kind]
    _check(row["file"].lower().endswith(".docx"), "请选择 Word 文稿。")
    if not case_id or not info.get("binding"):
        return {"unbound": True}, None

    complete = (len(info["documents"]) == 1 and not info["folder"] and not info["missing"]
                and not info.get("save_local"))
    record = info
    existing = info["saved"]
    if not existing:
        if not complete:
            record = _selected_document(info, kind)
        try:
            record, folder = delivery.load(case_id, record["id"])
            existing = True
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            delivery.publish(record, folder, verify)
            record, folder = delivery.load(case_id, record["id"])
    _check(record["binding"] == info["binding"] and record["documents"].get(kind, {}).get("file") == row["file"],
           "文稿或案件绑定已变化，请重新打开。", 409)
    # A lawyer may have edited the case file in WPS. Never overwrite or duplicate it.
    changed = intake.word.digest(_child(folder, row["file"])) != row["sha"]
    verify()
    receipt = dict(case_id=case_id, version_id=record["id"], destination=record["destination"],
                   existing=existing, changed=changed)
    return receipt, record if complete and not info["saved"] and not changed else None


def submit(task, arguments, runtime, db, agent, lock, tasks, grant):
    def current_task():
        _check(tasks.get(task["id"],grant()["token"]) is task and task["state"]=="reading"
               and (not task.get("agent") or (task["running"] and not task["stopped"].is_set())),
               "任务已变化，未保存。",409)

    def verify():
        with lock:
            current_task()

    with lock:
        current_task()
        _check(not task["writing"],"正在接收本次交付。",409)
        _check(set(arguments)=={"task_id","result"} and isinstance(arguments["result"],str)
               and len(arguments["result"].encode())<=MAX_SUBMISSION, "请仅交回成果清单 JSON。")
        draft = task["pleading"]
        delivery = Delivery(runtime,db,agent,draft["owner"])
        task["writing"] = True
    temp = None
    try:
        info, temp = delivery.build(task, arguments["result"])
        if temp and draft["mode"] == "rewrite":
            source = (draft["base"], draft["kind"], draft["base_sha256"])
            info = delivery.publish(info, Path(temp.name).resolve(), verify, editor_source=source)
        elif temp and (draft["autosave"] or draft.get("local_save")) and not info["missing"]:
            try:
                if draft.get("local_save"):
                    from .pleading_local import save_documents
                    info = save_documents(delivery, info, Path(temp.name).resolve(), verify)
                else:
                    info = delivery.publish(info,Path(temp.name).resolve(),verify)
            except (OSError,HTTPException) as exc:
                info["save_error"] = exc.detail if isinstance(exc,HTTPException) else "请检查工作成果目录权限与剩余空间。"
            except Exception as exc:
                # Only publication failed. Keep the checked draft after revalidating the task below.
                # Exception messages may contain private paths or document text.
                frame = traceback.extract_tb(exc.__traceback__, limit=-1)[0]
                LOG.error("文书自动保存异常 (%s, %s:%d)", type(exc).__name__, Path(frame.filename).name, frame.lineno)
                info["save_error"] = "自动保存时发生内部错误。请先下载初稿，再点「重试保存」。"
        with lock:
            current_task()
            if temp:
                if not info["saved"] and draft.get("local_save"):
                    info["save_local"] = True
                task["draft_info"] = info
                task["draft_result"] = view(info)
                if not info["saved"]:
                    task["draft_temp"],temp = temp,None
                if draft["mode"] == "rewrite":
                    report = f"《{draft['title']}》已另存为版本 {info['version']}，原稿已保留。"
                else:
                    report = f"收到 {len(info['documents'])} 份文书，{len(info['evidence'])} 项我方证据。"
                    if info["saved"]:
                        report += "已保存到本机文稿。" if info.get("local") else "已存入案件工作成果。"
                    else:
                        report += "成果暂存于本次任务，请及时保存或下载。"
            else:
                task["draft_result"] = info
                report = "请补充关键信息。" if info["question"] else "起草方案已就绪。"
            task["draft_turn"] = tasks.conversation_turn(task)
            tasks.finish(task,"done",report)
            if info.get("review_key"):
                # Keep only the existing live workspace and authorizations. The
                # retained history receives plan text, never the input objects.
                task["pleading"] = draft
            return {"state":"done","message":report}
    except OSError:
        raise HTTPException(409,"无法整理交付文件，请检查文件是否完整和可读。") from None
    finally:
        with lock:
            task["writing"] = False
        if temp:
            temp.cleanup()


def local(operation, body, runtime, db, agent, lock, tasks, grant, *, embedded=None):
    with lock:
        initial = grant()
    owner = initial.get("account","")
    delivery = Delivery(runtime,db,agent,owner)
    case_id = body.get("case_id")
    version_id = body.get("version_id")

    def verify():
        with lock:
            current = grant()
            _check(current["token"]==initial["token"] and current.get("account","")==owner,
                   "智能体连接已变化。",409)

    if operation in ("confirm", "resplit"):
        from . import pleading_plan
        _check(agent == "Harness" and embedded is not None, "请在 DeepSeek Harness 中审阅方案。", 403)
        if operation == "resplit":
            return pleading_plan.resplit(embedded, initial, body, verify)
        return pleading_plan.confirm(embedded, body, initial, db, lock, tasks, grant)
    if operation=="context":
        return intake.context(db,case_id)
    if operation=="skills":
        skills = [{k:v for k,v in row.items() if k!="path"} for row in intake.catalog(agent).values()]
        result = intake.preset_settings(runtime,agent,owner)
        verify()
        return dict(skills=skills,documents=intake.word.DOCS,**result)
    if operation=="history":
        items = delivery.history(case_id, body.get("series"), offset=body.get("offset", 0), limit=101)
        verify()
        return dict(items=items[:100], more=len(items)>100)
    task = None
    if body.get("id"):
        with lock:
            task = tasks.get(body["id"],initial["token"])
            grant(task["scopes"])
            info = task.get("draft_info")
            _check(info and info["id"]==version_id and info["case_id"]==case_id, "请重新打开本次成果。",409)
            temp = task.get("draft_temp")
            folder = Path(temp.name).resolve() if temp else None
    if not task or info["saved"]:
        info, folder = delivery.load(case_id,version_id)
    _check(folder, "临时文件已过期。",404)
    if operation=="load":
        if body.get("latest") is True and info["saved"]:
            newer = max(delivery.history(case_id, info["series"]), key=lambda row: row["version"], default=None)
            if newer and newer["version"] > info["version"]:
                info, _ = delivery.load(case_id, newer["id"])
        verify()
        return view(info)
    if operation=="editor":
        from .pleading_delivery import editor_copy
        try:
            result = editor_copy(info,folder,body.get("kind"))
        except OSError:
            raise HTTPException(409, "无法读取文书副本，请检查原文件后重试。") from None
        verify()
        return result
    if operation=="download":
        _check(type(body.get("save_to_case", False)) is bool, "请重新选择下载方式。")
        if not body.get("save_to_case"):
            return download(info,folder,body.get("file"))
    if operation=="open" and info["saved"] and not info.get("local"):
        from .task_pdf_split import open_directory
        from .case_visualization import _stat_version
        return open_directory((str(folder), *_stat_version(folder.lstat())[:2]), False)

    def current_temporary():
        current = grant(task["scopes"])
        _check(current["token"] == initial["token"] and current.get("account", "") == owner
               and tasks.get(task["id"], current["token"]) is task
               and task.get("draft_info") is info, "临时稿已变化，请重新打开。", 409)

    def check_temporary():
        with lock:
            current_temporary()

    def record_draft():
        if tasks.results:
            tasks.results.completed(task)
        if agent == "WorkBuddy":
            # A follow-up has its own short-lived handoff. Keep only the
            # published reference after the original draft grant expires.
            from .task_results import snapshot
            from .workbuddy_activity import _digest
            key = _digest(task["id"])
            for follow in tasks.items.values():
                if (follow.get("history_key") == key and follow.get("_owner", "") == owner
                        and follow["state"] != "cancelled" and follow["token"] == task["token"]):
                    follow["draft_version"] = snapshot(task)["draft_version"]
                    follow.pop("draft_temporary", None)
                    follow["draft_turn"] = task.get("draft_turn", 0)
                    tasks.checkpoint(follow["id"])
                    if tasks.results and not task.get("keep") and follow.get("keep"):
                        tasks.results.checkpoint(follow)

    def remember_saved(saved):
        with lock:
            current_temporary()
            task.update(draft_info=saved, draft_result=view(saved),
                        result="已保存到本机文稿。" if saved.get("local") else "已存入案件工作成果。")
            task.pop("draft_temp", None)
            record_draft()

    try:
        if operation=="download":
            _check(type(case_id) is int and set(body) <= {"id", "case_id", "version_id", "kind", "save_to_case"},
                   "请从文稿所在的任务选择下载。")
            receipt, saved = _case_document(delivery, info, folder, body.get("kind"),
                                            verify if info["saved"] else check_temporary)
            if saved is not None:
                remember_saved(saved)
                with lock:
                    tasks.checkpoint(task["id"])
                receipt["updated"] = view(saved)
            return receipt
        if operation=="save" and task:
            if not info["saved"]:
                if info.get("save_local"):
                    from .pleading_local import save_documents
                    saved = save_documents(delivery, info, folder, check_temporary)
                else:
                    saved = delivery.publish(info,folder,check_temporary)
                remember_saved(saved)
                return view(saved)
            return view(info)
        local_copy = not info["saved"] and task is not None and body.get("local") is True
        if operation=="revise" and (info["saved"] or local_copy):
            action = {k:body[k] for k in ("order","accept","decline","replacement") if k in body}
            _check(action, "请先选择修改内容。")
            if local_copy:
                _check(set(action) == {"replacement"} and "editor_sha256" in body,
                       "请在编辑器中保存当前文稿。", 409)
            if "editor_sha256" in body:
                digest = body["editor_sha256"]
                _check(set(action) == {"replacement"} and isinstance(digest, str) and len(digest) == 64
                       and all(char in "0123456789abcdef" for char in digest), "请重新打开要编辑的版本。", 409)
                action["editor_sha256"] = digest
            if "replacement" in action:
                _check(isinstance(action["replacement"],str) and action["replacement"] in info["documents"],
                       "请核对底稿类型。")
                try:
                    action["blob"] = b64decode(body.get("blob",""),validate=True)
                    _check(len(action["blob"])<=16*1024**2,"请使用 16 MiB 以内的底稿。")
                except (ValueError,TypeError,Error):
                    raise HTTPException(422,"请重新选择手改稿。") from None
                if action["blob"].startswith(bytes.fromhex("d0cf11e0a1b11ae1")):
                    _check("editor_sha256" not in action, "文书编辑器仅接受 DOCX。")
                    from .task_legacy_doc import convert_doc
                    action["blob"] = convert_doc(action["blob"])
                    _check(len(action["blob"])<=16*1024**2,"手改稿转换后超过 16 MiB，请精简图片后重试。")
            if local_copy:
                from .pleading_local import save_temporary
                saved = save_temporary(delivery, info, folder, action, check_temporary)
                with lock:
                    # Keep the temporary batch intact. History gets only references to
                    # individual files the user explicitly saved, never a task grant.
                    copies = task.setdefault("local_drafts", {})
                    copies.pop(action["replacement"], None)
                    copies[action["replacement"]] = saved["id"]
                    record_draft()
                return view(saved)
            with TemporaryDirectory(prefix="stella-revision-") as temp:
                staged = Path(temp).resolve()
                revised = delivery.revise(info,folder,staged,action)
                if "editor_sha256" in action:
                    original = (version_id, action["replacement"], action["editor_sha256"])
                    return view(delivery.publish(revised,staged,verify,editor_source=original))
                return view(delivery.publish(revised,staged,verify))
    except OSError:
        raise HTTPException(409,"保存失败，请检查目录权限和剩余空间，原版本仍保留。") from None
    raise HTTPException(422,"请先保存初稿并核对操作。")
