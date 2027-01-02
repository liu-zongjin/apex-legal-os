"""Local, versioned organizer state. No document contents or AI credentials."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import stat
import time
import uuid
from collections import Counter
from pathlib import Path

from fastapi import HTTPException

from . import case_automation as ca, case_folder_native as native, folder_organizer_io as disk
from .case_folder_materials import SUPPORTED
from .folder_organizer_party import infer_party

ROOT = "__CASE_ROOT__"
LABELS = {"stages": "stage", "parties": "party", "kinds": "kind", "specials": "special"}
FIELDS = tuple(LABELS)
CLASSIFICATION_VERSION = 4
CONFIRMABLE = (*LABELS.values(), "received", "submitted", "event", "group")
TIMELINE_FIELDS = (
    "received",
    "submitted",
    "estimated",
    "received_estimated",
    "submitted_estimated",
    "date_conflict",
    "event",
    "group",
)
PENDING = ("analyzing", "waiting", "applying", "rebuilding", "undoing")
STALE = "方案或文件夹已变化，请重新载入后核对"


def check(condition, message=STALE, status=409):
    if not condition:
        raise HTTPException(status, message)


def uid():
    return uuid.uuid4().hex


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def schema(db):
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS folder_organizer_drafts(
          id TEXT PRIMARY KEY, case_id INTEGER NOT NULL REFERENCES case_manager_cases(id) ON DELETE CASCADE,
          revision INTEGER NOT NULL, state TEXT NOT NULL, updated REAL NOT NULL, body TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS organizer_case_history ON folder_organizer_drafts(case_id,updated);
        CREATE TABLE IF NOT EXISTS folder_organizer_views(
          case_id INTEGER NOT NULL REFERENCES case_manager_cases(id) ON DELETE CASCADE,
          target TEXT NOT NULL, revision INTEGER NOT NULL, updated REAL NOT NULL, body TEXT NOT NULL,
          PRIMARY KEY(case_id,target));
        CREATE TABLE IF NOT EXISTS folder_organizer_choices(
          id TEXT PRIMARY KEY,case_id INTEGER NOT NULL REFERENCES case_manager_cases(id) ON DELETE CASCADE,
          expires REAL NOT NULL,body TEXT NOT NULL);
        """)
        disk.ensure_schema(c)
        c.commit()


def save(c, draft):
    old = draft["revision"]
    draft["revision"] += 1
    fields = (draft["revision"], draft["state"], time.time(), encode(draft), draft["id"], draft["case_id"])
    if not old:
        c.execute(
            "INSERT INTO folder_organizer_drafts(revision,state,updated,body,id,case_id) VALUES(?,?,?,?,?,?)",
            fields,
        )
    else:
        check(
            c.execute(
                "UPDATE folder_organizer_drafts SET revision=?,state=?,updated=?,body=? "
                "WHERE id=? AND case_id=? AND revision=?",
                fields + (old,),
            ).rowcount
            == 1
        )


def load(c, case_id, draft_id, revision=None):
    row = c.execute(
        "SELECT body FROM folder_organizer_drafts WHERE case_id=? AND id=?", (case_id, draft_id)
    ).fetchone()
    check(row, "未找到本案整理方案", 404)
    data = json.loads(row[0])
    check(revision is None or data["revision"] == revision)
    return data


def update(db, draft):
    with db() as c:
        save(c, draft)
        c.commit()


def vstat(info):
    return [str(info.st_dev), str(info.st_ino), info.st_size, info.st_mtime_ns]


def linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def identity(path):
    try:
        info = path.lstat()
        check(stat.S_ISDIR(info.st_mode) and not linked(info) and path.resolve(strict=True) == path)
        return vstat(info)[:2]
    except (RuntimeError, OSError):
        raise HTTPException(409, "目录不可用或已移动，请重新核对") from None


def version(root, relative):
    if not disk.valid_relative(relative):
        return None
    try:
        path = root
        for part in relative.split("/"):
            path /= part
            info = path.lstat()
            if linked(info):
                return None
        return vstat(info) if stat.S_ISREG(info.st_mode) and path.resolve(strict=True) == path else None
    except (OSError, ValueError, RuntimeError):
        return None


