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
HEADINGS = tuple("heading"+str(level) for level in range(1,10))
ROLES = BASE_ROLES + HEADINGS[2:] + ("party", "partyDetail", "partyEnd", "request", "requestNote", "basis",
                      "factsHeading", "conclusion", "salutation", "addressee", "representative", "date", "attachment")
NUM_FORMATS = ("chineseCounting", "chineseCountingThousand", "taiwaneseCountingThousand", "decimal")
NUM_PATTERNS = ("%1、", "%1.", "%1．", "（%1）", "(%1)")
LABELS = ("正文", "主标题", "一级标题", "二级标题", "落款")
DOC_TYPES = (
    "民事起诉状", "民事答辩状", "民事上诉状", "民事再审申请书", "民事反诉状", "民事裁定书", "民事判决书",
    "行政起诉状", "行政答辩状", "行政上诉状", "刑事自诉状", "刑事附带民事起诉状",
    "授权委托书", "法定代表人身份证明书", "财产保全申请书", "解除保全申请书", "调查令申请书",
    "强制执行申请书", "申请执行书", "执行异议申请书", "仲裁申请书", "仲裁反请求申请书", "仲裁反请求书", "反请求仲裁申请书", "仲裁答辩书", "仲裁裁决书",
    "代理意见", "质证意见", "补充代理意见", "法律意见书", "法律服务方案", "法律检索报告", "类案检索报告",
    "案例检索报告", "法律尽职调查报告", "案件分析报告", "合同审查意见", "律师函", "催告函", "告知函",
    "起诉状", "答辩状", "上诉状", "反诉状", "再审申请书", "执行申请书", "申请书", "委托书", "裁决书",
    "代理词", "辩护词", "证据目录", "证据清单", "和解协议书", "调解协议书", "会议纪要", "工作报告",
)
SPACING = ("before", "after", "beforeLines", "afterLines", "line")
AUTO_SPACING = ("beforeAutospacing", "afterAutospacing")
INDENT = ("left", "right", "firstLine", "hanging", "leftChars", "rightChars", "firstLineChars", "hangingChars")
P_FLAGS = ("keepNext", "keepLines", "pageBreakBefore", "contextualSpacing", "snapToGrid", "widowControl",
           "autoSpaceDE", "autoSpaceDN", "kinsoku", "wordWrap", "overflowPunct")
_P_ORDER = {W+tag:i for i,tag in enumerate((
    "pStyle","keepNext","keepLines","pageBreakBefore","framePr","widowControl","numPr",
    "suppressLineNumbers","pBdr","shd","tabs","suppressAutoHyphens","kinsoku","wordWrap",
    "overflowPunct","topLinePunct","autoSpaceDE","autoSpaceDN","bidi","adjustRightInd","snapToGrid",
    "spacing","ind","contextualSpacing","mirrorIndents","suppressOverlap","jc","textDirection",
    "textAlignment","textboxTightWrap","outlineLvl","divId","cnfStyle","rPr","sectPr","pPrChange"))}
R_FLAGS = ("b", "i", "bCs", "iCs", "caps", "smallCaps", "strike", "dstrike")
UNDERLINES = ("none", "single", "words", "double", "thick", "dotted", "dash", "wave", "dotDash", "dashLong")
SIDES = ("top", "left", "bottom", "right", "between", "bar")
ALIGN = ("left", "right", "center", "both", "distribute", "start", "end")
RULES = ("auto", "exact", "atLeast")
TEXT_ALIGNMENT = ("auto", "top", "center", "baseline", "bottom")
GRID = ("default", "lines", "linesAndChars", "snapToChars")
LANGUAGES = ("zh-CN","zh-TW","zh-HK","zh-Hans","zh-Hant","en-US","en-GB","ja-JP","ko-KR")
_HIGHLIGHTS = ("black","blue","cyan","green","magenta","red","yellow","white",
               "darkBlue","darkCyan","darkGreen","darkMagenta","darkRed","darkYellow","darkGray","lightGray")
COMPAT_FLAGS = ("spaceForUL","balanceSingleByteDoubleByteWidth","doNotLeaveBackslashAlone",
                "ulTrailSpace","doNotExpandShiftReturn","adjustLineHeightInTable",
                "doNotWrapTextWithPunct","doNotUseEastAsianBreakRules","useFELayout",
                "doNotUseIndentAsNumberingTabStop","useAltKinsokuLineBreakRules","splitPgBreakAndParaMark")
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
    if profile.get("version") in (2, 3):
        result["version"] = int(profile["version"])
    if isinstance(profile.get("toc"),dict):
        from .word_sample_toc import validated_toc
        toc = validated_toc(profile["toc"])
        if toc:
            result["toc"] = toc
    if isinstance(profile.get("headingNumbers"),dict):
        from .word_sample_numbering import validated_numbering
        numbers = validated_numbering(profile["headingNumbers"])
        if numbers:
            result["headingNumbers"] = numbers
    number = profile.get("number")
    if (isinstance(number, dict) and number.get("format") in NUM_FORMATS
            and number.get("pattern") in NUM_PATTERNS and number.get("suffix") in ("nothing","space","tab")):
        result["number"] = {k:number[k] for k in ("format","pattern","suffix")}
        if isinstance(number.get("level"),dict):
            from .word_sample_numbering import validated_numbering
            level = validated_numbering({"1":number["level"]}).get("1")
            if (level and level["level"]==0 and level["start"]==1 and
                    all(level[k]==number[k] for k in ("format","pattern","suffix"))):
                result["number"]["level"] = level
        if type(number.get("items")) is int and 2 <= number["items"] <= 99:
            result["number"]["items"] = number["items"]
            if type(number.get("nativePrefix")) is int and 0 < number["nativePrefix"] < number["items"]:
                result["number"]["nativePrefix"] = number["nativePrefix"]
    if isinstance(profile.get("table"), dict):
        from .word_sample_table import validated_table
        table = validated_table(profile["table"], _validated_style)
        if table:
            result["table"] = table
    from .word_sample_sections import validate_pages
    validate_pages(profile, result)
    if result.get("version")==3:
        if isinstance(profile.get("notes"),dict):
            from .word_sample_notes import validate_notes
            if notes := validate_notes(profile["notes"]):
                result["notes"] = notes
        if isinstance(profile.get("tableVariants"),dict):
            from .word_sample_table import validated_table
            for index in range(1,32):
                raw = profile["tableVariants"].get(str(index))
                if isinstance(raw,dict) and (shape := validated_table(raw, _validated_style)):
                    result.setdefault("tableVariants",{})[str(index)] = shape
        from .word_sample_variants import validated_variants
        from .word_sample_gaps import validate_gaps
        validate_gaps(profile, result)
        if variants := validated_variants(profile.get("paragraphMap")):
            result["paragraphMap"] = variants
            from .word_sample_numbering import body_lists
            if lists := body_lists(profile.get("bodyLists")):
                result["bodyLists"] = lists
    return result


def _border(src):
    if not isinstance(src,dict) or src.get("val") not in (
            "nil","none","single","double","thick","dotted","dashed","dotDash","dotDotDash",
            "triple","thinThickSmallGap","thickThinSmallGap","wave","doubleWave","dashSmallGap"):
        return
    value = {"val":src["val"]}
    for key, maximum in (("sz",96),("space",31)):
        if type(src.get(key)) is int and 0 <= src[key] <= maximum:
            value[key] = src[key]
    if re.fullmatch(r"(?:[0-9a-fA-F]{6}|auto)",str(src.get("color",""))):
        value["color"] = str(src["color"])
    return value


