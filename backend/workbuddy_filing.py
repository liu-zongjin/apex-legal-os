"""WorkBuddy may prepare a new local review job, never drive the court client."""
from __future__ import annotations

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re

from fastapi import HTTPException

from . import automated_filing as civil
from . import execution_filing as execution
from .case_automation import get_folder_binding, validate_case_folder
from .case_intake import _current_execution_objection
from .execution_court import EXECUTION_TARGETS, execution_draft_facts, execution_material_slot
from .workbuddy_tasks import MiB, _PDF_LOCK, _check, _text_layer_pages, prepare_files

FILING_TYPES = {"execution": "申请执行", "civil": "一审民商事诉讼"}
_OBJECTION_CAUSES = ("申请执行人执行异议之诉", "案外人执行异议之诉", "执行异议之诉")


def _version(path, stat):
    return sha256(f"{path}\0{stat.st_dev}:{stat.st_ino}:{stat.st_mtime_ns}:{stat.st_size}".encode()).hexdigest()[:24]


def inventory(get_db, source, case_id=None):
    """Browser-only inventory. Bind each selectable entry to a version under the chosen root."""
    _check(isinstance(source, dict) and source.get("type") in ("auto", "civil", "execution"), "请选择立案类型。")
    folder = source.get("folder")
    if case_id:
        binding = get_folder_binding(get_db, case_id, required=True)
        _check(binding.get("available") and binding["real_path"] == folder, "案件文件夹已变更，请重新选择。", 409)
    _check(isinstance(folder, str) and folder and Path(folder).is_absolute(), "请先选择材料文件夹。")
    root, _ = validate_case_folder(folder)
    scopes = source.get("subfolders") or None
    _check(scopes is None or (isinstance(scopes, list) and len(scopes) <= 50), "请缩小材料目录范围。")
    _, paths = civil._filing_folder_files(str(root), scopes)
    items, omitted, reasons = [], [], {}
    for path in paths:
        relative = path.relative_to(root)
        if any(p.startswith(".") for p in relative.parts):
            continue
        stat = path.stat()
        reason = ("律所内部审批表" if civil._internal_approval(path.name) else
                  "不支持的格式" if path.suffix.lower() not in civil.ALLOWED_SUFFIXES else
                  "空文件" if not stat.st_size else "超过大小限制" if stat.st_size > civil.MAX_FILE_BYTES else "")
        if reason:
            omitted.append(str(relative))
            reasons[str(relative)] = reason
            continue
        items.append(dict(key=_version(path, stat), name=path.name, relative_path=str(relative), size_bytes=stat.st_size,
                          mtime_ns=stat.st_mtime_ns))
    return dict(items=items, omitted=omitted, omitted_reasons=reasons)


def _unchanged(item):
    try:
        path = Path(item["path"])
        info = path.stat()
        if path.resolve(strict=True) == path and _version(path, info) == item["key"] and path.is_file():
            return path
    except (OSError, RuntimeError):
        pass
    raise HTTPException(409, "材料已移动或替换，请重新核对文件清单。")


def _pleading_kind(name, text):
    """Use the document's own heading, never a case cited in a judgment or in the facts."""
    for line in execution._material_titles(text)[:3]:
        if re.fullmatch(r"(?:(?:申请执行人|案外人)?执行异议之诉)?(?:民事)?起诉[状书](?:\(.{1,32}\))?", line):
            return "civil"
        if re.fullmatch(execution._MATERIAL_HEADERS["execution_application"], line):
            return "execution"
        if re.fullmatch(execution._MATERIAL_HEADERS["enforcement_basis"], line) or line in ("证据目录", "证据清单"):
            return ""
    # A scan may have no native text. “申请书” alone is not specific to enforcement.
    stem = re.sub(r"\s+", "", Path(name).stem)
    if any(label in stem for label in ("判决书", "裁定书", "证据目录", "证据清单")):
        return ""
    if "起诉状" in stem and "执行申请书" not in stem:
        return "civil"
    if stem and stem != "申请书" and execution.classify_material(stem) == "execution_application":
        return "execution"
    return ""


