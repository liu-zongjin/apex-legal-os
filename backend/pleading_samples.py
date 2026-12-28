"""Per-document style references. They never acquire an attachment or evidence number."""
from __future__ import annotations

from collections import Counter
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
from threading import RLock
import unicodedata

from fastapi import HTTPException

from . import codex_modes, pleading_files as word
from .pleading_review import amounts_in
from .workbuddy_tasks import MAX_FILES, MAX_UPLOAD, _check


PRESET_KINDS = word.DOCS.keys() - {"folder", "custom"}
_preset_lock = RLock()


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def _preset(root, name):
    meta = root / (name + ".json")
    if not meta.is_file():
        return None
    entry = json.loads(meta.read_text(encoding="utf-8"))
    # The first file keeps the pre-collection filename. Old, single-DOCX presets need no migration.
    names = entry.get("names", [entry["name"]] if entry.get("name") else [])
    _check(re.fullmatch("[a-f0-9]{24}",entry["stamp"]) and isinstance(names,list) and len(names)<=MAX_FILES,
           "常用范本记录已变更，请重新保存。",409)
    auto = entry.get("auto_apply") is True and (not names or entry["reference"] == "layout")
    return dict(skill=entry["skill"],reference=entry["reference"],stamp=entry["stamp"],auto_apply=auto,
                name=names[0] if names else "",names=names,layout_index=entry.get("layout_index"))


def presets(root):
    with _preset_lock:
        return {name:record for name in PRESET_KINDS if (record:=_preset(root,name))}


def library(personal, expected):
    with _preset_lock:
        shared = personal.parent / "shared"
        enabled = (shared / ".enabled").is_file()
        _check(enabled is expected, "范本库已切换，请刷新后重新选择。", 409)
        return shared if enabled else personal


def settings(personal):
    with _preset_lock:
        shared = personal.parent / "shared"
        enabled = (shared / ".enabled").is_file()
        own = presets(personal)
        return dict(shared=enabled, shared_exists=shared.is_dir(),
                    personal_count=sum(bool(p["names"]) for p in own.values()),
                    presets=presets(shared) if enabled else own)


def switch_library(personal, expected, enable, seed, verify):
    """Publish a first library as one directory. Later switches never rewrite either collection."""
    shared = personal.parent / "shared"
    marker = shared / ".enabled"
    with _preset_lock:
        library(personal, expected)
        if shared.is_dir():
            verify()
            if enable:
                marker.touch(exist_ok=False)
            else:
                marker.unlink()
            return settings(personal)
        source = presets(personal) if seed else {}

    shared.parent.mkdir(exist_ok=True, parents=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=shared.parent) as tmp:
        staged = Path(tmp) / "shared"
        staged.mkdir(mode=0o700)
        copies = {}
        for kind, row in source.items():
            if not row["names"]:
                continue
            # Fresh stamps keep references issued by the personal library out of the new one.
            stamp = secrets.token_hex(12)
            refs = [dict(preset=row["stamp"],index=i) for i in range(len(row["names"]))]
            files = _selected(dict(kind=kind,samples=refs),personal,[])
            for i, (name, blob) in enumerate(files):
                _write_copy(_path(staged,stamp,i,name),blob,copies,digest(blob))
            skill = row["skill"] if row["skill"].startswith("stella-") else ""
            entry = dict(row, stamp=stamp, skill=skill)
            (staged / (kind+".json")).write_text(json.dumps(entry,ensure_ascii=False),encoding="utf-8")
        (staged / ".enabled").touch()
        with _preset_lock:
            _check(not shared.exists() and (not seed or source==presets(personal)),
                   "范本库已变化，请刷新后重试。",409)
            verify()
            staged.rename(shared)
            return settings(personal)


def _path(root, stamp, index, filename):
    # Keep the original format and identity for future duplicate/evidence checks.
    suffix = ".doc" if str(filename).lower().endswith(".doc") else ".docx"
    return root / (stamp + (f"-{index}" if index else "") + suffix)