def _validated_style(src):
    style = {}
    for key, values in (("jc", ALIGN), ("textAlignment", TEXT_ALIGNMENT), ("lineRule", RULES), ("hint", ("default","eastAsia","cs")),
                        ("locale",LANGUAGES), ("eastLocale",LANGUAGES), ("highlight",_HIGHLIGHTS),
                        ("bidiLocale",("ar-SA","ar-EG","he-IL","fa-IR","ur-PK")),
                        ("vertAlign",("baseline","superscript","subscript"))):
        if src.get(key) in values:
            style[key] = src[key]
    for key in (*P_FLAGS, *R_FLAGS, *AUTO_SPACING):
        if type(src.get(key)) is bool:
            style[key] = src[key]
    if src.get("directOutline") is True:
        style["directOutline"] = True
    for key in ("eastAsia", "ascii", "hAnsi", "cs"):
        if _font(src.get(key)):
            style[key] = src[key]
    for key in (*SPACING, *INDENT, "tracking", "sz", "szCs", "styleSize", "kern", "position"):
        n = src.get(key)
        low, high = (2, 400) if key in ("sz","szCs","styleSize") else (-31680, 31680)
        if key in ("kern","position"):
            low, high = (0,400) if key=="kern" else (-400,400)
        if type(n) is int and low <= n <= high:
            style[key] = n
    if re.fullmatch("[0-9A-Fa-f]{6}", str(src.get("color", ""))):
        style["color"] = str(src["color"])
    if re.fullmatch("[0-9A-Fa-f]{6}", str(src.get("fill", ""))):
        style["fill"] = str(src["fill"])
    if src.get("underline") in UNDERLINES:
        style["underline"] = src["underline"]
    if type(src.get("scale")) is int and 1 <= src["scale"] <= 600:
        style["scale"] = src["scale"]
    if isinstance(src.get("tabs"),list):
        tabs = []
        for entry in src["tabs"][:32]:
            if (isinstance(entry,dict) and type(entry.get("pos")) is int and abs(entry["pos"]) <= 31680
                    and entry.get("val") in ("left","center","right","decimal","bar","clear","num","start","end")):
                tab = {"pos":entry["pos"], "val":entry["val"]}
                if entry.get("leader") in ("none","dot","hyphen","underscore","heavy","middleDot"):
                    tab["leader"] = entry["leader"]
                tabs.append(tab)
        if tabs:
            style["tabs"] = tabs
    if isinstance(src.get("borders"),dict):
        borders = {s:b for s in SIDES if (b:=_border(src["borders"].get(s)))}
        if borders:
            style["borders"] = borders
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


def _theme(tree, settings):
    fonts = {}
    lang = (_val(settings,"themeFontLang","eastAsia") or "").lower()
    script = {"ja":"Jpan","ko":"Hang"}.get(lang[:2],
        "Hant" if lang in ("zh-tw","zh-hk","zh-mo","zh-hant") else "Hans")
    for group in ("major", "minor"):
        root = tree.find(".//"+A+group+"Font")
        if root is None:
            continue
        for tag, category in (("latin", "latin"), (f'font[@script="{script}"]', "cjk"), ("ea", "cjk")):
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
        if node.find(W+"tabs") is not None:
            tabs = {t["pos"]:t for t in style.get("tabs",[])}
            for tab in node.findall(f"{W}tabs/{W}tab")[:32]:
                pos = _num(tab.get(W+"pos"))
                if pos is not None:
                    tabs[pos] = dict(pos=pos, val=tab.get(W+"val"), leader=tab.get(W+"leader"))
            style["tabs"] = [tabs[k] for k in sorted(tabs)]
        for side in SIDES:
            edge = node.find(f"{W}pBdr/{W}{side}")
            if edge is not None:
                style["borders"] = {**style.get("borders",{}),side:dict(
                    val=edge.get(W+"val"),color=edge.get(W+"color"),
                    sz=_num(edge.get(W+"sz")),space=_num(edge.get(W+"space")))}
        if _val(node,"shd","fill"):
            style["fill"] = _val(node,"shd","fill")
        align = _val(node, "jc")
        if align in ALIGN:
            style["jc"] = align
        if _val(node,"textAlignment") in TEXT_ALIGNMENT:
            style["textAlignment"] = _val(node,"textAlignment")
        for tag, attrs in (("spacing", SPACING), ("ind", INDENT)):
            el = node.find(W+tag)
            if el is None:
                continue
            if el.get(W+"lineRule") in RULES:
                style["lineRule"] = el.get(W+"lineRule")
            if tag == "spacing":
                for key in AUTO_SPACING:
                    if el.get(W+key) is not None:
                        style[key] = el.get(W+key) in ("1","true","on")
            for key in attrs:
                n = _num(el.get(W+key))
                # Newer Word files can use logical rather than physical indents.
                if tag == "ind" and key.startswith(("left","right")):
                    logical = key.replace("left","start").replace("right","end")
                    n = _num(el.get(W+logical), n)
                if n is None:
                    continue
                if key in ("firstLine", "hanging", "firstLineChars", "hangingChars"):
                    other = "firstLine" if key.startswith("hanging") else "hanging"
                    style.pop(other, None)
                    style.pop(other+"Chars", None)
                style[key] = n
        return
    if _val(node,"u") in UNDERLINES:
        style["underline"] = _val(node,"u")
    for key, attr in (("sz", "sz"), ("tracking", "spacing"), ("scale","w"),
                      ("kern","kern"), ("position","position"), ("szCs","szCs")):
        n = _num(_val(node, attr))
        if n is not None:
            style[key] = n
    color = _val(node, "color")
    if color:
        style["color"] = color
    for key,tag,attr in (("hint","rFonts","hint"),("vertAlign","vertAlign","val"),
                         ("locale","lang","val"),("eastLocale","lang","eastAsia")):
        value = _val(node,tag,attr)
        if value:
            style[key] = value
    f = node.find(W+"rFonts")
    if f is not None:
        for key in ("ascii", "hAnsi", "eastAsia", "cs"):
            theme = f.get(W+key+"Theme", "")
            # The theme slot itself selects the script. WPS and Word can
            # set asciiTheme and hAnsiTheme to minorEastAsia.
            category = "cjk" if theme.endswith("EastAsia") else "latin"
            family = fonts.get((theme[:5], category)) or f.get(W+key)
            if _font(family):
                style[key] = family


def inspect_sample(data, *, measured_lines=None, resources=None):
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
            numbering = _xml(archive, "word/numbering.xml")
            settings = _xml(archive, "word/settings.xml")
            fonts = _theme(_xml(archive, "word/theme/theme1.xml"), settings)
            parts = _xml(archive, "word/_rels/document.xml.rels")
            return _inspect(archive, doc, styles, fonts, numbering, settings, parts, measured_lines, resources, data)
    except (KeyError, ET.XMLSyntaxError, ValueError, OSError, RuntimeError, BadZipFile, EOFError, CompressionError) as exc:
        raise HTTPException(422, "无法解析范本，请另存为未加密的 Word .docx 文件。") from exc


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
    return re.sub(r"\s+", "", re.sub(r"^#{1,10}\s+|^(?:[-*•>])\s+", "", text.strip()).replace("**", "").replace("__", ""))