def _basis_attachment(name):
    """Only unmistakable titles. A generic ruling can be a preservation order."""
    stem = re.sub(r"\s+", "", Path(name).stem)
    if re.search(r"起诉|申请书|执行申请|财产|保全|查封|续封|冻结|清单|异议|生效证|证明|确认书|送达|证据|附件汇编|汇总|草稿|模板|样本", stem):
        return False
    if execution.classify_material(stem) not in ("enforcement_basis", "other"):
        return False
    return bool(re.search(r"判决书|调解书|仲裁裁决书|支付令|生效裁判文书|(?:生效|执行依据)(?:民事)?裁定书|(?:一审|二审|终审|生效|民事)判决$", stem))


def _native_document(path):
    """Extract local filing checks only. The agent receives the unchanged file."""
    if path.suffix.lower() == ".pdf":
        import fitz
        with _PDF_LOCK, fitz.open(str(path)) as doc:
            _check(not doc.needs_pass and len(doc), "请先解密或选择有内容的 PDF。")
            text, visual = [], False
            for page in doc:
                body = page.get_text()
                text.append(body)
                visual |= len(body.strip()) < 40 or bool(page.get_images())
            return "\n".join(text), visual, all(page.strip() for page in text)
    if path.suffix.lower() in (".doc", ".docx"):
        from zipfile import ZipFile, BadZipFile
        from .file_text import read_docx
        document = path
        if path.suffix.lower() == ".doc":
            from .task_legacy_doc import convert_doc
            document = BytesIO(convert_doc(path.read_bytes()))
        try:
            with ZipFile(document) as doc:
                _check(sum(i.file_size for i in doc.infolist()) <= 45 * MiB, "Word 解压后过大。")
                visual = any(n.startswith("word/media/") for n in doc.namelist())
            body = read_docx(document)
            return body, visual, bool(body.strip())
        except BadZipFile:
            raise HTTPException(422, "无法读取 Word 原件。") from None
    return "", True, False


def prepare(get_db, source, case_id, case_type="", *, whole=False):
    manifest = inventory(get_db, source, case_id)
    keys = source.get("keys")
    _check(isinstance(keys, list) and keys and all(isinstance(k, str) for k in keys), "请勾选立案材料。")
    files = [item for item in manifest["items"] if item["key"] in keys]
    _check(len(files) == len(keys), "材料清单已变化，请重新选择。", 409)
    root = Path(source["folder"]).resolve()
    pages, size = [], 0
    pleadings, causes = {}, set()
    # Resolve the workflow from the main documents before opening possible upload-only files.
    # Keep original file IDs even when a judgment sorts before the application.
    candidates = {i for i, item in enumerate(files, 1)
                  if source["type"] != "civil" and _basis_attachment(item["name"])}
    if len(candidates) == len(files):
        candidates.clear()  # No other source of information was selected.
    basis_attachments = []
    for i, item in sorted(enumerate(files, 1), key=lambda pair: pair[0] in candidates):
        item["path"] = str(root / item["relative_path"])
        path = _unchanged(item)
        if i in candidates and (set(pleadings.values()) == {"execution"}
                                or not pleadings and source["type"] == "execution"):
            basis_attachments.append(i)
            item["visual"] = False
            continue
        if whole:
            text, item["visual"], complete = _native_document(path)
            _unchanged(item)
            pieces = [dict(filename=item["name"], text=text, native_complete=complete)]
            scanned = False
        else:
            with path.open("rb") as stream:
                data = stream.read(item["size_bytes"] + 1)
            _check(len(data) == item["size_bytes"], "文件已变更，请重新选择。", 409)
            _unchanged(item)
            pieces, _ = prepare_files([(item["name"], data)], False, filing=True)
            scanned = any("_scan" in p for p in pieces)
            item["visual"] = scanned or any(p.get("image_jpeg") for p in pieces)
            size += (len(data) if scanned else 0) + sum(
                len(p.get("image_jpeg", "")) + len(p["text"].encode()) + 512 for p in pieces)
            _check(size <= 48 * MiB,
                   "立案材料在内存中超过 48 MiB，请缩小目录或取消勾选无关文件。", 413)
            text = "".join(p["text"] for p in pieces)
        kind = _pleading_kind(item["name"], text)
        if kind:
            pleadings[i] = kind
        elif scanned:
            _text_layer_pages(item["name"], pieces)
        if kind == "civil":
            objection = _current_execution_objection(text)
            causes.add(objection[0] if objection else "")
        pages.extend(dict(p, file_id=i) for p in pieces)
    kinds = set(pleadings.values())
    selected = source["type"]
    if selected == "auto":
        _check(len(kinds) < 2, "同时选有起诉状和执行申请书，请指定本次立案类型或缩小材料范围。")
        if not kinds and case_type in _OBJECTION_CAUSES:
            kinds.add("civil")
        _check(kinds, "未能从所选材料确定立案类型，请选择「申请执行」或「一审民商事诉讼」。")
        selected = next(iter(kinds))
    elif selected == "execution" and kinds == {"civil"}:
        # Older task centers and the filing workbench default to execution.
        selected = "civil"
    _check(selected != "civil" or kinds != {"execution"}, "所选主文书为执行申请书，请核对材料或选择「申请执行」。")
    _check(selected != "civil" or len(causes - {""}) < 2, "起诉状中的执行异议之诉案由不一致，请只勾选本案材料。")
    pages.sort(key=lambda part: part["file_id"])
    return pages, dict(folder=str(root), type=selected, files=files, pleadings=pleadings,
                       basis_attachments=basis_attachments,
                       cause=next(iter(causes)) if selected == "civil" and len(causes) == 1 else "",
                       corrected=selected == "civil" and source["type"] == "execution",
                       subfolders=sorted(set(str(Path(p).resolve()) for p in source.get("subfolders") or [])))


