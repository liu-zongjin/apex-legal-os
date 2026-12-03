"""Offline reading preview for the generated engagement contract."""
from __future__ import annotations

import base64
import re
from collections.abc import Iterable
from html import escape
from itertools import zip_longest
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from docx.text.run import Run

MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
VML_IMAGE = "{urn:schemas-microsoft-com:vml}imagedata"
NUMBERED_HEADING = re.compile(r"^(?:第[一二三四五六七八九十百〇\d]+条|[（(][一二三四五六七八九十百〇\d]+[）)]|[一二三四五六七八九十百〇\d]+[、.．])")
FEE_HEADING = re.compile(
    r"^(?:律师(?:代理|服务)?费(?:用)?|代理费|收费|费用)"
    r"(?:收款方案(?:[、与及和](?:账号|账户)(?:及发票)?)?|条款|标准|方案|方式|[及与和](?:支付|付款)方式)?(?:$|[：:])"
)
SECTION_LABELS = {
    "cover": ("委托代理合同",), "case": ("甲方：", "甲方(", "甲方（", "委托人："),
    "client-contact": ("送达地址", "联系地址", "电子邮箱", "联系人", "联系电话"),
    "client-id": ("统一社会信用代码", "公民身份号码", "身份证件号码", "证件号码"),
    "client-representative": ("法定代表人",),
    "client-representative-title": ("法定代表人职务",),
    "client-email": ("电子邮箱", "电子邮件", "邮箱"),
    "client-contact-name": ("联系人", "联络人", "甲方指定"),
    "client-phone": ("联系电话", "联系方式", "电话"),
    "case-number": ("案号", "案件编号"),
    "background": ("甲方因", "合同订立背景"),
    "matter": ("委托代理事项", "委托事项", "代理事项"),
    "matter-scope": ("具体委托代理事项", "具体委托事项", "具体代理事项", "代理范围"),
    "matter-court": ("受理机关", "审判／仲裁机构", "审判/仲裁机构", "审理机构"),
    "matter-subject": ("涉及标的", "争议标的", "案件标的"),
    "authority": ("委托代理权限", "代理权限"),
    "lawyer": ("代理律师", "承办律师", "指派律师", "受委托人"),
    "fee": (), "sign": ("代表律师", "签署日期", "签订日期", "甲方（签字", "签约日期"),
}
SECTION_FIELDS = {
    "case": "client.name", "client-contact": "client.address", "client-id": "client.identity_code",
    "client-representative": "client.legal_representative",
    "client-representative-title": "client.legal_representative_title",
    "client-email": "client.email", "client-contact-name": "client.contact_person", "client-phone": "client.phone",
    "case-number": "case.number", "background": "engagement.background_matter",
    "matter-scope": "engagement.scope",
    "matter-court": "case.court", "matter-subject": "case.subject_amount",
    "authority": "engagement.authority_lines", "lawyer": "engagement.lawyers",
    "fee": "engagement.fee_clause", "sign": "engagement.sign_date",
}
INLINE_LABEL_FIELDS = frozenset({
    "case-number", "client-id", "client-representative", "client-representative-title",
    "client-email", "client-contact-name", "client-phone",
})
LAWYER_APPOINTMENT = re.compile(r"^(?:乙方|本所|兹)(?:委派|指派|安排|指定)")


