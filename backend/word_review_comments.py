"""Native review comments for generated Word documents (python-docx 1.1)."""
from __future__ import annotations

import datetime
import re

from docx.opc.constants import CONTENT_TYPE as CT, RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import XmlPart
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn


class ReviewComments:
    """Attach to complete paragraph runs without rewriting or splitting the text."""

    def __init__(self, doc):
        self.doc = doc
        self.notes = {}

    def add(self, paragraph, text):
        if paragraph is None or not text:
            return
        text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", str(text)).strip()
        if text:
            self.notes.setdefault(paragraph, {})[text] = None

    def apply(self):
        if not self.notes:
            return
        doc_part = self.doc.part
        try:
            part = doc_part.part_related_by(RT.COMMENTS)
        except KeyError:
            part = XmlPart(PackURI("/word/comments.xml"), CT.WML_COMMENTS,
                           OxmlElement("w:comments"), doc_part.package)
            doc_part.relate_to(part, RT.COMMENTS)
        root = part.element if isinstance(part, XmlPart) else parse_xml(part.blob)
        ids = {c.get(qn("w:id")) for c in root}
        next_id = 0
        date = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        for paragraph, notes in self.notes.items():
            while str(next_id) in ids:
                next_id += 1
            ident = str(next_id)
            next_id += 1
            comment = OxmlElement("w:comment")
            comment.set(qn("w:id"), ident)
            comment.set(qn("w:author"), "Stella")
            comment.set(qn("w:date"), date)
            root.append(comment)
            for note in notes:
                for line in note.splitlines():
                    comment.append(OxmlElement("w:p"))
                    comment[-1].add_r().add_t(line)
            # Keep pPr in first position. Start/end at existing run boundaries
            # so Word can still shape the original text and position its fields.
            start = OxmlElement("w:commentRangeStart")
            end = OxmlElement("w:commentRangeEnd")
            ref = OxmlElement("w:commentReference")
            for node in (start, end, ref):
                node.set(qn("w:id"), ident)
            paragraph.insert(int(paragraph.find(qn("w:pPr")) is not None), start)
            paragraph.append(end)
            paragraph.add_r().append(ref)
        if not isinstance(part, XmlPart):
            # Existing comments in a template load as a generic OPC part in 1.1.
            from docx.opc.oxml import serialize_part_xml
            part._blob = serialize_part_xml(root)
        self.notes.clear()


_SOURCE_NOTICE = re.compile(r'\r?\n[ \t]*\r?\n[ \t]*>[ \t]*来源提示[：:]([^\r\n]+)\s*\Z')
_BODY_RESUMES = re.compile(r'^(?:【?(?:文书)?正文】?(?:[：:]|$)|附(?:件|表|录)?[一二三四五六七八九十\d]*[：:]|\[\^\d+\]:)')


def source_notice(answer):
    """The app appends these warnings outside an individual text artifact."""
    match = _SOURCE_NOTICE.search(answer)
    return match[1].strip() if match else ''


def _chat_notices(answer, context):
    """Move the app's own notices out of the draft. User prose can say 待核实."""
    match = _SOURCE_NOTICE.search(answer)
    if not match and not context:
        return answer, []
    status = match[1].strip() if match else context
    # An attachment must not inherit unrelated warnings from other attachments.
    notes = [status] if match else []
    if match:
        answer = answer[:match.start()]

    # The chat guards have already withdrawn an unsupported assertion.
    # Require the matching system warning as well as the replacement syntax.
    def move(found):
        notes.append(found[0])
        return ''

    if '已撤回将复核提示当作原文的表述' in status:
        answer = re.sub(r'(?<!\w)待核实。复核提示不能作为原文依据。?', move, answer)
    if '已撤回所引文件片段不足以证实的归纳' in status:
        answer = re.sub(r'(?<!\w)待核实。(?:引文|本轮引用片段中|另见|所引材料的陈述来源)'
                        r'[^。！？；\n|]{1,160}。?(?=[ \t]*(?:【依据|\[(?:FILE|文件)))', move, answer)
    if '所述给付方向与原判主文不一致' in status:
        answer = re.sub(r'给付方向与原判相反，待核实（[^）\n]{1,48}）', move, answer)
    if '处类案方向判断未通过同案原文核对' in status:
        answer = re.sub(r'(?m)^待核实。未在同一裁判的查明事实和裁判理由中核实引文，暂不判断支持方向。', move, answer)
    if '处类案引文与所标支持方向未能对应' in status:
        answer = re.sub(r'(?m)^待核实。(?:裁判引文|引文|所引裁判|所标方向|本审未明确|所问行为)'
                        r'[^。！？；\n|]{1,160}。(?=【依据)', move, answer)
    return answer, notes


def separate_review_notices(answer, *, context=''):
    """Separate only sections explicitly marked as outside the document."""
    answer, notes = _chat_notices(answer, context)
    if '正' not in answer or '文' not in answer:
        return answer, notes

    from .word_sample import _DATE, _REVIEW, _SECTION, _SIGNER, _plain
    from .word_sample_notes import fenced_lines

    lines = answer.splitlines(keepends=True)
    literal = set(fenced_lines(lines))
    kept, pending = [], []
    depth = 0
    for i, line in enumerate(lines):
        protected = i in literal or line.startswith(('    ', '\t')) or line.lstrip().startswith('>')
        heading = re.match(r'^(#{1,10})\s+', line.lstrip()) if not protected else None
        key = '' if protected else _plain(line)
        marked = _REVIEW.fullmatch(key)
        if pending:
            # A labelled appendix ends at its next peer, a new substantive
            # pleading section, the signature, exhibits or footnote definitions.
            boundary = (marked or (heading and len(heading[1]) <= depth)
                        or key in ('此致', '谨致', '敬呈', '呈送', '---', '***')
                        or _SECTION.fullmatch(key) or _SIGNER.match(key) or _DATE.fullmatch(key)
                        or _BODY_RESUMES.match(key))
            if boundary:
                notes.append(''.join(pending).strip())
                pending.clear()
        if marked:
            depth = len(heading[1]) if heading else 10
        if marked or pending:
            pending.append(line)
        else:
            kept.append(line)
    if pending:
        notes.append(''.join(pending).strip())
    return ''.join(kept), notes