def _fields(names):
    return dict.fromkeys(names.split(), "")


# The same allowlist describes the return format and validates nested data at the trust boundary.
_ID = _fields("document_type document_number")
_PERSON = {**_ID, **_fields("name mobile"), "document_candidates": [_ID]}
_PARTY = {**_PERSON, **_fields("identity_type nationality gender address"),
          "legal_representative": {**_PERSON, "title": ""}}
_SHARED = {**_fields("case_name court_name representation_mode"),
           "agents": [{**_PERSON, **_fields("practice_number law_firm address"), "represented_numbers": [""]}],
           "service_contact": _fields("mobile email address")}
_CIVIL = {**_SHARED, **_fields("cause lawsuit_request claim_amount facts_reason hearing_procedure prior_case"),
          "plaintiffs": [_PARTY], "defendants": [_PARTY], "third_parties": [_PARTY]}
_EXECUTION = {**_SHARED, **dict.fromkeys(execution.EXECUTION_SCALAR_FIELDS, ""),
              "agents": [{**_SHARED["agents"][0], **_fields("nationality legal_aid electronic_delivery")}],
              "applicants": [_PARTY], "respondents": [_PARTY],
              "payment_account": _fields("holder account_number bank_name contact_phone")}


def _categories(kind):
    values = {k: v[0] for k, v in civil.MATERIAL_DESTINATIONS.items() if k != "service_address_online"}
    if kind == "execution":
        values.pop("complaint")
        values.update(execution.EXECUTION_LABELS)
    return values