def contract_preview_anchors(rows: Iterable[str], values: dict[str, str]) -> dict[str, int]:
    """Select the first strongest match across the full document, even when text repeats."""
    def compact(text: str) -> str:
        return re.sub(r"\s+", "", text)

    clues = {name: compact(values.get(key, "").split("\n", 1)[0])[:18]
             for name, key in SECTION_FIELDS.items()}
    lawyer_name = re.split(r"[、，,]", clues["lawyer"], maxsplit=1)[0]
    selected_fee = compact(values.get("fee.anchor", "").split("\n", 1)[0])[:18]
    best: dict[str, tuple[int, int]] = {}
    for index, line in enumerate(rows):
        text = compact(line)
        caption = NUMBERED_HEADING.sub("", text, count=1)
        for name, labels in SECTION_LABELS.items():
            clue = clues.get(name, "")
            rank = 1 if len(clue) >= 2 and clue in text else 0
            if name in INLINE_LABEL_FIELDS and any(label + colon in caption for label in labels for colon in "：:"):
                rank = 2
            if caption.startswith(labels):
                rank = 3
            if name == "lawyer" and LAWYER_APPOINTMENT.match(caption):
                rank = 6 if lawyer_name and lawyer_name in caption else 4
            elif name == "lawyer" and lawyer_name and any(
                caption.startswith((label + "：", label + ":")) for label in labels
            ) and lawyer_name in caption:
                rank = 5
            if name == "fee":
                if len(selected_fee) >= 2 and text.startswith(selected_fee):
                    rank = 4
                elif caption.startswith("律师代理费收款方案"):
                    rank = 3
                elif rank:
                    rank = 2
                elif FEE_HEADING.match(caption):
                    rank = 1
            if rank > best.get(name, (0, 0))[0]:
                best[name] = rank, index
    if (best.get("client-representative-title", (0, 0))[0] < 2
            and best.get("client-representative", (0, 0))[0] >= 2):
        best["client-representative-title"] = best["client-representative"]
    return {name: index for name, (_rank, index) in best.items()}


