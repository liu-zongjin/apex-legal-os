"""Opt-in DOCX versions outside case folders, private to one agent and account."""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from threading import Lock

from fastapi import HTTPException

from . import pleading_files as word
from .workbuddy_tasks import _check


_LOCK = Lock()
_ID = re.compile("[a-f0-9]{32}")
_INVALID = "本机文稿记录已变化，请重新选择版本。"


def _root(store):
    # Resolve the runtime itself (e.g. /var on macOS), never aliases below it.
    runtime = store.parents[2]
    root = runtime.resolve() / store.relative_to(runtime) / "0"
    _check(root.resolve() == root, "本机文稿保存目录已变化。", 409)
    return root


def _validate(info):
    _check(type(info["case_id"]) is int and info["case_id"] == 0 and info["local"] is True and not info["folder"]
           and not info["missing"] and info["documents"] and _ID.fullmatch(info["id"])
           and type(info["version"]) is int and info["version"] > 0
           and all(isinstance(info[k], str) for k in ("date", "series", "identity", "stage", "destination"))
           and all(isinstance(info[k], list) for k in ("review", "changes", "evidence")), _INVALID, 409)
    for name, row in info["documents"].items():
        _check(name in word.DOCS and name != "folder"
               and {"sha", "refs", "skill", "sources"} <= row.keys()
               and row["file"] == word.label(row["title"]) + ".docx", _INVALID, 409)
    _check(all(set(row) == {"id", "name", "purpose"} for row in info["evidence"]), _INVALID, 409)


def load(store, record_id):
    from .pleading_delivery import _child

    _check(isinstance(record_id, str) and _ID.fullmatch(record_id), "请选择本机文稿。")
    folder = _root(store) / record_id
    _check(folder.is_dir(), "未找到当前账号的本机文稿。", 404)
    try:
        manifest = _child(folder, "version.json")
        info = json.loads(manifest.read_text(encoding="utf-8"))
        _check(info.pop("scope") == store.name and info["id"] == record_id and info["saved"] is True,
               _INVALID, 409)
        _validate(info)
        for row in info["documents"].values():
            _child(folder, row["file"])
    except (ValueError, KeyError, TypeError, AttributeError, RuntimeError, OSError):
        raise HTTPException(409, _INVALID) from None
    return info, folder


def history(store, series=None, *, offset=0, limit=100):
    root = _root(store)
    if not root.is_dir():
        return []
    versions = []
    for directory in root.iterdir():
        if _ID.fullmatch(directory.name):
            try:
                versions.append((directory.lstat().st_mtime_ns, directory.name))
            except FileNotFoundError:
                continue
    result = []
    for _, record_id in sorted(versions, reverse=True):
        try:
            info, _ = load(store, record_id)
            if series is not None and info["series"] != series:
                continue
            if offset:
                offset -= 1
                continue
            row = {k: info[k] for k in ("id", "date", "identity", "stage", "version", "destination", "series")}
            row.update(local=True, case_id=0, title="、".join(d["title"] for d in info["documents"].values()))
            result.append(row)
        except (HTTPException, KeyError):
            # One damaged or moved document must not hide the other versions.
            continue
        if len(result) == limit:
            break
    return result


def _record(info, selected=None):
    """Only final document data. No grants, file handles, templates or exhibit copies."""
    docs = {}
    for kind in ([selected] if selected else info["documents"]):
        item = info["documents"][kind]
        docs[kind] = {k: item[k] for k in ("title", "file", "sha", "refs", "skill", "sources", "delivery")
                      if k in item}
    evidence = [{k: row[k] for k in ("id", "name", "purpose")} for row in info["evidence"]] if "list" in docs else []
    record = {k: info[k] for k in ("id", "agent", "identity", "stage", "date", "version", "series", "parent")
              if k in info}
    record.update(case_id=0, local=True, folder=False, saved=False, destination="", binding=None,
                  output=None, documents=docs, evidence=evidence, review=[], changes=[], missing=[])
    if selected:
        # A single file has no linked exhibit package or batch review.
        docs[selected].update(refs=[], sources=[])
    else:
        record.update({k: info[k] for k in ("review", "changes", "checks", "review_version", "decisions", "reference_names")
                       if k in info})
    return record


def save_temporary(delivery, info, folder, action, verify):
    """Save one explicitly edited document. Its temporary siblings stay temporary."""
    from .pleading_delivery import _child

    kind = action["replacement"]
    _check(not info["saved"] and kind in info["documents"] and "editor_sha256" in action, _INVALID, 409)
    original = _record(info, kind)
    original.update(version=0, series=info["series"] + "-" + kind)
    row = original["documents"][kind]

    def check_original():
        verify()
        _check(word.digest(_child(folder, row["file"])) == action["editor_sha256"],
               "临时稿已变化，请重新打开。", 409)

    with TemporaryDirectory(prefix="stella-local-edit-") as path:
        staged = Path(path).resolve()
        edited = delivery.revise(original, folder, staged, action)
        return delivery.publish(edited, staged, check_original)


def save_documents(delivery, info, folder, verify):
    """A batch is persisted only when the user selected local saving at task creation."""
    _check(not info["saved"] and not info["folder"] and not info["missing"]
           and not any(row.get("file") for row in info["evidence"]),
           "本机文稿仅保存完整的 Word 文书，不包含证据合集。", 409)
    return delivery.publish(_record(info), folder, verify)


def publish(store, info, source, verify, *, editor_source=None):
    from .pleading_delivery import _child

    _validate(info)
    root = _root(store)
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    with TemporaryDirectory(prefix=".saving-", dir=root) as path:
        staging = Path(path)
        for kind, row in info["documents"].items():
            dest = staging / row["file"]
            shutil.copyfile(_child(source, row["file"]), dest)
            _check(word.digest(dest) == row["sha"], "文稿在保存过程中发生变化，请重新打开。", 409)
            word.checked_package(dest.read_bytes())
            if kind == "list":
                word.verify_list(dest, info["evidence"])
        with _LOCK:
            version = info["version"]
            if info.get("parent"):
                versions = history(store, info["series"])
                version = max(version, max((item["version"] for item in versions), default=0) + 1)
            # Recheck after copying and version discovery, immediately before committing.
            verify()
            _check(_root(store) == root and staging.resolve() == staging, _INVALID, 409)
            if editor_source is not None:
                version_id, kind, digest = editor_source
                parent, original = load(store, version_id)
                _check(info["parent"] == version_id and parent["series"] == info["series"]
                       and kind in parent["documents"]
                       and word.digest(_child(original, parent["documents"][kind]["file"])) == digest,
                       "另存期间原稿已被修改，请导出当前稿后核对。", 409)
            target = root / info["id"]
            if target.exists():
                existing, folder = load(store, info["id"])
                _check(existing["series"] == info["series"] and all(
                    word.digest(_child(folder, row["file"])) == row["sha"] for row in info["documents"].values()),
                    "上次另存的版本已被修改，请先导出当前文书并核对。", 409)
                return existing
            record = _record(info)
            record.update(version=version, saved=True, destination="本机文稿")
            (staging / "version.json").write_text(json.dumps(dict(record, scope=store.name), ensure_ascii=False),
                                                  encoding="utf-8")
            staging.rename(target)
    return record