def _cover_lines(lines):
    """Use short title lines before the body, including vertically split titles."""
    vertical = ""
    for line in lines:
        value = _plain(line)
        if len(value) == 1:
            vertical += value
            continue
        if vertical:
            yield vertical
            vertical = ""
        if 2 <= len(value) <= 60 and not re.search("[。！？；]", value):
            yield value
    if vertical:
        yield vertical


def _cover_kind(lines):
    for value in _cover_lines(lines):
        kind = max((t for t in DOC_TYPES if value.endswith(t)), key=len, default="")
        if kind:
            return kind
        # A short introductory line can announce the type before a colon.
        if re.search(r"质证意见.{0,24}[：:]$", value):
            return "质证意见"
    return ""


def paragraph_roles(lines, document_type="", *, outlines=None):
    """Classify ordered, nonempty paragraphs, independently of their font or length."""
    words = [_plain(s) for s in lines]
    roles = []
    phase = "opening"
    for i, key in enumerate(words):
        next_key = words[i+1] if i+1 < len(words) else ""
        section = _SECTION.fullmatch(key)
        party = _PARTY.match(key)
        level = outlines[i] if outlines else None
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
            if level and level!="heading1":
                role = level
        elif level:
            # Subheadings inside the facts do not end the legal argument.
            # Otherwise adding Markdown levels loses the later conclusion
            # anchor and invalidates the entire middle of the style map.
            phase,role = ("facts" if phase == "facts" else "body"),level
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


def _heading_style(name,outline):
    if outline == "9":  # explicit body level overrides the paragraph style
        return None
    if outline in tuple("012345678"):
        return HEADINGS[int(outline)]
    level = re.fullmatch(r"(?:heading|标题|標題)([1-9])",name.lower().replace(" ", ""))
    if level:
        return "heading"+level[1]


def _hint(text, style, name, outline, index):
    key = _plain(text)
    name = name.lower().replace(" ", "")
    if index < 4 and (name in ("title", "标题", "文档标题") or
                      (len(key) < 48 and (key in DOC_TYPES or style.get("jc") == "center"
                                          and any(key.endswith(t) for t in DOC_TYPES)))):
        return "title"
    if level:=_heading_style(name,outline):
        return level
    chapter = re.match(r"^第[一二三四五六七八九十百零〇\d]+(章|节|篇|部分)",key)
    if chapter:
        return "heading2" if chapter[1]=="节" else "heading1"
    if len(key)<75 and not re.search(r"[。；;，,！？]$",key):
        decimal = re.match(r"^\d+(?:[.．]\d+){1,8}(?!\d|[.．]\d)",key)
        if decimal and not re.match(r"[%％元万亿年月日]",key[decimal.end():]):
            return "heading"+str(1+len(re.findall(r"[.．]",decimal[0])))
        if re.match(r"^[①-⑳]",key):
            return "heading5"
        if _NUMBER.match(key):
            if key.startswith(("（","(")):
                return "heading4" if key[1].isdigit() else "heading2"
            return "heading3" if key[0].isdigit() else "heading1"
    return ""


