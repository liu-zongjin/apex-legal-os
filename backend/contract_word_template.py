"""Inspect and fill locally stored Word templates without rewriting their layout."""

from __future__ import annotations

import posixpath
import re
import unicodedata
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable, Iterator
from copy import deepcopy
from dataclasses import dataclass
from io import BytesIO
from math import isfinite
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from lxml import etree

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
CTYPE = "http://schemas.openxmlformats.org/package/2006/content-types"
W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
V = "urn:schemas-microsoft-com:vml"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
OFFICE = "urn:schemas-microsoft-com:office:office"
NS = {"w": W, "r": R, "w14": W14, "v": V, "a": A, "wp": WP, "o": OFFICE}
PICTURES = ".//a:blip[@r:embed] | .//v:imagedata[@r:id or @o:relid]"
MAIN = "word/document.xml"
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_XML_BYTES = 16 * 1024 * 1024
MAX_EXPANDED_BYTES = 96 * 1024 * 1024
MAX_PARTS = 2048
MAX_MAPPINGS = 1000
MAX_PARAGRAPHS = 5000

TOKEN = re.compile(r"\{\{\s*([^{}\r\n]{1,100}?)\s*\}\}|【\s*([^【】\r\n]{1,100}?)\s*】")
BLANK = re.compile(r"[_＿﹏]{2,}|【\s*】|〔\s*〕|[（(]\s*[）)]|\[\s*\]|…{2,}")
LABEL = re.compile(r"^\s*([^：:；;，,　\r\n]{1,36})\s*[：:]\s*")
PARTY_FIELDS = {"client.name", "firm.name", "opponents.names"}
INLINE_LABEL_DIVIDER = re.compile(r"[；;，,　]+| {2,}")
CLAUSE_HEADING = re.compile(r"^(?:第[一二三四五六七八九十百〇\d]+条\s*|[一二三四五六七八九十百〇\d]+[、．.]\s*)")
DANGEROUS_FIELDS = re.compile(r"(?:^|\s)(?:DDE(?:AUTO)?|INCLUDETEXT|INCLUDEPICTURE|LINK|DATABASE|RD)(?:\s|$)", re.I)
BOOLEAN_KEY = re.compile(r"^engagement\.(authorization|fee_plan|matter_kind)\.")
FEE_MARKER = re.compile(r"\{\{\s*([#/])\s*engagement\.fee_plan\.([a-z_]+)\s*\}\}")
FEE_OPTION_LABEL = re.compile(r"^\s*方案\s*[A-DＡ-Ｄ]\s*[.．、:：。)）][ \u3000]*", re.I)
FEE_PLANS = frozenset({"fixed", "staged_fixed", "base_risk", "recovery_tiered"})

ROLE_ALIASES = {
    "甲方(委托人)": "client.name",
    "委托人(甲方)": "client.name",
    "委托方(甲方)": "client.name",
    "委托方": "client.name",
    "乙方": "firm.name",
    "乙方(受托人)": "firm.name",
    "乙方(受托方)": "firm.name",
    "乙方(律师事务所)": "firm.name",
    "乙方(律所)": "firm.name",
    "受托人(乙方)": "firm.name",
    "受托方(乙方)": "firm.name",
    "受托方": "firm.name",
    "受托律师事务所": "firm.name",
    "律所": "firm.name",
    "律所名称": "firm.name",
    "乙方名称": "firm.name",
    "乙方地址": "firm.address",
    "乙方电话": "firm.phone",
    "乙方邮箱": "firm.email",
    "乙方统一社会信用代码": "firm.credit_code",
    "乙方法定代表人": "firm.legal_representative",
    "甲方统一社会信用代码": "client.identity_code",
    "委托人统一社会信用代码": "client.identity_code",
    "甲方法定代表人": "client.legal_representative",
    "委托人法定代表人": "client.legal_representative",
    "甲方联系人": "client.contact_person",
    "甲方送达地址": "client.address",
    "甲方电子邮箱": "client.email",
    "委托人名称": "client.name",
    "律所logo": "firm.logo",
    "firm-logo": "firm.logo",
    "律所标识": "firm.logo",
    "委托事项": "engagement.scope",
    "委托代理事项": "engagement.scope",
    "委托事项与范围": "engagement.scope",
    "代理权限": "engagement.authorization",
    "代理权限清单": "engagement.authority_lines",
    "委托事项条款": "engagement.scope",
    "代理事项": "engagement.scope",
    "案件编号": "case.number",
    "案件案号": "case.number",
    "律师费条款": "engagement.fee_clause",
    "律师服务费条款": "engagement.fee_clause",
    "律师代理费": "engagement.fee_amount",
    "费用条款": "engagement.fee_clause",
    "收费和支付方式": "engagement.fee_clause",
    "律师费总额": "engagement.fee_amount",
    "签约日期": "engagement.sign_date",
}
GENERIC_LABELS = {
    "联系人": ("client.contact_person", "firm.contact_person"),
    "联系电话": ("client.phone", "firm.phone"),
    "电话": ("client.phone", "firm.phone"),
    "邮箱": ("client.email", "firm.email"),
    "电子邮箱": ("client.email", "firm.email"),
    "地址": ("client.address", "firm.address"),
    "送达地址": ("client.address", "firm.address"),
    "统一社会信用代码": ("client.identity_code", "firm.credit_code"),
    "法定代表人": ("client.legal_representative", "firm.legal_representative"),
}


def _q(namespace: str, name: str) -> str:
    return f"{{{namespace}}}{name}"


def _parse_xml(raw: bytes) -> etree._Element:
    root = etree.fromstring(raw, etree.XMLParser(resolve_entities=False, no_network=True))
    if root.getroottree().docinfo.doctype:
        raise ValueError("模板包含不支持的 XML 文档类型声明")
    return root


def _scan_story(root: etree._Element) -> None:
    if root.xpath(".//w:altChunk | .//w:object | .//w:control | .//a:blip[@r:link]", namespaces=NS):
        raise ValueError("模板包含嵌入式对象、控件或外部文档片段，请另存为普通 Word 文档")
    for paragraph in root.iter(_q(W, "p")):
        instructions = "".join(paragraph.xpath(".//w:instrText/text()", namespaces=NS))
        simple_fields = paragraph.xpath(".//w:fldSimple/@w:instr", namespaces=NS)
        if any(DANGEROUS_FIELDS.search(text) for text in (instructions, *simple_fields)):
            raise ValueError("模板包含需要载入外部内容的 Word 域，请更新后取消该域的链接")


def _relationship_part(part: str) -> str:
    directory, name = posixpath.split(part)
    return posixpath.join(directory, "_rels", f"{name}.rels")


def _internal_target(relationship_part: str, path: str) -> str:
    source_directory = posixpath.dirname(posixpath.dirname(relationship_part))
    return posixpath.normpath(path.lstrip("/") if path.startswith("/") else posixpath.join(source_directory, path))


