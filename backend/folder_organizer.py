"""Case-bound review, one authorized analysis and journalled execution."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import subprocess
import threading
import time
from collections import Counter
from copy import deepcopy
from io import BytesIO
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from . import attachment_preview
from . import folder_organizer_context as crosscheck
from . import folder_organizer_routing as routing
from . import folder_organizer_io as disk, folder_organizer_plan as plan
from . import folder_organizer_store as store, folder_organizer_views as views
from .folder_organizer_store import check
from .matter_local_links import local
from .platform_files import has_opener, has_picker, run

RECIPIENTS = ("native", "codex", "workbuddy", "harness", "kimi")
FILE_STATES = ("applying", "undoing", "rebuilding", "interrupted")
CHOICES = dict(
    strategy=plan.STRATEGIES,
    business=plan.BUSINESS,
    date_style=("date", "event"),
    evidence=("party", "stage"),
    special=(True, False),
)
JOBS = {}
logger = logging.getLogger(__name__)


def select_folder(kind):
    check(has_picker(), "当前设备无法选择目录", 501)
    prompt = "选择独立副本目录" if kind == "copy" else "选择参考文件夹，仅统计目录结构"
    try:
        result = run(
            ["osascript", "-e", f'POSIX path of (choose folder with prompt "{prompt}")'],
            text=True,
            capture_output=True,
            timeout=120,
        )
        if result.returncode and "-128" in result.stderr:
            return None
        check(not result.returncode and result.stdout.strip(), "未能选择目录")
        path = Path(result.stdout.strip()).resolve(strict=True)
        check(path.parent != path, "请选择具体文件夹")
        return path
    except (OSError, RuntimeError, subprocess.SubprocessError):
        raise HTTPException(409, "目录无法访问或选择超时") from None


def read(db, case_id, body):
    key, rev = body.get("draft_id"), body.get("revision")
    check(isinstance(key, str) and type(rev) is int)
    with db() as c:
        return store.load(c, case_id, key, rev)


def require_current(data):
    check(
        data.get("classification_version") == store.CLASSIFICATION_VERSION, "旧版分类已停用，请重新预览后再继续"
    )


def _layout(data, dirs, *, skipped=None):
    """Compare the same scope and relative paths that the user approved."""
    protected = disk.protected_directories(data["names"])
    occupied, vacated, report = set(), set(), []
    for f in data["files"]:
        if data["copy"] and f["action"] != "copy":
            continue
        target = f["dst"] if f["action"] in ("copy", "move", "stay") else f["src"]
        occupied.update(p.as_posix() for p in Path(target).parents)
        if f["action"] == "move":
            vacated.update(p.as_posix() for p in Path(f["src"]).parents)
    # Reuse the same scan. Do not walk through links or inspect skipped items.
    children = {Path(p).parent.as_posix() for p in dirs}
    hidden = {Path(p).parent.as_posix() for p, _ in (skipped or ()) if Path(p).name != ".DS_Store"}
    for name in sorted(set(dirs) - occupied):
        if disk.path_key(name.split("/")[0]) in protected:
            reason = "系统归档目录，保留"
        elif skipped is not None and name in hidden:
            reason = "含跳过的项目，保留"
        elif skipped is not None and name in children:
            reason = "仍有子目录，保留"
        elif name not in vacated:
            reason = "不在本次移出范围，保留"
        elif skipped is None:
            reason = "移出后检查，仅清理空目录"
        elif data.get("cleanup_version", 1) < disk.CLEANUP_VERSION:
            reason = "本批移出后未见其他材料，可重新检查清理"
        else:
            reason = "未见其他材料，目录身份、标签或权限等保护条件未通过"
        report.append([name, reason])
    return report


def _verify_layout(db, data):
    root, meta = store.binding(db, data["case_id"], data, exclusive=True)
    dest = store.copy_check(db, data["copy"]) if data["copy"] else root
    report = disk.status(db, data["case_id"], data["id"])
    ops = {r["id"]: r for r in (report or {}).get("items", [])}
    expected = {}
    for f in data["files"]:
        if data["copy"] and f["action"] != "copy":
            continue
        op = ops.get(f["id"], {})
        path = f["dst"] if f["action"] in ("copy", "move", "stay") else f["src"]
        expected[path] = op.get("output_version") or f["version"]
    whole = not data["copy"] and data.get("paths") == [store.ROOT]
    if whole:
        files, dirs, skipped = store.inventory(root, meta["names"], [store.ROOT])
        actual = {f["src"]: f["version"] for f in files}
    else:
        actual = {p: store.version(dest, p) for p in expected}
        dirs, skipped = [], []
    changed = [p for p, v in expected.items() if actual.get(p) != v]
    return dict(total=len(expected), changed=changed, extra=sorted(actual.keys() - expected.keys()),
                folders=_layout(data, dirs, skipped=skipped), skipped=len(skipped), whole=whole)


def public(data):
    output = {
        k: v
        for k, v in data.items()
        if k
        not in (
            "root",
            "binding",
            "bound_at",
            "copy",
            "before",
            "previous",
            "dirs",
            "names",
            "parents",
            "model_revision",
            "_crosscheck",
        )
    }
    output["outdated"] = data.get("classification_version") != store.CLASSIFICATION_VERSION
    output["needs_route_review"] = not output["outdated"] and routing.pending_review(data)
    output["files"] = [{k: v for k, v in f.items() if k != "version"} for f in data["files"]]
    output["copy"] = data["copy"]["path"] if data.get("copy") else ""
    if data["state"] == "preview" and not data.get("copy") and data.get("paths") == [store.ROOT]:
        output["other_folders"] = _layout(data, data["dirs"])
    if data["state"] in ("complete", "partial"):
        output["result_root"] = output["copy"] or data["root"]
    if (data.get("state") == "preview" and data.get("business") == "court"
            and not output["outdated"] and not data.get("book_check_incomplete")):
        crosscheck.show_compilation_clues(output["files"])
    if data.get("state") == "preview" and not output["outdated"] and data.get("route_review_version"):
        routing.suggest_alternatives(data, output["files"])
    output["can_restore"] = bool(data.get("previous"))
    job = JOBS.get(data["id"])
    output["running"] = bool(job)
    if job:
        output["progress"] = job["progress"]
    return output


def checkpoint(data):
    data["previous"] = deepcopy(
        {
            k: v
            for k, v in data.items()
            if k
            in (
                *CHOICES,
                "subtype",
                "reason",
                "files",
                "strategy_locked",
                "business_locked",
                "recommendation",
                "parents",
                "book_check_incomplete",
            )
        }
    )


def verify_files(db, data, files):
    root, _ = store.binding(db, data["case_id"], data, exclusive=True)
    for f in files:
        check(store.version(root, f["src"]) == f["version"], "清单中的原件已发生变化，请重新扫描")
    return root


def _preview_source(db, case_id, body):
    """Resolve only this revision's original, even when its destination was edited."""
    data = read(db, case_id, body)
    check(data["state"] == "preview", "本次整理已开始或结束，请回到案件文件查看")
    item = next((f for f in data["files"] if f["id"] == body.get("file_id")), None)
    check(item, "这份文件不在本次整理范围内", 404)
    root, _ = store.binding(db, case_id, data, exclusive=True)
    scope = ("organizer", case_id, data["id"], data["revision"], item["id"])
    version = item["version"]
    limit = attachment_preview.MAX_PREVIEW_BYTES
    path = Path(item["src"])
    if path.suffix.lower() == ".pdf" and "证据册" in path.stem:
        # A local book can occupy the full existing two-document byte budget.
        limit *= 2
    check(version[2] <= limit, f"文件超过 {limit // (1024 * 1024)} MB，无法快速预览", 413)
    try:
        # Reuse the organizer's anchored, no-follow file access. A cached PDF
        # still needs the same binding and unchanged source on every page.
        with disk._file(root, data["binding"], item["src"]) as source:
            source.verify_parent()
            if body.get("preview_id"):
                source.check(version)
                return scope, source.path.name, None
            with source.read(version) as handle:
                content = handle.read(version[2] + 1)
                check(len(content) == version[2] and store.vstat(os.fstat(handle.fileno())) == version)
            source.verify_parent()
            source.check(version)
    except (OSError, disk._Conflict):
        raise HTTPException(409, "原件已变化或无法读取，请重新扫描") from None
    return scope, source.path.name, content


