"""Editable pleadings. Preserve the original OOXML package on targeted revisions."""
from __future__ import annotations

from copy import deepcopy
import hashlib
from io import BytesIO
from pathlib import Path
import re
from zipfile import ZipFile, BadZipFile

from docx import Document
from docx.shared import Cm, Pt
from fastapi import HTTPException
from lxml import etree as ET

from . import word_sample
from .workbuddy_tasks import _check

W = word_sample.W
DOCS = {
    "complaint": "民事起诉状", "arbitration": "仲裁申请书", "appeal": "民事上诉状",
    "retrial": "再审申请书", "defence": "民事答辩状", "arb_defence": "仲裁答辩状",
    "response": "二审答辩状", "jurisdiction": "管辖权异议申请书",
    "agreement": "确认仲裁协议效力申请书", "challenge": "质证意见", "hearing": "庭审提纲",
    "brief": "代理词", "counterclaim": "民事反诉状", "arb_counter": "仲裁反请求申请书",
    "list": "我方证据清单", "folder": "证据合集", "custom": "其他文书",
}
FORBIDDEN = re.compile(r'[\x00-\x1f\\/:*?"<>|]')
TOKEN = re.compile(r'\[\[(E[1-9][0-9]{0,4})\]\]')


def label(value, limit=100):
    _check(isinstance(value, str) and value.strip() and not FORBIDDEN.search(value)
           and not value.strip().endswith(".") and not re.match(r"^(CON|NUL|PRN|AUX|COM\d|LPT\d)(?:\.|$)",value.strip(),re.I)
           and len(value.strip().encode()) <= limit * 2,
           "请核对文书或证据名称，不能包含路径或特殊字符。")
    return value.strip()


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def checked_package(blob, parts=None):
    """Read XML only. Do not load remote relationships, linked files, or executable content."""
    try:
        with ZipFile(BytesIO(blob)) as z:
            names = z.namelist()
            _check("word/document.xml" in names and "[Content_Types].xml" in names and len(set(names)) == len(names) and
                   sum(i.file_size for i in z.infolist()) <= 128 * 1024 ** 2, "请使用有效的 DOCX 文档。")
            _check(not any(i.lower().endswith("vbaproject.bin") or "/embeddings/" in i for i in names),
                   "文书含有宏或嵌入对象，请先另存为普通 DOCX。")
            texts, media = [], set()
            for name in names:
                if name.endswith(".rels"):
                    tree = ET.fromstring(z.read(name), parser=ET.XMLParser(resolve_entities=False, no_network=True))
                    _check(all(node.get("TargetMode") != "External" or node.get("Type", "").endswith("/hyperlink")
                               for node in tree), "文书含外部文件引用，请移除链接对象。")
                if name.startswith("word/media/"):
                    media.add(hashlib.sha256(z.read(name)).digest())
                if name.startswith(("word/", "docProps/")) and name.endswith(".xml"):
                    tree = ET.fromstring(z.read(name), parser=ET.XMLParser(resolve_entities=False, no_network=True))
                    if name=="word/document.xml":
                        _check(tree.tag==W+"document" and bool(_text(tree).strip()), "文书缺少可编辑正文。")
                        fields = "".join(t.text or "" for t in tree.iter(W+"instrText"))
                        _check(not re.search(r"\b(DDEAUTO|DDE|INCLUDETEXT|INCLUDEPICTURE|LINK)\b",fields,re.I),
                               "文书包含外部加载域，请转成普通正文。")
                    if parts is not None:
                        areas = {"document":"正文","comments":"批注","header":"页眉","footer":"页脚",
                                 "footnotes":"脚注","endnotes":"尾注","core":"文档属性","custom":"文档属性"}
                        location = areas.get(re.sub(r"\d+$","",Path(name).stem))
                        if location:
                            lines = [_text(p) for p in tree.iter(W+"p")]
                            value = "\n".join(re.sub(r"\s+","",s) for s in (lines or list(tree.itertext())))
                            parts[location] = (parts.get(location,"")+"\n"+value).strip()
                            deleted = "".join(t.text or "" for t in tree.iter(W+"delText"))
                            if deleted:
                                parts["修订"] = parts.get("修订","")+re.sub(r"\s+","",deleted)+"\n"
                            hidden = [_text(r) for r in tree.iter(W+"r") if any(
                                flag.get(W+"val","1") not in ("false","off","0")
                                for flag in r.findall(W+"rPr/"+W+"vanish")+r.findall(W+"rPr/"+W+"webHidden"))]
                            if hidden:
                                parts["隐藏文字"] = parts.get("隐藏文字","")+"\n".join(hidden)+"\n"
                    texts.append("".join(tree.itertext()))
            return "\n".join(texts), media
    except (BadZipFile, ET.XMLSyntaxError, KeyError, ValueError, RuntimeError, OSError):
        raise HTTPException(422, "无法读取 Word 文档，请检查文件是否损坏或加密。") from None


