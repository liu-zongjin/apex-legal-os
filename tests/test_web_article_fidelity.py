"""Import regression fixtures for WeChat and general web layouts."""

from pathlib import Path
from unittest.mock import Mock, patch

from bs4 import BeautifulSoup
import requests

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