def instruction(source):
    enforce = source["type"] == "execution"
    cause = source.get("cause")
    reserved = set(source.get("basis_attachments", ()))
    return {
        "type": FILING_TYPES[source["type"]],
        "files": [{"file_id": i, "name": item["name"], "visual": item["visual"]} for i, item in enumerate(source["files"], 1)
                  if i not in reserved],
        "categories": _categories(source["type"]),
        "filing_draft": {"facts": _EXECUTION if enforce else _CIVIL,
                         **({"application_texts": [{"file_id": 1, "text": ""}]} if enforce else {}),
                         "materials": [{"file_id": 1, "category": "", "selected": True, "assigned_agent": "",
                                        **({"property_respondents": [""], "property_clues": [
                                            {"document_number": "", "content": "", "pages": ""}
                                        ]} if enforce else {})}],
                         "review_notes": []},
        "rules": (
            ("执行依据附件由 Stella 保留，无需调阅或交回。" if reserved else "")
            + "materials 覆盖 files 中每个 file_id 各一次，不补号。category 用 categories 的键，存疑或不上传填 selected=false。"
            "相同内容只选一份，优先清晰签章版，有实质差异留待决定。visual 仅提示可能含图像。\n"
            "facts 合并同一主体的互补信息。诉讼地位和请求以本次主文书为准，身份以证照为准，授权以委托书为准。"
            "姓名、单位、证件、请求按原文，金额用原文明示的元数字符串，不推算。"
            f"legal_representative 仅限{'、'.join(_PARTY['legal_representative'])}。未知省略，不猜填，不传路径、官网编号或确认状态。\n"
            "identity_type 用 natural_person 或 legal_entity，representation_mode 用 lawyer_agent、legal_representative、employee_agent、self 或 unknown。"
            "nationality 填国别或地区，大陆登记或居民身份证明确时填中国。多证件按本人分列 document_candidates。"
            "电话按本人归属，不混用。律师资料以所函、执业证为据，执业证号与身份证号分开。"
            "represented_numbers 只填明确委托人的证件号，assigned_agent 仅律师执业证填证上姓名。\n"
            "review_notes 默认 []，仅列仍需本人判断的实质冲突、关键模糊或版本取舍，注明文件页码，同一问题一条。"
            "普通缺项由 Stella 匹配本机档案后检查。申请执行人执行异议之诉、案外人执行异议之诉的起诉状属一审民商事诉讼。模板冲突用 error 说明。\n"
            + ("区分执行法院与裁判法院、执行依据文号 basis_document_number 与原审案号 basis_number。"
               "basis_type 民事判决书、调解书填民商，国内商事仲裁裁决书填国内仲裁。"
               f"target_types 限{'、'.join(EXECUTION_TARGETS)}，多项用顿号分隔。"
               "request 填完整执行请求。仅已选且 visual=true 的执行申请书需在 application_texts 交回标题及从「事实与理由」至「此致」的完整原文。"
               "execution_reason 由 Stella 提取。legal_aid、electronic_delivery 仅照录明确的是或否，不代用户同意。申请人收款截图归 payment_account_source，不上传。\n"
               "续封、查封、冻结裁定和财产清单归 property_clues。property_respondents 列被执行人证件号，property_clues 每人一条，document_number 与 respondents 一致。"
               "pages 填原件页码，content 按户名和归属列全明细，多项分行。开户行、完整账号、应冻结金额、已冻结金额、冻结起止日期分别照录，不合计、不当余额。"
               "房产列坐落及权证号，车辆列车牌等标识。不得串人、套用收款账户或仅写附件名。无法辨认时 content 留空并在 review_notes 说明。"
               if enforce else
               "起诉状归 complaint，按本诉地位列 plaintiffs、defendants、third_parties，不沿用保全或执行身份。申请人、被申请人分别填 plaintiffs、defendants。"
               "lawsuit_request、facts_reason 分别照录诉讼请求、事实与理由全文。"
               + (f"本案案由提示为{cause}，据原文填写 cause。" if cause else "")))
    }


def _validated(value, shape, key="facts"):
    if isinstance(shape, dict):
        _check(isinstance(value, dict) and value.keys() <= shape.keys(), f"请核对 {key} 的字段，只填示例列出的项目。")
        return {k: _validated(v, shape[k], k) for k, v in value.items()}
    if isinstance(shape, list):
        _check(isinstance(value, list) and len(value) <= 200, f"请检查 {key} 列表。")
        return [_validated(v, shape[0], key) for v in value]
    long = key in ("request", "execution_reason", "lawsuit_request", "facts_reason")
    _check(isinstance(value, str) and "\0" not in value and len(value) <= (80000 if long else 1000),
           f"请用文本填写 {key}，检查长度。")
    return value.strip()