def _write_copy(path, blob, copies, key):
    # Identical, immutable samples can share space within one library. Never link two libraries.
    if key in copies:
        try:
            os.link(copies[key],path)
            return
        except OSError:
            pass  # Volumes without hard links need independent copies.
    output = path.open("xb")
    try:
        with output:
            output.write(blob)
    except OSError:
        path.unlink(missing_ok=True)
        raise
    copies[key] = path


def _save(root, saves, expected, verify):
    """Stage immutable files once, then publish all selected kinds or restore their old records."""
    if not saves:
        if verify:
            verify()
        return {}
    root.mkdir(exist_ok=True, parents=True, mode=0o700)
    staged, copies = {}, {}
    with tempfile.TemporaryDirectory(dir=root) as tmp, ExitStack() as files:
        for name, (metadata, blobs) in saves.items():
            stamp = secrets.token_hex(12)
            staged[name] = dict(metadata,stamp=stamp)
            for index, blob in enumerate(blobs):
                path = _path(root,stamp,index,metadata["names"][index])
                _write_copy(path,blob,copies,id(blob))
                files.callback(path.unlink,missing_ok=True)
        with _preset_lock, ExitStack() as rollback:
            old = {k:_preset(root,k) for k in saves.keys() | expected.keys()}
            _check(all((old[k] or {}).get("stamp")==stamp for k,stamp in expected.items()),
                   "常用搭配已变化，请刷新后重新选择。",409)
            if verify:
                verify()
            for name, record in staged.items():
                previous = old[name]
                if not record["names"] or record["reference"]=="layout":
                    record.setdefault("auto_apply",bool(previous and previous["auto_apply"]))
                else:
                    record["auto_apply"] = False
                target = root / (name+".json")
                backup = Path(tmp) / (name+".old")
                if previous:
                    backup.write_bytes(target.read_bytes())
                if expected and not record["names"] and not record["skill"]:
                    target.unlink(missing_ok=True)
                else:
                    fresh = Path(tmp) / target.name
                    fresh.write_text(json.dumps(record,ensure_ascii=False),encoding="utf-8")
                    os.replace(fresh,target)
                if previous:
                    rollback.callback(os.replace,backup,target)
                else:
                    rollback.callback(target.unlink,missing_ok=True)
            rollback.pop_all()
            files.pop_all()
        for name in saves:
            if old[name]:
                for i, filename in enumerate(old[name]["names"]):
                    _path(root,old[name]["stamp"],i,filename).unlink(missing_ok=True)
    return staged


def _selected(item, root, uploads):
    # Preset members can be removed or combined with new uploads without sending a local path.
    refs = item.get("samples",[])
    old = "sample" in item or bool(item.get("preset"))
    _check(isinstance(refs,list) and not ("samples" in item and old) and len(refs)<=MAX_FILES,
           "请重新选择该文书的范本。")
    if "sample" in item:
        refs = [dict(sample=item["sample"])]
    elif item.get("preset"):
        refs = [dict(preset=item["preset"],index=0)]
    preset = None
    for ref in refs:
        _check(isinstance(ref,dict),"范本选择无效。")
        if set(ref)=={"sample"}:
            i = ref["sample"]
            _check(type(i) is int and 0<=i<len(uploads),"上传范本已变化，请重新选择。")
            yield uploads[i]
        else:
            _check(set(ref)=={"preset","index"},"无法识别范本来源，请重新选择。")
            if preset is None:
                with _preset_lock:
                    preset = _preset(root,item["kind"])
            i = ref["index"]
            _check(preset and preset["stamp"]==ref["preset"] and type(i) is int,
                   "常用范本已变化，请重新核对。",409)
            if old and not preset["names"]:
                continue
            _check(0<=i<len(preset["names"]) and (not old or len(preset["names"])==1),
                   "常用范本已变化，请刷新后重新选择。",409)
            path = _path(root,preset["stamp"],i,preset["names"][i])
            try:
                _check(not path.is_symlink() and path.is_file() and path.stat().st_size<=16*1024**2,
                       "常用范本不可用，请重新上传。",409)
                yield preset["names"][i],path.read_bytes()
            except OSError:
                raise HTTPException(409,"常用范本暂不可用，请重新选择。") from None