def _role(text, index, hint):
    # A complete conclusion with a final period can still be a pleading heading.
    if hint:
        return hint
    if index < 4 and re.match(r"^(?:案号[：:]|[（(]\d{4}[）)].{1,25}号$)",text):
        return "caseNumber"
    if re.match(r"^[一二三四五六七八九十]+、",text):
        return "heading1"
    if re.match(r"^[（(][一二三四五六七八九十]+[）)]",text):
        return "heading2"
    return "body"


def style_profile(blob):
    """Measure representative styles by role, keeping sample content local."""
    lines = []
    groups, sequence, _, warnings, page, dimensions, margins, extra = word_sample.inspect_sample(
        blob, measured_lines=lines)
    _check(groups, "范本缺少正文，无法提取版式。")
    weights = {}
    for i,(line,gid) in enumerate(zip(lines,sequence)):
        role = _role(line,i,groups[gid]["hint"])
        counts = weights.setdefault(role,{})
        counts[gid] = counts.get(gid,0)+len(line)
    styles = {role:groups[max(counts,key=counts.get)]["format"] for role,counts in weights.items()}
    styles.setdefault("body", max(groups, key=lambda row: row["chars"])["format"])
    styles.update(extra, page=page)
    profile = word_sample.validated(styles)
    if "caseNumber" in styles:
        profile["caseNumber"] = word_sample.validated({"body":styles["caseNumber"]})["body"]
    return layout_parameters(profile,margins,dimensions), warnings


def layout_parameters(profile,margins,dimensions):
    layout = dict(sample=profile, margins_cm=margins, page_size_cm=dimensions)
    for role in word_sample.ROLES[:4]:
        fmt = profile.get(role,profile["body"])
        layout[role+"_font"] = fmt.get("eastAsia") or fmt.get("ascii") or "宋体"
        layout[role+"_size"] = fmt.get("sz",22)/2
    return layout