def _application_reasons(facts, task, materials, transcripts):
    """Keep the filing workbench's original-section, provenance and version checks."""
    sources = execution._execution_application_sources(materials)
    visual = {i for i, item in enumerate(materials, 1) if item in sources and task["filing"]["files"][i-1]["visual"]}
    _check(isinstance(transcripts, list) and len(transcripts) <= len(visual), "请仅交回所选图像申请书的转录。")
    texts = {}
    for row in transcripts:
        _check(isinstance(row, dict) and set(row) == {"file_id", "text"} and type(row["file_id"]) is int
               and row["file_id"] in visual and row["file_id"] not in texts, "请核对申请书的转录编号。")
        texts[row["file_id"]] = _validated(row["text"], "", "execution_reason")
        _check(_pleading_kind("", texts[row["file_id"]]) != "civil",
               "转录的文书是起诉状，请改用一审民商事诉讼，不能按执行申请书回填。")
    documents = {}
    has_application = False
    for i, item in enumerate(materials, 1):
        if item not in sources:
            continue
        pieces = [p for p in task["pages"] if p["file_id"] == i]
        text = re.sub(r"\n\[第\d+页\]\n", "\n", "".join(p["text"] for p in pieces))
        complete = all(p.get("native_complete", p["text"].strip()) for p in pieces)
        method = "native"
        if (task["filing"]["pleadings"].get(i) == "execution"
                or _pleading_kind("", texts.get(i, "")) == "execution"):
            has_application = True
        if i in visual and (not complete or not execution._execution_reason_section(text)[0]):
            text, method = texts.get(i, ""), "codex" if "codex" in task else "workbuddy"
            complete = bool(text)
        documents[item["path"]] = dict(text=text, complete=complete, read_method=method)
    _check(has_application or not re.search(r"执行异议之诉(?:一案)?$", re.sub(r"\s+", "", facts.get("case_name", ""))),
           "案名为执行异议之诉，未识别到本次执行申请书。请核对主文书，起诉状应按一审民商事诉讼办理。")
    facts.pop("execution_reason", None)
    execution._merge_execution_reason_source(facts, sources, documents)


def _execution_labels(facts):
    """Map unambiguous connector wording before the normal workbench validation."""
    basis = re.sub(r"\s+", "", facts.get("basis_type", ""))
    if (execution.execution_basis_number_category(facts) == "民商"
            and re.fullmatch(r"(?:生效|一审|二审)?(?:民事)?(?:判决|调解|裁定)书?|民事支付令|支付令", basis)):
        facts["basis_type"] = "民商"

    aliases = dict.fromkeys(("金钱", "金钱给付义务", "给付金钱", "金钱支付", "支付金钱", "金钱债权", "货币给付"), "金钱给付")
    aliases.update({"行为给付": "行为", "履行行为": "行为", "财产权利": "财产性权益"})
    targets = []
    for part in re.split(r"[、,，;；\n]+", facts.get("target_types", "")):
        label = re.sub(r"\s+", "", part)
        if label:
            targets.append(aliases.get(label, label))
    if targets and all(label in EXECUTION_TARGETS for label in targets):
        facts["target_types"] = "、".join(dict.fromkeys(targets))


def include_basis_attachments(task, draft):
    """Restore Stella's upload rows before local approval without sending their contents to AI."""
    reserved = task["filing"].get("basis_attachments", ())
    if not reserved or not isinstance(draft, dict) or not isinstance(draft.get("materials"), list):
        return draft
    rows = draft["materials"]
    included = {row["file_id"] for row in rows if isinstance(row, dict) and type(row.get("file_id")) is int}
    return dict(draft, materials=rows + [dict(file_id=i, category="enforcement_basis", selected=True)
                                         for i in reserved if i not in included])