def _representative(layouts):
    """Pick a real document closest to the common settings. Never average conflicting styles."""
    votes = Counter()
    traits = {}
    for sid, layout in layouts.items():
        profile = layout["sample"]
        entries = {"page_size":layout["page_size_cm"],"margins":layout["margins_cm"]}
        for key in ("page","title","body","heading1","heading2","number","table"):
            if key in profile:
                entries[key] = profile[key]
        traits[sid] = [(key,json.dumps(value,sort_keys=True)) for key,value in entries.items()]
        votes.update(traits[sid])
    return max(layouts,key=lambda sid:sum(votes[pair]-1 for pair in traits[sid]),default=None)


def _shared_format(layouts,basis):
    """Use strict majorities for independent features. Keep dependent Word properties together."""
    def agreement(rows, keys):
        options = [tuple((k,row[k]) for k in keys if k in row) for row in rows]
        common,count = Counter(options).most_common(1)[0]
        return dict(common) if count>len(layouts)/2 else {}

    fallback = layouts[basis]
    profile = dict(fallback["sample"])
    shared = {}
    for field in ("margins_cm","page_size_cm"):
        value,count = Counter(tuple(x[field]) for x in layouts.values()).most_common(1)[0]
        if count>len(layouts)/2:
            shared[field] = list(value)
    features = [("eastAsia",),("ascii","hAnsi"),("sz",),("b",),("jc",),("line","lineRule"),
                ("before","beforeLines"),("after","afterLines"),
                ("left","right","firstLine","hanging","leftChars","rightChars","firstLineChars","hangingChars")]
    for role in ("page","title","body","heading1","heading2","signature","number"):
        rows = [layout["sample"].get(role,{}) for layout in layouts.values()]
        keys = {"page":[("header",),("footer",),("footerNumber",)],
                "number":[("format","pattern","suffix")]}.get(role,features)
        stable = {}
        merged = dict(profile.get(role,{}))
        for group in keys:
            agreed = agreement(rows,group)
            if agreed:
                for k in group:
                    merged.pop(k,None)
                merged.update(agreed)
                stable.update(agreed)
        if stable:
            shared[role] = stable
            profile[role] = merged
    if "page_size_cm" in shared:
        width,height = shared["page_size_cm"]
        profile["page"] = dict(profile["page"],orient="landscape" if width>height else "portrait")
    layout = word.layout_parameters(profile,shared.get("margins_cm",fallback["margins_cm"]),
                                    shared.get("page_size_cm",fallback["page_size_cm"]))
    return layout,shared


