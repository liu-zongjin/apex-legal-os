"""Import regression fixtures for WeChat and general web layouts."""

from pathlib import Path
from unittest.mock import Mock, patch

from bs4 import BeautifulSoup
import requests
import pytest

from backend.article_authors import identify_author
from backend.article_text import html_to_processing_text
from backend.article_web_import import fetch_webpage
from backend.web_article_html import extract_web_article_html

FIXTURE = Path(__file__).parent / "fixtures/weixin-article-fidelity.html"
URL = "https://mp.weixin.qq.com/s/anonymous"


def import_fixture(url=URL, html=None):
    text = FIXTURE.read_text() if html is None else html
    response = Mock(text=text, content=text.encode(), headers={"content-type": "text/html"},
                    apparent_encoding="utf-8", url=url)
    with patch.object(requests, "get", return_value=response):
        return fetch_webpage(url, read_pdf=Mock())


@pytest.mark.parametrize("title,body,expected", [
    ("【审判笔记】周宁：实务疑问", "责任编辑：李明", "周宁"),
    ("示例大学何明 | 合同争议", "编辑：李明", "何明"),
    ("合同实务培训PPT（周宁）", "编辑：李明", "周宁"),
    ("周宁律师：争议处理", "原文", "周宁"),
    ("周宁 李明：履行要点", "排版：王平", "周宁、李明"),
    ("最高院法官会议纪要汇总", "原文", "最高人民法院"),
    ("最高人民法院第二巡回法庭法官会议纪要", "原文", "最高人民法院"),
    ("广东高院发布典型案例", "原文", "广东省高级人民法院"),
    ("示例通知", "发文机关：广东高院", "广东省高级人民法院"),
    ("住建部对有关问题的答复", "原文", "住建部"),
    ("中国人民银行公告", "原文", "中国人民银行"),
    ("最高院法官会议纪要汇总", "本文作者：周宁（示例大学）、王明（示例所）", "周宁、王明"),
    ("解读要点", "原文作者：示例律师事务所 张明律师", "张明"),
    ("解读要点", "【作者】周宁、王明等", "周宁、王明"),
    ("解读要点", "作者：王明，李军，律师。", "王明、李军"),
    ("最高人民法院民一庭负责人就某解释答记者问", "原文", "最高人民法院"),
    ("示例仲裁委员会仲裁规则（2026年）", "原文", "示例仲裁委员会"),
    ("商事仲裁：从规则到实务", "编辑：王明", "案例研究与实务"),
    ("实务研究｜某某争议", "作者简介：王明，法学博士。", "王明"),
    ("执行篇 | 判例汇编", "作者：未知？\n编辑：王明", "案例研究与实务"),
    ("某法规解读", "原文提到最高人民法院发布了相关案例。", "案例研究与实务"),
])
def test_wechat_attribution_prioritizes_byline_then_issuer_then_profile(title, body, expected):
    article = import_fixture(html=f"""
      <title>微信公众平台</title><meta name="author" content="案例研究与实务">
      <h1 id="activity-name">{title}</h1><a id="js_name">案例研究与实务</a>
      <div id="js_content"><p>{'匿名文章的正文内容，用于验证作者提取与段落结构。' * 12}</p>
      <p>{body}</p></div>""")
    assert article["author"] == expected
    assert "案例研究与实务" not in article["content"]


def test_ai_byline_with_affiliation_wins_over_publisher_and_account():
    text = "周宁（示例大学副教授）\n原文提到最高人民法院发布的案例。"
    person = {"name": "周宁", "kind": "person", "evidence": "周宁（示例大学副教授）"}
    institution = {"name": "最高人民法院", "kind": "institution", "evidence": "最高人民法院发布的案例"}
    assert identify_author("最高院法官会议纪要汇总", text, URL, account="示例笔记", model=person).name == "周宁"
    assert identify_author("会议纪要综述", text, URL, account="示例笔记", model=institution).name == "示例笔记"