def _geometry(section, warnings):
    def size(tag, attr, fallback):
        n = _num(_val(section, tag, attr))
        if n is None:
            warnings.append("页面参数缺失的项目采用默认值。")
            return fallback
        return round(n*2.54/1440, 5)
    page = {k: _num(_val(section, "pgMar", k)) for k in ("header", "footer", "gutter")}
    if section is not None and section.find(W+"pgMar") is None:
        page["implicitMargins"] = True
    page.update(linePitch=_num(_val(section, "docGrid", "linePitch")), grid=_val(section, "docGrid", "type"),
                orient=_val(section, "pgSz", "orient"))
    return (page, [size("pgSz", "w", 21), size("pgSz", "h", 29.7)],
            [2.54]*4 if page.get("implicitMargins") else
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
    override = number.find(f'{W}lvlOverride[@{W}ilvl="0"]')
    if override is not None:
        if _val(override,"startOverride") not in (None,"1"):
            return
        if override.find(W+"lvl") is not None:
            lvl = override.find(W+"lvl")
    if (_val(lvl,"numFmt") in NUM_FORMATS and _val(lvl,"lvlText") in NUM_PATTERNS
            and _val(lvl,"start") in (None, "1")):
        from .word_sample_numbering import measure_numbering
        result = {"format":_val(lvl,"numFmt"), "pattern":_val(lvl,"lvlText"), "suffix":_val(lvl,"suff") or "tab"}
        level = measure_numbering(tree,{1:(number_id,"0")},[]).get("1")
        if level and any(key in level for key in ("font","ind","tab")):
            result["level"] = level
        return result


def _final_view(body, *, symbol_fonts=None):
    """Measure surviving runs and a single rendering of each text box."""
    from .file_text import select_word_branches, word_checkbox
    select_word_branches(body)
    # The mark itself belongs to the text signature. Remember only its
    # font family, never a sample selection to insert into a later answer.
    for symbol in list(body.iter(W+"sym")):
        box = word_checkbox(symbol)
        if box:
            text = ET.Element(W+"t")
            text.text = box[1]
            symbol.getparent().replace(symbol,text)
            if symbol_fonts is not None and len(symbol_fonts)<4096:
                symbol_fonts[text] = box[0]
    tags = tuple(W+k for k in ("del","moveFrom","ins","moveTo","pPrChange","rPrChange"))
    changes = list(body.iter(*tags))
    if not changes:
        return False
    joined = set()
    for node in changes:
        parent = node.getparent()
        if (node.tag==W+"del" and parent.tag==W+"rPr" and parent.getparent() is not None
                and parent.getparent().tag==W+"pPr"):
            # A deleted paragraph mark joins the text to the next paragraph.
            # Its surviving mark, on the right, supplies the paragraph style.
            joined.add(parent.getparent().getparent())
        if node.tag in (W+"ins", W+"moveTo"):
            for child in list(node):
                node.addprevious(child)
        parent.remove(node)
    # Work backwards so a sequence of deleted marks is resolved in one pass.
    for paragraph in reversed(body.findall(W+"p")):
        if paragraph not in joined:
            continue
        following = paragraph.getnext()
        if following is None or following.tag!=W+"p" or paragraph.find(W+"pPr/"+W+"sectPr") is not None:
            continue
        first = int(following.find(W+"pPr") is not None)
        for child in reversed(list(paragraph)):
            if child.tag!=W+"pPr":
                following.insert(first,child)
        body.remove(paragraph)
    return True


def _inspect(archive, doc, styles, fonts, numbering, settings, parts, measured_lines, resources, data):
    from .word_sample_toc import measure_toc
    from .word_sample_sections import measure_pages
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

    normal = dict(base)
    for layer in chain(default):
        _apply(normal,layer.find(W+"rPr"),fonts,paragraph=False,inherited=True)
    warnings = []
    def measure(paragraph, fragments=None):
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
        # Word resolves character-based indents against the paragraph style,
        # even when every visible run overrides its font size.
        if (style.get("sz")
                and any(style.get(k) for k in ("leftChars","rightChars","firstLineChars",
                                               "hangingChars","beforeLines","afterLines"))):
            style["styleSize"] = style["sz"]
        outline = _val(ppr, "outlineLvl") or outline
        number = _val(ppr, "numPr/"+W+"numId") or number
        runs, parts = Counter(), []
        for run in paragraph.iter(W+"r"):
            text = "".join("\t" if t.tag==W+"tab" else (t.text or "")
                           for t in run if t.tag in (W+"t",W+"tab"))
            parts.append(text)
            if not text or (not text.strip() and fragments is None):
                continue
            fmt = dict(style)
            props = run.find(W+"rPr")
            for layer in chain(_val(props, "rStyle")):
                _apply(fmt, layer.find(W+"rPr"), fonts, paragraph=False, inherited=True)
            _apply(fmt, props, fonts, paragraph=False)
            # Keep explicit language boundaries, even when the language
            # matches Normal. Flattening these can merge adjacent Word runs.
            for key,attr in (("locale","val"),("eastLocale","eastAsia")):
                if not _val(props,"lang",attr) and fmt.get(key)==normal.get(key):
                    fmt.pop(key,None)
            if fragments is not None:
                inherited_east = (not _val(props,"rStyle") and not _val(props,"rFonts","eastAsia")
                                  and not _val(props,"rFonts","eastAsiaTheme")
                                  and fmt.get("eastAsia") and fmt.get("eastAsia")==normal.get("eastAsia"))
                run_fmt = dict(fmt)
                if inherited_east:
                    run_fmt["inheritEastAsia"] = True
                # Local script switches and highlights belong to this span,
                # never to the predominant style of the entire body.
                for key,value in (("bidiLocale",_val(props,"lang","bidi")),
                                  ("highlight",_val(props,"highlight"))):
                    if value:
                        run_fmt[key] = value
                fragments.append((text,run_fmt,_val(props,"lang","eastAsia")))
            if text.strip():
                runs[json.dumps(fmt,sort_keys=True)] += len(text.strip())
        if len(runs)>1:
            warnings.append("混排段落在结构和字数吻合时还原分段格式，变化后优先匹配标签和正文。")
        text = "".join(parts)
        fmt = json.loads(runs.most_common(1)[0][0]) if runs else style
        if not runs and ppr is not None:
            _apply(fmt, ppr.find(W+"rPr"), fonts, paragraph=False)
        return text, fmt, _val(by_id.get(sid),"name") or "", outline, number

    measured = []
    body = doc.find(W+"body")
    if body is None:
        raise HTTPException(422, "无法读取 Word 正文。")
    symbol_fonts = {}
    if _final_view(body, symbol_fonts=symbol_fonts):
        warnings.append("范本含修订，按接受正文修订后的段落识别，不复制原稿的删除内容和修订记录。")
    toc, skip = measure_toc(body, measure, warnings, by_id)
    if resources is not None:
        from .word_sample_resources import capture
        resources.update(capture(archive, body, skip, data))
        if symbol_fonts:
            from .word_sample_resources import capture_boxes
            capture_boxes(body, symbol_fonts, resources)
    if any(next(body.iter(W+t),None) is not None for t in ("footnoteReference","endnoteReference")):
        warnings.append("脚注、尾注的原文不会随版式复制，排版和页数可能变化，请核对新稿注释。")
    from .word_sample_variants import measure_inline
    nodes, inline = [], {}
    for child in body:
        if child in skip or child.tag != W+"p":
            continue
        fragments = []
        item = measure(child,fragments)
        if not item[0].strip():
            continue
        info = measure_inline(fragments, child)
        mark = child.find(f"{W}pPr/{W}rPr")
        if item[4] not in ("0", None):
            props = dict(base)
            for layer in chain(_val(child.find(W+"pPr"),"pStyle") or default):
                _apply(props,layer.find(W+"rPr"),fonts,paragraph=False,inherited=True)
            _apply(props,mark,fonts,paragraph=False)
            props["b"] = props.get("b",False)
            first = next((style for text,style,_ in fragments if text.strip()),item[1])
            # Typed request labels are stripped before the run palette is
            # applied. Other automatic lists pick up their first visible run.
            if _val(mark,"spacing") is not None or any((_val(mark,"sz") and props.get("sz") != candidate.get("sz")) or
                   props["b"] != candidate.get("b",False) for candidate in (item[1],first)):
                info["mark"] = props
        if info:
            inline[str(len(measured))] = info
        measured.append(item)
        nodes.append(child)
        if len(measured) >= 2000:
            warnings.append("长文仅统计前 2000 个非空段落。")
            break
    if not measured:
        raise HTTPException(422,"没有可识别的 Word 正文段落，请提供含可编辑文字的范本。")

    groups, lookup, sequence = [], {}, []
    extra = {"version":3}
    if next(body.iter(W+"footnoteReference"),None) is not None:
        from .word_sample_notes import measure_notes
        extra["notes"] = measure_notes(archive,measure)
    if toc:
        extra["toc"] = toc
    refs, blocks, request_ids, lists, positioned_inline = {}, {}, [], {}, {}
    if skip:
        blocks[next(c for c in body if c in skip)] = "toc"
    title_type = _cover_kind(item[0] for item in measured[:6])
    roles = paragraph_roles([item[0] for item in measured],
                            outlines=[_heading_style(item[2],item[3]) for item in measured])
    for i, (text, fmt, name, outline, number) in enumerate(measured):
        hint = roles[i] or _hint(text, fmt, name, outline, i)
        if hint in ("review","supplement"):
            continue
        if str(i) in inline:
            positioned_inline[str(len(sequence))] = inline[str(i)]
            if resources is not None:
                from .word_sample_resources import capture_context
                capture_context(resources,len(sequence),text.strip(),inline[str(i)].get("spans"))
        if measured_lines is not None:
            measured_lines.append(text.strip())
        blocks[nodes[i]] = hint or "body"
        if (hint in HEADINGS and not _heading_style(name,outline)
                and (fmt.get("position") or fmt.get("firstLineChars") or fmt.get("leftChars"))):
            fmt["directOutline"] = True
        if number and number!="0":
            ppr = nodes[i].find(W+"pPr")
            sid = _val(ppr,"pStyle") or default
            ilvl = _val(ppr, "numPr/"+W+"ilvl")
            if ilvl is None:
                for layer in reversed(chain(sid)):
                    ilvl = _val(layer, f"pPr/{W}numPr/{W}ilvl")
                    if ilvl is not None:
                        break
            lists.setdefault(number,[]).append((len(sequence),hint or "body",ilvl))
            if hint in HEADINGS or hint=="factsHeading":
                refs.setdefault(1 if hint=="factsHeading" else int(hint[-1]),(number,ilvl,sid))
        if hint == "request":
            request_ids.append(number)
        if hint == "request" and number and "number" not in extra:
            extra["number"] = _request_numbering(numbering, number)
            if not extra["number"]:
                warnings.append("复杂请求编号保留成稿中的文字编号。")
        if text.endswith("\t") and hint in ("signature","representative","date","partyEnd","partyDetail"):
            fmt["tailTabs"] = len(text)-len(text.rstrip("\t"))
        if hint in ("signature","representative","date") and text.endswith(" "):
            fmt["tailSpaces"] = len(text)-len(text.rstrip(" "))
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
    if extra.get("number"):
        # Only an independent, single-level sequence can be rebuilt from 1.
        entries = lists.get(request_ids[0],[])
        count = len(entries)
        # A common mixed list starts with Word numbering and continues with
        # typed markers (or a final explanatory paragraph). Keep their exact
        # boundary, never a marker or any source text.
        if (not count or count>len(request_ids) or request_ids[:count]!=[request_ids[0]]*count
                or any(n not in (None,"0") for n in request_ids[count:])
                or any(role!="request" or level not in (None,"0") for _,role,level in entries)):
            extra.pop("number")
            warnings.append("请求项混用编号或接续其他列表，成稿保留文字编号。")
        elif len(request_ids)>=2:
            extra["number"]["items"] = len(request_ids)
            if count < len(request_ids):
                extra["number"]["nativePrefix"] = count
    tables = doc.findall(f"{W}body/{W}tbl")
    if tables:
        from .word_sample_table import measure_table
        if resources is not None:
            from .word_sample_numbering import measure_cell_lists
            numbered_cells = measure_cell_lists(body, numbering)
            if numbered_cells:
                resources["numberedCells"] = numbered_cells
        def cell_style(p, fragments=None):
            return measure(p,fragments)[1]
        extra["table"] = measure_table(tables[0], cell_style, by_id, fonts)
        for index,table in enumerate(tables[1:32],1):
            shape = measure_table(table, cell_style, by_id, fonts)
            if shape and shape != extra["table"]:
                extra.setdefault("tableVariants",{})[str(index)] = shape
        if not extra["table"] or len(tables)>1:
            warnings.append("前 32 张规则表格按顺序与列数匹配，复杂合并单元格请另行核对。")
    if refs:
        from .word_sample_numbering import measure_numbering
        extra["headingNumbers"] = measure_numbering(numbering,refs,warnings)
    if lists:
        from .word_sample_numbering import measure_body_lists
        extra["bodyLists"] = measure_body_lists(numbering,lists,warnings,
                                                include_requests=not extra.get("number"))
    blocks.update({table:"table" for table in tables})
    ordered = [(c,blocks[c]) for c in body if c in blocks]
    from .word_sample_gaps import measure_gaps
    from .word_sample_variants import capture_variants
    from .word_sample_toc import capture_anchor
    capture_anchor(toc, ordered)
    offsets = measure_gaps(body,ordered,skip,measure,extra)
    capture_variants(groups,sequence,extra,positioned_inline)
    page,dimensions,margins = measure_pages(archive,body,parts,settings,measure,warnings,ordered,extra,skip,offsets)
    page["normalSize"] = normal.get("sz")
    if not page["normalSize"]:
        page["normalSize"] = 20
    if normal.get("eastAsia"):
        page["normalFonts"] = {k:normal[k] for k in ("ascii","hAnsi","eastAsia","cs") if k in normal}
    default_lang = _val(styles.find(f"{W}docDefaults/{W}rPrDefault/{W}rPr"), "lang","eastAsia")
    for layer in chain(default):
        default_lang = _val(layer.find(W+"rPr"), "lang","eastAsia") or default_lang
    default_lang = default_lang or _val(settings, "themeFontLang", "eastAsia")
    if default_lang in LANGUAGES:
        page["eastAsiaLanguage"] = default_lang
    page["tabStop"] = _num(_val(settings, "defaultTabStop"))
    page["compression"] = _val(settings, "characterSpacingControl")
    if settings.find(W+"noPunctuationKerning") is not None:
        page["noPunctuationKerning"] = _val(settings,"noPunctuationKerning") not in ("0","false","off")
    for key in COMPAT_FLAGS:
        flag = settings.find(f"{W}compat/{W}{key}")
        if flag is not None:
            page[key] = flag.get(W+"val") not in ("0","false","off")
    page["compatibility"] = _num(_val(settings, f'compat/{W}compatSetting[@{W}name="compatibilityMode"]'))
    return groups, sequence, title_type, warnings, page, dimensions, margins, extra


async def recognize(data, classify=None, *, resources=None):
    from starlette.concurrency import run_in_threadpool
    groups, sequence, doc_type, warnings, page, dimensions, margins, extra = await run_in_threadpool(inspect_sample, data, resources=resources)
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
        ai_roles = BASE_ROLES + HEADINGS[2:]
        # Supply an allowlisted structural projection, never document strings,
        # font names, upload names, relationship targets or custom style names.
        candidates = sorted(groups, key=lambda g:(g["first"]>=4, -g["chars"]))[:32]
        features = [dict(id=g["id"], hint=g["hint"] if g["hint"] in ai_roles else "",
                         position=g["first"], count=g["count"],
                         length=g["chars"]//g["count"], bold=g["format"].get("b", False),
                         size=g["format"].get("sz",22)/2, align=g["format"].get("jc","left"),
                         indent=g["format"].get("firstLine",0)) for g in candidates]
        try:
            messages = [
                {"role":"system","content":"根据匿名分组的顺序、次数、长度和排版特征，判断文书的主标题、正文、各级标题、落款。仅返回 JSON，键为 title、body、heading1 至 heading9、signature，值为候选组的整数 id。没有依据则省略该键。不得编造或重复分组。"},
                {"role":"user","content":json.dumps(dict(groups=features,order=sequence[:60]))}]
            response = await asyncio.wait_for(classify(messages), timeout=25)
            proposed = parse_model_json(response)
            allowed = {g["id"] for g in candidates}
            if not isinstance(proposed,dict) or not any(type(v) is int and v in allowed
                    for k,v in proposed.items() if k in ai_roles):
                raise ValueError
            for role in ai_roles:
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
    if "paragraphMap" in extra:
        extra["paragraphMap"]["representatives"] = choices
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
    lines = [s for s in answer[:2000].splitlines() if s.strip()][:6]
    for source in (lines[0][:100] if lines else "", _cover_kind(lines), question[:4000]):
        text = re.sub(r"\s+", "", source).casefold()
        if not text:
            continue
        hits = [(len(kind), index, layout["id"]) for index, layout in enumerate(layouts)
                if (kind := re.sub(r"\s+", "", layout.get("document_type","")).casefold()) and kind in text]
        if hits:
            return max(hits)[2]
    return "legal_standard"


def apply_document_defaults(doc, page):
    """Use identical base metrics for freshly generated answers and pleadings."""
    from docx.shared import Pt
    normal = doc.styles["Normal"]
    if "normalSize" in page:
        normal.font.size = Pt(page["normalSize"]/2)
    if page.get("normalFonts"):
        fonts = normal.element.get_or_add_rPr().get_or_add_rFonts()
        for attr,family in page["normalFonts"].items():
            fonts.set(W+attr,family)
    if page.get("eastAsiaLanguage"):
        for lang in doc.styles.element.xpath("./w:docDefaults/w:rPrDefault/w:rPr/w:lang"):
            lang.set(W+"eastAsia",page["eastAsiaLanguage"])


def apply_page(doc, section, profile):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Twips
    page = profile.get("page", {})
    settings = doc.settings.element
    for key in COMPAT_FLAGS:
        if key not in page:
            continue
        compat = settings.find(W+"compat")
        if compat is None:
            compat = OxmlElement("w:compat")
            settings.insert_element_before(compat,"w:rsids","w:themeFontLang")
        flag = compat.find(W+key)
        if flag is None:
            flag = OxmlElement("w:"+key)
            setting = compat.find(W+"compatSetting")
            if setting is None:
                compat.append(flag)
            else:
                setting.addprevious(flag)
        flag.set(W+"val", "1" if page[key] else "0")
    for key, tag in (("tabStop","defaultTabStop"), ("noPunctuationKerning","noPunctuationKerning"),
                     ("compression","characterSpacingControl")):
        if key in page:
            prop = settings.find(W+tag)
            if prop is None:
                prop = OxmlElement("w:"+tag)
                settings.insert_element_before(prop,"w:characterSpacingControl","w:compat","w:rsids","w:themeFontLang")
            prop.set(W+"val",str(int(page[key]) if type(page[key]) is bool else page[key]))
    if "compatibility" in page:
        mode = settings.find(f'{W}compat/{W}compatSetting[@{W}name="compatibilityMode"]')
        if mode is not None:
            mode.set(W+"val",str(page["compatibility"]))
    for attr in ("header","footer"):
        if attr in page:
            setattr(section, attr+"_distance", Twips(page[attr]))
    if "gutter" in page:
        section.gutter = Twips(page["gutter"])
    if page.get("implicitMargins") and all(getattr(section,k+"_margin")==Twips(1440)
                                           for k in ("top","bottom","left","right")):
        section._sectPr.remove(section._sectPr.find(W+"pgMar"))
    if "orient" in page:
        section._sectPr.get_or_add_pgSz().set(qn("w:orient"), page["orient"])
    old = section._sectPr.find(qn("w:docGrid"))
    if old is not None:
        section._sectPr.remove(old)
    if page.get("mirror") and settings.find(W+"mirrorMargins") is None:
        settings.insert_element_before(OxmlElement("w:mirrorMargins"),"w:defaultTabStop","w:compat")
    if "start" in page:
        section._sectPr.get_or_add_type().set(W+"val",page["start"])
    if "columns" in page or "columnSpace" in page:
        cols = section._sectPr.find(W+"cols")
        if cols is None:
            cols = OxmlElement("w:cols")
            section._sectPr.insert_element_before(cols,"w:vAlign","w:titlePg","w:docGrid")
        for key,attr in (("columns","num"),("columnSpace","space"),("columnLine","sep")):
            if key in page:
                cols.set(W+attr,str(int(page[key])))
    if "vertical" in page:
        vertical = section._sectPr.find(W+"vAlign")
        if vertical is None:
            vertical = OxmlElement("w:vAlign")
            section._sectPr.insert_element_before(vertical,"w:titlePg","w:docGrid")
        vertical.set(W+"val",page["vertical"])
    if "linePitch" in page or "grid" in page or "charSpace" in page:
        grid = OxmlElement("w:docGrid")
        if "linePitch" in page:
            grid.set(qn("w:linePitch"),str(page["linePitch"]))
        if "charSpace" in page:
            grid.set(W+"charSpace",str(page["charSpace"]))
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
    from .word_sample_numbering import _create_list
    level = fmt.get("level") or dict(fmt, start=1, align="left")
    return _create_list(doc,{0:level})


def _request_lists(doc, lines, roles, fmt, *, markdown=False):
    """Never change a supplied sequence, e.g. an isolated '三、' or a skipped item."""
    result = {}
    start = 0
    while start < len(lines):
        if roles[start] != "request":
            start += 1
            continue
        end = start
        while end < len(lines) and roles[end] in ("request", "requestNote"):
            end += 1
        items = [i for i in range(start,end) if roles[i]=="request"]
        markers = {}
        native = fmt.get("nativePrefix")
        if native and len(items)!=fmt["items"]:
            start = end
            continue
        for pos,i in enumerate(items,1):
            text = lines[i]
            if markdown:
                text = re.sub(r"\*\*([^*]+)\*\*",r"\1",text.lstrip("> "))
            ordinal = _ordinal(pos,fmt["format"])
            label = fmt["pattern"].replace("%1",ordinal)
            typed = bool(ordinal and text.startswith(label) and text[len(label):].strip()
                         and not (label.endswith((".", "．")) and text[len(label)].isdigit()))
            if not typed and (re.match(r"^[-*•]\s+",lines[i]) or re.match(
                    r"^(?:第|[（(【\[\d①-⑳]|[一二三四五六七八九十百]+(?:[、.．:：)）]|$)|[A-Za-z]+[.、])",_plain(lines[i]))):
                # A conflicting or non-sequential label cancels the group.
                markers.clear()
                break
            if native and pos>native:
                continue
            if not typed and len(items)!=fmt.get("items"):
                markers.clear()
                break
            markers[i] = label if typed else ""
        # A partially typed sequence cannot be safely inferred. Only the
        # learned boundary may separate native and manual numbering.
        if len(set(map(bool,markers.values())))>1:
            markers.clear()
        if markers:
            num_id = _new_numbering(doc,fmt)
            result.update({i:(num_id,marker) for i,marker in markers.items()})
        while end < len(lines) and roles[end] in ("request","requestNote"):
            end += 1
        start = end
    return result


def export_plan(doc, lines, layout, *, excluded=(), markdown=False):
    """Map Markdown line indexes to sample roles before Word styles are assigned."""
    indices = [i for i,s in enumerate(lines) if i not in excluded and s.strip() and not re.fullmatch(r"-{3,}",s.strip())]
    content = [lines[i].strip() for i in indices]
    profile = layout["sample"]
    outlines = [HEADINGS[max(0,len(md[1])-2)] if (md:=re.match(r"^(#{1,10})\s+",line)) else None
                for line in content]
    roles = paragraph_roles(content, layout.get("document_type",""),
                            outlines=outlines if profile.get("version")==3 else None)
    # Some originals start directly with a numbered heading. A document
    # type inside its text is not a reason to discard the explicit level.
    if (profile.get("version")==3 and roles and roles[0]=="title" and "title" not in profile
            and outlines[0] in profile and not content[0].startswith("# ")):
        roles[0] = outlines[0]
    numbers = _request_lists(doc, content, roles, profile["number"], markdown=markdown) if profile.get("number") else {}
    result = {}
    for i,line in enumerate(content):
        role = roles[i]
        if not role or role == "supplement":
            # As in recognition, a case number can precede the document title.
            role = outlines[i] or _hint(line, {}, "", None, i) or "body"
        if profile.get("version")!=3 and role in HEADINGS[2:]:
            role = "heading2" if _plain(line).startswith(("（","(")) else (
                "heading1" if _NUMBER.match(_plain(line)) else "body")
        result[indices[i]] = (role,numbers.get(i))
    return result


def role_style(profile, role):
    if role in profile:
        return profile[role]
    if role in HEADINGS:
        return next((profile[r] for r in reversed(HEADINGS[:HEADINGS.index(role)]) if r in profile),
                    profile["body"])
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


def toc_placeholders(lines, plan, profile):
    """Replace standalone cover markers only when real entries will follow."""
    from .word_sample_toc import _TITLE, _PAGE_SUFFIX
    toc = profile.get("toc")
    if not toc:
        return set()
    levels = HEADINGS[toc["firstLevel"]-1:toc["levels"]]
    indices = list(plan)
    markers = set()
    for offset,i in enumerate(indices):
        role = plan[i][0]
        text = re.sub(r"^#{1,10}\s+", "",lines[i].strip())
        if text.upper()=="[TOC]":
            markers.add(i)
        elif _TITLE.fullmatch(text):
            if offset+1<len(indices) and _PAGE_SUFFIX.search(lines[indices[offset+1]].strip()[-80:]):
                return set()  # A manually maintained contents list is part of the draft.
            if toc.get("title"):
                markers.add(i)
        elif role in HEADINGS or role=="factsHeading":
            if not markers:
                return set()
            if role in levels or role=="factsHeading" and "heading1" in levels:
                return markers
        elif role in ("attachment","review","signature","salutation"):
            return set()
    return set()


def structured_plan(doc, lines, layout, *, tables=False, markdown=False):
    """Use the same boundaries for numbering, paragraph variants and rendering."""
    from .word_sample_notes import fenced_lines
    from .word_sample_variants import plan_variants
    literal = set(fenced_lines(lines))
    grids = {}
    excluded = set(literal)
    if tables:
        from .ai_artifacts import markdown_table
        for i,line in enumerate(lines):
            if i not in excluded and "|" in line:
                rows = markdown_table(lines,i)
                if rows:
                    grids[i] = rows
                    excluded.update(range(i,i+len(rows)+1))
    plan = export_plan(doc,lines,layout,excluded=excluded,markdown=markdown)
    markers = toc_placeholders(lines,plan,layout["sample"])
    for i in markers:
        del plan[i]
    return plan, plan_variants(plan,layout["sample"]), markers, literal, grids


def format_block(p, role, layout, number=None, *, fmt=None):
    """Restore paragraph marks, spacing and native numbering from the measured block."""
    if fmt is None:
        fmt = role_style(layout["sample"],role)
    base = layout["sample"].get("heading1" if role=="factsHeading" else role,{})
    inherited_size = base.get("styleSize",base.get("sz"))
    if role in (*HEADINGS,"factsHeading") and (
            fmt.get("directOutline") or
            (fmt.get("styleSize") and fmt["styleSize"]!=inherited_size) or
            (base.get("firstLineChars") and fmt.get("firstLine") and "firstLineChars" not in fmt)):
        # A heading inferred from numbering can have Normal's font metrics.
        # Keep the outline level directly on the paragraph in that case.
        p.style = None
    if ("styleSize" in fmt and fmt["styleSize"]!=layout["sample"].get("page",{}).get("normalSize")
            and role != "title" and p._p.style is None):
        from docx.enum.style import WD_STYLE_TYPE
        from docx.shared import Pt
        styles = p.part.document.styles
        name = "Stella Paragraph %d" % fmt["styleSize"]
        if name not in styles:
            style = styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
            style.base_style = styles["Normal"]
            style.font.size = Pt(fmt["styleSize"]/2)
        p.style = styles[name]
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
    for _ in range(fmt.get("blankBefore",0)):
        apply_paragraph(p.insert_paragraph_before(), role, layout, fmt=fmt.get("beforeGap",fmt))
    # A fully bold line still takes the selected paragraph style. A marked
    # phrase within ordinary text is intentional inline emphasis.
    runs = p.runs
    emphasis = [r for r in runs if r.bold] if any(r.text.strip() and not r.bold for r in runs) else []
    explicit_style = bool(emphasis) or any(r.underline for r in runs)
    apply_paragraph(p,role,layout,fmt=fmt)
    for run in emphasis:
        run.bold = True
    if "_inline" in fmt and not explicit_style:
        from .word_sample_variants import restore_inline
        restore_inline(p,fmt,role,layout)
    for key, char in (("tailTabs","\t"),("tailSpaces"," ")):
        if fmt.get(key) and not p.text.endswith(char):
            apply_run(p.add_run(char*fmt[key]),fmt,layout,role)
    inline = fmt.get("_inline") or {}
    if inline.get("startBreaks") or inline.get("endBreaks"):
        from docx.oxml import OxmlElement
        visible = [r for r in p.runs if r.text.strip()]
        if visible and not p._p.xpath("./w:r/w:br|./w:r/w:cr"):
            first = visible[0]._r
            for _ in range(inline.get("startBreaks",0)):
                first.insert(int(first.rPr is not None),OxmlElement("w:br"))
            for _ in range(inline.get("endBreaks",0)):
                visible[-1].add_break()
    if role == "review":
        p.paragraph_format.page_break_before = True
    for _ in range(fmt.get("blankAfter",0)):
        blank = p._parent.add_paragraph()
        apply_paragraph(blank,role,layout,fmt=fmt.get("afterGap",fmt))


def apply_paragraph(p, role, layout, *, fmt=None):
    """Restore measured values as direct properties, overriding Word defaults."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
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
    center_title = role=="title" and layout["sample"].get("version")!=3
    prop(ppr, "jc", fmt.get("jc", "center" if center_title else "left"))
    if "textAlignment" in fmt:
        prop(ppr, "textAlignment", fmt["textAlignment"])
    # A measured heading is rendered on top of the gallery style. Its
    # representative may have a hard page break or keep-lines not shared
    # by another occurrence at the same level.
    gallery = "heading1" if role=="factsHeading" else role
    base = layout.get("sample",{}).get(gallery,{}) if p._p.style and gallery in HEADINGS else {}
    for key in P_FLAGS:
        if key in fmt or key=="keepNext" or (key in ("pageBreakBefore","keepLines") and base.get(key)):
            prop(ppr,key,int(fmt.get(key,False)))
    if role in HEADINGS or role=="factsHeading":
        prop(ppr,"outlineLvl",0 if role=="factsHeading" else int(role[-1])-1)
    for key, tag in (("borders","pBdr"),("tabs","tabs"),("fill","shd")):
        if key not in fmt:
            continue
        old = ppr.find(W+tag)
        if old is not None:
            ppr.remove(old)
        root = OxmlElement("w:"+tag)
        ppr.insert_element_before(root,"w:spacing","w:ind","w:jc","w:outlineLvl","w:rPr","w:sectPr")
        if key == "fill":
            root.set(W+"val","clear")
            root.set(W+"fill",fmt[key])
            continue
        entries = fmt[key].items() if key=="borders" else (("tab",t) for t in fmt[key])
        for name, attrs in entries:
            item = OxmlElement("w:"+name)
            for k,v in attrs.items():
                item.set(W+k,str(v))
            root.append(item)
    spacing = ppr.get_or_add_spacing()
    for key in AUTO_SPACING:
        if key in fmt:
            spacing.set(W+key, str(int(fmt[key])))
    for key in SPACING:
        if key in ("before","after") and key not in fmt and key+"Lines" in fmt:
            # A direct zero can override a non-zero line-based distance.
            spacing.attrib.pop(W+key,None)
            continue
        if key in fmt or key in ("before", "after", "line"):
            spacing.set(qn("w:"+key),str(fmt.get(key,240 if key=="line" else 0)))
    spacing.set(qn("w:lineRule"),fmt.get("lineRule","auto"))
    indent = ppr.get_or_add_ind()
    for key in INDENT:
        if key in fmt:
            indent.set(qn("w:"+key),str(fmt[key]))
    if not any(k in fmt for k in ("firstLine", "firstLineChars", "hanging", "hangingChars")):
        indent.set(qn("w:firstLine"),"0")
    # A zero in twips cannot cancel an inherited character-based indent.
    if base.get("firstLineChars") and not fmt.get("firstLine") and not any(
            key in fmt for key in ("firstLineChars", "hanging", "hangingChars")):
        indent.set(qn("w:firstLineChars"),"0")
    # Native numbering uses the paragraph mark's character properties.
    runs = p.runs
    if not runs or ppr.find(W+"numPr") is not None or fmt.get("_inline",{}).get("mark"):
        mark_fmt = fmt.get("_inline",{}).get("mark",fmt)
        mark = ppr.find(W+"rPr")
        if mark is None:
            mark = OxmlElement("w:rPr")
            ppr.insert_element_before(mark,"w:sectPr")
        old = mark.find(W+"rFonts")
        if old is not None:
            mark.remove(old)
        fonts = OxmlElement("w:rFonts")
        mark.append(fonts)
        east = mark_fmt.get("eastAsia",layout[style+"_font"])
        for key in ("eastAsia","ascii","hAnsi"):
            fonts.set(qn("w:"+key),mark_fmt.get(key,east))
        prop(mark,"b",int(mark_fmt.get("b",False)))
        if "tracking" in mark_fmt:
            prop(mark,"spacing",mark_fmt["tracking"])
        prop(mark,"sz",int(mark_fmt.get("sz",2*layout[style+"_size"])))
    ppr[:] = sorted(ppr,key=lambda el:_P_ORDER.get(el.tag,len(_P_ORDER)))
    for run in runs:
        apply_run(run,fmt,layout,role)


def apply_run(run, fmt, layout, role="body"):
    from docx.oxml import OxmlElement
    from docx.shared import Pt, RGBColor
    style = role if role in BASE_ROLES[:4] else "body"
    east = fmt.get("eastAsia",layout[style+"_font"])
    latin = fmt.get("ascii",east)
    run.font.name = latin
    rpr = run._r.get_or_add_rPr()
    rpr.rFonts.set(W+"eastAsia",east)
    rpr.rFonts.set(W+"hAnsi",fmt.get("hAnsi",latin))
    if "hint" in fmt:
        rpr.rFonts.set(W+"hint",fmt["hint"])
    if "cs" in fmt:
        rpr.rFonts.set(W+"cs",fmt["cs"])
    if "locale" in fmt or "eastLocale" in fmt or "bidiLocale" in fmt:
        lang = rpr.find(W+"lang")
        if lang is None:
            lang = OxmlElement("w:lang")
            rpr.append(lang)
        for name, attr in (("locale","val"),("eastLocale","eastAsia"),("bidiLocale","bidi")):
            if name in fmt:
                lang.set(W+attr,fmt[name])
    run.font.size = Pt(fmt["sz"]/2 if "sz" in fmt else layout[style+"_size"])
    run.bold = fmt.get("b",layout.get(style+"_bold",False)) or bool(run.bold and role=="body")
    run.italic = fmt.get("i", False)
    run.font.color.rgb = RGBColor.from_string(fmt.get("color","000000"))
    for name,tag in (("tracking","spacing"),("scale","w"),("underline","u"),("highlight","highlight"),
                     ("kern","kern"), ("position","position"), ("vertAlign","vertAlign"), ("szCs","szCs"),
                     ("bCs","bCs"),("iCs","iCs"),("caps","caps"),("smallCaps","smallCaps"),
                     ("strike","strike"),("dstrike","dstrike")):
        if name in ("strike","dstrike") and not layout.get("_resources"):
            # A template deletion is not an instruction to strike new words.
            continue
        if name in fmt:
            prop = rpr.find(W+tag)
            if prop is None:
                prop = OxmlElement("w:"+tag)
                rpr.append(prop)
            prop.set(W+"val",str(int(fmt[name]) if type(fmt[name]) is bool else fmt[name]))


def _heading_styles(doc, layout):
    """Keep the editable Word style gallery in sync with the rendered headings."""
    from docx.oxml import OxmlElement
    from docx.text.paragraph import Paragraph
    for role in ("title", *HEADINGS):
        if role not in layout["sample"]:
            continue
        profile_style = layout["sample"][role]
        style = doc.styles["Title" if role=="title" else "Heading "+role[-1]]
        p = Paragraph(OxmlElement("w:p"), doc._body)
        run = p.add_run()
        apply_paragraph(p,role,layout)
        for props in (p._p.pPr,run._r.rPr):
            old = style.element.find(props.tag)
            if old is not None:
                style.element.remove(old)
            style.element.append(props)
        if "styleSize" in profile_style:
            from docx.shared import Pt
            style.font.size = Pt(profile_style["styleSize"]/2)


def finish_document(doc, layout, blocks, logo=None, *, existing=False, heading_label=None, toc_index=None):
    """Only the new headings can supply text for a contents entry."""
    from .word_sample_sections import restore_sections
    profile = layout["sample"]
    if not existing:
        from .word_sample_numbering import apply_body_lists
        apply_body_lists(doc,blocks,profile)
        _heading_styles(doc,layout)
        for paragraph,role in blocks:
            if role=="title" and "title" in profile:
                paragraph.style = "Title"
    resources = layout.get("_resources") if not existing else None
    same = False
    if resources:
        from .word_sample_resources import bind
        same = bind(doc, layout, blocks)
        if not same:
            # Only a fresh render from a saved sample reaches this branch.
            # Its run and gallery properties come from the template, never
            # from a native draft with the author's own revision markup.
            for root in (doc._element.body, doc.styles.element):
                for node in list(root.iter(W+"strike",W+"dstrike")):
                    node.getparent().remove(node)
        if resources.get("artwork") and not layout.get("use_stella_logo"):
            logo = None
    headings = [(p,1 if role=="factsHeading" else int(role[-1])) for p,role in blocks
                if role in HEADINGS or role=="factsHeading"]
    positions = [(p._element,role) for p,role in blocks]
    prefixes = {}
    if headings and profile.get("headingNumbers") and not existing:
        from .word_sample_numbering import apply_numbering
        prefixes = apply_numbering(doc,headings,layout)
    if headings and profile.get("toc"):
        from .word_sample_toc import apply_toc, toc_anchor
        from .word_sample_resources import layout_signature
        unchanged = same and resources.get("format") == layout_signature(layout)
        learned_anchor = toc_anchor(profile["toc"], positions)
        anchor = toc_index if toc_index is not None and 0<=toc_index<len(positions) else learned_anchor
        added = apply_toc(doc,layout,headings,positions[anchor][0],prefixes,refresh=not existing,
                          heading_label=heading_label,
                          cached_pages=resources.get("pages") if unchanged and anchor == learned_anchor else None)
        if added:
            positions.insert(anchor,(added[0]._p,"toc"))
    gap_targets = {}
    if not existing:
        from .word_sample_gaps import restore_gaps
        gap_targets = restore_gaps(doc,positions,layout)
    if existing and (len(doc.sections)>1 or doc._element.xpath(".//w:headerReference|.//w:footerReference")):
        # The draft may already contain its own case-specific running heads.
        apply_page(doc,doc.sections[0],profile)
    else:
        pages = restore_sections(doc, positions, layout, logo, gap_targets)
        if resources and resources.get("artwork"):
            from .word_sample_artwork import apply
            apply(doc, resources["artwork"], same_content=same, layout=layout, pages=pages)