def compare_layout(original, result, title, issues, expected=None, combined=False):
    try:
        if expected is None:
            expected, _ = style_profile(original)
        actual, _ = style_profile(result)
        for field,name in (("margins_cm","页边距"),("page_size_cm","纸张大小")):
            if any(abs(a-b)>.01 for a,b in zip(expected[field],actual[field])):
                issues.append(title+"的"+name+"与参考版式不同。")
        page = expected["sample"]["page"]
        other_page = actual["sample"]["page"]
        if any(page.get(k)!=other_page.get(k) for k in ("header","footer")):
            issues.append(title+"的页眉页脚位置与参考版式不同。")
        if page.get("useLogo") and not other_page.get("useLogo"):
            issues.append(title+"缺少图形页眉，请确认本案应使用的抬头。")
        elif page.get("useLogo") and page.get("logoWidth")!=other_page.get("logoWidth"):
            issues.append(title+"的页眉图形宽度与参考版式不同。")
        if page.get("footerNumber")=="plain" and other_page.get("footerNumber")=="none":
            issues.append(title+"未找到自动页码。")
        labels = {"eastAsia":"字体","ascii":"西文字体","sz":"字号","line":"行距","lineRule":"行距类型",
                  "before":"段前","after":"段后","beforeLines":"段前","afterLines":"段后",
                  "firstLine":"缩进","firstLineChars":"缩进","jc":"对齐","b":"加粗"}
        for role,name in (("body","正文"),("title","标题"),
                          *((role,str(i)+" 级标题") for i,role in enumerate(word_sample.HEADINGS,1)),
                          ("caseNumber","案号"),("party","当事人"),("signature","落款"),("representative","签署栏"),("date","日期")):
            fmt = expected["sample"].get(role,{})
            other = actual["sample"].get(role,{})
            if not other:
                continue  # A different pleading may need different sections.
            diff = dict.fromkeys(desc for key,desc in labels.items() if key in fmt and fmt[key]!=other.get(key))
            if diff:
                issues.append(title+"的"+name+"与参考版式不同，请复核"+"、".join(diff)+"。")
        if not combined:
            left, right = Document(BytesIO(original)), Document(BytesIO(result))
            if len(left.sections)!=len(right.sections):
                issues.append(title+"与范本分节不同，请核对附表与分页。")
            if _text(left.sections[0].header._element).strip()!=_text(right.sections[0].header._element).strip():
                issues.append(title+"的文字页眉与范本不同，请确认本案抬头。")
            if page.get("useLogo") and other_page.get("useLogo") and _header_image(left)!=_header_image(right):
                issues.append(title+"的页眉图形不同，请确认本案抬头。")
    except (HTTPException,ValueError,KeyError,TypeError,IndexError):
        issues.append(title+"的版式无法自动核实，请在 Word 中核对。")


def blank(layout=None):
    doc = Document()
    if layout:
        sec = doc.sections[0]
        sec.page_width, sec.page_height = map(Cm,layout["page_size_cm"])
        for key, value in zip(("top","bottom","left","right"),layout["margins_cm"]):
            setattr(sec, key + "_margin", Cm(value))
        if layout["sample"].get("version")!=3:
            word_sample.apply_page(doc, sec, layout["sample"])
        else:
            word_sample.apply_document_defaults(doc, layout["sample"].get("page",{}))
    return doc


def paragraph(doc, text, role, layout):
    p = doc.add_paragraph()
    run = p.add_run(text)
    if layout:
        word_sample.apply_paragraph(p, role, layout)
    elif role == "title":
        run.font.size = Pt(18)
        run.bold = True
        p.alignment = 1
    elif role.startswith("heading"):
        run.bold = True
    else:
        p.paragraph_format.first_line_indent = Pt(28)
        p.paragraph_format.line_spacing = 1.5
        run.font.size = Pt(14)
    return p


def _heading_label(text):
    # Evidence anchors belong to the original paragraph, never the TOC cache.
    return TOKEN.sub("",text)


def from_text(text, title, destination, layout=None):
    from .word_review_comments import ReviewComments, separate_review_notices

    _check(isinstance(text, str) and text.strip(), title + "缺少正文。")
    text, notices = separate_review_notices(text)
    doc = blank(layout)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    heading = paragraph(doc, title, "title", layout)
    comments = ReviewComments(doc)
    for notice in notices:
        comments.add(heading._p, notice)
    if lines and lines[0].lstrip("# ") == title:
        lines.pop(0)
    _check(lines, title + "只有标题。")
    if layout and layout["sample"].get("version")==3:
        blocks = [(heading,"title")]
        content = ["# "+title,*lines]
        plan,variants,markers,literal,_ = word_sample.structured_plan(doc,content,layout)
        toc_index = None
        for i,line in enumerate(lines,1):
            if i in markers:
                if toc_index is None:
                    toc_index = len(blocks)
                continue
            if i in literal:
                p = doc.add_paragraph(line)
                word_sample.format_block(p,"body",layout)
                blocks.append((p,"literal"))
                continue
            role,number = plan.get(i,("body",None))
            if role=="body":
                role = _role(line,i,"")
            value = re.sub(r"^#{1,10}\s+", "",line)
            p = doc.add_paragraph(re.sub(r"<br\s*/?>", "\n",value,flags=re.I))
            if role in word_sample.HEADINGS or role=="factsHeading":
                p.style = "Heading "+("1" if role=="factsHeading" else role[-1])
            word_sample.format_block(p,role,layout,number,fmt=variants.get(i) if role!="caseNumber" else None)
            blocks.append((p,role))
        word_sample.finish_document(doc,layout,blocks,heading_label=_heading_label,toc_index=toc_index)
    else:
        for line in lines:
            role = "heading1" if re.match(r"^(?:#+\s|[一二三四五六七八九十]+、)", line) else (
                "heading2" if re.match(r"^（[一二三四五六七八九十]+）", line) else "body")
            paragraph(doc, line.lstrip("# "), role, layout)
    comments.apply()
    doc.save(destination)