def _complete_basis_from_headers(facts, source):
    """Read native first-page headings locally only to resolve missing fields. Never OCR or render."""
    reserved = source.get("basis_attachments")
    document = execution._basis_case_number(facts.get("basis_document_number"))
    original = execution._basis_case_number(facts.get("basis_number"))
    evidence = execution._basis_case_number(facts.get("execution_reason"))
    need_issuer = document and not facts.get("basis_issuer")
    need_original = not original and "民初" in evidence
    need_document = not document and execution._BASIS_CASE_NUMBER.search(evidence)
    if not reserved or not (need_issuer or need_original or need_document):
        return
    import fitz
    headers = []
    for i in reserved:
        item = source["files"][i - 1]
        path = _unchanged(item)
        if path.suffix.lower() != ".pdf":
            continue
        try:
            with _PDF_LOCK, fitz.open(path) as pdf:
                if not len(pdf) or pdf.needs_pass:
                    continue
                lines, heading = execution._basis_heading(pdf[0].get_text())
        except (OSError, ValueError, RuntimeError, IndexError):
            continue
        _unchanged(item)
        docket = re.sub(r"\s+", "", execution._BASIS_DOCKET_LABEL.sub("", heading))
        number = execution._basis_case_number(docket)
        if not number or execution._basis_case_category(number) != "民商":
            continue
        titles = [re.sub(r"\s+", "", line) for line in lines]
        if not any(re.fullmatch(r"(?:民事)?(?:判决书|调解书|裁定书|支付令)", line) for line in titles):
            continue
        courts = {line for line in titles if re.fullmatch(r"[\u3400-\u9fff]{2,40}人民法院", line)}
        headers.append((number, docket, next(iter(courts)) if len(courts) == 1 else "", item["name"]))

    # Never infer effectiveness or party relationships from a filename or court level alone.
    cited = {n for n, *_ in headers if n in evidence}
    if not document:
        final = {n for n in cited if "民终" in n}
        if len(final) == 1 and all("民初" in n or n in final for n in cited):
            document = next(iter(final))
        elif len(cited) == 1 and len(reserved) == 1 and (not original or original in cited):
            single = next(iter(cited))
            if re.search(re.escape(single) + r"[^。；]{0,48}(?:已生效|发生法律效力|发生效力)", evidence):
                document = single
    if not original:
        first = {n for n in cited if "民初" in n}
        if len(first) == 1:
            original = next(iter(first))
    for field, number in (("basis_document_number", document), ("basis_number", original)):
        matches = [h for h in headers if h[0] == number]
        if len(matches) != 1:
            continue
        _, docket, court, filename = matches[0]
        if not facts.get(field):
            facts[field] = docket
            facts.setdefault("sources", {})[field] = dict(document=filename, excerpt=docket)
        if field == "basis_document_number" and not facts.get("basis_issuer") and court:
            facts["basis_issuer"] = court
            facts.setdefault("sources", {})["basis_issuer"] = dict(document=filename, excerpt=court)