class Collection:
    def __init__(self, root, uploads, files, native):
        self.root = root
        self.uploads = uploads
        self.native = native
        self.attachments = {digest(blob) for _,blob in files}
        self.originals = {}
        self.sample_names = {}
        self.sources = {}
        self.legacy_sizes = {}
        self.fingerprints = {}
        self.layouts = {}
        self.saves = {}
        self.size = 0
        self.index = {}
        self.measured = {}

    def configure(self, item, rule, skill):
        name = item["kind"]
        spec = item.get("reference","both")
        _check(spec in ("both","writing","layout"),"请重新选择范本用途。")
        anchor = item.get("layout_index")
        _check(anchor is None or (type(anchor) is int and anchor>=0 and spec!="writing"),
               "请重新选择版式基准。")
        names, ids, measured, warnings = [], [], {}, {}
        preferred = None
        for i,(filename,blob) in enumerate(_selected(item,self.root,self.uploads)):
            _check(self.native or spec=="layout","隔离模式不能发送原文副本，请选仅套版式或切换原生模式。")
            _check(isinstance(filename,str) and filename.lower().endswith((".doc", ".docx")) and 0<len(blob)<=16*1024**2,
                   "请使用每份 16 MiB 以内的非空 DOC 或 DOCX 范本。")
            signature = digest(blob)
            _check(signature not in self.attachments,"同一文件同时出现在附件和写作范本中，请从附件移除旧稿。")
            sid = self.index.get(signature)
            if not sid:
                source = blob
                if filename.lower().endswith(".doc"):
                    from .task_legacy_doc import convert_doc
                    blob = convert_doc(source)
                    self.legacy_sizes[signature] = len(source)
                    _check(digest(blob) not in self.attachments, "同一文件同时出现在附件和写作范本中，请从附件移除旧稿。")
                self.size += max(len(source),len(blob))
                _check(self.size<=MAX_UPLOAD and len(self.index)<MAX_FILES,"本次范本合计超限，请减少文件数量或大小。")
                sid = "S"+str(len(self.index)+1)
                self.index[signature] = sid
                # Local metadata only. The model-facing sample spec must never expose these names.
                self.sample_names[sid] = filename.replace("\\", "/").rsplit("/", 1)[-1]
                self.sources[sid] = source
                self.originals[sid] = blob
                self.fingerprints[sid] = fingerprint(blob)
            else:
                blob = self.originals[sid]
            if anchor==i:
                preferred = sid
            if sid in ids:
                continue
            ids.append(sid)
            names.append(filename)
            if spec!="writing":
                if sid not in self.measured:
                    try:
                        self.measured[sid] = word.style_profile(blob)
                    except HTTPException:
                        self.measured[sid] = None
                if self.measured[sid]:
                    measured[sid],warnings[sid] = self.measured[sid]
        _check(anchor is None or preferred is not None, "指定的版式范本已移除，请重新选择。")
        if ids:
            rule.update(reference=spec,samples=[dict(id=sid) for sid in ids])
            if spec!="writing":
                basis = preferred or _representative(measured)
                rule["layout_policy"] = "specified" if preferred else "common"
                if basis:
                    rule["layout_basis"] = basis
                _check(not preferred or preferred in measured,
                       rule["title"]+"无法读取指定范本的版式，请换一份排版或选择仅仿行文。")
                if basis in measured:
                    self.layouts[name] = measured[basis]
                    if not preferred and len(measured)>1:
                        self.layouts[name],common = _shared_format(measured,basis)
                        if spec=="both" and common:
                            rule["common_layout"] = common
                    # Never forward XML, names or pictures in the layout instructions.
                    # The anchor determines formatting only. The writing set stays intact.
                    if preferred or len(ids)==1:
                        rule["layout"] = self.layouts[name]
                else:
                    rule["layout_warnings"] = ["未能读取范本版式，请核对成稿排版。"]
                if spec=="layout":
                    _check(basis in measured,rule["title"]+"无法提取所选范本的排版参数，请另选版式范本。")
                    rule["layout"] = self.layouts[name]
                    rule["layout_warnings"] = list(warnings[basis])
                    if len(measured)<len(ids):
                        rule["layout_warnings"].append("部分范本无法提取版式，已按可识别的范本处理。")
            if any(filename.lower().endswith(".doc") for filename in names):
                rule.setdefault("layout_warnings", []).append("旧版 DOC 范本已在本机转换副本，请核对页眉页脚、表格、图片及段落版式。")
        if item.get("remember") is True and name!="custom":
            metadata = dict(names=names,skill=skill,reference=spec,layout_index=ids.index(preferred) if preferred else None)
            self.saves[name] = (metadata,[self.sources[sid] for sid in ids])

    def commit(self, expected=None, verify=None):
        return _save(self.root,self.saves,expected or {},verify)


def stage_samples(data,workspace):
    if data.get("staged"):
        return
    codex_modes.verify_workspace(workspace)
    directory = None
    for rule in data["items"].values():
        if rule.get("reference") not in ("writing","both"):
            continue
        if directory is None:
            directory = Path(tempfile.mkdtemp(prefix="style-only-",dir=workspace.name))
        for ref in rule["samples"]:
            path = directory/(ref["id"]+".docx")
            if not path.exists():
                with path.open("xb") as stream:
                    stream.write(data["originals"][ref["id"]])
            ref["sample_copy"] = (path.relative_to(workspace.name).as_posix()
                                  if data["agent"]=="Codex" else str(path))
        if len(rule["samples"])==1:
            rule["sample_copy"] = rule["samples"][0]["sample_copy"]
    data["staged"] = True