def render_reading_preview(docx_path: Path, *, anchors: dict[str, str] | None = None) -> Path:
    """Show document text, basic run styles and tables when pagination is unavailable."""
    document = Document(docx_path)
    wrappers = {qn(f"w:{name}") for name in ("sdt", "sdtContent", "hyperlink", "customXml", "smartTag", "ins", "fldSimple")}

    def visible_children(element, tags, containers=wrappers):
        for child in element:
            if child.tag in tags:
                yield child
            elif child.tag == MC + "AlternateContent":
                alternative = child.find(MC + "Choice")
                if alternative is None:
                    alternative = child.find(MC + "Fallback")
                if alternative is not None:
                    yield from visible_children(alternative, tags, containers)
            elif containers is None or child.tag in containers:
                yield from visible_children(child, tags, containers)

    body_paragraphs = list(document.element.body.iter(qn("w:p")))
    body_lines = (
        "".join(Run(run, Paragraph(element, document)).text for run in visible_children(element, {qn("w:r")}))
        for element in body_paragraphs
    )
    section_at: dict[object, list[str]] = {}
    for name, index in contract_preview_anchors(body_lines, anchors or {}).items():
        section_at.setdefault(body_paragraphs[index], []).append(name)

    def render_paragraph(paragraph: Paragraph, *, footer: bool) -> str:
        parts = []
        textboxes = []
        runs = [Run(element, paragraph) for element in visible_children(paragraph._p, {qn("w:r")})]
        if footer and re.fullmatch(r"\s*(?:\d+|第\s*\d+\s*页(?:\s*共\s*\d+\s*页)?)\s*",
                                   "".join(run.text for run in runs)) and any(
            re.match(r"\s*PAGE\b", field.text or "")
            for run in runs for field in run._r.iter(qn("w:instrText"))
        ):
            return ""
        for run in runs:
            element = run._r
            text = escape(run.text or "").replace("\n", "<br>")
            if text:
                for enabled, tag in ((run.bold, "b"), (run.italic, "i"), (run.underline, "u")):
                    if enabled:
                        text = f"<{tag}>{text}</{tag}>"
                styles = []
                props = element.rPr
                fonts = props.rFonts if props is not None else None
                name = (fonts.get(qn("w:eastAsia")) if fonts is not None else None) or run.font.name
                if name and re.fullmatch(r"[\w .()-]{1,80}", name):
                    styles.append(f"font-family:'{name}',serif")
                if run.font.size is not None:
                    styles.append(f"font-size:{run.font.size.pt:g}pt")
                if styles:
                    text = f'<span style="{";".join(styles)}">{text}</span>'
                parts.append(text)
            for item in visible_children(element, {qn("a:blip"), VML_IMAGE, qn("w:txbxContent")}, None):
                if item.tag == qn("w:txbxContent"):
                    textboxes.append(render_container(item, paragraph, footer=footer))
                    continue
                rel_id = item.get(qn("r:embed")) or item.get(qn("r:id"))
                part = paragraph.part.related_parts.get(rel_id)
                if part and part.content_type in {"image/png", "image/jpeg", "image/gif"}:
                    encoded = base64.b64encode(part.blob).decode("ascii")
                    parts.append(f'<img alt="" src="data:{part.content_type};base64,{encoded}">')
        alignment = paragraph.alignment
        if alignment is None and paragraph.style is not None:
            alignment = paragraph.style.paragraph_format.alignment
        align = {WD_ALIGN_PARAGRAPH.CENTER: "center", WD_ALIGN_PARAGRAPH.RIGHT: "right",
                 WD_ALIGN_PARAGRAPH.JUSTIFY: "justify"}.get(alignment, "left")
        styles = [f"text-align:{align}"]
        for prop, css in (("first_line_indent", "text-indent"), ("left_indent", "margin-inline-start"),
                          ("right_indent", "margin-inline-end")):
            length = getattr(paragraph.paragraph_format, prop)
            if length is not None:
                styles.append(f"{css}:{length.pt:g}pt")
        sections = " ".join(section_at.get(paragraph._p, []))
        focus = f' data-contract-section="{sections}"' if sections else ""
        return (f'<p{focus} style="{";".join(styles)}">{"".join(parts) or escape(paragraph.text)}</p>'
                f'{"".join(textboxes)}')

    def render_container(element, parent, *, footer: bool = False) -> str:
        return render_blocks(visible_children(element, {qn("w:p"), qn("w:tbl")}), parent, footer=footer)

    def render_blocks(elements, parent, *, footer: bool = False) -> str:
        blocks = []
        for block in elements:
            if block.tag == qn("w:p"):
                blocks.append(render_paragraph(Paragraph(block, parent), footer=footer))
            else:
                table = Table(block, parent)
                rows = []
                for row in table.rows:
                    cells = "".join(f"<td>{render_container(cell._tc, cell, footer=footer)}</td>" for cell in row.cells)
                    rows.append(f"<tr>{cells}</tr>")
                blocks.append("<table>" + "".join(rows) + "</table>")
        return "".join(blocks)

    preview = docx_path.with_suffix(".html")
    seen_parts = set()

    def render_story(section, kind: str) -> str:
        prefix = "first_page_" if section.different_first_page_header_footer else ""
        story = getattr(section, prefix + kind)
        if story.is_linked_to_previous or story.part.partname in seen_parts:
            return ""
        seen_parts.add(story.part.partname)
        return render_container(story._element, story, footer=kind == "footer")

    groups = [[]]
    for block in visible_children(document.element.body, {qn("w:p"), qn("w:tbl")}):
        groups[-1].append(block)
        if block.tag == qn("w:p") and block.find("w:pPr/w:sectPr", namespaces=block.nsmap) is not None:
            groups.append([])
    body = "".join(
        (render_story(section, "header") if section is not None else "")
        + render_blocks(group or [], document)
        + (render_story(section, "footer") if section is not None else "")
        for section, group in zip_longest(document.sections, groups)
    )
    preview.write_text(
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
        '<style>body{margin:0;background:#e8ebf0;color:#242528;font:15px/1.65 system-ui}'
        'main{box-sizing:border-box;max-width:794px;background:white;min-height:90vh;margin:12px auto;padding:6%}'
        'p{margin:0 0 .65em;white-space:pre-wrap;overflow-wrap:anywhere}img{max-width:100%;max-height:14rem}'
        'table{width:100%;border-collapse:collapse;margin:.5em 0}td{border:1px solid #ddd;padding:.4em}'
        '.contract-focus{background:#fff2b4;outline:2px solid #bb811f;outline-offset:2px}</style>'
        f'<main>{body}</main>'
        "<script>addEventListener('DOMContentLoaded',()=>parent.postMessage({type:'contract-preview-ready'},'*'));"
        "addEventListener('message',event=>{if(event.source!==parent||event.origin!==location.origin||"
        "event.data?.type!=='contract-focus'||typeof event.data.section!=='string'||"
        "!/^[a-z-]+$/.test(event.data.section))return;"
        "const target=document.querySelector(`[data-contract-section~=\"${event.data.section}\"]`);"
        "if(!target)return;document.querySelector('.contract-focus')?.classList.remove('contract-focus');"
        "target.classList.add('contract-focus');target.scrollIntoView({block:'center'});});</script></html>",
        encoding="utf-8",
    )
    return preview
