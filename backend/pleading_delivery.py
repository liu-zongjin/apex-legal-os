"""Versioned case products. Agent input can never select a destination or a local source path."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import secrets
import shutil
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_STORED

from fastapi import HTTPException
from starlette.background import BackgroundTask
from starlette.responses import FileResponse, Response

from . import case_files, codex_modes, pleading_files as word, pleading_local, pleading_samples, task_case_scope
from .case_automation import case_folder_lock, get_case_folder_names
from .case_folder_materials import _copy
from .pleading_tasks import context, key, text
from .pleading_review import SourceReview
from .workbuddy_tasks import _check

CATEGORY = "文书起草"


def array(data, name, limit=1000):
    value = data.get(name, [])
    _check(isinstance(value, list) and len(value) <= limit and all(isinstance(x, dict) for x in value),
           "请核对 " + name + " 清单。")
    return value


def parse_result(raw):
    try:
        data = json.loads(re.sub(r"^" + chr(96)*3 + r"(?:json)?\s*|\s*" + chr(96)*3 + "$", "", raw.strip()))
    except (ValueError, RecursionError, AttributeError):
        raise HTTPException(422, "请将文书成果清单作为一个 JSON 对象放在 result 中。") from None
    _check(isinstance(data, dict), "请交回本次成果清单。")
    return data


def _extract(path, pages):
    import fitz
    from .workbuddy_tasks import _PDF_LOCK
    _check(path.suffix.lower()==".pdf" and re.fullmatch(r"\d{1,6}(-\d{1,6})?(,\d{1,6}(-\d{1,6})?)*", pages),
           "请用 PDF 原件物理页号指定选页，如 1-3,6。")
    try:
        with _PDF_LOCK, fitz.open(path) as source, fitz.open() as result:
            _check(not source.needs_pass, "请先解锁证据 PDF。")
            last = 0
            for group in pages.split(","):
                span = group.split("-")
                start, end = int(span[0]), int(span[-1])
                _check(last < start <= end <= len(source), "选页重复、倒序或超出原件。")
                result.insert_pdf(source, from_page=start-1, to_page=end-1, links=False, annots=True)
                last = end
            result.save(str(path)+".pages", garbage=4, deflate=True)
        Path(str(path)+".pages").replace(path)
    except (ValueError, RuntimeError):
        raise HTTPException(422, "证据 PDF 选页失败，请复核原件。") from None


def _evidence(task, response, dest, product, db):
    from .case_folder_materials import SUPPORTED
    draft = task["pleading"]
    rows = product["evidence"]
    used = {r["id"] for r in rows}
    sample_digests = {hashlib.sha256(b).hexdigest() for b in draft["originals"].values()}
    sample_digests.update(draft.get("legacy_sizes", {}))
    for n, line in enumerate(array(response,"evidence"), 1):
        eid = text(line.get("id","E"+str(n)), 8)
        _check(re.fullmatch("E[1-9][0-9]{0,4}", eid) and eid not in used, "证据编号须唯一，如 E1。")
        used.add(eid)
        source = text(line.get("source",""), 12)
        name = word.label(line.get("name"), 80)
        purpose = text(line.get("purpose",""), 5000)
        pages = text(line.get("pages",""), 4096).replace("，",",").replace(" ","")
        doubt = text(line.get("doubt",""), 2000)
        if source in draft["internal"] or doubt or not purpose:
            problem = "仅供内部分析" if source in draft["internal"] else doubt or "缺少证明目的"
            product["review"].append(f"{name}（{source} {pages}）暂未列入清单。{problem}")
            continue
        _check(re.fullmatch("[CA][1-9][0-9]{0,7}",source), name+" 缺少有效来源 C 或 A。")
        num = int(source[1:])
        if source.startswith("C"):
            scope = task.get("materials")
            _check(scope and num in scope.entries and num in task["opened"], name+" 须先实际调阅本次授权的原件。",403)
            entry = scope.entries[num]
            filename = entry.relative
            scope.verify(db, entry)
            ext = entry.suffix
            version = key(repr(entry.version))
        else:
            _check(num <= len(draft["files"]), name + "不属于本次附件。", 403)
            filename, blob = draft["files"][num-1]
            ext = Path(filename).suffix.lower()
            version = hashlib.sha256(blob).hexdigest()
        _check(ext in SUPPORTED | {".md",".eml",".msg"}, "该证据格式暂不支持交付。")
        row = dict(id=eid,name=name,purpose=purpose,source=filename,pages=pages,ext=ext,
                   version=version,stage=draft["stage"],party=draft["identity"])
        if any((r["source"],r["pages"])==(filename,pages) and r.get("version")==version for r in rows):
            product["review"].append(name+"与已有证据引用相同原件和页段，请排查重复列证或重复计款。")
        def copy_evidence(path):
            if source[0]=="C":
                root, original = scope.source(entry)
                signature = _copy(root, original, path)
                scope.verify(db, entry)
            else:
                path.write_bytes(blob)
                signature = version
            _check(signature not in sample_digests, "选中的证据与旧案范本相同，请排除该项。")
            if pages:
                _extract(path, pages)

        if product["folder"]:
            path = dest / "证据合集" / (str(len(rows)+1).zfill(2)+" "+name+ext)
            path.parent.mkdir(exist_ok=True)
            copy_evidence(path)
            if line.get("excerpt"):
                import fitz
                from .workbuddy_tasks import _PDF_LOCK
                special = text(line["excerpt"],184)
                why = text(line.get("excerpt_reason",""),1000)
                _check(draft["native"] and pages and why and special.lower().endswith(".pdf"),
                       "特殊节选需注明原件页段和节选理由，并交回本任务的 PDF。")
                content = codex_modes.collect(task.get("work") or task.get("local_inputs"),[special],{})[special]
                try:
                    with _PDF_LOCK, fitz.open(stream=content,filetype="pdf") as doc:
                        _check(doc.is_pdf and not doc.needs_pass and doc.page_count and not doc.embfile_count(),
                               "特殊节选不能加密或携带附件。")
                except (ValueError,RuntimeError):
                    raise HTTPException(422,"请核对特殊节选文件。") from None
                row["excerpt_reason"] = why
                path.write_bytes(content)
                product["review"].append(f"{name}采用智能体节选，请对照{filename}第{pages}页复核。{why}")
            row.update(file=path.relative_to(dest).as_posix(), sha=word.digest(path))
        elif pages or (ext in (".doc", ".docx") and sample_digests):
            with TemporaryDirectory() as temp:
                copy_evidence(Path(temp) / ("selected"+ext))
        rows.append(row)


def _suggestions(product, response):
    for change in array(response, "changes", 200):
        kind = text(change.get("kind",""), 40)
        old, new = text(change.get("old","")), text(change.get("new",""))
        reason = text(change.get("reason",""),3000)
        _check(kind in product["documents"] and kind!="list" and old and new and old!=new and reason,
               "实质修改须列出受影响的文书、原句、新句及理由。")
        product["changes"].append(dict(kind=kind,old=old,new=new,reason=reason))


def _source_notes(task, sources, title, review, verify_source):
    """Resolve material numbers while the grant is live. A directory listing is not a read."""
    names = {f"C{i}":name for i,name in task.get("opened",{}).items()}
    names.update({f"A{i}":name for i,(name,_) in enumerate(task["pleading"]["files"],1)})
    unresolved = set()
    notes = []
    for value in sources:
        line = text(value,1000)
        if not line:
            continue
        if task["pleading"]["originals"]:
            # A product model such as “C1 第2页的 S1 型设备” isn't a sample citation.
            samples = re.findall(r"(?:^|[、，,；;\n]|范本|样稿)\s*[\[【]?(S[1-9]\d*)(?![a-zA-Z0-9])",line)
            _check("style-only-" not in line and not any(s in task["pleading"]["originals"] for s in samples),
                   title+"将写作范本列作依据，请改用本案原件并核实对应事实。")
        refs = dict.fromkeys(re.findall(r"(?<![A-Za-z0-9])[CA][0-9]{1,8}(?![A-Za-z0-9])",line))
        unresolved.update(refs.keys()-names.keys())
        for ref in refs.keys() & names.keys():
            verify_source(ref)
        labels = [ref+" "+names[ref] for ref in refs if ref in names and names[ref] not in line]
        _check(len(labels)<=24, "请按事实分别列出材料依据。")
        notes.append(line+("　·　"+"、".join(labels) if labels else ""))
    if unresolved:
        review.append(title+"的下列依据未对应到已调阅原件或本次附件，请核对："+"、".join(sorted(unresolved)))
    return notes


def _documents(task, data, folder, product, db):
    settings = task["pleading"]
    # A renamed copy in the case folder can also have a C number. Check only
    # cited, already opened files of a matching size, once per delivery.
    sizes = {len(blob) for blob in settings["originals"].values()}
    legacy = settings.get("legacy_sizes", {})
    sizes.update(legacy.values())
    checked = set()
    def verify_source(ref):
        if not sizes or ref in checked or not ref.startswith("C"):
            return
        scope = task["materials"]
        entry = scope.entries[int(ref[1:])]
        if entry.version[3] in sizes:
            scope.verify(db,entry)
            with task_case_scope._original(scope,entry) as (path,_):
                raw = path.read_bytes()
                _check(raw not in settings["originals"].values() and hashlib.sha256(raw).hexdigest() not in legacy,
                       ref+" 与写作范本相同，请改用本案原件作为事实依据。")
            scope.verify(db,entry)
        checked.add(ref)

    records = {}
    for row in array(data,"documents",30):
        kind = text(row.get("kind"), 40)
        _check(kind in settings["items"] and kind!="folder" and kind not in records,"交回文书与勾选的成果不一致。")
        records[kind] = row
    review = product["review"]
    checks = product["checks"] = {}
    reviewer = SourceReview(task,db)
    for kind, item in settings["items"].items():
        if kind=="folder":
            continue
        row = records.get(kind,{})
        title = item["title"]
        path = folder / (title+".docx")
        layout = settings["layouts"].get(kind)
        if row.get("file"):
            name = text(row["file"], 184)
            _check(settings["native"] and name.lower().endswith(".docx"), "只可交回本任务的 DOCX 成稿。")
            workspace = task.get("work") or task.get("local_inputs")
            original = task.get("outputs",{}).get(name)
            if original is None:
                original = codex_modes.collect(workspace, [name], {})[name]
            _check(original not in settings["originals"].values(), "不可直接交回旧案范本。")
            word.checked_package(original)
            path.write_bytes(original)
        elif kind=="list":
            word.make_list(path, title, product["evidence"], layout)
        elif row.get("text"):
            word.from_text(text(row["text"], 1000000),title,path,layout)
            if settings["agent"] == "Harness":
                if settings["native"]:
                    review.append(title + "未收到 DeepSeek Harness 的原生 DOCX，已由 Stella 按正文排版，请复核版式。")
            else:
                review.append(title + "由正文排版，未收到智能体制作的原格式文件。")
        else:
            product["missing"].append(title)
            continue
        basis = item.get("layout_basis")
        combined = item.get("layout_policy")=="common" and len(item.get("samples",[]))>1
        formatting = checks.setdefault("版式",[])
        if basis and layout and not combined:
            word.apply_layout(path,settings["originals"][basis],layout,title,formatting,
                              from_text=not row.get("file"))
        if kind=="list":
            word.verify_list(path,product["evidence"])
            refs = []
        else:
            refs = word.references(path, product["evidence"], review)
        notes = row.get("sources",[])
        _check(isinstance(notes,list) and len(notes)<=1500, "请按文书列出依据。")
        sources = _source_notes(task,notes,title,review,verify_source)
        rendered = path.read_bytes()
        parts = {}
        _,images = word.checked_package(rendered,parts)
        confirmed = reviewer.check(parts,notes,title,checks)
        if settings["originals"]:
            pleading_samples.check_content(settings,parts,images,title,checks.setdefault("旧案信息",[]),confirmed)
            if basis:
                word.compare_layout(settings["originals"][basis],rendered,title,formatting,layout,combined)
            formatting.extend(title+"："+value for value in item.get("layout_warnings",[]))
            pleading_samples.check_reading(item,row,checks.setdefault("行文",[]))
        used = text(row.get("skill_used",""), 350)
        if item.get("skill") and item["skill"]["name"] not in used:
            review.append(title+"未确认使用指定技能，请核查。")
        if kind!="list" and not sources:
            review.append(title+"未提供可定位的事实依据，请核对原件。")
        if kind!="list" and product["evidence"] and not refs:
            review.append(title+"没有可联动的证据引用，请在调序时核对正文。")
        product["documents"][kind] = dict(title=title,file=path.name,sha=word.digest(path),
                                            skill=used,sources=sources,refs=refs)
        if settings["agent"] == "Harness":
            product["documents"][kind]["delivery"] = ("原生 DOCX" if row.get("file") else
                "Stella 本机排版" if kind == "list" or not settings["native"] else "未收到原生 DOCX · Stella 正文排版")
    if not product["evidence"] and (product["folder"] or "list" in settings["items"]):
        product["missing"].append("可采纳的我方证据")
    _check(product["documents"] or product["evidence"] or review, "未交回所选成果，请核对交付目录和文件名。")


def _child(root, relative):
    _check(isinstance(relative,str) and relative and not Path(relative).is_absolute() and
           ".." not in Path(relative).parts and "\\" not in relative, "成果路径无效。", 409)
    path = root / relative
    _check(path.resolve() == path and root in path.parents and path.is_file() and
           path.stat().st_nlink == 1, "成果文件已移走或替换，请重新关联。",409)
    return path


def editor_copy(info, folder, kind, *, expected_sha256=None):
    """Only the requested draft, never a user-supplied path or an exhibit."""
    _check(isinstance(kind, str) and kind in info["documents"], "请选择本版本的文书。", 404)
    path = _child(folder, info["documents"][kind]["file"])
    _check(path.suffix.lower() == ".docx", "请先另存为 DOCX。")
    with path.open("rb") as src:
        data = src.read(16 * 1024**2 + 1)
    digest = hashlib.sha256(data).hexdigest()
    if expected_sha256 is not None:
        _check(digest == expected_sha256, "文书已变化，请在 Stella 编辑器重新打开，核对后再续改。", 409)
    _check(0 < len(data) <= 16 * 1024**2, "编辑器支持 16 MiB 以内的 DOCX，请下载原文件处理。", 413)
    word.checked_package(data)
    _check(word.digest(path) == digest, "文书在打开过程中发生变化，请重新打开。", 409)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Cache-Control": "no-store", "X-Document-Hash": digest})


def _files(info):
    return [*info["documents"].values(), *(row for row in info["evidence"] if row.get("file"))]


_REFERENCE = re.compile(r"(?<![A-Za-z0-9_])([CASE][1-9][0-9]{0,7})"
                        r"(?![A-Za-z0-9_]|\.[A-Za-z]|\s*(?:型|纸|尺寸|规格|驾驶证|驾照|栋|楼|号楼))")


def _basename(value):
    return value.replace("\\", "/").rsplit("/", 1)[-1].strip()


def _reference_ids(info, previous=None):
    # A supplement can start a fresh numbering scheme. Only its appended rows belong to it.
    previous = previous or {}
    lines = info["review"][len(previous.get("review", [])):]
    lines.extend(change["reason"] for change in info["changes"][len(previous.get("changes", [])):])
    lines.extend(row["purpose"] for row in info["evidence"][len(previous.get("evidence", [])):])
    if not previous:
        lines.extend(value for group in info.get("checks", {}).values() for value in group)
        lines.extend(line.partition("　·　")[0] for doc in info["documents"].values() for line in doc["sources"])
    return {ref for line in lines for ref in _REFERENCE.findall(line)}


def _reference_names(info):
    if "reference_names" in info:
        return dict(info["reference_names"])
    # Older deliveries kept names in read order, not file-id order. Only recover
    # explicit source/name pairs, never zip that list to C1, C2, ... .
    names = {}
    read = set(info.get("read", []))
    for doc in info["documents"].values():
        for note in doc["sources"]:
            line, _, labels = note.partition("　·　")
            refs = set(_REFERENCE.findall(line))
            for label in re.split(r"、(?=[CA][1-9][0-9]* )", labels):
                ref, _, path = label.partition(" ")
                if ref in refs and path and (ref.startswith("A") or not read or path in read):
                    names.setdefault(ref, set()).add(path)
            # When the agent already named the file, _source_notes appended no suffix.
            for match in _REFERENCE.finditer(line):
                ref = match[1]
                if ref.startswith("C"):
                    rest = line[match.end():].lstrip(" ：:《「【")
                    rest = re.sub(r"^(?:物理)?第\s*\d+(?:\s*[-至、,，]\s*\d+)*\s*页", "", rest).lstrip(" ：:《「【")
                    for end in re.finditer(r"[ 》」】第，,、。]|$", rest):
                        path = rest[:end.start()]
                        if path in read:
                            names.setdefault(ref, set()).add(path)
    resolved = {ref:_basename(next(iter(paths))) for ref, paths in names.items() if len(paths) == 1}
    resolved.update({row["id"]:row["name"] for row in info["evidence"]})
    return resolved


def _record_reference_names(info, task, previous):
    draft = task["pleading"]
    current = {f"C{i}":_basename(path) for i,path in task.get("opened", {}).items()}
    current.update({f"A{i}":_basename(path) for i,(path, _) in enumerate(draft["files"], 1)})
    current.update(draft.get("sample_names", {}))
    current.update({row["id"]:row["name"] for row in info["evidence"]})
    names = _reference_names(previous) if previous else {}
    earlier = _reference_ids(previous) if previous else set()
    for ref in _reference_ids(info, previous):
        if ref in earlier and current.get(ref) != names.get(ref):
            # A single code now has multiple possible meanings. Preserve its number.
            names.pop(ref, None)
        elif current.get(ref):
            names[ref] = current[ref]
    info["reference_names"] = names


def view(info):
    public = {k: info[k] for k in ("id","case_id","series","version","date","stage","identity","saved",
                                    "destination","evidence","review","changes","missing","folder")}
    if info.get("local"):
        public["local"] = True
    if info.get("save_local"):
        public["save_local"] = True
    public["documents"] = {k:{name:row[name] for name in ("title","file","skill","sources")}
                           for k,row in info["documents"].items()}
    public["reference_names"] = _reference_names(info)
    for kind, row in info["documents"].items():
        if row.get("sha"):
            public["documents"][kind]["sha256"] = row["sha"]
        if row.get("delivery"):
            public["documents"][kind]["delivery"] = row["delivery"]
    if "review_version" in info:
        public["review_version"] = info["review_version"]
    if "checks" in info:
        public["checks"] = {k:list(dict.fromkeys(v)) for k,v in info["checks"].items() if v}
        # Older clients render only the flat review list.
        public["review"] = [*info["review"],*(s for group in public["checks"].values() for s in group)]
    if info.get("save_error"):
        public["save_error"] = info["save_error"]
    return public


def _folder_identity(db, root, info):
    """Called under case_folder_lock after _bound_root verified the native reference.

    Keep the bookmark in SQLite. Its digest binds a saved version to this case,
    path and directory independently of the mount's temporary device number.
    """
    with db() as conn:
        row = conn.execute(
            "SELECT inode,native_locator,datetime(updated_at) < datetime(?) "
            "FROM case_manager_folder_bindings WHERE case_id=? AND real_path=? AND status='active'",
            (info["date"], info["case_id"], str(root)),
        ).fetchone()
        if not row:
            return None, False
        inode, locator, predates_version = row
        if not inode or not locator:
            return None, False
        identity = key(repr((info["case_id"], str(root), inode, locator, info["binding"])))
        saved = info.get("folder_identity")
        if saved and saved != identity:
            # Only an independently verified home migration can link two native
            # identities. A rebind, even at the same path, severs that link.
            for old_inode, old_locator in conn.execute(
                    "SELECT previous_inode,previous_locator FROM case_manager_folder_migrations "
                    "WHERE case_id=? AND current_inode=? AND current_locator=?",
                    (info["case_id"], inode, locator)):
                previous = key(repr((info["case_id"], str(root), old_inode, old_locator, info["binding"])))
                if previous == saved:
                    return previous, bool(predates_version)
        return identity, bool(predates_version)


class Delivery:
    def __init__(self, runtime, db, agent, owner):
        self.db = db
        self.store = runtime / "data" / "pleading-versions" / key(agent + ":" + owner)

    def history(self, case_id, series=None, *, offset=0, limit=100):
        _check(series is None or (isinstance(series, str) and 0 < len(series) <= 100), "请重新选择文稿。")
        _check(type(offset) is int and 0 <= offset < 2**31, "请重新选择文稿页码。")
        if type(case_id) is int and case_id == 0:
            return pleading_local.history(self.store, series, offset=offset, limit=limit)
        _check(type(case_id) is int and case_id>0, "请先选择案件。")
        folder = self.store / str(case_id)
        records = []
        if folder.is_dir():
            entries = sorted(folder.glob("*.json"), key=lambda p:p.stat().st_mtime_ns, reverse=True)
            if series is None:
                entries, offset = entries[offset:offset+limit], 0
            for f in entries:
                info = json.loads(f.read_text(encoding="utf-8"))
                if series is not None and info["series"] != series:
                    continue
                if offset:
                    offset -= 1
                    continue
                row = {k:info[k] for k in ("id","date","identity","stage","version","destination","series")}
                row["title"] = "、".join(doc["title"] for doc in info["documents"].values())
                records.append(row)
                if len(records) == limit:
                    break
        return records

    def load(self, case_id, record_id):
        if type(case_id) is int and case_id == 0:
            return pleading_local.load(self.store, record_id)
        _check(type(case_id) is int and 0<case_id<2**63 and isinstance(record_id,str)
               and re.fullmatch("[a-f0-9]{32}",record_id), "请重新选择本案初稿。")
        file = self.store / str(case_id) / (record_id+".json")
        _check(file.is_file(),"未找到当前账号的文书版本。",404)
        info = json.loads(file.read_text(encoding="utf-8"))
        _check(info["case_id"] == case_id and info["id"]==record_id, "案件归属已变化。",409)
        with case_folder_lock:
            root = case_files._bound_root(self.db, case_id)
            current = task_case_scope.binding(self.db, case_id)
            legacy = False
            if current != info["binding"]:
                identity, predates = _folder_identity(self.db, root, info)
                legacy = "folder_identity" not in info
                _check(info.get("saved") and identity and (predates if legacy else identity == info["folder_identity"]),
                       "无法确认文稿属于当前案件目录，请核对原案件文件夹。", 409)
            output = get_case_folder_names(self.db,root)["ai_answer"]
            folder = root / output / CATEGORY / info["series"] / ("初稿 %02d"%info["version"])
            _check(folder.resolve()==folder and folder.is_dir() and root in folder.parents, "未找到原版本文件夹。",409)
        if legacy:
            # Older versions have no durable identity. Verify every original outside
            # the folder lock, then recheck the binding before using this version.
            files = _files(info)
            try:
                _check(files and all(word.digest(_child(folder, row["file"])) == row.get("sha") for row in files),
                       "旧版文稿或证据与保存记录不符，请核对原版本文件。", 409)
            except OSError:
                raise HTTPException(409, "无法核对原版本文件，请检查文件是否完整和可读。") from None
            _check(task_case_scope.binding(self.db, case_id) == current, "案件目录正在变化，请重试。", 409)
        # Only the in-memory copy follows the current mount. Publication still
        # verifies the live task binding both before and after staging.
        info["binding"] = current
        info["output"] = output
        info["destination"] = folder.relative_to(root).as_posix()
        return info,folder

    def previous(self, draft):
        info, folder = self.load(draft["case_id"],draft["base"])
        docs = {}
        latest = {}
        for name, row in info["documents"].items():
            path = _child(folder,row["file"])
            latest[name] = word.digest(path)
            word.checked_package(path.read_bytes())
            if name=="list":
                word.verify_list(path,info["evidence"])
            paragraphs = [value for _,_,value in word._paragraphs(word._body(path))]
            docs[name] = "\n".join(paragraphs)
        _check(sum(len(t) for t in docs.values())<500000, "底稿较长，请先分开复核。")
        draft["baseline"] = latest
        draft["previous"] = dict(existing=docs,evidence=info["evidence"])

    def build(self, task, raw):
        data = parse_result(raw)
        draft = task["pleading"]
        if draft["mode"] == "rewrite":
            from .pleading_rewrite import build_rewrite
            return build_rewrite(self, task, data)
        if draft["mode"]=="plan" or data.get("question"):
            if draft["agent"] == "Harness" and draft["mode"] == "plan" and not data.get("question"):
                from .pleading_plan import receive
                return receive(data, draft["owner"]), None
            plan = text(data.get("question") or data.get("plan"), 120000)
            _check(plan, "请交回起草方案。")
            return dict(plan=plan,question=bool(data.get("question"))), None
        temp = TemporaryDirectory(prefix="stella-pleadings-")
        try:
            folder = Path(temp.name).resolve()
            issues = data.get("review", [])
            _check(isinstance(issues,list) and len(issues)<=1000,"请逐项列示待核事项。")
            issues = [text(s,3000) for s in issues]
            original = None
            if draft.get("previous"):
                original, src = self.load(draft["case_id"],draft["base"])
                for name, doc in original["documents"].items():
                    _check(word.digest(_child(src,doc["file"]))==draft["baseline"][name],
                           "补证期间律师已保存新稿，请重新核对。",409)
                info = self.revise(original,src,folder,{})
                info["review"].extend(issues)
                if info["folder"] or "list" in info["documents"]:
                    _evidence(task,data,folder,info,self.db)
                if "list" in info["documents"] and len(info["evidence"])!=len(original["evidence"]):
                    doc = info["documents"]["list"]
                    word.reorder_list(folder/doc["file"],original["evidence"],info["evidence"])
                    doc["sha"] = word.digest(folder/doc["file"])
            else:
                info = dict(id=secrets.token_hex(16),date=datetime.now().isoformat(timespec="seconds"),version=1,
                    series=datetime.now().strftime("%Y%m%d")+"-"+secrets.token_hex(4),case_id=draft["case_id"],
                    binding=draft["binding"],output=draft["output"],identity=draft["identity"],stage=draft["stage"],
                    saved=False,destination="",folder="folder" in draft["items"],documents={},evidence=[],
                    review=issues,changes=[],missing=[])
                if info["folder"] or "list" in draft["items"]:
                    _evidence(task,data,folder,info,self.db)
                _documents(task,data,folder,info,self.db)
            if draft["agent"] == "Harness":
                info.setdefault("review_version", info["version"])
            info["agent"] = draft["agent"]
            info["execution"] = task["id"]
            info["read"] = list(task.get("opened",{}).values())
            info["selection"] = {kind:pleading_samples.selection(draft,item)
                                 for kind,item in draft["items"].items()}
            if draft["originals"] and info["evidence"] and "list" not in info["documents"]:
                passages = {"第"+str(i)+"项证据":r["name"]+"\n"+r["purpose"]
                            for i,r in enumerate(info["evidence"],1)}
                pleading_samples.check_passages(draft,passages,"证据合集",info.setdefault("checks",{}).setdefault("旧案信息",[]))
            _suggestions(info,data)
            _record_reference_names(info, task, original)
            return info,temp
        except BaseException:
            temp.cleanup()
            raise

    def publish(self, info, source, verify, *, editor_source=None):
        _check(not info["missing"],"成果尚未齐全，请先补齐后保存。",409)
        if info.get("local"):
            return pleading_local.publish(self.store, info, source, verify, editor_source=editor_source)
        case_id = info["case_id"]
        _check(case_id > 0, "请在编辑器中保存到本机文稿。", 409)
        with case_folder_lock:
            root = case_files._bound_root(self.db,case_id,writable=True)
            _check(task_case_scope.binding(self.db,case_id)==info["binding"], "案件目录绑定已变化，未写入。",409)
        # Stage on the same volume, outside the folder that settings can rename mid-copy.
        with TemporaryDirectory(prefix=".起草-",dir=root) as name:
            staging = Path(name)
            for row in _files(info):
                src = _child(source,row["file"])
                dest = staging/row["file"]
                dest.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(src,dest)
                _check(word.digest(dest)==row["sha"], "写入过程中成果已改变，请刷新。",409)
            verify()
            with case_folder_lock:
                _check(task_case_scope.binding(self.db,case_id)==info["binding"], "案件目录绑定已变化，未写入。",409)
                output = get_case_folder_names(self.db,root)["ai_answer"]
                series = root / output / CATEGORY / info["series"]
                _check(series.resolve()==series and root in series.parents, "请核对保存位置。",409)
                series.mkdir(exist_ok=True,parents=True)
                version = info["version"]
                target = series / ("初稿 %02d" % version)
                while target.exists():
                    version += 1
                    target = series / ("初稿 %02d" % version)
                record = dict(info,output=output,version=version,destination=target.relative_to(root).as_posix(),saved=True)
                record["folder_identity"], _ = _folder_identity(self.db, root, record)
                record.pop("save_error",None)
                directory = self.store / str(case_id)
                directory.mkdir(parents=True,exist_ok=True,mode=0o700)
                path = directory / (info["id"]+".json")
                if editor_source is not None:
                    version_id, kind, digest = editor_source
                    parent, original = self.load(case_id,version_id)
                    _check(word.digest(_child(original,parent["documents"][kind]["file"])) == digest,
                           "另存期间原稿已被修改，请导出当前稿后核对。", 409)
                if path.exists():
                    existing, published = self.load(case_id,info["id"])
                    if editor_source is not None:
                        _check(all(word.digest(_child(published,row["file"])) == row["sha"] for row in _files(info)),
                               "上次另存的版本已被修改，请先导出当前文书并核对。", 409)
                    return existing
                tmp = path.with_suffix(".tmp")
                tmp.write_text(json.dumps(record,ensure_ascii=False),encoding="utf-8")
                staging.rename(target)
                try:
                    tmp.replace(path)
                except OSError:
                    target.rename(staging)
                    raise
        return record

    def revise(self, original, source, dest, action):
        info = deepcopy(original)
        info.update(id=secrets.token_hex(16),parent=original["id"],version=info["version"]+1,saved=False,destination="",
                    date=datetime.now().isoformat(timespec="seconds"))
        current = {} if info.get("local") else context(self.db,info["case_id"])
        info["output"] = current.get("output")
        by_id = {row["id"]:row for row in info["evidence"]}
        order = action.get("order",list(by_id))
        _check(isinstance(order,list) and all(isinstance(i,str) and i in by_id for i in order)
               and len(set(order))==len(order) and (order or not by_id), "请核对证据顺序，至少保留一项。")
        info["evidence"] = [by_id[i] for i in order]
        removed = [row["name"] for k,row in by_id.items() if k not in order]
        if removed:
            info["review"].append("本版移除"+"、".join(removed)+"，请核实金额、事实及证明目的是否仍有依据。")
        accepted = action.get("accept",[])
        declined = action.get("decline",[])
        _check(isinstance(accepted,list) and isinstance(declined,list) and all(
            type(i) is int and 0 <= i < len(info["changes"]) for i in accepted+declined),
            "请核对所选修改建议。")
        _check(len(set(accepted+declined))==len(accepted+declined), "同一建议只能作一次决定。")
        info["decisions"] = [dict(info["changes"][i],accepted=i in accepted) for i in accepted+declined]
        for i in accepted:
            adopted = info["changes"][i]
            for j, other in enumerate(info["changes"]):
                if (j in declined and adopted["kind"]!=other["kind"]
                        and (adopted["old"],adopted["new"])==(other["old"],other["new"])):
                    titles = [info["documents"][r["kind"]]["title"] for r in (adopted,other)]
                    issue = f"《{titles[0]}》已修改，《{titles[1]}》保留了原文「{other['old'][:80]}」。请核对两份文书的表述。"
                    if issue not in info["review"]:
                        info["review"].append(issue)
        for index, row in enumerate(info["evidence"],1):
            if not row.get("file"):
                continue
            src = _child(source,row["file"])
            _check(word.digest(src)==row["sha"],"证据副本已变化，请核对原件。",409)
            row["file"] = "证据合集/"+str(index).zfill(2)+" "+row["name"]+row["ext"]
            path = dest / row["file"]
            path.parent.mkdir(exist_ok=True)
            shutil.copyfile(src,path)
        for name, row in info["documents"].items():
            src = _child(source,row["file"])
            path = dest / row["file"]
            baseline = word.digest(src)
            if action.get("replacement") == name:
                if "editor_sha256" in action:
                    _check(baseline == action["editor_sha256"],
                           "底稿已被其他程序修改，未覆盖。请先导出当前改稿，再重新打开本案文稿。", 409)
                content = action["blob"]
                word.checked_package(content)
                path.write_bytes(content)
            else:
                shutil.copyfile(src,path)
                _check(word.digest(path)==baseline,"底稿在处理期间发生变化，请刷新后再试。",409)
                word.checked_package(path.read_bytes())
            if name=="list" and "editor_sha256" in action:
                # No evidence reordering for a direct edit. Verify without rewriting the table.
                word.verify_list(path,info["evidence"])
            elif name=="list":
                word.reorder_list(path,original["evidence"],info["evidence"])
            else:
                changes = [info["changes"][i] for i in accepted if info["changes"][i]["kind"]==name]
                row["refs"] = word.references(path,info["evidence"],info["review"],before=original["evidence"],
                                              anchors=row["refs"],changes=changes)
            row["sha"] = word.digest(path)
            if "delivery" in row and row["sha"] != original["documents"][name]["sha"]:
                row["delivery"] = "手改稿" if action.get("replacement") == name else "Stella 修订稿"
            if "editor_sha256" in action:
                expected = hashlib.sha256(action["blob"]).hexdigest() if action["replacement"] == name else baseline
                _check(row["sha"] == expected,
                       "底稿中的证据引用需要联动调整，请先导出当前稿并核对引用。", 409)
            _check(word.digest(src)==baseline,"律师已手改底稿，请核对后重试。",409)
        info["changes"] = [x for i,x in enumerate(info["changes"]) if i not in accepted+declined]
        if action:
            # Replaying the same edits against the same physical inputs is a retry.
            transaction = [info["parent"],order,sorted(accepted),sorted(declined),
                           [(f["file"],f["sha"]) for f in _files(info)]]
            info["id"] = key(json.dumps(transaction,ensure_ascii=False))[:32]
        return info


def _download_source(folder, item):
    path = _child(folder,item["file"])
    # The lawyer can edit Word drafts directly. Evidence must still match the selected original.
    if "source" in item:
        _check(word.digest(path)==item["sha"],item["file"]+" 已变化，请对照 "+item["source"]+" 核对。",409)
    return path


def download(info, folder, relative):
    headers = {"Cache-Control":"no-store"}
    if relative:
        item = next((x for x in _files(info) if x["file"]==relative),None)
        _check(item,"请选择本版本成果。",404)
        path = _download_source(folder,item)
        return FileResponse(path, filename=path.name,headers=headers)
    temp = TemporaryDirectory(prefix="stella-package-")
    path = Path(temp.name)/"文书初稿.zip"
    with ZipFile(path,"w",compression=ZIP_STORED) as output:
        for item in _files(info):
            output.write(_download_source(folder,item),item["file"])
    return FileResponse(path,filename=path.name,headers=headers,background=BackgroundTask(temp.cleanup))
