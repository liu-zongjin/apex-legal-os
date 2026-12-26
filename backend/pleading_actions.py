"""Shared local actions for the two independently authorized task pools."""
from __future__ import annotations

from base64 import b64decode
from binascii import Error
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
import traceback

from fastapi import HTTPException

from . import pleading_tasks as intake
from .pleading_delivery import Delivery, download, view
from .workbuddy_tasks import MAX_SUBMISSION, _check

LOG = logging.getLogger(__name__)


def submit(task, arguments, runtime, db, agent, lock, tasks, grant):
    def current_task():
        _check(tasks.get(task["id"],grant()["token"]) is task and task["state"]=="reading"
               and (not task.get("codex") or (task["running"] and not task["stopped"].is_set())),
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
        if temp and draft["autosave"] and not info["missing"]:
            try:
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
                task["draft_info"] = info
                task["draft_result"] = view(info)
                if not info["saved"]:
                    task["draft_temp"],temp = temp,None
                report = f"收到 {len(info['documents'])} 份文书，{len(info['evidence'])} 项我方证据。"
                report += "已存入案件工作成果。" if info["saved"] else "成果暂存于本次任务，请及时下载。"
            else:
                task["draft_result"] = info
                report = "请补充关键信息。" if info["question"] else "起草方案已就绪。"
            tasks.finish(task,"done",report)
            return {"state":"done","message":report}
    except OSError:
        raise HTTPException(409,"无法整理交付文件，请检查文件是否完整和可读。") from None
    finally:
        with lock:
            task["writing"] = False
        if temp:
            temp.cleanup()


def local(operation, body, runtime, db, agent, lock, tasks, grant):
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

    if operation=="context":
        return intake.context(db,case_id)
    if operation=="skills":
        skills = [{k:v for k,v in row.items() if k!="path"} for row in intake.catalog(agent).values()]
        return dict(skills=skills,presets=intake.presets(runtime,agent,owner),documents=intake.word.DOCS)
    if operation=="history":
        return dict(items=delivery.history(case_id))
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
        return view(info)
    if operation=="download":
        return download(info,folder,body.get("file"))
    if operation=="open" and info["saved"]:
        from .task_pdf_split import open_directory
        from .case_visualization import _stat_version
        return open_directory((str(folder), *_stat_version(folder.lstat())[:2]), False)
    try:
        if operation=="save" and task:
            if not info["saved"]:
                info = delivery.publish(info,folder,verify)
                with lock:
                    _check(tasks.get(task["id"],grant(task["scopes"])["token"]) is task, "任务已变化。",409)
                    task.update(draft_info=info,draft_result=view(info),result="已存入案件工作成果。")
                    task.pop("draft_temp",None)
                    if tasks.results:
                        tasks.results.completed(task)
            return view(info)
        if operation=="revise" and info["saved"]:
            action = {k:body[k] for k in ("order","accept","decline","replacement") if k in body}
            _check(action, "请先选择修改内容。")
            if "replacement" in action:
                _check(isinstance(action["replacement"],str) and action["replacement"] in info["documents"],
                       "请核对底稿类型。")
                try:
                    action["blob"] = b64decode(body.get("blob",""),validate=True)
                    _check(len(action["blob"])<=16*1024**2,"请使用 16 MiB 以内的底稿。")
                except (ValueError,TypeError,Error):
                    raise HTTPException(422,"请重新选择手改稿。") from None
                if action["blob"].startswith(bytes.fromhex("d0cf11e0a1b11ae1")):
                    from .task_legacy_doc import convert_doc
                    action["blob"] = convert_doc(action["blob"])
                    _check(len(action["blob"])<=16*1024**2,"手改稿转换后超过 16 MiB，请精简图片后重试。")
            with TemporaryDirectory(prefix="stella-revision-") as temp:
                staged = Path(temp).resolve()
                revised = delivery.revise(info,folder,staged,action)
                return view(delivery.publish(revised,staged,verify))
    except OSError:
        raise HTTPException(409,"保存失败，请检查目录权限和剩余空间，原版本仍保留。") from None
    raise HTTPException(422,"请先保存初稿并核对操作。")