# Only shared facts and copied passages are a reason to review. A matching tone,
# numbering scheme, heading pattern or customary salutation is expected.
_MARKERS = {
    "案号或长编号": r"[（(]\d{4}[）)][\u4e00-\u9fff\w]{1,30}号|(?<!\d)\d{15,19}(?!\d)",
    "当事人": r"(?:原告|被告|申请人|被申请人|上诉人|被上诉人|被?答辩人)(?:\([^)]{1,15}\))?[：:]([\u4e00-\u9fff]{2,40})",
    "具体法条": r"《[^《》\n]{2,60}》第[零〇一二三四五六七八九十百千万0-9]{1,12}条",
    "案由": r"[\u4e00-\u9fff]{2,16}纠纷",
}


def _marks(text):
    text = unicodedata.normalize("NFKC",text)
    for value,_ in amounts_in(text):
        yield "金额",value
    text = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))","",text)
    for label,pattern in _MARKERS.items():
        for match in re.findall(pattern,text):
            yield label,match
    for line in re.split(r"[\n。；！？]",text):
        if len(line)>=22 and re.search(r"\d{4}年|签订|交付|支付|收取|约定|转账|违约|履行|承担赔偿|解除合同|应当承担|不享有|无权|不足以证明|没有事实依据|优先受偿",line):
            yield "事实或主张原句",line


def fingerprint(blob):
    parts = {}
    _,images = word.checked_package(blob,parts)
    marks = set()
    for value in parts.values():
        marks.update(_marks(value))
    return dict(body=digest(parts["正文"].replace("\n","").encode()),marks=marks,images=images)


def check_content(data,parts,images,title,issues,confirmed=""):
    body = digest(parts["正文"].replace("\n","").encode())
    for ref in data["fingerprints"].values():
        _check(body!=ref["body"],title+"正文与旧案范本相同，请按本案重新起草。")
    if any(images & ref["images"] for ref in data["fingerprints"].values()):
        issues.append(title+"沿用了范本图片，请核对是否只有律所标识，避免带入旧案印章、签字。")
    extra = [key for key in ("批注","修订","隐藏文字") if key in parts]
    if extra:
        issues.append(title+"含"+"、".join(extra)+"，请核对是否残留旧案信息。")
    check_passages(data,parts,title,issues,confirmed)


def check_passages(data,parts,title,issues,confirmed=""):
    if not data["fingerprints"]:
        return
    seen = set()
    marks = set().union(*(ref["marks"] for ref in data["fingerprints"].values()))
    current = set(_marks(re.sub(r"\s+","",confirmed))) if confirmed else set()
    for location,content in parts.items():
        matched = {}
        for i,line in enumerate(content.splitlines(),1):
            for mark in _marks(line):
                label = mark[0]
                if label not in seen and mark in marks and not (
                        location=="正文" and (mark in current or (label=="当事人" and mark[1] in confirmed)) and
                        label in ("当事人","案号或长编号","金额")):
                    matched.setdefault(i,[]).append(label)
                    seen.add(label)
        for i,labels in matched.items():
            where = location+("第"+str(i)+"段" if location=="正文" else "")
            issues.append(title+where+"与旧稿含相同的"+"、".join(labels)+"，请核对本案依据。")


def check_reading(item,row,issues):
    """Agent-reported coverage is a review aid, never proof of style quality."""
    refs = item.get("samples",[])
    if len(refs)<2 or item.get("reference") not in ("writing","both"):
        return
    reported = row.get("style_samples")
    used = {s for s in reported if isinstance(s,str)} if isinstance(reported,list) else set()
    missing = [str(i) for i,ref in enumerate(refs,1) if ref["id"] not in used]
    if missing:
        which = ("第"+"、".join(missing)+" 份") if len(missing)<=6 else str(len(missing))+" 份"
        issues.append(item["title"]+"共选了 "+str(len(refs))+" 份范本，智能体未确认读过"+which+"，请核对文风。")
    if used.difference(ref["id"] for ref in refs):
        issues.append(item["title"]+"报告使用了未为该文书选定的范本，请复核。")


def selection(data,item):
    examples = item.get("samples",[])
    ids = [ref["id"] for ref in examples]
    basis = item.get("layout_basis")
    return dict(skill=item.get("skill",{}).get("name",""),reference=item.get("reference",""),
                samples=[digest(data["originals"][sid]) for sid in ids],
                layout_index=ids.index(basis) if basis in ids else None,layout_policy=item.get("layout_policy",""))