def checked_draft(task, draft):
    """Validate before requesting approval. Repeat on save to recheck the originals."""
    source = task["filing"]
    enforce = source["type"] == "execution"
    allowed = {"facts", "materials", "review_notes"}
    if enforce:
        allowed.add("application_texts")
    _check(isinstance(draft, dict) and draft.keys() <= allowed,
           "请按 filing_draft 示例交回字段和材料。")
    facts = _validated(draft.get("facts"), _EXECUTION if enforce else _CIVIL)
    notes = _validated(draft.get("review_notes", []), [""], "review_notes")
    if source.get("corrected"):
        notes.insert(0, "所选主文书为起诉状，已从申请执行改为一审民商事诉讼，请核对。")
    roles = ("applicants", "respondents") if enforce else ("plaintiffs", "defendants", "third_parties")
    _check(any(facts.get(k) for k in (*roles, "court_name", "request", "lawsuit_request")), "没有可核对的立案信息。")
    for role in (*roles, "agents"):
        _check(all(p.get("name") and p.get("identity_type", "") in ("", "unknown", "natural_person", "legal_entity")
                   for p in facts.get(role, [])), "请核对当事人和代理人的姓名、主体类型，未知时省略该项。")
    facts["agents"] = civil._dedupe_agents(facts.get("agents"))
    mode = facts.get("representation_mode", "")
    _check(mode in ("", "unknown", "lawyer_agent", "legal_representative", "employee_agent", "self"),
           "请选择示例中的代理方式，无法判断请填 unknown。")
    if source["subfolders"]:
        facts["filing_selected_folders"] = source["subfolders"]
    facts["filing_kind"] = source["type"]
    if enforce:
        _check(all(agent.get(field, "") in ("", "是", "否") for agent in facts["agents"]
                   for field in ("legal_aid", "electronic_delivery")), "请核对法律援助与电子送达，仅照录是或否。")
        _execution_labels(facts)
        facts = execution_draft_facts(facts)
        if "payment_account" in facts:
            facts["payment_account"] = execution.normalize_execution_payment_account(facts["payment_account"])
    else:
        facts.update(case_type="民事一审", filing_method="网上立案")
        if facts["agents"]:
            facts["agent"] = facts["agents"][0]
        if mode and mode != "unknown":
            facts["applicant_role"] = "当事人本人" if mode == "self" else "代理人"
        facts["cause"] = civil._normalise_cause(facts.get("cause"))
        if source.get("cause"):
            if facts["cause"] and facts["cause"] != source["cause"]:
                notes.append(f"起诉状识别的案由为{source['cause']}，与交回的{facts['cause']}不一致，请核对案由。")
            facts["cause"] = source["cause"]
        facts["party_details"] = {role: civil._dedupe_parties(facts.get(role, [])) for role in roles}
        for role in roles:
            facts[role] = [p["name"] for p in facts["party_details"][role]]
        if not facts.get("case_name"):
            title = civil._civil_case_name(facts)
            if title:
                facts["case_name"] = title
    mapping = include_basis_attachments(task, draft).get("materials")
    files = source["files"]
    _check(isinstance(mapping, list) and len(mapping) == len(files) and all(
        isinstance(item, dict) and type(item.get("file_id")) is int for item in mapping)
        and {row["file_id"] for row in mapping} == set(range(1, len(files)+1)), "请逐份列齐材料编号，不能重复或添加文件。")
    labels = _categories(source["type"])
    materials = []
    for row in sorted(mapping, key=lambda item: item["file_id"]):
        item = files[row["file_id"] - 1].copy()
        _unchanged(item)
        item.pop("key")
        item.pop("visual")
        category = row.get("category")
        if row["file_id"] in source.get("basis_attachments", ()):
            _check(row.get("selected") is True and category == "enforcement_basis" and len(row) == 3,
                   "只填写需要识别的文件编号，执行依据附件由 Stella 保留。")
        _check(row.keys() <= {"file_id", "category", "selected", "property_respondents", "property_clues", "assigned_agent"}
               and isinstance(category, str) and category in labels and type(row.get("selected")) is bool,
               "请按材料编号、类别和是否上传填写，不能指定路径或官网操作。")
        if category in ("execution_application", "complaint"):
            actual = source.get("pleadings", {}).get(row["file_id"])
            _check(not actual or actual == source["type"], "主文书类别与原件不符，请核对起诉状和执行申请书。")
        item.update(category=category, label=labels[category], selected=row["selected"], readable=True)
        if row.get("assigned_agent"):
            _check(category == "lawyer_certificate" and any(a["name"] == row["assigned_agent"] for a in facts["agents"]),
                   "请核对律师执业证对应的代理人姓名。")
            item["assigned_agent"] = row["assigned_agent"]
        if enforce:
            item["destination"] = execution_material_slot(item)
            if category in ("payment_account_source", "payment_account_confirmation"):
                item.update(selected=False, payment_account_source=True)
            if category == "property_clues":
                details = execution.property_clue_details(row.get("property_clues", []), item["name"])
                numbers = [entry["document_number"] for entry in details]
                owners = _validated(row.get("property_respondents", numbers), [""])
                owners = list(dict.fromkeys(civil._party_document_number({"document_number": v}) for v in owners if v))
                known = [civil._party_document_number(p) for p in facts.get("respondents", [])]
                _check(all(known.count(v) == 1 for v in set(owners + numbers)),
                       "财产线索的证件号码须唯一对应本案被执行人，请核对归属。")
                _check(not item["selected"] or ("property_clues" in row and set(owners) == set(numbers)),
                       f"「{item['name']}」的 property_clues 需为每位相关被执行人填写 document_number、content 和 pages。无法辨认时 content 留空。")
                if item["selected"] and (not details or any(not d["content"] for d in details)):
                    notes.append(f"「{item['name']}」有财产线索尚未确认，请在材料中核对被执行人并补充线索内容。")
                item.update(property_respondents=owners, property_clues=details)
        else:
            item["destination"] = civil.MATERIAL_DESTINATIONS[category][1]
            if category == "complaint":
                item["label"] = civil._case_terms(facts["cause"])["document_label"]
        materials.append(item)
    if enforce:
        _application_reasons(facts, task, materials, draft.get("application_texts", []))
    if not enforce and not any(m["category"] == "service_address" and m["selected"] for m in materials):
        label, destination = civil.MATERIAL_DESTINATIONS["service_address_online"]
        materials.append(dict(name=label, path="", relative_path="官网在线生成", category="service_address_online",
                              label=label, destination=destination, size_bytes=0, readable=True, selected=True, generated_online=True))
    return facts, materials, list(dict.fromkeys(filter(None, notes)))


