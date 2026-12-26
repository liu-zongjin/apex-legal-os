"""Learn reusable paragraph roles from a DOCX, never keep the sample package.

Quantities are read locally in Word's own units. A model can only nominate a
numbered group for an ambiguous role. Neither input text nor model-generated
formatting or XML is copied into the stored profile.
"""
from __future__ import annotations

import asyncio
from collections import Counter
from io import BytesIO
import json
import re
from zipfile import BadZipFile, ZipFile
from zlib import error as CompressionError

from fastapi import HTTPException
from lxml import etree as ET

from .legal_knowledge import parse_model_json

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
BASE_ROLES = ("body", "title", "heading1", "heading2", "signature")
ROLES = BASE_ROLES + ("party", "partyDetail", "partyEnd", "request", "requestNote", "basis",
                      "factsHeading", "conclusion", "salutation", "addressee", "representative", "date", "attachment")
NUM_FORMATS = ("chineseCounting", "chineseCountingThousand", "decimal")
NUM_PATTERNS = ("%1、", "%1.", "%1．", "（%1）", "(%1)")
LABELS = ("正文", "主标题", "一级标题", "二级标题", "落款")
DOC_TYPES = (
    "民事起诉状", "民事答辩状", "民事上诉状", "民事再审申请书", "民事反诉状", "民事裁定书", "民事判决书",
    "行政起诉状", "行政答辩状", "行政上诉状", "刑事自诉状", "刑事附带民事起诉状",
    "授权委托书", "法定代表人身份证明书", "财产保全申请书", "解除保全申请书", "调查令申请书",
    "强制执行申请书", "申请执行书", "执行异议申请书", "仲裁申请书", "仲裁答辩书", "仲裁裁决书",
    "代理意见", "质证意见", "补充代理意见", "法律意见书", "法律服务方案", "法律检索报告", "类案检索报告",
    "案例检索报告", "法律尽职调查报告", "案件分析报告", "合同审查意见", "律师函", "催告函", "告知函",
    "起诉状", "答辩状", "上诉状", "反诉状", "再审申请书", "执行申请书", "申请书", "委托书", "裁决书",
    "代理词", "辩护词", "证据目录", "证据清单", "和解协议书", "调解协议书", "会议纪要", "工作报告",
)
SPACING = ("before", "after", "beforeLines", "afterLines", "line")
INDENT = ("left", "right", "firstLine", "hanging", "leftChars", "rightChars", "firstLineChars", "hangingChars")
P_FLAGS = ("keepNext", "keepLines", "pageBreakBefore", "contextualSpacing", "snapToGrid", "widowControl",
           "autoSpaceDE", "autoSpaceDN", "kinsoku", "wordWrap", "overflowPunct")
R_FLAGS = ("b", "i")
ALIGN = ("left", "right", "center", "both", "distribute", "start", "end")
RULES = ("auto", "exact", "atLeast")
GRID = ("default", "lines", "linesAndChars", "snapToChars")
MAX_FILE = 16 * 1024 * 1024