def make_list(path, title, rows, layout=None):
    doc = blank(layout)
    heading = paragraph(doc, title, "title", layout)
    table = doc.add_table(rows=1, cols=3)
    table.style = "Table Grid"
    for cell, name in zip(table.rows[0].cells, ("序号", "证据名称", "证明目的")):
        cell.text = name
    for n, item in enumerate(rows, 1):
        for cell, value in zip(table.add_row().cells, (str(n).zfill(2), item["name"], item["purpose"])):
            cell.text = value
    from .word_sample_table import restore_table, select_table
    shape = select_table((layout or {}).get("sample",{}),0,table.rows)
    if shape:
        restore_table(table,shape,[[c.text for c in r.cells] for r in table.rows],layout)
    if layout and layout["sample"].get("version")==3:
        word_sample.finish_document(doc,layout,[(heading,"title"),(table,"table")])
    doc.save(path)


def _body(path):
    with ZipFile(path) as archive:
        return ET.fromstring(archive.read("word/document.xml"), parser=ET.XMLParser(resolve_entities=False, no_network=True))


def _write_body(path, tree):
    data = ET.tostring(tree, encoding="UTF-8", xml_declaration=True, standalone=True)
    staging = path.with_suffix(".writing")
    with ZipFile(path) as src, ZipFile(staging, "w") as out:
        for part in src.infolist():
            out.writestr(part, data if part.filename == "word/document.xml" else src.read(part))
    staging.replace(path)


def _text(node):
    return "".join(t.text or "" for t in node.iter(W + "t"))


def _set(node, text):
    runs = list(node.iter(W + "t"))
    if not runs:
        raise HTTPException(409, "清单表格结构已变更，请重新关联最新稿。")
    runs[0].text = text
    for run in runs[1:]:
        run.text = ""


def _ordered_rows(tree, rows):
    for table in tree.iter(W + "tbl"):
        lines = table.findall(W + "tr")
        if len(lines) != len(rows) + 1:
            continue
        heading=[re.sub(r"\s","",_text(cell)) for cell in lines[0].findall(W+"tc")]
        def column(names,default):
            return next((i for i,v in enumerate(heading) if v in names),default)
        number=column(("序号","编号","证据编号","证据序号"),0)
        name=column(("名称","证据名称","材料名称","证据材料"),1)
        purpose=column(("证明目的","证明事项","证明内容","待证事实","证明对象"),2)
        cells = [row.findall(W + "tc") for row in lines[1:]]
        if len({number,name,purpose})==3 and all(len(cols)>max(number,name,purpose)
               and re.sub(r"^证据\s*","",_text(cols[number]).strip()).lstrip("0")==str(i)
               and _text(cols[name]).strip()==item["name"] and _text(cols[purpose]).strip()
               for i,(cols,item) in enumerate(zip(cells,rows),1)):
            return table, lines[1:], (number,name,purpose)
    raise HTTPException(409, "清单中的证据序号、名称或行数与证据合集不一致，请核对清单。")