def overlaps(a, b):
    a, b = (disk.path_key(Path(p).as_posix()).rstrip("/") for p in (a, b))
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def binding(db, case_id, draft=None, *, exclusive=False):
    """Unlike get_folder_binding, this probe cannot rename managed folders."""
    with db() as c:
        b = c.execute("SELECT * FROM case_manager_folder_bindings WHERE case_id=?", (case_id,)).fetchone()
        check(b, "请先绑定本案文件夹", 409)
        b = dict(b)
        root = Path(b["real_path"])
        key = identity(root)
        inode = ca._folder_identity_from_db(b["inode"])
        check(inode and inode == int(key[1]), "文件夹已更换，请在案件详情核对绑定")
        if b.get("native_locator"):
            check(native.matches(b["native_locator"], root, root.stat()), "文件夹身份不符，请核对绑定")
        else:
            check(int(key[0]) == ca._folder_identity_from_db(b["device_id"]))
        if exclusive:
            for row in c.execute(
                "SELECT real_path FROM case_manager_folder_bindings WHERE case_id<>?", (case_id,)
            ):
                check(not overlaps(root, row[0]), "本目录与其他案件共用或嵌套，请先为案件绑定独立目录")
        context = dict(c.execute("SELECT * FROM case_manager_cases WHERE id=?", (case_id,)).fetchone())
        check(context.get("source_status") in (None, "", "active", "archived"), "本案当前不可用")
    if draft:
        check(draft["root"] == str(root) and draft["binding"] == key and b["updated_at"] == draft["bound_at"])
    info = {k: str(context.get(k) or "")[:160] for k in ("title", "case_type", "current_stage", "case_kind")}
    return root, dict(
        root=str(root),
        binding=key,
        bound_at=b["updated_at"],
        names=ca._applied_folder_names(b["subdirs_json"]),
        context=info,
    )


def excluded(names):
    return {
        disk.path_key(n)
        for n in (
            *ca.case_work_product_names(names["ai_answer"]),
            "#" + ca.CASE_FOLDER_NAMES["ai_answer"][0].lstrip("#"),
            names["case_archive"],
            ca.CASE_ARCHIVE_SUBDIR,
            "APEX案卷归档",
        )
    }


def inventory(root, names, paths):
    """Only regular files. Keep explicit accounting of excluded/unsupported items."""
    check(
        isinstance(paths, list)
        and 0 < len(paths) <= 200
        and all(
            isinstance(s, str) and (s == ROOT or disk.valid_relative(s[:-1] if s.endswith("/") else s))
            for s in paths
        )
        and (ROOT not in paths or paths == [ROOT]),
        "请选择有效的文件或目录，最多 200 个选项",
        400,
    )
    whole = paths == [ROOT]
    root_dev = root.stat().st_dev
    directories, files, skipped, pending = [], [], [], [root]
    protected = excluded(names)
    while pending:
        directory = pending.pop()
        try:
            if directory.resolve(strict=True) != directory or linked(directory.lstat()):
                raise OSError()
            with os.scandir(directory) as entries:
                for e in entries:
                    path = Path(e.path)
                    rel = path.relative_to(root).as_posix()
                    if not whole and not any(
                        p == rel or p.startswith(rel + "/") or p.endswith("/") and rel.startswith(p)
                        for p in paths
                    ):
                        continue
                    try:
                        st = e.stat(follow_symlinks=False)
                    except OSError:
                        skipped.append([rel, "无法访问"])
                        continue
                    if (
                        linked(st)
                        or st.st_dev != root_dev
                        or not disk.valid_relative(rel)
                        or disk.path_key(e.name) in protected
                        or getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_HIDDEN
                        or getattr(st, "st_flags", 0) & stat.UF_HIDDEN
                    ):
                        skipped.append([rel, "保留系统目录、链接或临时项目"])
                    elif stat.S_ISDIR(st.st_mode):
                        check(whole or rel not in paths, "所选文件已变为目录")
                        directories.append(rel)
                        pending.append(path)
                    elif stat.S_ISREG(st.st_mode) and (not st.st_ino or st.st_nlink != 1):
                        skipped.append([rel, "无法确认独立文件身份或跨越挂载点"])
                    elif stat.S_ISREG(st.st_mode):
                        check(whole or rel + "/" not in paths, "所选目录已变为文件")
                        files.append(
                            dict(src=rel, version=vstat(st), supported=path.suffix.lower() in SUPPORTED)
                        )
                    else:
                        skipped.append([rel, "非常规文件"])
        except (OSError, RuntimeError):
            skipped.append([directory.relative_to(root).as_posix(), "目录不可读，内部数量未知"])
    files.sort(key=lambda f: disk.path_key(f["src"]))
    return files, sorted(directories), skipped