def save(get_db, task, draft):
    facts, materials, notes = checked_draft(task, draft)
    source = task["filing"]
    files = source["files"]
    enforce = source["type"] == "execution"
    if enforce and source.get("basis_attachments"):
        _complete_basis_from_headers(facts, source)
        _execution_labels(facts)
        facts = execution_draft_facts(facts)
    stamp = civil._now()
    root = Path(source["folder"])
    agent = "Codex" if "codex" in task else "WorkBuddy"
    key = ("execution:" if enforce else "") + agent.lower() + ":" + task["id"]
    with get_db() as conn:
        # Profiles are consulted locally only after approval. Never send them back to the agent.
        local_sources = []
        parties = facts if enforce else facts["party_details"]
        people = dict(applicants=parties.get("applicants" if enforce else "plaintiffs", []),
                      respondents=parties.get("respondents" if enforce else "defendants", []) + parties.get("third_parties", []),
                      agents=facts["agents"] if facts.get("representation_mode") == "lawyer_agent" else [])
        execution.complete_filing_profiles(conn, people, notes, local_sources=local_sources)
        civil._filing_phones(facts)
        notes = list(dict.fromkeys(notes))
        if not enforce:
            facts["court_cause_candidates"] = civil._verified_cause_candidates(conn)
        materials = civil._with_library_certificates(conn, materials)
        civil._select_library_certificates(materials, [a["name"] for a in facts["agents"]])
        missing = (civil._missing_official_required_fields(facts, materials) if not enforce else [])
        ai = dict(model=agent, status="partial" if notes or missing else "complete", review_notes=notes,
                  documents=task["names"], local_sources=local_sources, updated_at=stamp)
        if not enforce and facts.get("case_name") and not civil._norm(draft["facts"].get("case_name")):
            ai["defaulted_case_name"] = True
        cursor = conn.execute("""INSERT INTO automated_filing_jobs
            (folder_path,real_path,folder_name,status,facts_json,materials_json,warnings_json,ai_json,created_at,updated_at)
            VALUES(?,?,?,'review_ready',?,?,?,?,?,?)""", (
                str(root), key, root.name, civil._json(facts), civil._json(materials), civil._json(notes),
                civil._json(ai), stamp, stamp))
        job_id = cursor.lastrowid
        civil._event(conn, job_id, agent.lower(), f"{agent} 已回填立案信息和材料，等待核对，未写入官网。")
        conn.commit()
    return {"filing_id": job_id, "saved_fields": {"材料": len(files), "待上传": sum(
        m["selected"] and bool(m.get("path")) for m in materials)}}