def reorder_list(path, before, after):
    """Retain the lawyer's proof text, revisions and row formatting."""
    tree = _body(path)
    table, lines, (number,name,purpose) = _ordered_rows(tree, before)
    original = {item["id"]: row for item, row in zip(before, lines)}
    for row in lines:
        table.remove(row)
    for n, item in enumerate(after, 1):
        row = original.get(item["id"])
        if row is None:
            _check(bool(lines), "缺少可参照的清单行。")
            row = deepcopy(lines[-1])
            cells = row.findall(W + "tc")
            for cell in cells:
                for child in list(cell):
                    if child.tag != W + "tcPr":
                        cell.remove(child)
                ET.SubElement(ET.SubElement(ET.SubElement(cell, W+"p"), W+"r"), W+"t")
            _set(cells[name], item["name"])
            _set(cells[purpose], item["purpose"])
        else:
            item["purpose"] = _text(row.findall(W+"tc")[purpose]).strip()
        cell=row.findall(W+"tc")[number]
        if row is not original.get(item["id"]) or not re.fullmatch(r"(?:证据\s*)?0*"+str(n), _text(cell).strip()):
            _check(not any(t.tag in (W+"ins",W+"del",W+"fldChar") for t in cell.iter()),
                   "证据编号含未接受修订或域，请先复核该列。",409)
            _set(cell, ("证据" if _text(cell).startswith("证据") else "") + str(n).zfill(2))
        table.append(row)
    _write_body(path, tree)


def verify_list(path, items):
    _, lines, (_,_,purpose) = _ordered_rows(_body(path), items)
    for row,item in zip(lines,items):
        item["purpose"]=_text(row.findall(W+"tc")[purpose]).strip()


def _paragraphs(tree):
    for p in tree.iter(W + "p"):
        runs = list(p.iter(W + "t"))
        if runs:
            yield p, runs, "".join(t.text or "" for t in runs)


def _replace(runs, start, end, value):
    offsets, pos = [], 0
    for run in runs:
        length = len(run.text or "")
        if start==end and pos<=start<=pos+length:
            run.text = (run.text or "")[:start-pos] + value + (run.text or "")[start-pos:]
            return
        if pos < end and pos + length > start:
            offsets.append((run, max(start-pos, 0), min(end-pos, length)))
        pos += length
    for i, (run, a, b) in enumerate(offsets):
        run.text = run.text[:a] + (value if not i else "") + run.text[b:]


def _drop_citation_joins(text, operations):
    """Remove a dangling separator only between two managed evidence references."""
    joins = re.compile(r'[ \t]*(?:[、,，]|以及|及|和|与)[ \t]*')
    for i, (a, b, replacement, key) in enumerate(operations):
        if key is not False:
            continue
        # Never reassign a removed citation's number to another exhibit.
        # Once an earlier reference survives, consume preceding separators,
        # including for successive removals at the end of a list.
        if i and operations[i-1][3] is not None and joins.fullmatch(text[operations[i-1][1]:a]):
            a = operations[i-1][1]
        elif i + 1 < len(operations) and operations[i+1][3] is not None and joins.fullmatch(text[b:operations[i+1][0]]):
            b = operations[i+1][0]
        operations[i] = a, b, replacement, key