def parents(data):
    roots = (Path(data["root"]), Path(data["copy"]["path"]) if data.get("copy") else Path(data["root"]))
    found = {}
    for f in data["files"]:
        if f["keep"] or f.get("review") or f.get("issue"):
            continue
        for root, key in zip(roots, ("src", "dst")):
            path = (root / f[key]).parent
            while path != root and str(path) not in found:
                found[str(path)] = store.identity(path) if os.path.lexists(path) else None
                path = path.parent
    return found


def render(data):
    plan.render(data)
    data["parents"] = parents(data)


def scan(db, case_id, body):
    root, meta = store.binding(db, case_id, exclusive=True)
    paths = body.get("paths", [store.ROOT])
    token = body.get("copy_token")
    check(token is None or isinstance(token, str) and token, "请选择有效的副本位置", 400)
    copy = store.chosen(db, case_id, token) if token else None
    target = "copy-" + hashlib.sha256(store.encode(copy).encode()).hexdigest()[:24] if copy else "original"
    with db() as c:
        view = store.current(c, case_id, target)
        if view.get("root") != str(root) or view.get("binding") != meta["binding"]:
            view["items"] = {}
        previous = [
            json.loads(row[0])
            for row in c.execute(
                "SELECT json_extract(body,'$.habit') FROM folder_organizer_views "
                "WHERE json_extract(body,'$.habit') IS NOT NULL ORDER BY updated DESC LIMIT 100"
            )
        ]
    files, dirs, skipped = store.inventory(root, meta["names"], paths)
    store.restore_mappings(files, view)
    data = dict(
        meta,
        case_id=case_id,
        id=store.uid(),
        revision=0,
        state="preview",
        files=files,
        dirs=dirs,
        paths=paths,
        skipped=skipped,
        all=body.get("all") is True,
        copy=copy,
        target=target,
        view_revision=view["revision"],
        mode="smart",
        progress="",
        error="",
    )
    rules = Counter(store.patterns(dirs))
    extra = body.get("rules", {})
    check(
        isinstance(extra, dict)
        and all(
            k in ("date", "event", "time", "party", "kind", "special", "pin")
            and type(v) is int
            and 0 <= v <= 100000
            for k, v in extra.items()
        ),
        "参考规则无效",
        400,
    )
    rules.update(extra)
    biz, _ = plan.business(
        data["context"], " ".join(f["src"] for f in files if not plan.REFERENCE.search(f["src"]))
    )
    matches = [h for h in previous if h["business"] == biz]
    for h in matches:
        rules[h["strategy"]] += 2
        rules[h["date_style"]] += 2
    plan.initialize(data, rules)
    if extra.get("date") or extra.get("event"):
        data["date_style"] = "event" if extra.get("event", 0) > extra.get("date", 0) else "date"
    if any(extra.get(key) for key in plan.STRATEGIES):
        strategy = max(plan.STRATEGIES, key=lambda key: extra.get(key, 0))
        data.update(strategy=strategy, recommendation=strategy, reason="优先参考指定文件夹的分类方式")
    if matches:
        data.update(special=matches[0]["special"], evidence=matches[0]["evidence"])
    for f in files:
        if f.get("unchanged") and copy:
            old = view["items"][f["id"]]
            if store.version(Path(copy["path"]), old["path"]) != old["version"]:
                f.update(uncertain=True, keep=True, reason="已有副本已移动或被编辑，请核对")
            else:
                f.update(keep=True, reason="已有副本，保留既有位置。全案重排请使用新的独立目录")
        if not data["all"] and not copy and not f.get("unchanged") and "/" in f["src"]:
            folder = f["src"].rsplit("/", 1)[0]
            if (
                f["special"]
                and ("鉴定" in folder or meta["names"]["contract"] in folder)
                or plan.date_of(folder)
                and any(k in folder for k in ("一审", "二审", "仲裁", "执行"))
            ):
                f.update(keep=True, manual=True, reason="检测到已有手工分类，默认保留位置")
    render(data)
    store.update(db, data)
    return data