def test_platform_account_must_come_from_current_article():
    for url, markup, name in [
        (URL, '<a id="js_name">商事案例研究与专业实务交流中心</a>', "商事案例研究与专业实务交流中心"),
        ("https://m.toutiao.com/article/1/", '<div class="article-meta"><a href="/c/user/1/">法治笔记</a></div>', "法治笔记"),
        ("https://example.com/", '<a id="js_name">法治笔记</a>', ""),
    ]:
        html = '<h1>匿名资料</h1>' + markup + '<div id="js_content"><article>' + '原文分析。' * 50 + '</article></div>'
        assert import_fixture(url, html)["author"] == name
    text = "2025-09-01 18:00·法律观察号作品声明：个人观点、仅供参考"
    assert identify_author("实务", text, "https://toutiao.com/article/1").name == "法律观察号"
    assert identify_author("实务", text, "https://toutiao.com.example.test/").name == ""
    assert identify_author("实务", "原创 周宁 法治笔记 2026年6月30日", URL).name == "周宁"
    assert identify_author("实务", "微信公众号：今日头条", URL).name == ""
    assert identify_author("实务", "欢迎关注公众号司法专栏", URL, model={
        "kind": "account", "name": "司法专栏", "evidence": "欢迎关注公众号司法专栏"
    }).name == ""


@pytest.mark.parametrize("kind,name,quote", [
    ("person", "王明", "责任编辑：王明"),
    ("person", "王明", "原告王明"),
    ("person", "王明", "作者：王明"),
    ("institution", "最高人民法院", "根据最高人民法院发布的文件"),
    ("institution", "最高人民法院", "最高人民法院发布的文件"),
    ("account", "司法专栏", "欢迎订阅司法专栏"),
    ("person", "周宁", "原告王明"),
])
def test_model_cannot_substitute_a_mention_for_a_signature(kind, name, quote):
    text = "根据最高人民法院发布的文件，原告王明提出上诉。\n责任编辑：王明\n欢迎订阅司法专栏"
    raw = dict(kind=kind, name=name, evidence=quote)
    assert identify_author("案例讨论", text, URL, model=raw).name == ""


def test_wechat_import_preserves_structure_and_visual_styles():
    article = import_fixture()
    root = BeautifulSoup(article["content"], "html.parser").select_one(".body-web-import")
    assert article["title"] == "匿名公司回购实务笔记"
    entries = root.select(".body-web-toc-entry")
    assert len(entries) == 6
    assert entries[2].get_text() == "三交易条款的效力与履行"
    assert "color:#104f85" in entries[2].strong["style"]
    assert "border:1px solid #afccef" in entries[0].find_parent(class_="body-web-toc")["style"]
    main, sub = root.h2, root.h3
    assert "background:#ecf5ff" in main.parent["style"] and "display:flex" in main["style"]
    assert main.span.get_text() == "一"
    assert "border-left:3px solid #2869b8" in sub.parent["style"]
    assert len(root.find_all("h2")) == 6
    assert root.ol["start"] == "3" and root.ol.find("li", value="6").ul
    assert root.blockquote.p.get_text() == "同一术语在全文应保持一致。"
    assert root.figure.figcaption and root.img["src"] == "https://mp.weixin.qq.com/sample.png"
    assert root.img["width"] == "180" and root.table.th["colspan"] == "2"
    assert root.select_one('[href="#web-source-1"]') and root.select_one('[data-web-anchor="web-source-1"]')
    assert root.select_one('[href="https://mp.weixin.qq.com/s/reference"]')
    assert "核对合同约定与履行条件。重点审查价款" in html_to_processing_text(article["content"])
    assert "推荐内容" not in root.get_text()
    assert root.select_one("p strong").get_text() == "目录"
    assert root.select_one("p br")