def references(path, rows, issues, *, before=None, anchors=None, changes=()):
    """Bind only declared citations. Never search/replace bare numbers or quoted opponent labels."""
    tree = _body(path)
    paragraphs = list(_paragraphs(tree))
    targets = {row["id"]: i for i, row in enumerate(rows, 1)}
    edits = {}
    for change in changes:
        source = change["old"]
        hits = [(i, text.index(source)) for i, (_, _, text) in enumerate(paragraphs) if source in text]
        # count() misses overlapping positions, e.g. 000 in 10000.
        _check(source and len(hits) == 1 and paragraphs[hits[0][0]][2].rfind(source) == hits[0][1],
               "底稿已变化或原文不唯一，请核对后再采用。", 409)
        i, a = hits[0]
        # Keep the unaffected runs (including a numbered reference) when a lawyer
        # approves a change to just the amount or a phrase within a longer sentence.
        target = change["new"]
        left, right = 0, 0
        while left<min(len(source),len(target)) and source[left]==target[left]:
            left += 1
        while right<min(len(source),len(target))-left and source[-right-1]==target[-right-1]:
            right += 1
        edits.setdefault(i, []).append((a+left, a+len(source)-right, target[left:len(target)-right], None))
    if before is not None:
        for ref in anchors or ():
            matching = [i for i, (_, _, text) in enumerate(paragraphs) if text == ref["context"]]
            if len(matching) != 1:
                issues.append(path.stem + "中有手改或重复段落，请核实引用「" + ref["context"][:100] + "」。")
                continue
            i = matching[0]
            key = ref["id"]
            start = ref["offset"]
            if key not in targets:
                issues.append(path.stem + "原引文失去依据，请核实「" + ref["context"][:100] + "」。")
                # The review panel records the affected clause. No warning
                # or stale evidence number belongs in the revised pleading.
                edits.setdefault(i, []).append((start, start+ref["length"], "", False))
            else:
                replacement = "我方证据" + str(targets[key])
                edits.setdefault(i, []).append((start, start+ref["length"], replacement, key))
    else:
        for i, (_, _, text) in enumerate(paragraphs):
            for token in TOKEN.finditer(text):
                key = token[1]
                _check(key in targets, "正文引用了清单里不存在的证据 " + key)
                edits.setdefault(i, []).append((*token.span(), "我方证据" + str(targets[key]), key))
    result, touched = [], False
    for i, (para, runs, text) in enumerate(paragraphs):
        operations = sorted(edits.get(i, []), key=lambda v:v[0])
        if not operations:
            continue
        if any(node.tag in (W+"ins", W+"del", W+"fldChar") for node in para.iter()):
            _check(not changes and before is not None, "请先处理引用或拟修改段落中的 Word 修订或域。",409)
            issues.append(path.stem + "存在未接受修订或域，请核实「" + text[:100] + "」。")
            continue
        _check(all(a[1] <= b[0] for a, b in zip(operations, operations[1:])), "建议与证据引用重叠，请分开处理。", 409)
        _drop_citation_joins(text, operations)
        for a, b, new, _ in reversed(operations):
            if text[a:b] != new:
                _replace(runs, a, b, new)
                touched = True
        delta = 0
        for a, b, new, key in operations:
            if key:
                result.append(dict(id=key, offset=a+delta, length=len(new), context=_text(para)))
            delta += len(new)-(b-a)
    if touched:
        _write_body(path, tree)
    return result
def _header_image(doc):
    """Only the sole, embedded banner in a plain header. Never import a header part or its relationships."""
    header = doc.sections[0].header
    root = header._element
    images = list(root.iter(word_sample.A+"blip"))
    if len(images)!=1 or _text(root).strip() or len(header.paragraphs)!=1 or header.tables:
        return None
    rid = images[0].get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed")
    rel = header.part.rels.get(rid)
    if rel and not rel.is_external and rel.reltype.endswith("/image") and rel.target_part.content_type in ("image/png","image/jpeg"):
        return rel.target_part.blob