def _relationship_ids(element: etree._Element) -> set[str]:
    return {
        value for item in element.iter() for key, value in item.attrib.items()
        if key.startswith(f"{{{R}}}") or key == _q(OFFICE, "relid")
    }


def _scope(part: str) -> str:
    if part == MAIN:
        return "body"
    match = re.fullmatch(r"word/(header|footer|footnotes|endnotes)\d*\.xml", part)
    return match.group(1) if match else ""


class _WordTemplate:
    def __init__(self, path: Path):
        self.path = path
        self.parts: dict[str, etree._Element] = {}
        self.main: dict[str, etree._Element] = {}
        try:
            if not 0 < path.stat().st_size <= MAX_FILE_BYTES:
                raise ValueError("Word 模板文件必须小于或等于 20 MB")
            with ZipFile(path) as archive:
                members = archive.infolist()
                self.names = {member.filename for member in members}
                if (
                    len(members) != len(self.names)
                    or len(members) > MAX_PARTS
                    or sum(member.file_size for member in members) > MAX_EXPANDED_BYTES
                ):
                    raise ValueError("Word 模板的内部文件过多、过大或有重复项")
                for member in members:
                    name = member.filename
                    if (
                        name.startswith("/") or "\\" in name or ".." in name.split("/")
                        or member.flag_bits & 1
                        or re.search(r"(?:vbaProject|activeX/|embeddings/)", name, re.I)
                    ):
                        raise ValueError("Word 模板包含加密、宏或嵌入式对象")
                    if not name.lower().endswith((".xml", ".rels", ".vml", ".svg")):
                        continue
                    if member.file_size > MAX_XML_BYTES:
                        raise ValueError("Word 模板的 XML 部件过大")
                    root = _parse_xml(archive.read(member))
                    if name.endswith(".rels"):
                        self._check_relationships(name, root)
                    elif name.lower().endswith(".svg"):
                        self._check_svg(root)
                    elif name.startswith("word/"):
                        _scan_story(root)
                    if _scope(name):
                        self.parts[name] = root
                    elif name.endswith(".rels") or name == "[Content_Types].xml":
                        self.main[name] = root
        except (OSError, BadZipFile, etree.XMLSyntaxError, NotImplementedError, RuntimeError) as exc:
            raise ValueError("模板损坏、加密或不是有效的 DOCX 文件") from exc
        manifest = self.main.get("[Content_Types].xml")
        relationships = self.main.get("_rels/.rels")
        if manifest is None or MAIN not in self.parts or self.parts[MAIN].tag != _q(W, "document"):
            raise ValueError("模板缺少标准 Word 正文")
        if (
            self.parts[MAIN].find(_q(W, "body")) is None
            or not any(
                item.get("PartName") == f"/{MAIN}"
                and item.get("ContentType") == "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
                for item in manifest
            )
            or relationships is None
            or not any(
                item.get("Type") == f"{R}/officeDocument"
                and item.get("Target", "").lstrip("/") == MAIN
                for item in relationships
            )
        ):
            raise ValueError("请选择普通 .docx 文件")
        self.paragraphs = {
            name: list(root.iter(_q(W, "p"))) for name, root in self.parts.items()
        }
        self.controls = {
            name: list(root.iter(_q(W, "sdt"))) for name, root in self.parts.items()
        }
        if sum(map(len, self.paragraphs.values())) > MAX_PARAGRAPHS:
            raise ValueError("Word 模板段落超过 5000 段")
        self.fee_blocks = _fee_blocks(self.paragraphs[MAIN])
        self.fee_markers = {
            marker for block in self.fee_blocks for marker in (block.opening, block.closing)
        }
        self.paragraph_fee_plans = {
            paragraph: block.plan for block in self.fee_blocks
            for paragraph in block.paragraphs()
        }
        self.changed: set[str] = set()
        self.new_media: dict[str, bytes] = {}
        self.replaced_picture_ids: dict[str, set[str]] = defaultdict(set)

    def _check_relationships(self, part: str, root: etree._Element) -> None:
        for item in root:
            target = urlsplit(item.get("Target", ""))
            if item.get("TargetMode", "").lower() != "external":
                internal_path = unquote(target.path)
                if not internal_path and not target.scheme and not target.netloc and target.fragment:
                    continue
                absolute_path = _internal_target(part, internal_path)
                if target.scheme or target.netloc or absolute_path not in self.names:
                    raise ValueError("Word 模板存在无效或缺失的内部部件引用")
                continue
            if (
                item.get("Type", "").endswith("/hyperlink")
                and target.scheme.lower() in {"https", "http", "mailto"}
            ):
                continue
            raise ValueError("Word 模板引用了外部文件或资源，请将图片和内容嵌入文档后重新上传")

    @staticmethod
    def _check_svg(root: etree._Element) -> None:
        for element in root.iter("*"):
            if etree.QName(element).localname.lower() in {"script", "foreignobject"}:
                raise ValueError("Word 模板中的矢量图片包含活动内容")
            for attribute, value in element.attrib.items():
                if etree.QName(attribute).localname.lower() == "href" and not value.startswith("#"):
                    raise ValueError("Word 模板中的矢量图片引用了外部资源")

    def paragraph(self, locator: dict[str, Any]) -> tuple[str, etree._Element]:
        try:
            part = locator["part"]
            index = locator["paragraph"]
            if not isinstance(index, int) or isinstance(index, bool) or index < 0:
                raise ValueError
            return part, self.paragraphs[part][index]
        except (KeyError, TypeError, IndexError, ValueError) as exc:
            raise ValueError("找不到映射的 Word 段落，请重新识别模板字段") from exc

    def logo_relationship(self, part: str, logo: bytes) -> str:
        content_part = "word/media/stella-contract-logo.png"
        while content_part in self.names:
            content_part = content_part.removesuffix(".png") + "-new.png"
        if content_part not in self.new_media:
            self.new_media[content_part] = logo
            manifest = self.main["[Content_Types].xml"]
            if not any(item.get("Extension", "").lower() == "png" for item in manifest):
                item = etree.SubElement(manifest, _q(CTYPE, "Default"))
                item.set("Extension", "png")
                item.set("ContentType", "image/png")
                self.changed.add("[Content_Types].xml")
        rel_part = _relationship_part(part)
        if rel_part not in self.main:
            self.main[rel_part] = etree.Element(_q(PKG, "Relationships"), nsmap={None: PKG})
        relationships = self.main[rel_part]
        target = posixpath.relpath(content_part, posixpath.dirname(part))
        for relationship in relationships:
            if relationship.get("Target") == target:
                return relationship.get("Id")
        identifiers = {item.get("Id") for item in relationships}
        identifier = "rIdStellaContractLogo"
        while identifier in identifiers:
            identifier += "New"
        item = etree.SubElement(relationships, _q(PKG, "Relationship"))
        item.set("Id", identifier)
        item.set("Type", f"{R}/image")
        item.set("Target", target)
        self.changed.add(rel_part)
        return identifier

    def _discard_stale_images(self) -> set[str]:
        targets: set[str] = set()
        for part, original_ids in self.replaced_picture_ids.items():
            removed_ids = original_ids - _relationship_ids(self.parts[part])
            rel_part = _relationship_part(part)
            relationships = self.main.get(rel_part)
            if not removed_ids or relationships is None:
                continue
            for relation in list(relationships):
                if relation.get("Id") in removed_ids and relation.get("Type") == f"{R}/image":
                    path = unquote(urlsplit(relation.get("Target", "")).path)
                    targets.add(_internal_target(rel_part, path))
                    relationships.remove(relation)
                    self.changed.add(rel_part)
        if self.changed:
            # A Word file thumbnail represents the original template. It may
            # still show the old logo or client text after fields are filled.
            rel_part = "_rels/.rels"
            relationships = self.main[rel_part]
            for relation in list(relationships):
                if relation.get("Type") == f"{PKG}/metadata/thumbnail":
                    path = unquote(urlsplit(relation.get("Target", "")).path)
                    targets.add(_internal_target(rel_part, path))
                    relationships.remove(relation)
                    self.changed.add(rel_part)
        if not targets:
            return set()
        for rel_part, relationships in self.main.items():
            if rel_part.endswith(".rels"):
                for relation in relationships:
                    if relation.get("TargetMode", "").lower() != "external":
                        path = unquote(urlsplit(relation.get("Target", "")).path)
                        targets.discard(_internal_target(rel_part, path))
        manifest = self.main["[Content_Types].xml"]
        for item in list(manifest):
            if item.tag == _q(CTYPE, "Override") and unquote(item.get("PartName", "")).lstrip("/") in targets:
                manifest.remove(item)
                self.changed.add("[Content_Types].xml")
        return targets

    def write(self) -> bytes:
        if not self.changed:
            return self.path.read_bytes()
        removed = self._discard_stale_images()
        output = BytesIO()
        with ZipFile(self.path) as source, ZipFile(output, "w", ZIP_DEFLATED) as target:
            for name in source.namelist():
                if name not in self.changed and name not in removed:
                    target.writestr(name, source.read(name))
            for name in sorted(self.changed):
                root = self.parts[name] if name in self.parts else self.main[name]
                target.writestr(name, etree.tostring(root, encoding="UTF-8", xml_declaration=True))
            for name, content in self.new_media.items():
                target.writestr(name, content)
        return output.getvalue()