def edit_file(f, fields):
    allowed = (
        "stage",
        "party",
        "kind",
        "special",
        "event",
        "group",
        "received",
        "submitted",
        "override",
        "keep",
    )
    check(isinstance(fields, dict) and fields and set(fields) <= set(allowed), "无效的更正项", 400)
    for key, value in fields.items():
        if key == "keep":
            check(type(value) is bool, "请选择是否保留", 400)
        else:
            check(isinstance(value, str), "无效的分类", 400)
            value = value.strip()
            if key == "override":
                check(
                    not value
                    or disk.valid_relative(value)
                    and Path(value).suffix.lower() == Path(f["src"]).suffix.lower(),
                    "请填写有效相对路径，保留原扩展名",
                    400,
                )
            elif key in ("received", "submitted"):
                check(not value or value == plan.date_of(value), "请按 YYYY-MM-DD 填写有效日期", 400)
                f[key + "_estimated"] = False
                f["estimated"] = any(
                    f.get(k) and f.get(k + "_estimated", f["estimated"])
                    for k in ("received", "submitted")
                    if k != key
                )
            else:
                check(
                    value == plan.part(value) and (key not in ("stage", "kind") or value),
                    "分类含无效字符或过长",
                    400,
                )
            f.update(locked=True, basis="manual", reason="已手工更正")
            f.pop("route", None)
            f.pop("route_adjusted", None)
            f.pop("review_note", None)
            f.pop("preparation", None)
            f.pop("book_match", None)
            if key != "override":
                f.setdefault("manual_labels", {})[key] = value
            if key in ("party", "special", "kind", "stage") or key in ("submitted", "received") and value:
                f.pop("conflict", None)
        f[key] = value