def test_wechat_import_expands_vertical_rich_text_boxes():
    article = import_fixture(html="""
    <div id="activity-name">匿名案例汇编</div>
    <div id="js_content">
      <section>
        <h2>案例一</h2>
        <section><section><div style="height:380px;max-height:420px;overflow-y:auto;
          width:100%;padding:15px;background-color:#ebf5ff">
          <h3>案情简介</h3>
          <p>投资方与目标公司约定了股权回购的条件、价格和履行期限。</p>
          <h3>裁判结果</h3>
          <p>法院结合约定和履行情况认定回购条件成就，具体内容见<a href="/s/reference">参考案例</a>。</p>
          <h3>典型意义</h3>
          <p>当事人应保留上市筹备、股权交割以及履行催告等证据。</p>
        </div></section></section>
        <section><p><span>上下滑动</span><span> 查看更多</span></p><svg></svg></section>
      </section>
      <h2>案例二</h2>
      <section style="overflow:hidden scroll;max-height:22rem">
        <h3>裁判结果</h3><p>法院审查了股东签署的交易文件和投资款的支付凭证。</p>
      </section>
      <p style="height:30px;overflow-y:auto">向下滑动阅读更多</p>
      <div style="height:130px;overflow:auto hidden">
        <p>横向图文区域保留原有高度。</p>
      </div>
      <div style="height:90px;overflow-y:hidden!important;overflow:auto">
        <p>显式关闭了纵向滚动的其他内容。</p>
      </div>
      <p>上下滑动查看更多</p>
    </div>
    """)
    root = BeautifulSoup(article["content"], "html.parser").select_one(".body-web-import")
    first, second = root.select(".body-web-expanded-scroll")
    assert first["style"] == "width:100%;padding:15px;background-color:#ebf5ff"
    assert "style" not in second.attrs
    assert [heading.get_text() for heading in first.find_all("h3")] == ["案情简介", "裁判结果", "典型意义"]
    assert first.a["href"] == "https://mp.weixin.qq.com/s/reference"
    text = html_to_processing_text(article["content"])
    assert text.index("保留上市筹备") < text.index("案例二") < text.index("法院审查了股东")
    assert text.count("上下滑动查看更多") == 1 and "向下滑动阅读更多" not in text
    assert root.select_one('[style="height:130px"]').get_text(strip=True) == "横向图文区域保留原有高度。"
    assert root.select_one('[style="height:90px"]').get_text(strip=True) == "显式关闭了纵向滚动的其他内容。"


def test_general_web_uses_same_safe_html_and_preserves_repeated_content():
    article = import_fixture("https://example.com/news/article", """
    <title>参考手册</title>
    <main><header>站点导航</header><article><h1>参考手册</h1>
    <nav aria-label="Table of contents"><ol start="2">
    <li><a href="#second">Application</a></li><li><a href="#third">Scope</a></li>
    </ol></nav>
    <h2 id="second">Application</h2><p>This part explains <em>how</em> to apply the policy.</p>
    <p>This sentence is repeated deliberately.</p><p>This sentence is repeated deliberately.</p>
    <h2 id="third">Scope</h2><p>Additional context.</p></article></main>
    """)
    content = BeautifulSoup(article["content"], "html.parser")
    assert content.h1.get_text() == "参考手册"
    assert content.em.get_text() == "how"
    assert len(content.select(".body-web-toc li.body-web-toc-entry a")) == 2
    assert content.get_text().count("This sentence is repeated deliberately.") == 2
    assert "站点导航" not in content.get_text()