def _font(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[^<>\\/\x00-\x1f]{1,80}", value))


def validated(profile):
    """Whitelist all properties again at save and render. Never accept raw XML."""
    if not isinstance(profile, dict) or not isinstance(profile.get("body"), dict):
        raise HTTPException(400, "范本版式数据缺失，请重新识别。")
    result = {}
    for role in ROLES:
        src = profile.get(role)
        if not isinstance(src, dict):
            continue
        result[role] = _validated_style(src)
        for key in ("beforeGap","afterGap"):
            if isinstance(src.get(key),dict):
                result[role][key] = _validated_style(src[key])
    if profile.get("version") == 2:
        result["version"] = 2
    number = profile.get("number")
    if (isinstance(number, dict) and number.get("format") in NUM_FORMATS
            and number.get("pattern") in NUM_PATTERNS and number.get("suffix") in ("nothing","space","tab")):
        result["number"] = {k:number[k] for k in ("format","pattern","suffix")}
    if isinstance(profile.get("table"), dict):
        from .word_sample_table import validated_table
        table = validated_table(profile["table"], _validated_style)
        if table:
            result["table"] = table
    page = profile.get("page")
    if isinstance(page, dict):
        result["page"] = {k: page[k] for k in ("header", "footer", "gutter", "linePitch")
                          if type(page.get(k)) is int and 0 <= page[k] <= 31680}
        if page.get("grid") in GRID:
            result["page"]["grid"] = page["grid"]
        if page.get("orient") in ("landscape", "portrait"):
            result["page"]["orient"] = page["orient"]
        for key, minimum, maximum in (("tabStop",1,31680), ("normalSize",2,400),
                                      ("logoOffset",0,720), ("compatibility",12,16)):
            if type(page.get(key)) is int and minimum<=page[key]<=maximum:
                result["page"][key] = page[key]
        if page.get("compression") in ("compressPunctuation","doNotCompress","compressPunctuationAndJapaneseKana"):
            result["page"]["compression"] = page["compression"]
        if page.get("footerNumber") in ("none","plain"):
            result["page"]["footerNumber"] = page["footerNumber"]
        if type(page.get("useLogo")) is bool:
            result["page"]["useLogo"] = page["useLogo"]
        if type(page.get("logoWidth")) is int and 100 <= page["logoWidth"] <= 6804:
            result["page"]["logoWidth"] = page["logoWidth"]
    return result


def _validated_style(src):
    style = {}
    for key, values in (("jc", ALIGN), ("lineRule", RULES)):
        if src.get(key) in values:
            style[key] = src[key]
    for key in (*P_FLAGS, *R_FLAGS):
        if type(src.get(key)) is bool:
            style[key] = src[key]
    for key in ("eastAsia", "ascii", "hAnsi"):
        if _font(src.get(key)):
            style[key] = src[key]
    for key in (*SPACING, *INDENT, "tracking", "sz"):
        n = src.get(key)
        low, high = (2, 400) if key == "sz" else (-31680, 31680)
        if type(n) is int and low <= n <= high:
            style[key] = n
    if re.fullmatch("[0-9A-Fa-f]{6}", str(src.get("color", ""))):
        style["color"] = str(src["color"])
    for key in ("blankBefore", "blankAfter", "tailSpaces"):
        if type(src.get(key)) is int and 1 <= src[key] <= (20 if key=="tailSpaces" else 3):
            style[key] = src[key]
    if type(src.get("tailTabs")) is int and 1 <= src["tailTabs"] <= 12:
        style["tailTabs"] = src["tailTabs"]
    return style


def _xml(archive, name, required=False):
    if name not in archive.namelist() and not required:
        return ET.Element("empty")
    data = archive.read(name)
    parser = ET.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
    root = ET.fromstring(data, parser)
    if root.getroottree().docinfo.doctype:
        raise ValueError("DTD")
    return root


def _num(v, default=None):
    return int(v) if v and re.fullmatch(r"-?\d{1,7}", v) else default


def _val(node, key, attr="val"):
    child = node.find(W+key) if node is not None else None
    return child.get(W+attr) if child is not None else None


def _theme(tree):
    fonts = {}
    for group in ("major", "minor"):
        root = tree.find(".//"+A+group+"Font")
        if root is None:
            continue
        for tag, category in (("latin", "latin"), ("ea", "cjk"), ('font[@script="Hans"]', "cjk")):
            el = root.find(A+tag)
            if el is not None and _font(el.get("typeface")):
                fonts[group, category] = el.get("typeface")
    return fonts


def _apply(style, node, fonts, *, paragraph, inherited=False):
    if node is None:
        return
    for key in P_FLAGS if paragraph else R_FLAGS:
        el = node.find(W+key)
        if el is not None:
            enabled = el.get(W+"val") not in ("0", "off", "false")
            if inherited and not paragraph:  # bold/italic toggle in the Word style hierarchy
                if enabled:
                    style[key] = not style.get(key, False)
            else:
                style[key] = enabled
    if paragraph:
        align = _val(node, "jc")
        if align in ALIGN:
            style["jc"] = align
        for tag, attrs in (("spacing", SPACING), ("ind", INDENT)):
            el = node.find(W+tag)
            if el is None:
                continue
            if el.get(W+"lineRule") in RULES:
                style["lineRule"] = el.get(W+"lineRule")
            for key in attrs:
                n = _num(el.get(W+key))
                if n is None:
                    continue
                if key in ("firstLine", "hanging", "firstLineChars", "hangingChars"):
                    other = "firstLine" if key.startswith("hanging") else "hanging"
                    style.pop(other, None)
                    style.pop(other+"Chars", None)
                style[key] = n
        return
    for key, attr in (("sz", "sz"), ("tracking", "spacing")):
        n = _num(_val(node, attr))
        if n is not None:
            style[key] = n
    color = _val(node, "color")
    if color:
        style["color"] = color
    f = node.find(W+"rFonts")
    if f is not None:
        for key in ("ascii", "hAnsi", "eastAsia"):
            theme = f.get(W+key+"Theme", "")
            family = fonts.get((theme[:5], "cjk" if key == "eastAsia" else "latin")) or f.get(W+key)
            if _font(family):
                style[key] = family


def _read(data):
    if not data or len(data) > MAX_FILE:
        raise HTTPException(413, "请选择 16 MiB 以内的 DOCX 范本。")
    try:
        with ZipFile(BytesIO(data)) as archive:
            items = archive.infolist()
            if (len(items) > 2000 or len(set(archive.namelist())) != len(items)
                    or sum(i.file_size for i in items) > 64 * 1024**2
                    or any(i.flag_bits & 1 or i.filename.lower().endswith("vbaproject.bin") for i in items)
                    or any(i.file_size > 8 * 1024**2 for i in items if i.filename.endswith(".xml"))):
                raise HTTPException(413, "范本过大、加密或含宏，请另存为普通 DOCX 后重试。")
            doc = _xml(archive, "word/document.xml", required=True)
            styles = _xml(archive, "word/styles.xml")
            fonts = _theme(_xml(archive, "word/theme/theme1.xml"))
            numbering = _xml(archive, "word/numbering.xml")
            settings = _xml(archive, "word/settings.xml")
            parts = _xml(archive, "word/_rels/document.xml.rels")
            section = doc.find(".//"+W+"sectPr")

            def referenced(tag):
                if section is not None:
                    node = section.find(f'{W}{tag}Reference[@{W}type="default"]')
                    if node is not None:
                        rid = node.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
                        for rel in parts:
                            target = rel.get("Target","")
                            if rel.get("Id")==rid and re.fullmatch(r"(?:/word/)?"+tag+r"[0-9]+\.xml",target):
                                return _xml(archive, target[1:] if target.startswith("/") else "word/"+target)
                return ET.Element("empty")

            header,footer = referenced("header"),referenced("footer")
    except (KeyError, ET.XMLSyntaxError, ValueError, OSError, RuntimeError, BadZipFile, EOFError, CompressionError) as exc:
        raise HTTPException(422, "无法解析范本，请另存为未加密的 Word .docx 文件。") from exc
    return doc, styles, fonts, numbering, header, footer, settings


# Both passes use the same document structure. In particular, a caption and
# a signature may start with exactly the same characters.
_PARTY = re.compile(r"^(?:[（(]?(?:反请求|反诉|再审|执行|保全|仲裁|复议|强制执行|追加)?"
                    r"(?:被申请人|申请执行人|被执行人|申请人|被上诉人|上诉人|原告|被告|"
                    r"第三人|被答辩人|答辩人|申诉人|被申诉人|委托人|受托人|被告人))"
                    r"[一二三四五六七八九十\d]*(?:[（(][^）)]{1,24}[）)])?[：:]")
_DETAIL = re.compile(r"^(?:住址|地址|住所地?|所在地|注册地|注册地址|联系地址|通讯地址|送达地址|法律文书送达地址|"
                     r"法定代表人|负责人|统一社会信用代码|社会信用代码|组织机构代码|公民身份号码|身份证(?:号[码]?)?|"
                     r"联系电话|联系方式|电话|手机|委托代理人|委托诉讼代理人|代理人|邮编|民族|性别|出生日期)[：:]")
_SIGNER = re.compile(r"^(?:签名|签章|[委托诉讼仲裁特别授权]*代理人|律师|具状人|申请执行人|"
                     r"申请人|答辩人|上诉人|申诉人|起诉人|首席仲裁员|仲裁员|审判长|审判员|书记员|"
                     r"出具人|委托人|受托人|原告|被告|代表人|负责人|法定代表人)(?:[（(].{1,12}[）)])?[：:]")
_DATE = re.compile(r"^(?:日期[：:])?[二〇○ＯO零一三四五六七八九十\d_]{0,4}年[一二三四五六七八九十\d_]{0,3}月[一二三四五六七八九十廿\d_]{0,3}日$")
_NUMBER = re.compile(r"^(?:[一二三四五六七八九十百\d]+(?:、|[.．](?!\d))|[（(][一二三四五六七八九十百\d]+[)）])")
_SECTION = re.compile(r"^(?:[一二三四五六七八九十\d]+[、.．])?"
                      r"(?:(?P<requests>(?:变更|增加|补充)?(?:诉讼|上诉|仲裁|反诉|仲裁反|反|再审|执行|保全|申请)?请求(?:事项)?|申请事项|请求裁决事项)"
                      r"|(?P<basis>仲裁依据|管辖依据|仲裁协议|法律依据|申请依据)"
                      r"|(?P<facts>(?:事实|上诉|申请|答辩|再审|反诉|异议)(?:与|及|和)?理由|案件事实|事实经过|事实及法律依据)"
                      r"|(?P<other>证据和证据来源|答辩意见|代理意见|证据目录|证据清单))[：:]?$")
_REVIEW = re.compile(r"^(?:材料来源与核对说明|核对说明|起草说明|核对清单|材料来源|待核事项)[（(][^）)]*(?:非文书正文|不属[于]?正文|不纳入正文|不入正文)[^）)]*[）)][：:]?$")


def _plain(text):
    return re.sub(r"\s+", "", re.sub(r"^#{1,6}\s+|^(?:[-*•>])\s+", "", text.strip()).replace("**", "").replace("__", ""))


def paragraph_roles(lines, document_type=""):
    """Classify ordered, nonempty paragraphs, independently of their font or length."""
    words = [_plain(s) for s in lines]
    roles = []
    phase = "opening"
    for i, key in enumerate(words):
        next_key = words[i+1] if i+1 < len(words) else ""
        section = _SECTION.fullmatch(key)
        party = _PARTY.match(key)
        if _REVIEW.fullmatch(key):
            phase = "review"
            role = "review"
        elif phase == "review":
            role = "supplement"
        elif i == 0 and (lines[i].startswith("# ") or key in DOC_TYPES or
                         (document_type and re.sub(r"\s+", "", document_type) in key and len(key) < 75)):
            role = "title"
        elif section:
            phase = section.lastgroup
            role = "factsHeading" if phase == "facts" else "heading1"
        elif key.rstrip("：:") in ("此致", "谨致", "敬呈", "呈送"):
            phase, role = "closing", "salutation"
        elif key in ("敬礼", "敬礼！", "敬礼!") or (phase == "closing" and
                not _SIGNER.match(key) and not _DATE.fullmatch(key)):
            phase, role = "signing", "addressee"
        elif re.match(r"^附(?:件|录|表)?[一二三四五六七八九十\d]*[：:]", key):
            phase, role = "attachment", "attachment"
        elif phase != "attachment" and _DATE.fullmatch(key) and (phase in ("closing","signing")
                or (phase != "parties" and i >= len(words)-3)):
            phase, role = "signing", "date"
        elif party and (phase in ("opening","parties") or
                        (phase=="body" and (i<3 or _DETAIL.match(next_key) or _PARTY.match(next_key)))):
            phase, role = "parties", "party"
        elif phase == "parties" and (_DETAIL.match(key) or (len(key) <= 55 and
                re.match(r"^[\u4e00-\u9fff]{2,12}[：:]",key) and not _NUMBER.match(key))):
            role = "partyEnd" if _PARTY.match(next_key) else "partyDetail"
        elif phase != "attachment" and len(key) <= 85 and (_SIGNER.match(key) or key.endswith("律师事务所")) and (
                phase in ("signing","closing") or _DATE.fullmatch(next_key) or
                (i >= len(words)-4 and not _DETAIL.match(next_key) and i > 1)):
            phase = "signing"
            role = "representative" if key.startswith(("法定代表人","负责人","代表人")) else "signature"
        elif phase in ("requests","basis") and lines[i].strip().startswith(("# ","## ","### ")) and not _NUMBER.match(key):
            phase, role = "body", ""
        elif phase == "requests":
            role = "requestNote" if re.fullmatch(r"[（(].+[）)][。；;]?",key) else "request"
        elif phase == "basis":
            role = "basis"
        elif phase == "facts" and key.startswith(("综上","据此","为此","综前所述")):
            role = "conclusion"
        else:
            if phase in ("opening","parties"):
                phase = "body"
            role = ""
        roles.append(role)
    return roles


def _hint(text, style, name, outline, index):
    key = _plain(text)
    name = name.lower().replace(" ", "")
    if index < 4 and (name in ("title", "标题", "文档标题") or
                      (len(key) < 48 and (key in DOC_TYPES or style.get("jc") == "center"
                                          and any(key.endswith(t) for t in DOC_TYPES)))):
        return "title"
    if outline in ("0", "1"):
        return "heading1" if outline == "0" else "heading2"
    if name in ("heading1", "标题1") or re.match(r"^第[一二三四五六七八九十]+[章节]",key):
        return "heading1"
    if name in ("heading2", "标题2"):
        return "heading2"
    if _NUMBER.match(key) and not re.search(r"[。；;，,！？]$",key) and len(key)<75:
        return "heading2" if key.startswith(("（","(")) else "heading1"
    return ""


def _geometry(doc, warnings):
    sections = doc.findall(".//"+W+"sectPr")
    if len(sections)>1:
        warnings.append("有多个分节，仅采用首节页面设置。")
    section = sections[0] if sections else None
    def size(tag, attr, fallback):
        n = _num(_val(section, tag, attr))
        if n is None:
            warnings.append("页面参数缺失的项目采用默认值。")
            return fallback
        return round(n*2.54/1440, 5)
    page = {k: _num(_val(section, "pgMar", k)) for k in ("header", "footer", "gutter")}
    page.update(linePitch=_num(_val(section, "docGrid", "linePitch")), grid=_val(section, "docGrid", "type"),
                orient=_val(section, "pgSz", "orient"))
    return (page, [size("pgSz", "w", 21), size("pgSz", "h", 29.7)],
            [size("pgMar", k, default) for k, default in zip(("top","bottom","left","right"), (3,2.5,2.5,2.5))])


def _request_numbering(tree, number_id):
    if not number_id or number_id == "0":
        return
    number = next((n for n in tree.findall(W+"num") if n.get(W+"numId")==number_id), None)
    abstract_id = _val(number, "abstractNumId")
    definition = next((n for n in tree.findall(W+"abstractNum")
                       if n.get(W+"abstractNumId")==abstract_id), None)
    if definition is None:
        return
    lvl = definition.find(f'{W}lvl[@{W}ilvl="0"]')
    if (_val(lvl,"numFmt") in NUM_FORMATS and _val(lvl,"lvlText") in NUM_PATTERNS
            and _val(lvl,"start") in (None, "1")):
        return {"format":_val(lvl,"numFmt"), "pattern":_val(lvl,"lvlText"), "suffix":_val(lvl,"suff") or "tab"}


def _page_furniture(header, footer, page, warnings):
    # Only the dimensions of the first header image. Never read image data,
    # links, headers, company names or seals into the reusable layout.
    wp = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
    page["useLogo"] = False
    for drawing in header.iter(W+"drawing"):
        extent = drawing.find(".//"+wp+"extent")
        if extent is None or drawing.find(".//"+A+"blip") is None:
            continue
        width = _num(extent.get("cx"), 0)
        if width:
            page.update(useLogo=True, logoWidth=round(width/635))
            offset = drawing.find(f'.//{wp}positionV[@relativeFrom="paragraph"]/{wp}posOffset')
            if offset is not None:
                page["logoOffset"] = round(_num(offset.text,0)/635)
        break
    fields = [n.text or "" for n in footer.iter(W+"instrText")]
    fields += [n.get(W+"instr","") for n in footer.iter(W+"fldSimple")]
    if not any(re.match(r"\s*PAGE\b", s, re.I) for s in fields):
        page["footerNumber"] = "none"
    elif not any(re.search(r"[^\s\d]", t.text or "") for t in footer.iter(W+"t")):
        page["footerNumber"] = "plain"
    if header.find(".//"+W+"instrText") is not None:
        warnings.append("页眉中的浮动域不复制，页码以页脚为准。")


def inspect_sample(data):
    doc, styles, fonts, numbering, header, footer, settings = _read(data)
    by_id = {s.get(W+"styleId"):s for s in styles.findall(W+"style")}
    default = next((key for key, s in by_id.items() if s.get(W+"type")=="paragraph"
                    and s.get(W+"default") in ("1","true")), "Normal")
    base = {}
    for tag in ("rPr", "pPr"):
        _apply(base, styles.find(f"{W}docDefaults/{W}{tag}Default/{W}{tag}"), fonts, paragraph=tag=="pPr")

    def chain(sid):
        seen = []
        while sid in by_id and sid not in seen and len(seen) < 24:
            seen.append(sid)
            sid = _val(by_id[sid], "basedOn")
        return [by_id[s] for s in reversed(seen)]

    warnings = []
    page, dimensions, margins = _geometry(doc, warnings)
    _page_furniture(header, footer, page, warnings)
    page["normalSize"] = _num(_val(by_id.get(default), "rPr/"+W+"sz"))
    page["tabStop"] = _num(_val(settings, "defaultTabStop"))
    page["compression"] = _val(settings, "characterSpacingControl")
    page["compatibility"] = _num(_val(settings, f'compat/{W}compatSetting[@{W}name="compatibilityMode"]'))

    def measure(paragraph):
        ppr = paragraph.find(W+"pPr")
        sid = _val(ppr, "pStyle") or default
        style = dict(base)
        outline = None
        number = None
        for layer in chain(sid):
            prop = layer.find(W+"pPr")
            _apply(style, prop, fonts, paragraph=True)
            _apply(style, layer.find(W+"rPr"), fonts, paragraph=False, inherited=True)
            outline = _val(prop, "outlineLvl") or outline
            number = _val(prop, "numPr/"+W+"numId") or number
        _apply(style, ppr, fonts, paragraph=True)
        outline = _val(ppr, "outlineLvl") or outline
        number = _val(ppr, "numPr/"+W+"numId") or number
        runs, parts = Counter(), []
        for run in paragraph.iter(W+"r"):
            text = "".join("\t" if t.tag==W+"tab" else (t.text or "")
                           for t in run if t.tag in (W+"t",W+"tab"))
            parts.append(text)
            if not text.strip():
                continue
            fmt = dict(style)
            props = run.find(W+"rPr")
            for layer in chain(_val(props, "rStyle")):
                _apply(fmt, layer.find(W+"rPr"), fonts, paragraph=False, inherited=True)
            _apply(fmt, props, fonts, paragraph=False)
            runs[tuple(sorted(fmt.items()))] += len(text.strip())
        if len(runs)>1:
            warnings.append("混排段落按占字数最多的格式识别。")
        text = "".join(parts)
        fmt = dict(runs.most_common(1)[0][0]) if runs else style
        if not runs and ppr is not None:
            _apply(fmt, ppr.find(W+"rPr"), fonts, paragraph=False)
        return text, fmt, _val(by_id.get(sid),"name") or "", outline, number

    measured = []
    blanks = 0
    gap = {}
    body = doc.find(W+"body")
    if body is None:
        raise HTTPException(422, "无法读取 Word 正文。")
    for child in body:
        if child.tag != W+"p":
            if blanks and measured and child.tag == W+"tbl":
                measured[-1][1].update(blankAfter=min(3, blanks),afterGap=gap)
            blanks = 0
            continue
        item = measure(child)
        if not item[0].strip():
            blanks += 1
            gap = item[1]
            continue
        if blanks:
            item[1].update(blankBefore=min(3, blanks),beforeGap=gap)
            blanks = 0
        measured.append(item)
        if len(measured) >= 2000:
            warnings.append("长文仅统计前 2000 个非空段落。")
            break
    if not measured:
        raise HTTPException(422,"没有可识别的 Word 正文段落，请提供含可编辑文字的范本。")

    groups, lookup, sequence = [], {}, []
    extra = {"version":2}
    title_type = ""
    roles = paragraph_roles([item[0] for item in measured])
    for i, (text, fmt, name, outline, number) in enumerate(measured):
        hint = roles[i] or _hint(text, fmt, name, outline, i)
        if hint == "request" and number and "number" not in extra:
            extra["number"] = _request_numbering(numbering, number)
            if not extra["number"]:
                warnings.append("复杂请求编号保留成稿中的文字编号。")
        if text.endswith("\t") and hint in ("signature","representative","date","partyEnd","partyDetail"):
            fmt["tailTabs"] = len(text)-len(text.rstrip("\t"))
        if hint in ("signature","representative","date") and text.endswith(" "):
            fmt["tailSpaces"] = len(text)-len(text.rstrip(" "))
        if hint in ("review","supplement"):
            continue
        compact = _plain(text)
        if i<4 and len(compact)<=60 and not title_type:
            title_type = max((t for t in DOC_TYPES if compact.endswith(t)), key=len, default="")
        key = (hint, json.dumps(fmt,sort_keys=True))
        if key not in lookup:
            lookup[key] = len(groups)
            groups.append(dict(format=fmt, id=len(groups), first=i, hint=hint, count=0, chars=0))
        group = groups[lookup[key]]
        group["chars"] += len(text)
        group["count"] += 1
        sequence.append(group["id"])
    if not groups:
        raise HTTPException(422,"未发现可作为范本的正文段落。")
    tables = doc.findall(f"{W}body/{W}tbl")
    if tables:
        from .word_sample_table import measure_table
        extra["table"] = measure_table(tables[0], lambda p:measure(p)[1])
        if not extra["table"] or len(tables)>1:
            warnings.append("仅支持首张规则表格，列数不一致时使用通用表格。")
    return groups, sequence, title_type, warnings, page, dimensions, margins, extra


async def recognize(data, classify=None):
    from starlette.concurrency import run_in_threadpool
    groups, sequence, doc_type, warnings, page, dimensions, margins, extra = await run_in_threadpool(inspect_sample, data)
    choices = {}
    for role in ROLES:
        marked = [g for g in groups if g["hint"]==role]
        if marked:
            choices[role] = max(marked, key=lambda g:(g["count"], g["chars"]))["id"]
    if "heading1" not in choices and "factsHeading" in choices:
        choices["heading1"] = choices["factsHeading"]
    unmarked = [g for g in groups if not g["hint"]]
    body = max(unmarked or [g for g in groups if g["hint"] in ("basis","request","partyDetail","conclusion")]
               or groups, key=lambda g:g["chars"])
    if not unmarked:
        warnings.append("缺少独立的正文样段，请核对正文参数。")
    choices["body"] = body["id"]
    mode = "local"
    if classify:
        # Supply an allowlisted structural projection, never document strings,
        # font names, upload names, relationship targets or custom style names.
        candidates = sorted(groups, key=lambda g:(g["first"]>=4, -g["chars"]))[:32]
        features = [dict(id=g["id"], hint=g["hint"] if g["hint"] in BASE_ROLES else "",
                         position=g["first"], count=g["count"],
                         length=g["chars"]//g["count"], bold=g["format"].get("b", False),
                         size=g["format"].get("sz",22)/2, align=g["format"].get("jc","left"),
                         indent=g["format"].get("firstLine",0)) for g in candidates]
        try:
            messages = [
                {"role":"system","content":"根据匿名分组的顺序、每组出现次数、长度和排版特征，判断中文文书的主标题、正文、一级和二级标题、右侧落款。仅返回 JSON，键为 title, body, heading1, heading2, signature，值为候选组的整数 id。没有依据则省略该键。不得编造或重复分组。"},
                {"role":"user","content":json.dumps(dict(groups=features,order=sequence[:60]))}]
            response = await asyncio.wait_for(classify(messages), timeout=25)
            proposed = parse_model_json(response)
            allowed = {g["id"] for g in candidates}
            if not isinstance(proposed,dict) or not any(type(v) is int and v in allowed
                    for k,v in proposed.items() if k in BASE_ROLES):
                raise ValueError
            for role in BASE_ROLES:
                n = proposed.get(role)
                if type(n) is not int or n not in allowed or groups[n]["hint"] or n in choices.values():
                    continue
                if role == "body" and groups[n]["chars"] >= body["chars"]*.6:
                    choices[role] = n
                elif role not in choices and (role!="title" or groups[n]["first"]<4):
                    choices[role] = n
            mode = "ai"
        except Exception:
            warnings.append("AI 分组不可用，已按本机 Word 样式和段落统计识别。")
    if "title" not in choices and 0 not in choices.values():
        first = groups[0]["format"]
        if first.get("jc")=="center" or first.get("sz",0)>body["format"].get("sz",22):
            choices["title"] = 0
    styles = {role:groups[i]["format"] for role,i in choices.items()}
    styles.update(extra, page=page)
    profile = validated(styles)
    result = dict(name=(doc_type or "我的文书")+"版式", document_type=doc_type,
                  page_size_cm=dimensions, margins_cm=margins, sample=profile, accent=[0,0,0])
    for role, label in zip(ROLES[:4],LABELS):
        if role not in profile:
            warnings.append(label+"无明确样段，暂用正文参数。")
        fmt = profile.get(role, profile["body"])
        if not fmt.get("eastAsia") and not fmt.get("ascii"):
            warnings.append("未指定字体的段落暂用宋体。")
        result[role+"_font"] = fmt.get("eastAsia") or fmt.get("ascii") or "宋体"
        result[role+"_size"] = fmt.get("sz",22)/2
        if role.startswith("heading"):
            result[role+"_bold"] = fmt.get("b",False)
        if role!="title":
            result[role+"_before"] = fmt.get("before",0)/20
            result[role+"_after"] = fmt.get("after",0)/20
    normal = profile["body"]
    result["first_line_chars"] = round(normal.get("firstLineChars",
        normal.get("firstLine",0)*5/max(1,result["body_size"]))/100, 4)
    result["line_spacing"] = (normal.get("line",240)/20 if normal.get("lineRule") in ("exact","atLeast")
                              else normal.get("line",240)*result["body_size"]/240)
    if not doc_type:
        warnings.append("未确定文书种类，请填写同类文书的匹配词。")
    return dict(layout=result, mode=mode, paragraphs=len(sequence), warnings=list(dict.fromkeys(warnings)))


def match_layout(layouts, question, answer=""):
    """Prefer the type of the produced heading, then the drafting request."""
    for source in (next((s for s in answer.splitlines() if s.strip()), "")[:100], question[:4000]):
        text = re.sub(r"\s+", "", source).casefold()
        if not text:
            continue
        hits = [(len(kind), index, layout["id"]) for index, layout in enumerate(layouts)
                if (kind := re.sub(r"\s+", "", layout.get("document_type","")).casefold()) and kind in text]
        if hits:
            return max(hits)[2]
    return "legal_standard"


def apply_page(doc, section, profile):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Twips
    page = profile.get("page", {})
    settings = doc.settings.element
    for key, tag in (("tabStop","defaultTabStop"),("compression","characterSpacingControl")):
        if key in page:
            prop = settings.find(W+tag)
            if prop is None:
                prop = OxmlElement("w:"+tag)
                settings.append(prop)
            prop.set(W+"val",str(page[key]))
    if "compatibility" in page:
        mode = settings.find(f'{W}compat/{W}compatSetting[@{W}name="compatibilityMode"]')
        if mode is not None:
            mode.set(W+"val",str(page["compatibility"]))
    for attr in ("header","footer"):
        if attr in page:
            setattr(section, attr+"_distance", Twips(page[attr]))
    if "gutter" in page:
        section.gutter = Twips(page["gutter"])
    if "orient" in page:
        section._sectPr.get_or_add_pgSz().set(qn("w:orient"), page["orient"])
    old = section._sectPr.find(qn("w:docGrid"))
    if old is not None:
        section._sectPr.remove(old)
    if "linePitch" in page or "grid" in page:
        grid = OxmlElement("w:docGrid")
        if "linePitch" in page:
            grid.set(qn("w:linePitch"),str(page["linePitch"]))
        if "grid" in page:
            grid.set(qn("w:type"),page["grid"])
        section._sectPr.append(grid)


def _ordinal(n, fmt):
    if fmt == "decimal":
        return str(n)
    nums = "零一二三四五六七八九"
    if n >= 100:
        return ""
    return (("" if n<20 else nums[n//10]) + "十" if n>=10 else "") + (nums[n%10] if n%10 else "")


def _new_numbering(doc, fmt):
    """Rebuild only allowlisted native list properties, never import a sample part."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    root = doc.part.numbering_part.element
    new_id = max([int(n) for n in root.xpath("w:abstractNum/@w:abstractNumId")] + [-1]) + 1
    abstract = OxmlElement("w:abstractNum")
    abstract.set(qn("w:abstractNumId"),str(new_id))
    level = OxmlElement("w:lvl")
    level.set(qn("w:ilvl"),"0")
    abstract.append(level)
    for key, value in (("start","1"),("numFmt",fmt["format"]),("suff",fmt["suffix"]),
                       ("lvlText",fmt["pattern"]),("lvlJc","left")):
        el = OxmlElement("w:"+key)
        el.set(qn("w:val"),value)
        level.append(el)
    root.insert_element_before(abstract, "w:num", "w:numIdMacAtCleanup")
    return root.add_num(new_id).numId


def _request_lists(doc, lines, roles, fmt):
    """Never change a supplied sequence, e.g. an isolated '三、' or a skipped item."""
    result = {}
    start = 0
    while start < len(lines):
        if roles[start] != "request":
            start += 1
            continue
        end = start
        markers = {}
        while end < len(lines) and roles[end] in ("request", "requestNote"):
            if roles[end] == "request":
                text = _plain(lines[end])
                match = _NUMBER.match(text)
                if match:
                    ordinal = _ordinal(len(markers)+1, fmt["format"])
                    expected = fmt["pattern"].replace("%1",ordinal)
                    if not ordinal or match[0] != expected:
                        markers.clear()
                        break
                    markers[end] = expected
            end += 1
        if markers:
            num_id = _new_numbering(doc,fmt)
            result.update({i:(num_id,marker) for i,marker in markers.items()})
        while end < len(lines) and roles[end] in ("request","requestNote"):
            end += 1
        start = end
    return result


def export_plan(doc, lines, layout):
    """Map Markdown line indexes to sample roles before Word styles are assigned."""
    indices = [i for i,s in enumerate(lines) if s.strip() and not re.fullmatch(r"-{3,}",s.strip())]
    content = [lines[i].strip() for i in indices]
    roles = paragraph_roles(content, layout.get("document_type",""))
    profile = layout["sample"]
    numbers = _request_lists(doc, content, roles, profile["number"]) if profile.get("number") else {}
    result = {}
    for i,line in enumerate(content):
        role = roles[i]
        if not role or role == "supplement":
            if line.startswith("### "):
                role = "heading2"
            elif line.startswith(("# ", "## ")):
                role = "heading1"
            else:
                role = _hint(line, {}, "", None, 9) or "body"
        result[indices[i]] = (role,numbers.get(i))
    return result


def role_style(profile, role):
    if role in profile:
        return profile[role]
    fallback = {"partyEnd":"partyDetail", "requestNote":"request", "factsHeading":"heading1",
                "representative":"signature", "date":"signature", "review":"heading1"}.get(role)
    if fallback in profile:
        return profile[fallback]
    if role in ("party", "partyDetail","partyEnd", "addressee", "attachment"):
        # Profiles saved before caption detection contain no such measurements.
        fmt = dict(profile["body"], firstLine=0, firstLineChars=0, jc="left")
        for key in ("hanging", "hangingChars", "blankBefore", "blankAfter"):
            fmt.pop(key,None)
        if role == "party":
            fmt["b"] = True
        return fmt
    return profile["body"]


def format_block(p, role, layout, number=None):
    """Restore paragraph marks, spacing and native numbering from the measured block."""
    fmt = role_style(layout["sample"],role)
    if number:
        num_id, marker = number
        if p.text.startswith(marker):
            length = len(marker) + len(p.text[len(marker):]) - len(p.text[len(marker):].lstrip())
            for run in p.runs:
                if not length:
                    break
                take = min(len(run.text),length)
                run.text = run.text[take:]
                length -= take
            n = p._p.get_or_add_pPr().get_or_add_numPr()
            n.get_or_add_ilvl().val = 0
            n.get_or_add_numId().val = num_id
    if fmt.get("tailTabs"):
        p.add_run("\t"*fmt["tailTabs"])
    if fmt.get("tailSpaces"):
        p.add_run(" "*fmt["tailSpaces"])
    for _ in range(fmt.get("blankBefore",0)):
        apply_paragraph(p.insert_paragraph_before(), role, layout, fmt=fmt.get("beforeGap",fmt))
    apply_paragraph(p,role,layout,fmt=fmt)
    if role == "review":
        p.paragraph_format.page_break_before = True
    for _ in range(fmt.get("blankAfter",0)):
        blank = p._parent.add_paragraph()
        apply_paragraph(blank,role,layout,fmt=fmt.get("afterGap",fmt))


def apply_paragraph(p, role, layout, *, fmt=None):
    """Restore measured values as direct properties, overriding Word defaults."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor
    if fmt is None:
        fmt = role_style(layout['sample'],role)
    ppr = p._p.get_or_add_pPr()
    def prop(parent, key, value):
        tag = qn("w:"+key)
        el = parent.find(tag)
        if el is None:
            el = OxmlElement("w:"+key)
            parent.append(el)
        el.set(qn("w:val"), str(value))

    style = role if role in BASE_ROLES[:4] else "body"
    prop(ppr, "jc", fmt.get("jc", "center" if role=="title" else "left"))
    for key in P_FLAGS:
        if key in fmt or key=="keepNext":
            prop(ppr,key,int(fmt.get(key,False)))
    spacing = ppr.get_or_add_spacing()
    for key in SPACING:
        if key in fmt or key in ("before", "after", "line"):
            spacing.set(qn("w:"+key),str(fmt.get(key,240 if key=="line" else 0)))
    spacing.set(qn("w:lineRule"),fmt.get("lineRule","auto"))
    indent = ppr.get_or_add_ind()
    for key in INDENT:
        if key in fmt:
            indent.set(qn("w:"+key),str(fmt[key]))
    if not any(k in fmt for k in ("firstLine", "firstLineChars", "hanging", "hangingChars")):
        indent.set(qn("w:firstLine"),"0")
    # Native numbering uses the paragraph mark's character properties.
    runs = p.runs
    if not runs or ppr.find(W+"numPr") is not None:
        mark = OxmlElement("w:rPr")
        ppr.append(mark)
        fonts = OxmlElement("w:rFonts")
        mark.append(fonts)
        east = fmt.get("eastAsia",layout[style+"_font"])
        for key in ("eastAsia","ascii","hAnsi"):
            fonts.set(qn("w:"+key),fmt.get(key,east))
        prop(mark,"b",int(fmt.get("b",False)))
        prop(mark,"sz",int(fmt.get("sz",2*layout[style+"_size"])))
    for run in runs:
        east = fmt.get("eastAsia",layout[style+"_font"])
        latin = fmt.get("ascii",east)
        run.font.name = latin
        rpr = run._r.get_or_add_rPr()
        rpr.rFonts.set(qn("w:eastAsia"),east)
        rpr.rFonts.set(qn("w:hAnsi"),fmt.get("hAnsi",latin))
        run.font.size = Pt(fmt["sz"]/2 if "sz" in fmt else layout[style+"_size"])
        run.bold = fmt.get("b",layout.get(style+"_bold",False)) or bool(run.bold and role=="body")
        run.italic = fmt.get("i", False)
        if "tracking" in fmt:
            prop(rpr, "spacing", fmt["tracking"])
        run.font.color.rgb = RGBColor.from_string(fmt.get("color","000000"))