def validate_docx(path: Path) -> None:
    """Reject malformed Word packages and linked or active content before conversion."""
    _WordTemplate(path)


def _nodes(paragraph: etree._Element) -> list[etree._Element]:
    return list(_paragraph_nodes(paragraph, _q(W, "t")))


def _paragraph_nodes(paragraph: etree._Element, *tags: str):
    return (
        node for node in paragraph.iter(*tags)
        if next(node.iterancestors(_q(W, "p")), None) is paragraph
        and next(node.iterancestors(_q(W, "del")), None) is None
    )


def _text(element: etree._Element) -> str:
    return "".join(node.text or "" for node in _nodes(element))


@dataclass(frozen=True)
class _FeeBlock:
    plan: str
    opening: etree._Element
    closing: etree._Element
    content: tuple[etree._Element, ...]

    def paragraphs(self) -> Iterator[etree._Element]:
        return (paragraph for item in self.content for paragraph in item.iter(_q(W, "p")))


def _fee_blocks(paragraphs: list[etree._Element]) -> list[_FeeBlock]:
    blocks = []
    pending = None
    for paragraph in paragraphs:
        source = _text(paragraph).strip()
        marker = FEE_MARKER.search(source)
        if not marker:
            continue
        if marker[0] != source or _placeholder_interrupts(paragraph) or paragraph.xpath(
            "./w:pPr/w:sectPr", namespaces=NS,
        ):
            raise ValueError("收费方案起止标记必须各自占一段，且与条款位于同一正文或表格单元格内")
        action, plan = marker.groups()
        if plan not in FEE_PLANS:
            raise ValueError(f"Word 模板中的收费方案标记无法识别：{plan}")
        if action == "#" and pending is None:
            pending = (plan, paragraph)
            continue
        if action != "/" or pending is None or plan != pending[0]:
            raise ValueError("收费方案起止标记需成对使用，各方案条款不得嵌套")
        opening = pending[1]
        parent = opening.getparent()
        if parent is not paragraph.getparent():
            raise ValueError("收费方案的两个标记须处于同一正文或同一个表格单元格内")
        content = tuple(parent[parent.index(opening) + 1:parent.index(paragraph)])
        if not content:
            raise ValueError("收费方案起止标记之间须填写该方案的条款")
        blocks.append(_FeeBlock(plan, opening, paragraph, content))
        pending = None
    if pending is not None:
        raise ValueError("Word 模板中的收费方案缺少结束标记")
    return blocks


PLACEHOLDER_INTERRUPTS = {
    _q(W, name) for name in (
        "br", "cr", "tab", "ptab", "sym", "drawing", "pict", "noBreakHyphen", "softHyphen", "fldChar",
    )
}


def _placeholder_interrupts(paragraph: etree._Element) -> list[int]:
    positions = []
    offset = 0
    text_tag = _q(W, "t")
    for node in _paragraph_nodes(paragraph, text_tag, *PLACEHOLDER_INTERRUPTS):
        if node.tag == text_tag:
            offset += len(node.text or "")
        else:
            positions.append(offset)
    return positions


def _paragraph_display(paragraph: etree._Element) -> dict[str, Any]:
    properties = paragraph.find(f"./{{{W}}}pPr/{{{W}}}jc")
    value = properties.get(_q(W, "val"), "") if properties is not None else ""
    alignment = {
        "start": "left", "end": "right", "left": "left", "right": "right",
        "center": "center", "both": "justify", "distribute": "justify",
    }.get(value, "left")
    fragments = []
    separators = []
    offset = 0
    text_tag = _q(W, "t")
    tab = _q(W, "tab")
    for node in _paragraph_nodes(paragraph, text_tag, tab, _q(W, "br"), _q(W, "cr")):
        if node.tag != text_tag:
            separators.append({"offset": offset, "kind": "tab" if node.tag == tab else "break"})
            continue
        end = offset + len(node.text or "")
        run_properties = node.getparent().find(_q(W, "rPr"))
        styles = {}
        if run_properties is not None:
            for tag, name in (("b", "bold"), ("i", "italic"), ("u", "underline")):
                element = run_properties.find(_q(W, tag))
                if element is not None and element.get(_q(W, "val")) not in {"0", "false", "off", "none"}:
                    styles[name] = True
        if styles and end > offset:
            fragments.append({"start": offset, "end": end, **styles})
        offset = end
    return {"alignment": alignment, "fragments": fragments, "separators": separators}


