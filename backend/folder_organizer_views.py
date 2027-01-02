"""A confirmed file has one location and any number of logical memberships."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import urlencode

from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from . import folder_organizer_facets as facets
from . import folder_organizer_store as store
from .case_files import preview_path, preview_content
from .case_visualization import _open_regular_read
from .folder_organizer_store import FIELDS, SUPPORTED, check, version
from .platform_files import has_opener, run


def distinct(labels):
    return list(dict.fromkeys(x.strip() for x in labels if x.strip()))


def mapping(data, f, v, prior):
    path = f["dst"]
    events = [
        dict(
            date=f[key],
            label=name + (" · " + f["event"] if f["event"] else ""),
            estimated=f.get(key + "_estimated", f["estimated"]),
        )
        for key, name in [("received", "收件"), ("submitted", "提交")]
        if f.get(key)
    ]
    for event in f.get("events", []):
        if event not in events:
            events.append(event)
    item = dict(
        id=f["id"],
        path=path,
        version=v,
        source=f["src"] if data["copy"] else path,
        source_version=f["version"] if data["copy"] else v,
        events=events,
        batch=data["id"],
        manual=[],
        classification_version=data.get("classification_version"),
        basis=f.get("basis", "local"),
        timeline={key: f[key] for key in store.TIMELINE_FIELDS if key in f},
    )
    # Freeze only the field names the user explicitly chose. `manual` starts
    # empty for this batch and records later view edits that must survive undo.
    confirmed = {name for name in store.CONFIRMABLE if name in f.get("manual_labels", {})}
    for key, name in store.LABELS.items():
        item[key] = distinct(f[name].split("、"))
        if prior and (key in prior.get("manual", ()) or name in prior.get("confirmed_fields", ())):
            if name not in confirmed or f[name] == "、".join(prior[key]):
                item[key] = prior[key]
            confirmed.add(name)
    item["analyzed_dates"] = f.get("analyzed_dates", (prior or {}).get("analyzed_dates", {}))
    if prior and "links" in prior.get("manual", ()):
        item["links"] = prior["links"]
        item["manual"].append("links")
    item["confirmed_fields"] = sorted(confirmed)
    return item


def publish(db, data, report):
    """Commit the journal projection and draft together. Safe on crash replay."""
    case_id, target = data["case_id"], data["target"]
    root, _ = store.binding(db, case_id, data, exclusive=True)
    dest = store.copy_check(db, data["copy"]) if data["copy"] else root
    operations = {r["id"]: r for r in report["items"]}
    undo = report.get("undo_requested", False)
    before = data.setdefault("before", {})
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        view = store.current(c, case_id, target)
        if data.pop("reset_view", False):
            view.update(items={}, undo=[])
        rows = view["items"]
        changed = False
        for f in data["files"]:
            key = f["id"]
            op = operations.get(key, {})
            status = op.get("status", f["action"])
            f.update(result=status, error=op.get("error", ""))
            prior = rows.get(key)
            if undo:
                if status not in ("undone", "stay") or not prior or prior["batch"] != data["id"]:
                    continue
                old = before.get(key)
                if old:
                    for field in prior["manual"]:
                        old[field] = prior[field]
                    old["manual"] = distinct([*old["manual"], *prior["manual"]])
                    rows[key] = old
                else:
                    rows.pop(key)
                changed = True
                continue
            if status == "keep" and f.get("manual") and prior and version(root, f["src"]) == f["version"]:
                prior["source"] = f["src"]
                if not data["copy"]:
                    prior["path"] = f["src"]
                changed = True
            if status not in ("moved", "copied", "stay") or prior and prior["batch"] == data["id"]:
                continue
            v = op.get("output_version") or f["version"]
            if version(dest, f["dst"]) != v:
                f.update(result="failed", error="文件已变化，未加入视图")
                continue
            if prior:
                before[key] = prior
            # An explicitly reviewed replacement supersedes a disconnected locator.
            for stale in [k for k, item in rows.items() if k != key and item["path"] == f["dst"]]:
                rows.pop(stale)
            rows[key] = mapping(data, f, v, prior)
            changed = True
        if changed:
            view.update(root=data["root"], binding=data["binding"], copy=data["copy"], undo=[])
            if (
                undo
                and view.get("habit_batch") == data["id"]
                and not any(item["batch"] == data["id"] for item in rows.values())
            ):
                view.pop("habit", None)
                view.pop("habit_batch", None)
                if data.get("prior_habit"):
                    view.update(data["prior_habit"])
            elif not undo and any(item["batch"] == data["id"] for item in rows.values()):
                data.setdefault("prior_habit", {k: view[k] for k in ("habit", "habit_batch") if k in view})
                view["habit_batch"] = data["id"]
                view["habit"] = {
                    key: data[key] for key in ("business", "strategy", "date_style", "special", "evidence")
                }
            store.put_view(c, case_id, target, view)
        state = report["status"]
        if state == "complete" and any(f["result"] == "failed" for f in data["files"]):
            state = "partial"
        data.update(state=state, reversing=undo, progress="", error="", view_revision=view["revision"])
        if "cleaned" in report:
            data["cleaned"] = report["cleaned"]
            data["cleanup_version"] = report.get("cleanup_version", 1)
        store.save(c, data)
        c.commit()


def resolve(db, case_id, view):
    root, meta = store.binding(db, case_id, exclusive=True)
    check(view.get("root") == str(root) and view.get("binding") == meta["binding"], "目录已改绑，请重新整理本案")
    return store.copy_check(db, view["copy"]) if view["copy"] else root


def catalog(db, case_id, target):
    with db() as c:
        refs = c.execute(
            "SELECT target,json_extract(body,'$.copy.path') FROM folder_organizer_views "
            "WHERE case_id=? AND json_extract(body,'$.items')<>'{}' ORDER BY updated DESC",
            (case_id,),
        ).fetchall()
        targets = [dict(id=r[0], label="副本 · " + str(r[1]) if r[1] else "原件", copy=bool(r[1])) for r in refs]
        target = target or (targets[0]["id"] if targets else "")
        view = store.current(c, case_id, target)
        ctx = facets.context(c, case_id, view) if view["items"] else None
    items = []
    error = ""
    if view["items"]:
        try:
            root = resolve(db, case_id, view)
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
            root, error = None, exc.detail
        for x in view["items"].values():
            path = Path(x["path"])
            items.append(
                dict(
                    {k: x[k] for k in (*FIELDS, "id", "path")},
                    **facets.project(x, ctx),
                    name=path.name,
                    size=x["version"][2],
                    available=root is not None and version(root, x["path"]) == x["version"],
                    ai_supported=not view["copy"] and path.suffix.lower() in SUPPORTED,
                )
            )
    return dict(
        targets=targets,
        target=target if items else "",
        batch=view.get("habit_batch", ""),
        revision=view["revision"],
        items=items,
        can_undo=bool(view["undo"]),
        error=error,
    )


def edit(view, body, ctx=None):
    action = body.get("action")
    if action == "undo":
        check(view["undo"], "已经没有可以撤销的分类调整")
        for key, field, values, manual in view["undo"].pop():
            view["items"][key][field] = values
            view["items"][key]["manual"] = manual
        return
    field, ids, value = (body.get(k) for k in ("field", "ids", "value"))
    previous = body.get("previous", "")
    check(
        field in (*FIELDS, "links")
        and action in ("replace", "add", "remove")
        and isinstance(ids, list)
        and 0 < len(ids) <= 2000
        and all(isinstance(k, str) and k in view["items"] for k in ids)
        and isinstance(value, str)
        and 0 < len(value.strip()) <= 80
        and not re.search(r"[\x00-\x1f]", value)
        and isinstance(previous, str),
        "分类或选材无效，请重新选择",
        400,
    )
    changes = []
    for key in dict.fromkeys(ids):
        item = view["items"][key]
        raw = item.get(field, [])
        old = facets.project(item, ctx).get(field, raw) if ctx else raw
        new = list(old)
        if action == "replace":
            check(previous in old, "待更正的分类已变化")
            new[new.index(previous)] = value.strip()
        elif action == "add":
            new.append(value.strip())
        elif value in old:
            new.remove(value)
        new = distinct(new)
        check(len(new) <= 100, "同一维度最多支持 100 个分类")
        if old != new:
            changes.append([key, field, raw, item["manual"]])
            item[field] = new
            item["manual"] = distinct([*item["manual"], field])
    if changes:
        view["undo"] = view["undo"][-19:] + [changes]


def register(router, db):
    @router.get("/api/case-manager/cases/{case_id}/organizer/views")
    def organizer_views(case_id: int, target: str = ""):
        return catalog(db, case_id, target)

    @router.post("/api/case-manager/cases/{case_id}/organizer/views/refresh")
    def organizer_refresh(case_id: int, body: dict):
        """Only a deliberate refresh reconciles missing originals. Never adopt a same-name replacement."""
        check(body.get("target") == "original")
        with db() as c:
            view = store.current(c, case_id, "original")
        check(view["revision"] == body.get("revision"))
        root = resolve(db, case_id, view)
        lost = {key for key, x in view["items"].items() if version(root, x["path"]) != x["version"]}
        if lost:
            _, meta = store.binding(db, case_id, exclusive=True)
            files, _, _ = store.inventory(root, meta["names"], [store.ROOT])
            store.restore_mappings(files, view)
            repairs = [f for f in files if f.get("manual") and f["id"] in lost]
            if repairs:
                with db() as c:
                    c.execute("BEGIN IMMEDIATE")
                    check(store.current(c, case_id, "original")["revision"] == view["revision"])
                    check(
                        not c.execute(
                            "SELECT 1 FROM folder_organizer_drafts WHERE case_id=? "
                            "AND state IN ('applying','undoing','rebuilding','interrupted')",
                            (case_id,),
                        ).fetchone(),
                        "请在当前整理完成后再刷新",
                    )
                    resolve(db, case_id, view)
                    for f in repairs:
                        check(version(root, f["src"]) == f["version"])
                        view["items"][f["id"]].update(path=f["src"], source=f["src"])
                    store.put_view(c, case_id, "original", view)
                    c.commit()
        return catalog(db, case_id, "original")

    @router.post("/api/case-manager/cases/{case_id}/organizer/views/edit")
    def organizer_edit(case_id: int, body: dict):
        target = body.get("target")
        check(isinstance(target, str))
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            view = store.current(c, case_id, target)
            check(view["revision"] == body.get("revision"))
            resolve(db, case_id, view)
            edit(view, body, facets.context(c, case_id, view))
            store.put_view(c, case_id, target, view)
            c.commit()
        return catalog(db, case_id, target)

    def locate(case_id, target, key):
        check(isinstance(target, str) and isinstance(key, str))
        with db() as c:
            view = store.current(c, case_id, target)
        item = view["items"].get(key)
        check(item, "文件已不在此视图，请刷新后重试", 404)
        root = resolve(db, case_id, view)
        check(version(root, item["path"]) == item["version"], "文件已移动或被修改，请重新核对，未打开同名文件")
        return root / item["path"], item["path"]

    def selected(case_id, body, originals=False):
        ids, target = body.get("ids"), body.get("target")
        check(
            isinstance(ids, list)
            and 0 < len(ids) <= 2000
            and all(isinstance(k, str) for k in ids)
            and isinstance(target, str),
            "请选择 1 至 2000 份文件",
            400,
        )
        with db() as c:
            view = store.current(c, case_id, target)
        check(view["revision"] == body.get("revision") and set(ids) <= set(view["items"]))
        check(not originals or not view["copy"], "副本不能作为本案原件授权", 400)
        root = resolve(db, case_id, view)
        rows = [view["items"][k] for k in dict.fromkeys(ids)]
        check(all(version(root, r["path"]) == r["version"] for r in rows), "选材中有项目已变化，请重新核对")
        return root, rows

    @router.post("/api/case-manager/cases/{case_id}/organizer/views/selection")
    def organizer_selection(case_id: int, body: dict):
        _, rows = selected(case_id, body, True)
        return dict(
            files=[
                dict(
                    id=r["id"],
                    path=r["path"],
                    name=Path(r["path"]).name,
                    ai_supported=Path(r["path"]).suffix.lower() in SUPPORTED,
                )
                for r in rows
            ]
        )

    @router.post("/api/case-manager/cases/{case_id}/organizer/views/export")
    def organizer_export(case_id: int, body: dict):
        root, rows = selected(case_id, body)
        tmp = tempfile.TemporaryFile()
        try:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
                for r in rows:
                    with _open_regular_read(root / r["path"]) as source:
                        check(store.vstat(os.fstat(source.fileno())) == r["version"])
                        with archive.open(r["path"], "w", force_zip64=True) as output:
                            for block in iter(lambda: source.read(1024 * 1024), b""):
                                output.write(block)
                                check(tmp.tell() <= 500 * 1024**2, "压缩包超过 500 MB，请分批导出", 413)
                        check(store.vstat(os.fstat(source.fileno())) == r["version"])
            selected(case_id, body)
            size = tmp.tell()
            check(size <= 500 * 1024**2, "压缩包超过 500 MB，请分批导出", 413)
            tmp.seek(0)
        except (OSError, HTTPException) as exc:
            tmp.close()
            if isinstance(exc, HTTPException):
                raise
            raise HTTPException(409, "无法导出，请检查文件可用性和磁盘空间") from None
        return StreamingResponse(
            iter(lambda: tmp.read(256 * 1024), b""),
            media_type="application/zip",
            headers={
                "Cache-Control": "no-store",
                "Content-Length": str(size),
                "Content-Disposition": 'attachment; filename="Stella-files.zip"',
            },
            background=BackgroundTask(tmp.close),
        )

    @router.get("/api/case-manager/cases/{case_id}/organizer/views/preview")
    async def organizer_preview(case_id: int, target: str, id: str):
        path, relative = locate(case_id, target, id)
        url = f"/api/case-manager/cases/{case_id}/organizer/views/content?" + urlencode(
            dict(target=target, id=id)
        )
        result = await preview_path(path, relative, url)
        check(locate(case_id, target, id)[0] == path)
        return result

    @router.get("/api/case-manager/cases/{case_id}/organizer/views/content")
    def organizer_content(case_id: int, target: str, id: str):
        return preview_content(locate(case_id, target, id)[0])

    def show(case_id, body, reveal):
        path, _ = locate(case_id, body.get("target"), body.get("id"))
        check(has_opener(), "系统不支持此操作", 501)
        check(
            reveal
            or path.suffix.lower() in SUPPORTED | {".rtf", ".odt", ".mp3", ".mp4", ".m4a", ".wav", ".mov"},
            "此类文件仅支持定位，请在系统目录核对后打开",
            400,
        )
        try:
            run(["open", *(["-R"] if reveal else []), str(path)], check=True, timeout=15)
        except (OSError, subprocess.SubprocessError):
            raise HTTPException(409, "无法打开，请检查文件和默认应用") from None
        return {"ok": True}

    @router.post("/api/case-manager/cases/{case_id}/organizer/views/open")
    def organizer_open(case_id: int, body: dict):
        return show(case_id, body, False)

    @router.post("/api/case-manager/cases/{case_id}/organizer/views/reveal")
    def organizer_reveal(case_id: int, body: dict):
        return show(case_id, body, True)