_DATE = re.compile(r"^((?:19|20)\d{2})[-年.]?([01]\d)[-月.]?([0-3]\d)日?(?!\d)(.*)")
_PARTY_SUFFIX = re.compile(r"(?:方|当事人)?(?:提交的?|提供的?)?(?:材料|资料|文件|证据|证据材料)?")
_KIND = re.compile(r"(?:一审|二审|再审|仲裁|执行)?(?:证据|法律文书)(?:材料|类)?")
_SPECIAL = re.compile(r"(?:鉴定(?:程序|材料)?|保全(?:程序|材料)?|(?:委托|授权).*)(?:（.*）|\(.*\))?")


def _category(leaf):
    """One level casts one vote. A date's free-form caption is never a role or material type."""
    if match := _DATE.fullmatch(leaf):
        try:
            dt.date(*map(int, match.group(1, 2, 3)))
        except ValueError:
            return "", ""
        return "time", "event" if match[4].strip() else "date"
    if _KIND.fullmatch(leaf):
        return "kind", ""
    role, _ = infer_party(leaf + "/")
    if role != "来源待核" and leaf.startswith(role) and _PARTY_SUFFIX.fullmatch(leaf[len(role) :]):
        return "party", ""
    if _SPECIAL.fullmatch(leaf):
        return "special", ""
    return "", ""


def patterns(dirs):
    """Count the first organizing dimension per branch, independently of date formatting."""
    counts = Counter()
    # A court stage can precede any rule. Under 一审/原告/日期, more dates
    # strengthen the date style only. Under 一审/日期/原告 the date takes priority.
    branches = {}
    for path in dirs:
        missing = []
        while path and path not in branches:
            missing.append(path)
            path = path.rpartition("/")[0]
        parent = branches.get(path, "")
        for path in reversed(missing):
            leaf = path.rsplit("/", 1)[-1]
            key, style = _category(leaf.lstrip("#").strip())
            if leaf.startswith("#"):
                counts["pin"] += 1
            if style:
                counts[style] += 1
            if key and (not parent or key == "special"):
                counts[key] += 1
            parent = branches[path] = parent or key
    return dict(counts)


def reference(root):
    pending, dirs = [root], []
    while pending:
        p = pending.pop()
        try:
            if linked(p.lstat()) or p.resolve(strict=True) != p:
                continue
            with os.scandir(p) as entries:
                for e in entries:
                    if e.name.startswith(".") or not e.is_dir(follow_symlinks=False):
                        continue
                    if not linked(e.stat(follow_symlinks=False)):
                        dirs.append(Path(e.path).relative_to(root).as_posix())
                        check(len(dirs) <= 100000, "参考目录过大，请选择更具体的目录")
                        pending.append(Path(e.path))
        except (OSError, RuntimeError):
            continue
    return dict(count=len(dirs), rules=patterns(dirs))


def copy_check(db, copy):
    root = Path(copy["path"])
    check(identity(root) == copy["identity"], "副本目录已变化，请重新选择")
    with db() as c:
        for row in c.execute("SELECT real_path FROM case_manager_folder_bindings"):
            check(not overlaps(root, row[0]), "请在所有案件绑定目录以外选择独立的副本文件夹")
    return root