def revise(data, body):
    if body.get("reclassify") is True:
        check(
            data.get("classification_version") != store.CLASSIFICATION_VERSION, "已使用当前分类，请重新打开预览"
        )
        options = {key: data[key] for key in CHOICES if key in data}
        if not data.get("business_locked"):
            options.pop("business", None)
        else:
            options["subtype"] = data.get("subtype", "")
        old = data["files"]
        data["files"] = [
            {
                k: v
                for k, v in f.items()
                if k in ("id", "src", "version", "supported", "manual", "prior", "unchanged", "uncertain")
            }
            for f in old
        ]
        plan.initialize(data, data["rules"])
        data.update(options, error="", progress="")
        for f, prior in zip(data["files"], old):
            if data.get("business_locked"):
                f.update(plan.suggest(data["context"], f, data["business"], data["names"]["contract"]))
            f["keep"] = prior["keep"] or bool(plan.REFERENCE.search(f["src"]))
            if prior.get("locked"):
                # Old drafts did not record which fields changed. Keep their
                # explicit destinations; require a check of inherited guesses.
                f.update(
                    {
                        key: prior[key]
                        for key in (
                            *plan.REFINE_FIELDS,
                            "override",
                            "locked",
                            "received_estimated",
                            "submitted_estimated",
                        )
                        if key in prior
                    }
                )
                f.update(basis="manual", conflict="旧版手工更正，请核对位置", reason="保留旧版更正")
        data.pop("previous", None)
        render(data)
        return
    require_current(data)
    if body.get("review_routes") is True:
        check(set(body) <= {"draft_id", "revision", "review_routes"} and routing.pending_review(data),
              "整理预览已更新，请重新打开整理记录")
        checkpoint(data)
        routing.review(data, plan.inputs(data))
    elif body.get("restore") is True:
        previous = data.pop("previous", None)
        check(previous, "没有可恢复的预览")
        for key in ("business_locked", "strategy_locked"):
            data.pop(key, None)
        data.update(previous)
    else:
        checkpoint(data)
        options = body.get("options", {})
        check(isinstance(options, dict) and set(options) <= {*CHOICES, "subtype"}, "选项无效", 400)
        if any(data.get(key) != value for key, value in options.items()):
            for f in data["files"]:
                f.pop("route", None)
                f.pop("route_adjusted", None)
        for key, value in options.items():
            if key == "subtype":
                check(isinstance(value, str) and value and value == plan.part(value), "请输入非诉业务类型", 400)
            else:
                check(value in CHOICES[key], "选项无效", 400)
            if key in ("strategy", "business", "subtype"):
                data["strategy_locked" if key == "strategy" else "business_locked"] = True
            data[key] = value
        if "business" in options:
            for f in data["files"]:
                if not f.get("locked"):
                    if data["business"] != "court":
                        f.pop("book_match", None)
                        f.pop("preparation", None)
                    if "stage" not in f.get("manual_labels", {}):
                        f["stage"] = plan.suggest(data["context"], f, data["business"])["stage"]
                    f["folders"] = []
        if "ids" in body:
            ids = body["ids"]
            check(
                isinstance(ids, list)
                and 1 <= len(ids) <= len(data["files"])
                and all(isinstance(k, str) for k in ids)
            )
            index = {f["id"]: f for f in data["files"]}
            check(set(ids) <= set(index))
            for key in set(ids):
                edit_file(index[key], body.get("fields"))
        if "scope" in body:
            scope = body["scope"]
            check(
                isinstance(scope, list)
                and all(isinstance(k, str) for k in scope)
                and set(scope) <= {f["id"] for f in data["files"]},
                "请重新选择整理范围",
                400,
            )
            selected = set(scope)
            for f in data["files"]:
                f["keep"] = f["id"] not in selected
    data.update(error="", progress="")
    render(data)


def authorized(db, case_id, draft_id, revision, agent):
    data = read(db, case_id, dict(draft_id=draft_id, revision=revision))
    check(
        data["state"] == "waiting"
        and data["agent"] == agent
        and agent in RECIPIENTS[1:]
        and data["expires"] > time.time(),
        "本次授权已过期或任务已切换",
        409,
    )
    require_current(data)
    verify_files(db, data, plan.inputs(data))
    return data


def agent_request(get_db, case_id, draft_id, revision, agent, *, include_data=False):
    data = authorized(get_db, case_id, draft_id, revision, agent)
    files = plan.inputs(data)
    return dict(
        **({"data": data} if include_data else {
            "prompt": routing.goal(data) if data.get("folder_only") else plan.prompt(data, files)
        }),
        mode=data["mode"],
        paths=data["paths"],
        expires=data["expires"],
        files=[dict(id=f["id"], path=f["src"]) for f in files],
    )