def _crosses_placeholder_interrupt(span: tuple[int, int], interrupts: list[int]) -> bool:
    index = bisect_right(interrupts, span[0])
    return index < len(interrupts) and interrupts[index] < span[1]


def _normalize_label(label: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", label)).lower().strip(":：")


def _field_aliases(fields: dict[str, dict[str, Any]]) -> dict[str, set[str]]:
    aliases: dict[str, set[str]] = defaultdict(set)
    for key, info in fields.items():
        for label in (info["label"], *info.get("patterns", ())):
            aliases[_normalize_label(label)].add(key)
    for alias, key in ROLE_ALIASES.items():
        if key in fields:
            aliases[alias] = {key}
    for alias, keys in GENERIC_LABELS.items():
        candidates = set(keys).intersection(fields)
        if candidates:
            aliases[alias] = candidates
    return aliases


def _detect_field(
    label: str, fields: dict[str, dict[str, Any]], aliases: dict[str, set[str]], role: str = "",
) -> tuple[str, float]:
    label = _normalize_label(label)
    if label in fields:
        return label, 1.0
    candidates = aliases.get(label, set())
    contextual = sorted(key for key in candidates if role and key.startswith(f"{role}."))
    if len(contextual) == 1:
        return contextual[0], 0.94
    if label in GENERIC_LABELS:
        return "", 0.0
    if len(candidates) == 1:
        return next(iter(candidates)), 0.98
    return "", 0.0


def _mapping(
    fields: dict[str, dict[str, Any]], locator: dict[str, Any], fill_type: str,
    token: str, key: str, confidence: float, *, label: str = "", confirmed: bool | None = None,
) -> dict[str, Any]:
    return {
        "semantic_key": key,
        "label": fields.get(key, {}).get("label") or label or "请选择对应字段",
        "locator": locator,
        "fill_type": fill_type,
        "token_text": token,
        "required": key in {"client.name", "case.title"},
        "confidence": confidence,
        "confirmed": bool(key) if confirmed is None else confirmed,
    }


def _pictures(paragraph: etree._Element) -> list[etree._Element]:
    pictures = []
    seen = set()
    for node in paragraph.xpath(PICTURES, namespaces=NS):
        if next(node.iterancestors(_q(W, "p")), None) is not paragraph:
            continue
        visual, _ = _picture_alternatives(node)
        if visual not in seen:
            pictures.append(node)
            seen.add(visual)
    return pictures


def _picture_container(image: etree._Element) -> etree._Element:
    for element in image.iterancestors():
        if element.tag in {_q(W, "drawing"), _q(W, "pict")}:
            return element
    return image


def _picture_alternatives(image: etree._Element) -> tuple[etree._Element, list[etree._Element]]:
    container = _picture_container(image)
    branch = container.getparent()
    alternate = branch.getparent() if branch is not None else None
    if alternate is None or alternate.tag != _q(MC, "AlternateContent"):
        return container, [image]
    alternatives = []
    for branch in alternate:
        if len(branch) != 1 or branch[0].tag not in {_q(W, "drawing"), _q(W, "pict")}:
            return container, [image]
        pictures = branch[0].xpath(PICTURES, namespaces=NS)
        if len(pictures) != 1 or _picture_container(pictures[0]) is not branch[0]:
            return container, [image]
        alternatives.append(pictures[0])
    return alternate, alternatives


def _control_label(control: etree._Element) -> str:
    return next(iter(control.xpath("./w:sdtPr/w:tag/@w:val | ./w:sdtPr/w:alias/@w:val", namespaces=NS)), "")


def _control_field(
    control: etree._Element, fields: dict[str, dict[str, Any]], aliases: dict[str, set[str]],
) -> tuple[str, float]:
    for selector in ("tag", "alias"):
        element = control.find(f"./{{{W}}}sdtPr/{{{W}}}{selector}")
        label = element.get(_q(W, "val"), "") if element is not None else ""
        key, score = _detect_field(label, fields, aliases)
        if key:
            return key, score
    return "", 0.0


def _control_paragraph(control: etree._Element) -> etree._Element | None:
    contents = control.find(_q(W, "sdtContent"))
    if contents is None or contents.xpath("./w:tbl | .//w:sdt | .//w:drawing | .//w:pict", namespaces=NS):
        return None
    inside = list(contents.iter(_q(W, "p")))
    if len(inside) == 1:
        return inside[0]
    if not inside:
        return next(control.iterancestors(_q(W, "p")), None)
    return None


def _paragraph_context(paragraph: etree._Element) -> str:
    if next(paragraph.iterancestors(_q(W, "txbxContent")), None) is not None:
        return "文本框"
    if next(paragraph.iterancestors(_q(W, "tc")), None) is not None:
        return "表格"
    return ""


def _adjacent_cell_label(paragraph: etree._Element) -> str:
    cell = paragraph.getparent()
    if cell.tag != _q(W, "tc") or cell.find(_q(W, "p")) is not paragraph:
        return ""
    previous = cell.getprevious()
    if previous is None or previous.tag != _q(W, "tc"):
        return ""
    return " ".join(_text(item) for item in previous.findall(_q(W, "p"))).strip()


def _table_column(paragraph: etree._Element) -> tuple[etree._Element, int] | None:
    cell = next(paragraph.iterancestors(_q(W, "tc")), None)
    if cell is None:
        return None
    table = next(cell.iterancestors(_q(W, "tbl")), None)
    row = next(cell.iterancestors(_q(W, "tr")), None)
    if table is None or row is None:
        return None
    properties = row.find(f"./{{{W}}}trPr/{{{W}}}gridBefore")
    first_column = properties.get(_q(W, "val"), "0") if properties is not None else "0"
    column = int(first_column) if first_column.isdecimal() else 0
    for previous in cell.itersiblings(_q(W, "tc"), preceding=True):
        span = previous.find(f"./{{{W}}}tcPr/{{{W}}}gridSpan")
        width = span.get(_q(W, "val"), "1") if span is not None else "1"
        column += int(width) if width.isdecimal() else 1
    return table, column


def _label_segments(source: str, interrupts: list[int]):
    """Split combined field lines at real leading labels, keeping value punctuation."""
    candidates = [(match.start(), match.end()) for match in INLINE_LABEL_DIVIDER.finditer(source)]
    candidates.extend((offset, offset) for offset in interrupts)
    start = 0
    for before, after in sorted(set(candidates)):
        if before > start and LABEL.match(source[after:]):
            yield start, before
            start = after
    yield start, len(source)


def _text_mappings(
    source: str, location: dict[str, Any], semantic_fields: dict[str, dict[str, Any]],
    aliases: dict[str, set[str]], role: str, adjacent_label: str, interrupts: list[int],
    controlled_spans: list[tuple[int, int]], warnings: set[str],
) -> tuple[list[dict[str, Any]], set[str]]:
    mappings = []
    seen_roles = set()
    for start, end in _label_segments(source, interrupts):
        segment = source[start:end]
        label_match = LABEL.match(segment)
        label = label_match[1] if label_match else adjacent_label if start == 0 else ""
        key, confidence = _detect_field(label, semantic_fields, aliases, role)
        heading_key, _ = _detect_field(segment.strip().rstrip("：:"), semantic_fields, aliases)
        party = key if key in PARTY_FIELDS else heading_key if heading_key in PARTY_FIELDS else ""
        if party:
            role = party.split(".", 1)[0]
            seen_roles.add(role)

        tokens = []
        for token in TOKEN.finditer(source, start, end):
            if any(_overlaps(token.span(), span) for span in controlled_spans):
                continue
            if _crosses_placeholder_interrupt(token.span(), interrupts):
                warnings.add("跨换行、制表符或图片的占位符未自动匹配，请在 Word 中将占位符写在同一行。")
            else:
                tokens.append(token)
        if tokens:
            for token in tokens:
                token_label = token.group(1) or token.group(2)
                token_key, token_confidence = _detect_field(token_label, semantic_fields, aliases, role)
                if not token_key and token.group(1) is None and len(token_label) < 2:
                    continue
                mappings.append(_mapping(
                    semantic_fields, {**location, "start": token.start(), "end": token.end()},
                    "replace_token", token[0], token_key, token_confidence, label=token_label,
                    confirmed=bool(token_key) and (
                        token.group(1) is not None or segment.strip() != token[0] or token_key in PARTY_FIELDS
                    ),
                ))
            continue

        if key or _normalize_label(label) in GENERIC_LABELS:
            offset = start + (label_match.end() if label_match else 0)
            remainder = source[offset:end]
            blanks = list(BLANK.finditer(remainder))
            exact_blank = BLANK.fullmatch(remainder.strip())
            unit_blank = re.fullmatch(rf"(?:{BLANK.pattern})\s*[元份%％]", remainder.strip())
            if not remainder.strip() or exact_blank or (unit_blank and key.endswith(("amount", "copies"))):
                blank_start = offset + (blanks[0].start() if blanks else len(remainder))
                blank_end = offset + (blanks[0].end() if blanks else len(remainder))
                if not remainder.strip() and label_match:
                    # Use the style of the trailing spaces when they form a Word blank.
                    blank_start = start + len(label_match[0].rstrip())
                blank_span = (blank_start, blank_end)
                if not _crosses_placeholder_interrupt(blank_span, interrupts) and not any(
                    _overlaps(blank_span, span) for span in controlled_spans
                ):
                    mappings.append(_mapping(
                        semantic_fields, {**location, "start": blank_start, "end": blank_end},
                        "fill_blank", source[blank_start:blank_end], key, confidence, label=label,
                    ))
                continue
            if not blanks:
                value_end = offset + len(remainder.rstrip())
                if not _crosses_placeholder_interrupt((offset, value_end), interrupts) and not any(
                    _overlaps((offset, value_end), span) for span in controlled_spans
                ):
                    mappings.append(_mapping(
                        semantic_fields, {**location, "start": offset, "end": value_end},
                        "replace_text", source[offset:value_end], key, min(confidence, 0.75),
                        label=label, confirmed=False,
                    ))
                    continue
        for blank in BLANK.finditer(source, start, end):
            if blank[0].strip() in {"()", "（）", "[]"} or any(
                _overlaps(blank.span(), span) for span in controlled_spans
            ):
                continue
            mappings.append(_mapping(
                semantic_fields, {**location, "start": blank.start(), "end": blank.end()},
                "fill_blank", blank[0], "", 0.0, label="待匹配的填写空白",
            ))
    return mappings, seen_roles


def analyze_docx(
    path: Path, semantic_fields: dict[str, dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
    """Recognize explicit fields and cautiously suggest ambiguous source positions."""
    template = _WordTemplate(path)
    aliases = _field_aliases(semantic_fields)
    body = template.parts[MAIN]
    structure: dict[str, Any] = {
        "paragraphs": [],
        "tables": len(list(body.iter(_q(W, "tbl")))),
        "sections": len(list(body.iter(_q(W, "sectPr")))),
        "fee_blocks": list(dict.fromkeys(block.plan for block in template.fee_blocks)),
    }
    mappings: list[dict[str, Any]] = []
    warnings: set[str] = set()
    for part in sorted(template.parts, key=lambda name: (name != MAIN, name)):
        root = template.parts[part]
        controlled_paragraphs: dict[etree._Element, list[tuple[int, etree._Element]]] = defaultdict(list)
        for index, control in enumerate(template.controls[part]):
            paragraph = _control_paragraph(control)
            if paragraph is not None:
                controlled_paragraphs[paragraph].append((index, control))
            elif _control_label(control) and not _pictures_in_control(control):
                warnings.add("多段或嵌套 Word 内容控件需在 Word 内简化后才能自动填写。")
        party_context: dict[tuple[etree._Element, int] | None, tuple[str, int]] = {}
        for index, paragraph in enumerate(template.paragraphs[part]):
            if paragraph in template.fee_markers:
                continue
            source = _text(paragraph)
            location = {
                "scope": _scope(part), "part": part, "paragraph": index,
                "source": source, "context": _paragraph_context(paragraph),
            }
            if paragraph in template.paragraph_fee_plans:
                location["fee_plan"] = template.paragraph_fee_plans[paragraph]
            structure["paragraphs"].append({
                "locator": location, "text": source, "display": _paragraph_display(paragraph),
            })
            column = _table_column(paragraph)
            role, last_party_paragraph = party_context.get(column, party_context.get(None, ("", -1)))
            if (column is None and index - last_party_paragraph > 7) or CLAUSE_HEADING.match(source.strip()):
                role = ""
                party_context.pop(column, None)
            detected_controls = controlled_paragraphs.get(paragraph, [])
            controlled_spans: list[tuple[int, int]] = []
            for control_index, control in detected_controls:
                control_key, control_confidence = _control_field(control, semantic_fields, aliases)
                control_label = _control_label(control)
                span = _control_span(control, paragraph)
                if span is not None:
                    controlled_spans.append(span)
                checkbox = control.find(f"./{{{W}}}sdtPr/{{{W14}}}checkbox") is not None
                if checkbox and not BOOLEAN_KEY.match(control_key):
                    control_key, control_confidence = "", 0.0
                control_location = {**location, "control": control_index, "checkbox": checkbox}
                if span is not None:
                    control_location.update(start=span[0], end=span[1])
                mappings.append(_mapping(
                    semantic_fields, control_location,
                    "content_control", control_label, control_key, control_confidence,
                    label=control_label or ("未命名复选框" if checkbox else "未命名内容控件"),
                ))
            for image_index, image in enumerate(_pictures(paragraph)):
                container, _ = _picture_alternatives(image)
                metadata = container.xpath(".//wp:docPr/@descr | .//wp:docPr/@title", namespaces=NS)
                control = next(image.iterancestors(_q(W, "sdt")), None)
                labels = [*metadata, _control_label(control) if control is not None else ""]
                recognized = any(
                    _detect_field(label, semantic_fields, aliases)[0] == "firm.logo"
                    for label in labels
                )
                separate_alternative = next(container.iterancestors(_q(MC, "AlternateContent")), None) is not None
                if recognized and separate_alternative:
                    warnings.add("复杂兼容图形中的律所标识需分别核对各个图片位置。")
                mappings.append(_mapping(
                    semantic_fields, {**location, "image": image_index}, "replace_image",
                    "律所标识" if recognized else f"图片 {image_index + 1}",
                    "firm.logo" if recognized else "", 1.0 if recognized else 0.0,
                    label="图片（可指定为律所标识）", confirmed=recognized and not separate_alternative,
                ))
            text_mappings, seen_roles = _text_mappings(
                source, location, semantic_fields, aliases, role, _adjacent_cell_label(paragraph),
                _placeholder_interrupts(paragraph), controlled_spans, warnings,
            )
            mappings.extend(text_mappings)
            if seen_roles:
                party_context[column] = (next(iter(seen_roles)) if len(seen_roles) == 1 else "", index)
        if root.xpath(".//w:checkBox", namespaces=NS):
            warnings.add("旧式 Word 表单复选框按原样保留，可换成带字段标签的内容控件。")
    if any(not item["confirmed"] for item in mappings):
        warnings.add("可按需确认建议。未设置字段的位置保留原文和图片。")
    if not any(item["semantic_key"] for item in mappings):
        warnings.add("未识别到可直接匹配的字段，可通过模板段落选择填写位置。")
    if len(mappings) > MAX_MAPPINGS:
        raise ValueError("Word 模板字段或候选位置超过 1000 项")
    for order, item in enumerate(mappings):
        item["sort_order"] = order
    return structure, mappings, sorted(warnings)


def _pictures_in_control(control: etree._Element) -> bool:
    return bool(control.xpath(".//w:drawing | .//w:pict", namespaces=NS))


def _content_nodes(control: etree._Element, paragraph: etree._Element) -> list[etree._Element]:
    return [
        node for node in _nodes(paragraph)
        if any(parent is control for parent in node.iterancestors(_q(W, "sdt")))
    ]


def _span(source: str, locator: dict[str, Any], token: str, mode: str) -> tuple[int, int]:
    if mode == "insert_text" and "start" not in locator and "end" not in locator and not token:
        return len(source), len(source)
    start, end = locator.get("start"), locator.get("end")
    if (
        type(start) is int and type(end) is int
        and 0 <= start <= end <= len(source) and token == source[start:end]
        and (start == end if mode == "insert_text" else start != end or mode == "fill_blank")
    ):
        return start, end
    raise ValueError("无法确定要替换的原文，请重新选择字段位置")


def _prepare_mappings(
    template: _WordTemplate, mappings: list[dict[str, Any]],
    fields: dict[str, dict[str, Any]] | None,
) -> list[tuple[dict[str, Any], etree._Element | None, etree._Element | None]]:
    if not isinstance(mappings, list) or len(mappings) > MAX_MAPPINGS:
        raise ValueError("模板映射最多支持 1000 项")
    positioned: list[tuple[dict[str, Any], etree._Element | None, etree._Element | None]] = []
    ranges: dict[tuple[str, int], list[tuple[int, int]]] = defaultdict(list)
    paragraph_interrupts: dict[etree._Element, list[int]] = {}
    selected: set[etree._Element] = set()
    for order, item in enumerate(mappings):
        if not isinstance(item, dict) or not isinstance(item.get("locator"), dict):
            raise ValueError("字段映射格式无效")
        locator = dict(item["locator"])
        key = item.get("semantic_key") or ""
        mode = item.get("fill_type") or "replace_token"
        token = item.get("token_text") or ""
        if not all(isinstance(value, str) for value in (key, mode, token)):
            raise ValueError("字段映射格式无效")
        confirmed = bool(item.get("confirmed", True)) and bool(key)
        if confirmed and fields is not None and key not in fields:
            raise ValueError("存在 Stella 不支持的合同字段，请重新选择")
        try:
            confidence = float(item.get("confidence") or 0)
        except (TypeError, ValueError) as exc:
            raise ValueError("字段映射置信度格式无效") from exc
        if not isfinite(confidence) or not 0 <= confidence <= 1:
            raise ValueError("字段映射置信度超出范围")
        normalized = {
            "semantic_key": key,
            "label": (fields or {}).get(key, {}).get("label") or str(item.get("label") or key),
            "locator": locator,
            "fill_type": mode,
            "token_text": token,
            "required": bool(item.get("required")),
            "confidence": confidence,
            "confirmed": confirmed,
            "sort_order": order,
        }
        if not confirmed:
            positioned.append((normalized, None, None))
            continue
        part, paragraph = template.paragraph(locator)
        if paragraph in template.fee_markers:
            raise ValueError("收费方案起止标记不能映射为合同字段")
        locator.pop("fee_plan", None)
        if paragraph in template.paragraph_fee_plans:
            locator["fee_plan"] = template.paragraph_fee_plans[paragraph]
        source = _text(paragraph)
        if locator.get("source") != source:
            raise ValueError("Word 模板内容已变更，请重新分析并确认映射")
        target: etree._Element | None = None
        span: tuple[int, int] | None = None
        if mode == "content_control":
            control_id = locator.get("control")
            if (
                not isinstance(control_id, int) or isinstance(control_id, bool)
                or not 0 <= control_id < len(template.controls[part])
            ):
                raise ValueError("找不到对应的 Word 内容控件")
            target = template.controls[part][control_id]
            if _control_paragraph(target) is not paragraph:
                raise ValueError("该 Word 内容控件无法填写所选字段")
            if target.find(f"./{{{W}}}sdtPr/{{{W14}}}checkbox") is not None and not BOOLEAN_KEY.match(key):
                raise ValueError("Word 复选框需要对应一项代理权限、收费方案或委托事项类型")
            span = _control_span(target, paragraph)
        elif mode == "replace_image":
            pictures = _pictures(paragraph)
            image_id = locator.get("image")
            if key != "firm.logo" or (
                not isinstance(image_id, int) or isinstance(image_id, bool)
                or not 0 <= image_id < len(pictures)
            ):
                raise ValueError("请为图片指定有效的律所标识映射")
            target = pictures[image_id]
        elif mode in {"replace_text", "replace_token", "insert_text", "fill_blank"}:
            span = _span(source, locator, token, mode)
            if paragraph not in paragraph_interrupts:
                paragraph_interrupts[paragraph] = _placeholder_interrupts(paragraph)
            if _crosses_placeholder_interrupt(span, paragraph_interrupts[paragraph]):
                raise ValueError("字段跨越换行、制表符或图片，请分别选择位置")
        else:
            raise ValueError("存在未识别的映射方式")
        if target is not None:
            if target in selected:
                raise ValueError("同一 Word 位置不能重复映射")
            selected.add(target)
        if span is not None:
            locator["start"], locator["end"] = span
            existing = ranges[(part, locator["paragraph"])]
            if any(_overlaps(span, other) for other in existing):
                raise ValueError("同一段落中的字段位置重叠，请保留其中一个映射")
            existing.append(span)
        positioned.append((normalized, paragraph, target))
    return positioned


def _overlaps(first: tuple[int, int], second: tuple[int, int]) -> bool:
    start, end = first
    other_start, other_end = second
    if start == end == other_start == other_end:
        return True
    return start < other_end and other_start < end


def _control_span(control: etree._Element, paragraph: etree._Element) -> tuple[int, int] | None:
    controlled_nodes = set(_content_nodes(control, paragraph))
    if not controlled_nodes:
        return None
    offset = 0
    start = None
    end = 0
    for node in _nodes(paragraph):
        length = len(node.text or "")
        if node in controlled_nodes:
            if start is None:
                start = offset
            end = offset + length
        offset += length
    return (start, end) if start is not None else None


def validate_mappings(
    path: Path, mappings: list[dict[str, Any]], semantic_fields: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Validate selected locators against the original template before persisting them."""
    result = _prepare_mappings(_WordTemplate(path), mappings, semantic_fields)
    return [mapping for mapping, _paragraph, _target in result]


def _set_text(node: etree._Element, text: str) -> None:
    node.text = text
    attribute = _q("http://www.w3.org/XML/1998/namespace", "space")
    if text != text.strip():
        node.set(attribute, "preserve")
    else:
        node.attrib.pop(attribute, None)


def _text_elements(value: str) -> list[etree._Element]:
    value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", value)
    nodes: list[etree._Element] = []
    for chunk in re.split(r"(\r\n?|\n|\t)", value):
        if chunk in {"\n", "\r", "\r\n", "\t"}:
            nodes.append(etree.Element(_q(W, "tab" if chunk == "\t" else "br")))
        elif chunk:
            node = etree.Element(_q(W, "t"))
            _set_text(node, chunk)
            nodes.append(node)
    return nodes


def _insert_outside_field(
    container: etree._Element, node: etree._Element, nodes: list[etree._Element],
    *, after: bool, elements: list[etree._Element],
) -> bool:
    """An insertion at the outside edge of a hyperlink or control stays outside it."""
    wrappers = []
    for ancestor in node.iterancestors():
        if ancestor is container:
            break
        if ancestor.tag in {_q(W, "hyperlink"), _q(W, "sdt"), _q(W, "fldSimple")}:
            wrappers.append(ancestor)
    for wrapper in reversed(wrappers):
        contained = [text for text in nodes if wrapper in text.iterancestors() and text.text]
        if contained and contained[-1 if after else 0] is node:
            run = etree.Element(_q(W, "r"))
            style = node.getparent().find(_q(W, "rPr"))
            if style is not None:
                run.append(deepcopy(style))
            run.extend(elements)
            if after:
                wrapper.addnext(run)
            else:
                wrapper.addprevious(run)
            return True
    return False


def _replace_span(
    container: etree._Element, nodes: list[etree._Element], start: int, end: int,
    elements: list[etree._Element],
) -> None:
    if not nodes:
        if elements:
            runs = container.findall(_q(W, "r"))
            if runs:
                run = runs[-1]
            else:
                run = etree.SubElement(container, _q(W, "r"))
                style = container.find(f"./{{{W}}}pPr/{{{W}}}rPr")
                if style is not None:
                    run_style = deepcopy(style)
                    for change in run_style.xpath(
                        "./w:ins | ./w:del | ./w:moveFrom | ./w:moveTo | ./w:rPrChange", namespaces=NS,
                    ):
                        run_style.remove(change)
                    run.append(run_style)
            run.extend(elements)
        return
    offsets = [0]
    for node in nodes:
        offsets.append(offsets[-1] + len(node.text or ""))
    at_caret = start == end and container.tag == _q(W, "p")
    if at_caret and start:
        first = next((index for index in range(len(nodes)) if offsets[index + 1] >= start), len(nodes) - 1)
    else:
        first = next((index for index in range(len(nodes)) if offsets[index + 1] > start), len(nodes) - 1)
    last = next((index for index in range(first, len(nodes)) if offsets[index + 1] >= end), len(nodes) - 1)
    node = nodes[first]
    if at_caret and elements and start in (offsets[first], offsets[first + 1]):
        if _insert_outside_field(
            container, node, nodes, after=start == offsets[first + 1], elements=elements,
        ):
            return
    prefix = (node.text or "")[:start - offsets[first]]
    tail = (nodes[last].text or "")[end - offsets[last]:]
    text_tag = _q(W, "t")
    if elements and elements[0].tag == text_tag:
        prefix += elements[0].text or ""
        elements = elements[1:]
    if first != last:
        for removed in nodes[first + 1:last]:
            _set_text(removed, "")
        _set_text(nodes[last], tail)
    elif not elements:
        prefix += tail
    elif tail:
        if elements[-1].tag == text_tag:
            _set_text(elements[-1], (elements[-1].text or "") + tail)
        else:
            tail_node = etree.Element(text_tag)
            _set_text(tail_node, tail)
            elements = [*elements, tail_node]
    _set_text(node, prefix)
    for element in reversed(elements):
        node.addnext(element)
    if elements and not prefix:
        node.getparent().remove(node)


def _fill_checkbox(properties: etree._Element, checked: bool) -> str:
    checkbox = properties.find(_q(W14, "checkbox"))
    state = checkbox.find(_q(W14, "checked"))
    if state is None:
        state = etree.Element(_q(W14, "checked"))
        checkbox.insert(0, state)
    state.set(_q(W14, "val"), "1" if checked else "0")
    style = checkbox.find(_q(W14, "checkedState" if checked else "uncheckedState"))
    if style is not None:
        try:
            return chr(int(style.get(_q(W14, "val"), ""), 16))
        except (ValueError, OverflowError):
            pass
    return "☑" if checked else "☐"


def _fill_control(
    control: etree._Element, paragraph: etree._Element, value: str,
    elements: list[etree._Element] | None = None,
) -> None:
    contents = control.find(_q(W, "sdtContent"))
    properties = control.find(_q(W, "sdtPr"))
    if properties is not None:
        for name in ("showingPlcHdr", "dataBinding"):
            item = properties.find(_q(W, name))
            if item is not None:
                properties.remove(item)
        if properties.find(_q(W14, "checkbox")) is not None:
            value = _fill_checkbox(properties, _is_checked(value))
    nodes = _content_nodes(control, paragraph)
    container = paragraph if paragraph.getparent() is contents else contents
    length = sum(len(node.text or "") for node in nodes)
    _replace_span(container, nodes, 0, length, _text_elements(value) if elements is None else elements)


def _is_checked(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "☑", "☒"}


def _as_logo(logo: bytes | None) -> tuple[bytes | None, tuple[int, int]]:
    if not logo:
        return None, (0, 0)
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(BytesIO(logo)) as image:
            if image.format not in {"PNG", "WEBP"} or max(image.size) > 4096:
                raise ValueError("律所标识必须是尺寸不超过 4096 像素的 PNG 或 WebP")
            if image.format == "PNG":
                image.verify()
                return logo, image.size
            normalized = image.convert("RGBA")
            output = BytesIO()
            normalized.save(output, format="PNG")
            return output.getvalue(), normalized.size
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise ValueError("律所标识不是可用的图片，请在设置中重新上传") from exc


def _inline_logo(
    template: _WordTemplate, part: str, logo: bytes, size: tuple[int, int],
) -> etree._Element:
    from docx.oxml.shape import CT_Inline

    width, height = size
    ratio = min(1_920_240 / width, 640_080 / height)
    root = template.parts[part]
    identifier = max(
        (int(item.get("id")) for item in root.iter(_q(WP, "docPr")) if item.get("id", "").isdigit()),
        default=0,
    ) + 1
    relationship = template.logo_relationship(part, logo)
    inline = CT_Inline.new_pic_inline(
        identifier, relationship, "firm-logo.png", round(width * ratio), round(height * ratio)
    )
    drawing = etree.Element(_q(W, "drawing"))
    drawing.append(inline)
    return drawing


def _replace_picture(
    template: _WordTemplate, part: str, picture: etree._Element, logo: bytes,
) -> None:
    _, alternatives = _picture_alternatives(picture)
    identifier = template.logo_relationship(part, logo)
    for original in alternatives:
        template.replaced_picture_ids[part].update(_relationship_ids(original))
        for extension in original.findall(_q(A, "extLst")):
            original.remove(extension)
        for attribute in (_q(R, "embed"), _q(R, "id"), _q(OFFICE, "relid")):
            if attribute in original.attrib:
                original.set(attribute, identifier)


def fill_docx(
    path: Path, mappings: list[dict[str, Any]], values: dict[str, str], *, logo: bytes | None = None,
    transform: Callable[[_WordTemplate], None] | None = None,
    anchors: dict[str, str] | None = None,
) -> tuple[bytes, list[str]]:
    """Fill selected fields in the original package, returning named missing inputs."""
    template = _WordTemplate(path)
    positioned = [
        item for item in _prepare_mappings(template, mappings, None) if item[1] is not None
    ]
    plan = None
    if template.fee_blocks:
        plan = values.get("engagement.fee_plan") or template.fee_blocks[0].plan
        if not any(block.plan == plan for block in template.fee_blocks) and not any(
            item[0]["semantic_key"] == "engagement.fee_clause" and not item[0]["locator"].get("fee_plan")
            for item in positioned
        ):
            raise ValueError("当前 Word 模板没有所选收费方式的条款，请切换收费方式或合同模板")
        positioned = [
            item for item in positioned if item[0]["locator"].get("fee_plan", plan) == plan
        ]
        _apply_fee_blocks(template, plan)
    logo, logo_size = _as_logo(logo if any(item[0]["semantic_key"] == "firm.logo" for item in positioned) else None)
    missing: list[str] = []
    # Right-to-left replacements leave the original offsets of earlier fields intact.
    positioned.sort(key=lambda item: (
        item[0]["locator"].get("start", -1), item[0]["locator"].get("end", -1),
    ), reverse=True)
    for mapping, paragraph, target in positioned:
        key = mapping["semantic_key"]
        mode = mapping["fill_type"]
        location = mapping["locator"]
        part = location["part"]
        raw_value = values.get(key)
        value = str(raw_value) if raw_value is not None else ""
        if mapping["required"] and (not logo if key == "firm.logo" else not value.strip()):
            missing.append(mapping["label"] or key)
        if mode == "replace_image":
            if logo:
                _replace_picture(template, part, target, logo)
                template.changed.add(part)
            continue
        if not value.strip() and key != "firm.logo" and mode != "replace_token":
            continue
        if key != "firm.logo" and not BOOLEAN_KEY.match(key) and mode != "content_control" and value == mapping["token_text"]:
            continue
        if key == "firm.logo":
            elements = [_inline_logo(template, part, logo, logo_size)] if logo else []
        else:
            if BOOLEAN_KEY.match(key):
                value = "☑" if _is_checked(value) else "☐"
            elements = _text_elements(value)
        if mode == "content_control":
            _fill_control(target, paragraph, value, elements if key == "firm.logo" else None)
        else:
            _replace_span(paragraph, _nodes(paragraph), location["start"], location["end"], elements)
        template.changed.add(part)
    if transform is not None:
        transform(template)
    if plan is not None:
        selected_blocks = [block for block in template.fee_blocks if block.plan == plan]
        for block in selected_blocks:
            for paragraph in block.paragraphs():
                source = _text(paragraph)
                if source.strip():
                    label = FEE_OPTION_LABEL.match(source)
                    if label:
                        _replace_span(paragraph, _nodes(paragraph), 0, label.end(), [])
                    break
        if anchors is not None:
            selected = (_text(paragraph).strip() for block in selected_blocks for paragraph in block.paragraphs())
            anchor = next(filter(None, selected), "")
            if anchor:
                anchors["fee.anchor"] = anchor
    return template.write(), list(dict.fromkeys(missing))


def _apply_fee_blocks(template: _WordTemplate, plan: str) -> None:
    affected_cells = set()
    for block in template.fee_blocks:
        parent = block.opening.getparent()
        remove = (block.opening, block.closing) if block.plan == plan else (
            block.opening, *block.content, block.closing,
        )
        for item in remove:
            template.replaced_picture_ids[MAIN].update(_relationship_ids(item))
            parent.remove(item)
        if parent.tag == _q(W, "tc"):
            affected_cells.add(parent)
    for cell in affected_cells:
        if not len(cell) or cell[-1].tag != _q(W, "p"):
            etree.SubElement(cell, _q(W, "p"))
    template.changed.add(MAIN)