def choice(db, case_id, path):
    data = dict(path=str(path), identity=identity(path))
    copy_check(db, data)
    key = uid()
    with db() as c:
        c.execute("DELETE FROM folder_organizer_choices WHERE expires<?", (time.time(),))
        c.execute(
            "INSERT INTO folder_organizer_choices VALUES(?,?,?,?)",
            (key, case_id, time.time() + 7200, encode(data)),
        )
        c.commit()
    return dict(token=key, label=path.name)


def chosen(db, case_id, token):
    with db() as c:
        r = c.execute(
            "SELECT body FROM folder_organizer_choices WHERE id=? AND case_id=? AND expires>?",
            (token, case_id, time.time()),
        ).fetchone()
    check(r, "副本目录选择已过期，请重新选择")
    data = json.loads(r[0])
    copy_check(db, data)
    return data


def current(c, case_id, target):
    row = c.execute(
        "SELECT body FROM folder_organizer_views WHERE case_id=? AND target=?", (case_id, target)
    ).fetchone()
    return json.loads(row[0]) if row else dict(revision=0, items={}, undo=[])


def put_view(c, case_id, target, view):
    view["revision"] += 1
    c.execute(
        "INSERT INTO folder_organizer_views VALUES(?,?,?,?,?) ON CONFLICT(case_id,target) "
        "DO UPDATE SET revision=excluded.revision,updated=excluded.updated,body=excluded.body",
        (case_id, target, view["revision"], time.time(), encode(view)),
    )


def restore_mappings(files, view):
    """Track external rename only for a unique, matching identity and version."""
    known = view["items"]
    by_version = {}
    for key, item in known.items():
        by_version.setdefault(tuple(item["source_version"]), []).append(key)
    counts = Counter(tuple(f["version"]) for f in files)
    sources = {x["source"] for x in known.values()}
    keys_seen = {tuple(x["source_version"][:2]) for x in known.values()}
    for f in files:
        v = tuple(f["version"])
        keys = by_version.get(v, [])
        old = next((k for k in keys if known[k]["source"] == f["src"]), None)
        if not old and v[1] != "0" and len(keys) == counts[v] == 1:
            old = keys[0]
        f["id"] = old or uid()
        if old:
            prior = known[old]
            f["prior"] = prior["path"]
            f["unchanged"] = True
            f["manual"] = prior["source"] != f["src"]
            _prior_labels(f, prior)
        elif f["src"] in sources or v[:2] in keys_seen:
            f["uncertain"] = True


def _prior_labels(f, prior):
    # Project only classification fields. Do not reuse the old target, prompt,
    # reading status or free-form explanation as evidence for a fresh analysis.
    labels = {name: "、".join(prior[key]) for key, name in LABELS.items()}
    timeline = prior.get("timeline", {})
    labels.update({key: timeline[key] for key in TIMELINE_FIELDS if key in timeline})
    confirmed = set(prior.get("confirmed_fields", ()))
    confirmed.update(name for key, name in LABELS.items() if key in prior.get("manual", ()))
    manual = {k: labels[k] for k in CONFIRMABLE if k in confirmed and k in labels}
    if manual:
        f["manual_labels"] = manual
    if prior.get("classification_version") == CLASSIFICATION_VERSION:
        # mapping() places receipt and submission before the other events.
        primary = sum(bool(labels.get(key)) for key in ("received", "submitted"))
        labels["events"] = prior.get("events", [])[primary:]
        labels["basis"] = prior["basis"] if prior.get("basis") in ("manual", "ai") else "local"
        f["prior_labels"] = labels
    elif manual:
        # Explicit edits (including removals) survive even when the older
        # classifier's guesses must be replaced by fresh suggestions.
        f["prior_labels"] = dict(manual)


def restore_labels(f):
    """Apply the matched file's classifications after suggesting from its current name."""
    previous = f.pop("prior_labels", None)
    if previous:
        f.update(previous)
        if f.get("manual_labels"):
            f["basis"] = "manual"
        if "party" in previous:
            f["party_reason"] = ""
        f["reason"] = "沿用上次确认的分类"