def finish_analysis(db, data, result, *, folder_only=False):
    checkpoint(data)
    if folder_only:
        routing.apply(data, result, plan.inputs(data))
        plan.render(data)
    else:
        plan.apply_result(data, result)
    data.pop("folder_only", None)
    if data["mode"] != "refine":
        data["book_check_incomplete"] = bool(data.get("_crosscheck", {}).get("incomplete"))
    data.pop("_crosscheck", None)
    data.update(state="preview", progress="", error="", parents=parents(data))
    store.update(db, data)


def agent_result(get_db, case_id, draft_id, revision, agent, result, *, folder_only=False):
    data = authorized(get_db, case_id, draft_id, revision, agent)
    finish_analysis(get_db, data, result, folder_only=folder_only)
    return dict(ok=True, draft_id=draft_id, case_id=case_id, revision=data["revision"])


def model_check(models, data):
    check(
        any(m["value"] == data["model"] and m["revision"] == data["model_revision"] for m in models()["items"]),
        "请在 AI 设置接入模型并重新核对本次接收方",
        409,
    )


def claim_disk(db, data, state):
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        check(
            not c.execute(
                "SELECT 1 FROM folder_organizer_drafts WHERE case_id=? AND id<>? "
                "AND state IN ('applying','undoing','rebuilding','interrupted')",
                (data["case_id"], data["id"]),
            ).fetchone(),
            "本案还有未结束的整理，请先从历史恢复或撤销",
        )
        view = store.current(c, data["case_id"], data["target"])
        if state == "undoing":
            disk.check_undo_order(c, data["case_id"], data["id"])
        if state == "applying":
            check(view["revision"] == data["view_revision"], "文件分类已变化，请重新扫描")
            if view.get("binding") != data["binding"] or view.get("root") != data["root"]:
                data["reset_view"] = True
        else:
            for f in data["files"]:
                entry = view["items"].get(f["id"])
                if not entry or f["action"] in ("keep", "review"):
                    continue
                previous = data.get("before", {}).get(f["id"])
                check(
                    entry["batch"] == data["id"]
                    or previous
                    and entry["batch"] == previous["batch"]
                    or entry["path"] == f["src"]
                    and not f.get("result"),
                    "后续批次已整理其中的文件，请先撤销较新的批次",
                )
        data.update(state=state, error="", progress="正在核对文件")
        store.save(c, data)
        c.commit()


def run_disk(db, data, action, job):
    args = (db, data["case_id"], data["id"])
    root, _ = store.binding(db, data["case_id"], data, exclusive=True)
    dest = store.copy_check(db, data["copy"]) if data["copy"] else None

    def progress(n, total):
        job["progress"] = f"已核对 {n} / {total} 份文件"

    options = dict(should_stop=job["stop"].is_set, progress=progress)
    if action == "execute":
        items = [f for f in data["files"] if f["action"] in ("move", "copy")]
        report = disk.execute(*args, root, items, copy_root=dest, parents=data["parents"], **options)
    elif action == "undo":
        report = disk.undo(*args, root, **options)
    elif action in ("rebuild", "cleanup"):
        if action == "cleanup":
            disk.cleanup(*args, root)
        report = disk.status(*args)
        check(report, "找不到整理日志")
    else:
        report = disk.recover(*args, root, **options)
    views.publish(db, data, report)


def schedule(db, data, work):
    key = data["id"]
    job = JOBS[key] = dict(progress=data["progress"], stop=threading.Event())
    rev = data["revision"]

    async def background():
        try:
            await work(job)
        except Exception as exc:
            # An interrupted background job must remain discoverable on restart.
            if not isinstance(exc, HTTPException):
                logger.exception("Organizer background task failed")
            with db() as c:
                saved = store.load(c, data["case_id"], key)
                if saved["revision"] == rev:
                    journal = c.execute(
                        "SELECT 1 FROM folder_organizer_batches WHERE case_id=? AND batch_id=?",
                        (data["case_id"], key),
                    ).fetchone()
                    saved.update(
                        state="interrupted" if journal else "preview",
                        progress="",
                        error=exc.detail
                        if isinstance(exc, HTTPException) and exc.status_code in (409, 422)
                        else "本次处理未完成，请检查权限、模型及文件状态后重试",
                    )
                    store.save(c, saved)
                    c.commit()
        finally:
            JOBS.pop(key, None)

    job["task"] = asyncio.create_task(background())
    return public(data)