def _restore_furniture(source, doc, page, issues, title):
    from .word_sample_furniture import reserved_letterhead
    from docx.oxml import OxmlElement
    from docx.shared import Twips
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    def empty(area, spacer=None):
        return len(area.paragraphs)==1 and not area.tables and not _text(area._element).strip() and not any(
            node is not spacer and node.tag in (W+"drawing",W+"pict",W+"instrText",W+"fldSimple",W+"object")
            for node in area._element.iter())

    section = doc.sections[0]
    header = section.header
    spacer = reserved_letterhead(header)
    if empty(header,spacer) and not section.different_first_page_header_footer:
        image = _header_image(source)
        old = source.sections[0].header
        caption = _text(old._element).strip()
        # Rebuild simple firm letterheads only. Fields, addresses, signatures and case text stay behind.
        if image and page.get("logoWidth") and len(image)<=2*1024**2:
            from PIL import Image
            with Image.open(BytesIO(image)) as pic:
                if pic.width>=2*pic.height and pic.width*pic.height<=8000000:
                    p = header.paragraphs[0]
                    if spacer is not None:
                        spacer.getparent().remove(spacer)
                    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    p.add_run().add_picture(BytesIO(image),width=Twips(page["logoWidth"]))
        elif len(old.paragraphs)==1 and not old.tables and re.fullmatch(
                r"[\u4e00-\u9fff（）()]{2,32}律师事务所",caption) and not any(
                n.tag in (W+"instrText",W+"fldSimple",W+"drawing",W+"pict",W+"vanish") for n in old._element.iter()):
            p = header.paragraphs[0]
            p.alignment = old.paragraphs[0].alignment
            run = p.add_run(caption)
            runs = old.paragraphs[0].runs
            if runs:
                run.font.size,run.bold = runs[0].font.size,runs[0].bold
                run.font.name = runs[0].font.name
            issues.append(title+"已按范本补入律所抬头，请确认适用于本案。")
    if page.get("footerNumber")=="plain" and empty(section.footer):
        p = section.footer.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        field = OxmlElement("w:fldSimple")
        field.set(W+"instr"," PAGE ")
        p._p.append(field)


def _native_heading(p):
    level = word_sample._val(p._p.find(W+"pPr"),"outlineLvl")
    style = p.style
    for _ in range(24):
        if style is None:
            break
        level = level or word_sample._val(style.element.find(W+"pPr"),"outlineLvl")
        hint = word_sample._heading_style(style.name or "",level)
        if hint:
            return hint
        style = style.base_style
    return word_sample._heading_style("",level)


def _format_native(doc, layout, title):
    profile = layout["sample"]
    # Don't format the cached results of a draft's existing TOC as body text.
    from .word_sample_toc import _fields
    children = list(doc._element.body)
    excluded = {p for start,end,_ in _fields(children) for p in children[start:end+1]}
    paragraphs = [p for p in doc.paragraphs if p._p not in excluded and p.text.strip()]
    lines = [p.text.strip() for p in paragraphs]
    roles = word_sample.paragraph_roles(lines,title,outlines=[_native_heading(p) for p in paragraphs])
    blocks = []
    for i,(p,hint) in enumerate(zip(paragraphs,roles)):
        role = _role(lines[i],i,hint or word_sample._hint(lines[i],{},"",None,i))
        blocks.append((p,role))
        if role not in profile and role!="representative":
            continue
        if p._p.find(W+"pPr/"+W+"numPr") is not None:
            continue  # preserve native numbering and its paragraph mark
        for key in ("spacing","ind"):
            old = p._p.find(W+"pPr/"+W+key)
            if old is not None:
                old.getparent().remove(old)
        word_sample.apply_paragraph(p,role,layout)
    return blocks


def apply_layout(path, original, layout, title, issues, *, from_text=False):
    """Apply only measured formatting to this draft, before recording its evidence anchors."""
    try:
        doc = Document(path)
        source = Document(BytesIO(original))
        profile = layout["sample"]
        sec = doc.sections[0]
        sec.page_width,sec.page_height = map(Cm,layout["page_size_cm"])
        for edge,cm in zip(("top","bottom","left","right"),layout["margins_cm"]):
            setattr(sec,edge+"_margin",Cm(cm))
        # Generated files already carry the selected layout. A second pass
        # would misclassify TOC entries, evidence tokens and numbered headings.
        if profile.get("version")!=3:
            _format_native(doc,layout,title)
            word_sample.apply_page(doc,sec,profile)
        elif not from_text:
            blocks = _format_native(doc,layout,title)
            word_sample.finish_document(doc,layout,blocks,existing=True,heading_label=_heading_label)
        _restore_furniture(source,doc,profile["page"],issues,title)
        result = BytesIO()
        doc.save(result)
        checked_package(result.getvalue())
    except (ValueError,KeyError,TypeError,IndexError,HTTPException,OSError,ET.XMLSyntaxError):
        issues.append(title+"无法完整套用版式，已保留原稿，请在 Word 中核对。")
        return
    path.write_bytes(result.getvalue())
