from bs4 import BeautifulSoup
from docx import Document

from backend.article_document_import import parse_docx
from backend.article_structure import classify_article_block
from backend.article_text import html_to_processing_text
from backend.library_law_review import law_text_evidence
from backend.web_article_html import extract_web_article_html

from backend.main import (
    _merge_pdf_page_text,
    _split_article_paragraphs,
    normalize_content,
    text_to_article_html,
)


def test_conservative_structure_classification():
    assert classify_article_block("第一章 总则") == "body-heading"
    assert classify_article_block("第二节 受理") == "body-heading-secondary"
    assert classify_article_block("裁判要旨") == "body-label-heading"
    assert classify_article_block("（2021）最高法民申5326号") == "body-document-meta"
    assert classify_article_block("一、二审法院据此认定存在垫付") == ""
    assert classify_article_block("（一）大型基础设施、公用事业等关系社会公共利益的项目；") == "body-list-item"
    assert classify_article_block("(1)对象广泛性。正文说明") == "body-list-item"
    assert classify_article_block("一、合同效力") == "body-heading"
    assert classify_article_block("二、实质合并审查趋严，明确协调审理、集中管辖的替代路径") == "body-heading"
    assert classify_article_block("三、这是一个普通列举项；") == ""
    assert classify_article_block("（一）合同效力") == "body-list-item"
    assert classify_article_block("（一）合同效力", explicit_heading=True) == "body-heading-secondary"


def test_plain_text_html_uses_list_and_meta_classes():
    html = text_to_article_html(
        "第一章 总则\n（2021）最高法民申5326号\n（一）申请人基本情况；\n一、合同效力"
    )
    assert '<p class="body-heading">第一章 总则</p>' in html
    assert '<p class="body-document-meta">（2021）最高法民申5326号</p>' in html
    assert '<p class="body-list-item">（一）申请人基本情况；</p>' in html
    assert '<p class="body-heading">一、合同效力</p>' in html


def test_word_toc_ends_before_first_body_chapter_and_section(tmp_path):
    doc = Document()
    entries = ['第一章 总 则', '第一节 一般规定', '第二章 登记', '第一节 一般规定']
    for line in ['目　录', *entries, '第一章　总则', '第一节　一般规定', '第一条　适用本规定。']:
        doc.add_paragraph(line)
    path = tmp_path / 'chapters.docx'
    doc.save(path)
    body = BeautifulSoup(parse_docx(str(path))['content'], 'html.parser')
    assert [p.get_text() for p in body.select('p.body-toc-entry')] == entries
    assert body.select_one('p.body-heading').get_text() == '第一章　总则'
    assert body.select_one('p.body-heading-secondary').get_text() == '第一节　一般规定'


def test_word_statute_breaks_keep_provisions_subparagraphs_and_inline_styles(tmp_path):
    doc = Document()
    paragraph = doc.add_paragraph('第八条　适用本规定。\n 第九')
    paragraph.add_run('条　申请人提交')
    paragraph.add_run('以下材料：\n （一）申请书；').italic = True
    paragraph.add_run('\n （二）附件 <甲> & 乙。\n 同条第二款参照第八条规定。\n')
    paragraph.add_run('第十条').bold = True
    paragraph.add_run('　其他事项。').underline = True
    path = tmp_path / 'statute.docx'
    doc.save(path)
    content = parse_docx(str(path), preserve_source_format=True)['content']
    body = BeautifulSoup(content, 'html.parser')
    lines = [line.strip() for line in paragraph.text.splitlines()]
    assert [p.get_text() for p in body.select('p')] == lines
    assert [s.get_text() for s in body.select('p > strong')] == ['第八条', '第九条', '第十条']
    assert [p.get_text() for p in body.select('p.body-list-item')] == lines[2:4]
    assert [e.get_text().strip() for e in body.select('em')] == ['以下材料：', '（一）申请书；']
    assert body.u.get_text().strip() == '其他事项。'
    assert len(_split_article_paragraphs(content)) == len(lines)
    assert not law_text_evidence(paragraph.text, html_to_processing_text(content))


def test_word_manual_break_and_provision_references_stay_inside_ordinary_text(tmp_path):
    doc = Document()
    doc.add_paragraph('第九条规定如下。\n文中援引第十条 及其他规定。')
    path = tmp_path / 'notes.docx'
    doc.save(path)
    body = BeautifulSoup(parse_docx(str(path))['content'], 'html.parser')
    assert len(body.select('p')) == 1
    assert body.p.br and not body.strong
    assert body.p.get_text('\n') == doc.paragraphs[0].text


def test_paragraph_index_does_not_use_list_item_as_heading_context():
    content = """
    <p class="body-heading">第一章 总则</p>
    <p>第一条 本法适用于相关活动。</p>
    <p class="body-list-item">（一）大型基础设施项目；</p>
    <p>前款项目应当依法办理审批手续。</p>
    """
    paragraphs = _split_article_paragraphs(content)
    assert paragraphs[-1]["heading"] == "第一章 总则"
    assert any(item["text"].startswith("（一）") for item in paragraphs)


def test_normalizer_preserves_source_boundaries_and_repairs_punctuation_fragment():
    raw = "一、二审法院据此认定\n，建工公司具有诉讼主体资格。\n\n公司公司治理规则"
    normalized = normalize_content(raw)
    assert "一、二审法院据此认定，建工公司具有诉讼主体资格。" in normalized
    assert "公司公司治理规则" in normalized


def test_pdf_line_merge_respects_structural_and_list_boundaries():
    merged, _ = _merge_pdf_page_text(
        "第一章 总则\n第一条 本法适用于相关活动。\n（一）第一类项目；\n（二）第二类项目。"
    )
    paragraphs = merged.split("\n\n")
    assert paragraphs[0] == "第一章 总则"
    assert paragraphs[1].startswith("第一条")
    assert paragraphs[2].startswith("（一）")
    assert paragraphs[3].startswith("（二）")


def test_weixin_bold_emphasis_is_not_automatically_a_heading():
    soup = BeautifulSoup(
        "<div>"
        "<section><strong>一、二审法院据此认定</strong><span>，该合同合法有效。</span></section>"
        "<p><strong>（一）大型基础设施、公用事业项目；</strong></p>"
        "<section><strong>一、合同效力</strong></section>"
        "</div>",
        "html.parser",
    )
    html = extract_web_article_html(soup.div, 'https://example.com/post')
    assert BeautifulSoup(html, "html.parser").p.get_text() == "一、二审法院据此认定，该合同合法有效。"
    assert '<p><strong>（一）大型基础设施、公用事业项目；</strong></p>' in html
    assert '<h2><strong>一、合同效力</strong></h2>' in html


def test_major_numbered_heading_with_internal_commas_survives_weixin_import():
    soup = BeautifulSoup(
        "<div>"
        "<p>前言</p>"
        "<p><strong>一、破产案件原则上由开发项目所在地法院管辖</strong></p>"
        "<p><strong>二、实质合并审查趋严，明确协调审理、集中管辖的替代路径</strong></p>"
        "<p><strong>三、明确前期风险处置专班、预重整机构可直接转任管理人</strong></p>"
        "</div>",
        "html.parser",
    )
    html = extract_web_article_html(soup.div, 'https://example.com/post')
    assert '<h2><strong>二、实质合并审查趋严，明确协调审理、集中管辖的替代路径</strong></h2>' in html