def register(app, db, *, models, parse_file, call_ai, require_action, ocr_config=None, ocr_page=None):
    def gate(request: Request):
        local(request)
        require_action(request)
        check(
            request.method == "GET"
            or request.headers.get("content-type", "").split(";")[0] == "application/json",
            "请从 Stella 本机页面操作",
            403,
        )
        store.schema(db)

    router = APIRouter(dependencies=[Depends(gate)])
    views.register(router, db)

    @router.post("/api/case-manager/cases/{case_id}/organizer/open-folder")
    def organizer_open_folder(case_id: int, body: dict):
        # Never accept a desktop path from the page, including for old results.
        data = read(db, case_id, body)
        check(data["state"] in ("complete", "partial"), "请在整理结束后打开文件夹")
        root, _ = store.binding(db, case_id, data, exclusive=True)
        destination = store.copy_check(db, data["copy"]) if data["copy"] else root
        check(has_opener(), "系统不支持打开文件夹", 501)
        try:
            run(["open", str(destination)], check=True, timeout=15)
        except (OSError, subprocess.SubprocessError):
            raise HTTPException(409, "无法打开整理后的文件夹，请检查目录位置和访问权限") from None
        return {"ok": True}

    @router.get("/api/case-manager/cases/{case_id}/organizer/home")
    def organizer_home(case_id: int, brief: bool = False):
        with db() as c:
            case = c.execute("SELECT title FROM case_manager_cases WHERE id=?", (case_id,)).fetchone()
            check(case, "案件不存在", 404)
            b = c.execute(
                "SELECT real_path FROM case_manager_folder_bindings WHERE case_id=?", (case_id,)
            ).fetchone()
            current = c.execute(
                "SELECT v.target, d.id FROM folder_organizer_views v JOIN folder_organizer_drafts d "
                "ON v.case_id=d.case_id AND json_extract(v.body,'$.habit_batch')=d.id "
                "WHERE v.case_id=? AND d.state='complete' AND json_extract(v.body,'$.root')=? "
                "AND json_extract(v.body,'$.items')<>'{}' ORDER BY d.updated DESC LIMIT 1",
                (case_id, b[0] if b else ""),
            ).fetchone()
            latest = dict(current) if current else None
            if brief:
                return {"last_view": latest}
            recent = c.execute(
                "SELECT id,revision,state,updated,json_extract(body,'$.strategy') AS strategy,"
                "json_array_length(body,'$.files') AS count FROM folder_organizer_drafts "
                "WHERE case_id=? ORDER BY updated DESC LIMIT 40",
                (case_id,),
            ).fetchall()
        return dict(
            bound=b[0] if b else "",
            last_view=latest,
            title=case[0],
            history=[dict(r) for r in recent],
            models=models(),
            ocr=dict(
                provider="SCNet · 超算互联网",
                configured=bool(ocr_page and ocr_config and ocr_config.key()),
                revision=ocr_config.revision() if ocr_config else "",
            ),
        )

    @router.post("/api/case-manager/cases/{case_id}/organizer/pick")
    def organizer_pick(case_id: int, body: dict):
        store.binding(db, case_id, exclusive=True)
        kind = body.get("kind")
        check(kind in ("copy", "reference"), "选择类型无效", 400)
        path = select_folder(kind)
        if not path:
            return dict(cancelled=True)
        if kind == "copy":
            return store.choice(db, case_id, path)
        return dict(label=path.name, **store.reference(path))

    @router.post("/api/case-manager/cases/{case_id}/organizer/scan")
    def organizer_scan(case_id: int, body: dict):
        return public(scan(db, case_id, body))

    @router.post("/api/case-manager/cases/{case_id}/organizer/preview")
    async def organizer_preview(case_id: int, body: dict):
        page, token = body.get("page", 1), body.get("preview_id", "")
        check(
            body.keys() <= {"draft_id", "revision", "file_id", "page", "preview_id"}
            and type(page) is int
            and page >= 1
            and isinstance(token, str)
            and len(token) <= 128,
            "预览参数无效",
            400,
        )
        scope, name, content = await run_in_threadpool(_preview_source, db, case_id, body)
        try:
            if token:
                response = await attachment_preview.preview_page(scope, token, page)
            elif len(content) > attachment_preview.MAX_PREVIEW_BYTES:
                check(content[:1024].lstrip().startswith(b"%PDF-"), "证据册不是有效的 PDF", 415)
                response = await attachment_preview._render_pdf(scope, content, page)
            else:
                response = await attachment_preview.preview_response(scope, name, content, page)
        except HTTPException as exc:
            # Mail and court attachments offer a download. This source is already local.
            reason, download, _ = str(exc.detail).partition("，请下载")
            if not download:
                raise
            hint = "请打开原件输入密码查看" if "已加密" in reason else "请在案件文件中打开原件"
            raise HTTPException(exc.status_code, f"{reason}，{hint}") from exc
        if response.media_type == "text/plain":
            # Change only the renderer's appended truncation notice, never source text.
            notice = "\n\n— 仅显示前 50 万字，请下载查看全文 —".encode()
            if response.body.endswith(notice) and len(response.body.decode()) > 500_000:
                local_notice = "\n\n— 仅显示前 50 万字，请打开原件查看全文 —".encode()
                response.body = response.body[: -len(notice)] + local_notice
                response.headers["Content-Length"] = str(len(response.body))
        if "X-Preview-Pages" in response.headers:
            from PIL import Image

            with Image.open(BytesIO(response.body)) as image:
                response.headers["X-Preview-Width"] = str(image.width)
                response.headers["X-Preview-Height"] = str(image.height)
        return response

    @router.get("/api/case-manager/cases/{case_id}/organizer/draft")
    def organizer_draft(case_id: int, draft_id: str, brief: bool = False):
        with db() as c:
            if brief:
                row = c.execute(
                    "SELECT revision,state,json_extract(body,'$.expires') FROM folder_organizer_drafts "
                    "WHERE case_id=? AND id=?",
                    (case_id, draft_id),
                ).fetchone()
                check(row, "未找到本案整理方案", 404)
                job = JOBS.get(draft_id)
                return dict(
                    revision=row[0],
                    state=row[1],
                    expires=row[2],
                    running=bool(job),
                    progress=job["progress"] if job else "",
                )
            data = store.load(c, case_id, draft_id)
        result = public(data)
        if data["state"] == "complete" and not result["running"]:
            try:
                result["layout_check"] = _verify_layout(db, data)
            except (OSError, HTTPException):
                result["layout_check"] = {"error": "无法核对当前目录，请检查绑定或访问权限"}
        return result

    @router.post("/api/case-manager/cases/{case_id}/organizer/revise")
    def organizer_revise(case_id: int, body: dict):
        data = read(db, case_id, body)
        check(data["state"] == "preview")
        store.binding(db, case_id, data, exclusive=True)
        if data["copy"]:
            store.copy_check(db, data["copy"])
        if body.get("reclassify") is True or body.get("review_routes") is True:
            verify_files(db, data, [f for f in data["files"] if not f["keep"]])
        revise(data, body)
        store.update(db, data)
        return public(data)

    @router.post("/api/case-manager/cases/{case_id}/organizer/analyze")
    async def organizer_analyze(case_id: int, body: dict):
        data = read(db, case_id, body)
        check(data["state"] == "preview" and body.get("approved") is True and data["id"] not in JOBS)
        require_current(data)
        agent, mode = body.get("agent"), body.get("mode")
        check(agent in RECIPIENTS and mode in ("smart", "full", "refine"), "请核对阅读方式及接收方", 400)
        instruction = body.get("instruction", "")
        check(
            isinstance(instruction, str)
            and len(instruction) <= 2000
            and (mode != "refine" or instruction.strip()),
            "请填写调整要求，最长 2000 字",
            400,
        )
        allow_ocr = agent == "native" and mode != "refine" and body.get("ocr") is True
        if allow_ocr:
            check(
                ocr_page and ocr_config and ocr_config.key(), "尚未配置 SCNet OCR，请先在设置中配置或关闭云 OCR"
            )
            ocr_revision = body.get("ocr_revision")
            ocr_key = ocr_config.key()
            check(ocr_revision == ocr_config.revision() and ocr_key, "SCNet OCR 配置已变化，请重新核对")
        data.update(
            mode=mode,
            agent=agent,
            instruction=instruction,
            ocr=allow_ocr,
            expires=time.time() + 7200,
            error="",
            progress="正在准备分析",
        )
        files = plan.inputs(data)
        check(files, "当前没有待识别材料，请检查保留项和手工更正", 400)
        root = await run_in_threadpool(verify_files, db, data, files)
        data.pop("_crosscheck", None)
        compare = body.get("crosscheck") is True and mode != "refine" and data["business"] == "court"
        data["folder_only"] = agent != "native" and mode == "smart" and not compare

        async def correlate(live):
            data["_crosscheck"] = await run_in_threadpool(
                crosscheck.build, root, files, data["context"].get("title") or "", live
            )
            live()
            await run_in_threadpool(verify_files, db, data, files)

        if agent != "native":
            if compare:
                await correlate(lambda: check(time.time() < data["expires"], "本次授权已过期"))
            data.update(state="waiting", progress="等待授权或第三方交回建议")
            store.update(db, data)
            return public(data)
        data.update(state="analyzing", model=body.get("model"), model_revision=body.get("model_revision"))
        model_check(models, data)
        store.update(db, data)

        async def work(job):
            def live():
                check(not job["stop"].is_set() and time.time() < data["expires"], "本次分析已停止或授权已过期")

            async def progress(message):
                live()
                job["progress"] = message

            async def guarded(model, messages):
                await progress("正在分析 · " + data["model"])
                check(model == data["model"], "所选模型已变化，请重新核对")
                model_check(models, data)
                answer, reason, actual = await call_ai(model, messages)
                check(actual == model, "模型与本次授权不一致，未采用结果")
                return answer, reason, actual

            def recognize(image):
                # Recheck the same account and authorization immediately before each page upload.
                model_check(models, data)
                check(
                    ocr_config.revision() == ocr_revision and ocr_config.key() == ocr_key,
                    "SCNet OCR 配置已变化，请重新核对",
                )
                live()
                return ocr_page(image, api_key=ocr_key, filename="page.png", retry_count=1)

            if compare:
                await progress("正在本机对照证据清单和证据册")
                await correlate(live)
            result = await plan.native(
                data, db, parse_file, guarded, progress, ocr_page=recognize if allow_ocr else None
            )
            await progress("正在生成整理预览")
            await run_in_threadpool(verify_files, db, data, files)
            await run_in_threadpool(finish_analysis, db, data, result)

        return schedule(db, data, work)

    @router.post("/api/case-manager/cases/{case_id}/organizer/stop")
    async def organizer_stop(case_id: int, body: dict):
        data = read(db, case_id, body)
        job = JOBS.get(data["id"])
        if job:
            job["stop"].set()
            job["progress"] = "正在安全停止"
        if data["state"] in ("analyzing", "waiting"):
            data.pop("_crosscheck", None)
            data.update(state="preview", progress="", error="本次分析已停止，保留原预览")
            store.update(db, data)
        elif not job and data["state"] in FILE_STATES:
            report = disk.status(db, case_id, data["id"])
            if report:
                check(body.get("finish") is True, "请先核对未完成的整理记录")
                operations = {r["id"]: r for r in report["items"]}
                for f in data["files"]:
                    row = operations.get(f["id"], {})
                    f.update(result=row.get("status", f["action"]), error=row.get("error", ""))
                data.update(
                    state="partial", progress="", error="已停止剩余操作，保留已完成项目，可按记录重建视图"
                )
            else:
                data.update(state="preview", progress="", error="尚未执行，请核对后重新确认")
            store.update(db, data)
        return public(data)

    @router.post("/api/case-manager/cases/{case_id}/organizer/execute")
    async def organizer_execute(case_id: int, body: dict):
        data = read(db, case_id, body)
        check(body.get("confirmed") is True and data["state"] == "preview" and data["id"] not in JOBS)
        require_current(data)
        check(not routing.pending_review(data), "有新的分组修正，请重新打开整理记录查看后再确认")
        check(not any(f["issue"] for f in data["files"]), "请先解决重名或目录冲突")
        check(any(f["action"] in ("move", "copy") for f in data["files"]), "没有需要移动或复制的材料", 400)
        await run_in_threadpool(
            verify_files, db, data, [f for f in data["files"] if f["action"] in ("move", "copy", "stay")]
        )
        if data["copy"]:
            store.copy_check(db, data["copy"])
        check(data["parents"] == await run_in_threadpool(parents, data), "目录结构已变化，请重新核对清单")
        await run_in_threadpool(claim_disk, db, data, "applying")
        return schedule(db, data, lambda job: run_in_threadpool(run_disk, db, data, "execute", job))

    @router.post("/api/case-manager/cases/{case_id}/organizer/history")
    async def organizer_history(case_id: int, body: dict):
        data = read(db, case_id, body)
        action = body.get("action")
        check(body.get("confirmed") is True and data["id"] not in JOBS
              and action in ("undo", "recover", "rebuild", "cleanup"))
        check(data["state"] in (*FILE_STATES, "complete", "partial"))
        store.binding(db, case_id, data, exclusive=True)
        report = disk.status(db, case_id, data["id"])
        check(report, "尚未写入整理记录，请点击停止返回预览")
        if action == "cleanup":
            check(data["state"] == report["status"] == "complete" and not data["copy"]
                  and report.get("cleanup_version") != disk.CLEANUP_VERSION,
                  "仅可清理尚未检查空目录的原地整理记录")
            await run_in_threadpool(verify_files, db, data, [
                dict(src=row["dst"], version=row["output_version"]) for row in report["items"]
            ])
        await run_in_threadpool(claim_disk, db, data, "undoing" if action == "undo" else "rebuilding")
        return schedule(db, data, lambda job: run_in_threadpool(run_disk, db, data, action, job))

    app.include_router(router)