def test_legacy_external_article_uses_title_and_body_beside_publication_metadata():
    article = import_fixture("https://example.com/Content/2021/02-05/sample.html?utm_source=test", """
    <html><head><title>匿名律师事务所</title></head><body>
    <div class="ncont_header"><ul><li><a href="/">首页</a></li><li>走进律所</li></ul></div>
    <div class="ncont_main"><div class="ncont_wrap"><div class="ncont_part1">
      <div class="path"><a href="/Articles/">栏目入口</a></div>
      <div class="txt">匿名投融资研究（六） ——合同履行｜实务观察</div>
      <div class="tit"><span>发布时间：2021.02.05 19:56</span>
        <span>作者：示例研究组</span><span>来源：示例专栏</span></div>
      <div class="tet"><figure><img data-original="/media/cover.jpg"></figure>
        <p style="line-height:1.8">编者按：本文整理了合同履行中的常见争议。<br>
        <a href="../reference.html">参阅报告前文</a><br><br>
        <span style="font-weight:600">一、问题的提出</span><br><br>
        当事人约定以财产权利清偿债务，应当结合合同解释确定履行条件及法律效果。<br><br>
        <strong>二、合同履行</strong><br><br>
        清偿安排应结合履行顺序、交付方式、当事人意思表示以及第三人权益综合判断。<br><br>
        注释：<br>[1] 参见匿名研究资料。</p></div>
    </div></div><div class="ncont_part2">相关人员</div>
    <div class="ncont_part3">上一篇文章 <a href="/Articles/">返回列表</a></div></div>
    <div class="footer">免责声明</div></body></html>
    """)
    root = BeautifulSoup(article["content"], "html.parser").select_one(".body-web-import")
    assert article["title"] == "匿名投融资研究（六） ——合同履行｜实务观察"
    assert article["author"] == "示例研究组"
    assert root.img["src"] == "https://example.com/media/cover.jpg"
    assert root.a["href"] == "https://example.com/Content/2021/reference.html"
    assert [heading.get_text(strip=True) for heading in root.find_all("h2")] == ["一、问题的提出", "二、合同履行"]
    body_text = root.get_text(" ", strip=True)
    assert "编者按：本文整理了合同履行中的常见争议。" in body_text
    assert "[1] 参见匿名研究资料。" in body_text
    for unrelated in ("首页", "走进律所", "栏目入口", "相关人员", "上一篇文章", "返回列表", "免责声明"):
        assert unrelated not in body_text


def test_general_web_prefers_article_content_over_the_page_shell():
    article = import_fixture("https://example.com/insights/article", """
    <html><head><title>示例新闻站</title>
      <meta property="og:title" content="交易履行 - 实务问题｜研究笔记"></head>
    <body><header><h1>示例新闻站</h1><nav>站点导航</nav></header>
    <main id="content"><div class="sidebar">热门文章与订阅服务</div>
      <section itemprop="articleBody">
        <p>本篇讨论交易中出现的法律问题，并从当事人意思表示、合同义务以及履行情况出发，分析相关约定的效力和争议处理方法。</p>
        <nav aria-label="目录"><a href="#detail">具体分析</a></nav>
        <h2 id="detail">具体分析</h2><p>当事人应依据合同约定提交交易材料。</p>
      </section>
      <div class="related-articles">这几篇文章是站点另外推荐的内容。</div>
    </main></body></html>
    """)
    assert article["title"] == "交易履行 - 实务问题｜研究笔记"
    root = BeautifulSoup(article["content"], "html.parser").select_one(".body-web-import")
    assert root.p.get_text().startswith("本篇讨论")
    assert root.select_one(".body-web-toc a[href^='#web-source-']")
    assert "热门文章" not in root.get_text()
    assert "另外推荐" not in root.get_text()


def test_import_only_reemits_allowed_markup_urls_and_styles():
    source = BeautifulSoup("""
    <article><p style="color:rgb(15, 32, 51);background:url(https://example.invalid/pixel);
      position:fixed;z-index:90;margin:-100px;line-height:1.8" onclick="ignored">
      <strong>正常内容</strong><custom><b>也是正文</b></custom>
      <a href="javascript:ignored">无效链接</a>
      <img src="data:image/svg+xml;base64,AAAA">
      <img src="../image.png" onerror="ignored"><iframe src="/frame"></iframe>
      <span hidden>隐藏文字</span><span style="display:none!important">隐藏文字</span>
      <svg><text>装饰图</text></svg><style>样式表</style>
      </p></article>
    """, "html.parser")
    doc = BeautifulSoup(extract_web_article_html(source.article, "https://example.com/docs/page"), "html.parser")
    assert doc.p["style"] == "color:rgb(15, 32, 51);line-height:1.8"
    assert doc.b.get_text() == "也是正文"
    assert len(doc.find_all("img")) == 1 and doc.img["src"] == "https://example.com/image.png"
    assert "href" not in doc.a.attrs and "onclick" not in doc.p.attrs and "onerror" not in doc.img.attrs
    assert not doc.find(["iframe", "svg", "style", "custom"])
    assert "隐藏文字" not in doc.get_text()
