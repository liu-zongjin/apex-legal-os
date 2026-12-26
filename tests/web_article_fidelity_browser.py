"""Exercise imported article fidelity in the shipped Stella reader and editor.

Run from the repository root with python -m tests.web_article_fidelity_browser.
"""

import argparse
import asyncio
import json
import mimetypes
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from tests.test_web_article_fidelity import FIXTURE, import_fixture, URL

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
ORIGIN = "http://127.0.0.1:17882"


async def verify_dynamic_wechat_import(launch):
    from backend import article_web_import

    async def launch_fixture(chromium):
        browser = await chromium.launch(**launch)
        new_context = browser.new_context

        async def local_context(**options):
            context = await new_context(**options)

            async def respond(route):
                if route.request.url == URL:
                    # Simulate WeChat showing its initially hidden article after load.
                    html = FIXTURE.read_text().replace("display:none;font-size", "font-size")
                    html = html.replace('<div id="js_content"', '<a id="js_name">示例法研社</a><div id="js_content"')
                    await route.fulfill(content_type="text/html; charset=utf-8", body=html)
                else:
                    await route.abort()

            await context.route("**/*", respond)
            return context

        browser.new_context = local_context
        return browser

    with patch.object(article_web_import, "_launch_weixin_browser", new=launch_fixture):
        result = await article_web_import.fetch_weixin_article_async(URL)
    assert result["title"] == "匿名公司回购实务笔记"
    assert result["account"] == result["author"] == "示例法研社"
    assert "示例法研社" not in result["content"]
    assert result["directory_rows"] == [["材料", "交易合同"]]
    assert result["content"].count("body-web-toc-entry") == 6
    assert "border-left:3px solid #2869b8" in result["content"]
    assert "font-size:15px;line-height:1.9" in result["content"]


def verify_workbuddy_outline(page, article):
    from backend.workbuddy_articles import TocEntry, _toc_positions
    markup = """<title>合同纠纷实务</title><div id="js_content">
        <p style="margin-bottom:16px"><strong><u>材料清点</u></strong></p>
        <p>匿名案例中应当核对清单和签收记录。<br>核对步骤<br>逐件核实。</p>
        <p>交接时应清点全部材料，核实清单内容与签收时间，逐项记录差异并保留书面凭证。</p>
        <p>收到材料后</p><p>核对日期和份数，遇到差异及时回查交付清单。本例仅用于检验文章的排版与目录定位功能。</p>
        <p>对不同的证据材料逐项核对并归档保存，完成后记录日期及处理结果。</p>
        </div>"""
    article.update(import_fixture(html=markup))
    labels = ["材料清点", "核对步骤", "收到材料后"]
    selected = [TocEntry(text=t, level=n) for t, n in zip(labels, [1, 2, 1])]
    article["toc_positions"] = _toc_positions(article["content"], selected)
    page.reload()
    page.wait_for_function("appStartupComplete")
    page.evaluate("openArticleInTab(1, '合同纠纷实务')")
    body = page.locator(".tab-article-body-text .body-web-import").first
    body.locator("strong u").wait_for()
    links = page.locator(".sidebar-toc-link")
    assert [s.strip() for s in links.all_text_contents()] == labels
    assert "level-2" in links.nth(1).get_attribute("class")
    for i, label in enumerate(labels):
        links.nth(i).click()
        assert body.locator(".body-toc-target-flash").last.inner_text().strip() == label
    assert body.inner_text().count("核对步骤") == 1
    article.pop("toc_positions")


def verify_case_collection(page, article):
    body_html = """<title>匿名典型案例汇编</title><div id="js_content">
      <h2>点击上方“蓝字”关注我们</h2>
      <section>
        <p style="font-size:24px;text-align:center"><strong>一、合同履行中应兼顾当事人的合理预期，争议应当依据实际交易情况作出判断——甲公司与乙公司买卖合同纠纷案</strong></p>
        <p>（匿名典型案例一）</p><h3>【基本案情】</h3><p>甲乙双方签订买卖合同，并按合同约定交付货物。后双方就结算发生争议。</p>
        <h3>【裁判结果】</h3><p>裁判结果说明。</p><h3>【典型意义】</h3><p>典型意义说明。</p>
      </section>
      <section>
        <h2 style="font-size:24px;text-align:center">二、某投资公司与某科技公司</h2>
        <h2 style="font-size:24px;text-align:center">决议纠纷案</h2>
        <p>（匿名典型案例二）</p><h3>【基本案情】</h3><p>公司股东就决议效力发生争议。</p>
        <h3>【裁判结果】</h3><p>裁判结果说明。</p><h2>【一审案号】匿名法院（2025）示例1号</h2>
      </section>
      <section>
        <p style="font-size:24px;text-align:center"><strong>三、某公司与某股东<br>股东资格确认纠纷案</strong></p>
        <h3>【基本案情】</h3><p>双方就股东资格发生争议，并依约申请解决。</p>
        <h3>【裁判结果】</h3><p>裁判结果说明。</p>
      </section>
      <h2>来源：示例公众号</h2>
    </div>"""
    article.update(import_fixture(html=body_html))
    page.reload()
    page.wait_for_function("appStartupComplete")
    page.evaluate("openArticleInTab(1, '匿名典型案例汇编')")
    web = page.locator(".tab-article-body-text .body-web-import").first
    web.get_by_text("【基本案情】", exact=True).first.wait_for()
    toc = page.locator(".sidebar-toc-link")
    labels = toc.all_text_contents()
    assert len(labels) == 3, labels
    assert labels[0].strip() == "一、合同履行中应兼顾当事人的合理预期，争议应当依据实际交易情况作出判断——甲公司与乙公司买卖合同纠纷案"
    assert labels[1].strip() == "二、某投资公司与某科技公司决议纠纷案"
    assert labels[2].strip() == "三、某公司与某股东股东资格确认纠纷案"
    assert toc.locator("xpath=self::*[contains(@class, 'level-1')]").count() == 3
    toc.nth(1).click()
    assert web.locator(".body-toc-target-flash").inner_text() == "二、某投资公司与某科技公司"
    assert web.get_by_text("【基本案情】", exact=True).count() == 3
    assert web.get_by_text("来源：示例公众号", exact=True).count() == 1
    regular = page.evaluate("""() => renderBodyContentWithToc(
      '<div class="body-web-import"><h2>点击上方“蓝字”关注我们</h2><h2>引言</h2>'
      + '<p>介绍正文。</p><h3>方法</h3><p>方法正文。</p><h2>来源：示例公众号</h2></div>'
    ).toc""")
    assert [(item["text"], item["level"]) for item in regular] == [("引言", 1), ("方法", 2)]


def verify_legacy_scroll_cards(page, article):
    def card(number, title_tag):
        prose = "该段为匿名案例的完整正文。" * 35
        content = ''.join(f'<h3 style="{style}">{label}</h3><p>{prose}第{number}例{label}末尾。</p>'
                          for label, style in (("案情简介", "color:white"),
                                               ("裁判结果", "color:white;background:#234678"),
                                               ("典型意义", "")))
        return f'''<div class="body-web-block">
          <h2>0{number}</h2><{title_tag}><strong>【案例{number}】回购条件的审查</strong></{title_tag}>
          <div class="body-web-block"><div class="body-web-block">
            <div class="body-web-block" style="height:380px;width:100%;padding:0 16px">{content}</div>
          </div></div>
          <div class="body-web-block"><div class="body-web-block"><p>上下滑动查看更多</p></div></div>
        </div>'''

    article.update(title="匿名滚动案例汇编", content=(
        '<div class="body-web-import">'
        + card(1, "p") + card(2, "h2")
        + '<div class="body-web-block" style="height:120px"><p>独立排版块。</p></div></div>'
    ))
    page.reload()
    page.wait_for_function("appStartupComplete")
    page.evaluate("openArticleInTab(1, '匿名滚动案例汇编')")
    web = page.locator(".tab-article-body-text .body-web-import").first
    first_end = web.get_by_text("第1例典型意义末尾。", exact=False)
    second_title = web.get_by_text("【案例2】回购条件的审查", exact=True)
    first_end.wait_for()
    assert page.locator(".sidebar-toc-link").all_text_contents() == [
        "【案例1】回购条件的审查", "【案例2】回购条件的审查",
    ]
    color = "el => getComputedStyle(el).color"
    assert web.get_by_role("heading", name="案情简介").first.evaluate(color) != "rgb(255, 255, 255)"
    assert web.get_by_role("heading", name="裁判结果").first.evaluate(color) == "rgb(255, 255, 255)"
    for width in (1440, 430):
        page.set_viewport_size({"width": width, "height": 900})
        assert first_end.evaluate("el => el.getBoundingClientRect().height") > 0
        assert second_title.bounding_box()["y"] >= first_end.evaluate("el => el.getBoundingClientRect().bottom")
        assert web.get_by_text("第2例典型意义末尾。", exact=False).is_visible()
        assert "上下滑动查看更多" not in web.inner_text()
        assert web.get_by_text("独立排版块。").evaluate("el => el.parentElement.style.height") == "120px"
    page.set_viewport_size({"width": 1440, "height": 900})


def verify_reader_outline(page):
    # One long publisher paragraph, with line breaks both inside and outside
    # strong elements. No changing block indices or stored content to build a TOC.
    labels = ["【案情】", "【分歧】", "【评析】", "一、履行条件", "二、审查范围", "三、责任承担"]
    prose = "这是案例正文，行内有<strong>重点提示</strong>，不应进入目录。" * 9
    body = '<div class="body-web-import"><p><span>' + ''.join(
        f'<strong><span>{label}</span><span><br></span><span><br></span></strong>'
        f'<span>{prose}</span><span><br></span><br>' for label in labels
    ) + '</span></p><p>来源：示例报</p><h2>审核:示例</h2></div>'
    result = page.evaluate("""html=>{
      const {toc, html: rendered} = renderBodyContentWithToc(html, true);
      const doc = document.createElement('div');
      doc.innerHTML = rendered;
      const clean = sanitizeBodyHtml(rendered);
      return {toc, same: clean === sanitizeBodyHtml(html), targets: toc.map(item =>
        doc.querySelector('[data-article-toc-anchor="'+item.targetKey+'"]')?.textContent.trim())};
    }""", body)
    assert result["same"]
    assert result["targets"] == labels, result
    assert [item["level"] for item in result["toc"]] == [1, 1, 1, 2, 2, 2]
    assert len(set(item["targetKey"] for item in result["toc"])) == len(labels)

    def outline(body):
        return [(item["text"], item["level"]) for item in page.evaluate(
            "html=>renderBodyContentWithToc(html, true).toc", body)]

    assert outline('''<div class="body-web-import">
      <h2>资料梳理</h2><h3>【第一组】</h3><h4>① 分项说明</h4>
      <p>句中<strong>一、不是标题</strong>的情况。</p>
      <p><strong><span style="font-size:20px">争点复盘：双方意见，如何判断</span></strong></p>
      <h2>案情：</h2><p>这是正文。</p><h2>处理结果：</h2><p>最后一段。</p>
      <p><span style="font-size:20px;font-weight:bold">还有哪些问题？</span></p>
      <p><span style="font-size:22px;font-weight:bold">附</span><span style="font-size:19px;font-weight:bold">《示例表》</span></p>
      <h3>建议您：</h3><ul><li><p>请收藏+转发</p></li><li>请关注本公众号</li></ul><h2>欢迎关注</h2>
      </div>''') == [
        ("资料梳理", 1), ("【第一组】", 2), ("① 分项说明", 3),
        ("争点复盘：双方意见，如何判断", 1), ("案情：", 2), ("处理结果：", 2),
        ("还有哪些问题？", 1), ("附《示例表》", 1),
    ]
    legacy = ('<p>01</p><p class="body-label-heading">基本案情</p><p>正文。</p>'
              '<p class="body-heading">核心问题</p><p>正文。</p><p>03</p>'
              '<p class="body-heading">专家意见</p><p>正文。</p><p>04</p>'
              '<p class="body-heading">论证结尾</p><p>正文。</p>')
    assert outline(legacy + '<p>配套精讲课程</p><p>点击下方卡片，了解详情</p>'
                   '<p class="body-heading">11.21-11.22【加开场】专题课程</p>'
                   '<p class="body-heading">专家论证</p><p>往期推荐</p>') == [
        ("基本案情", 1), ("核心问题", 1), ("专家意见", 1), ("论证结尾", 1)]
    assert outline('<div class="body-web-import"><p>文字<strong>重点</strong>说明。</p>'
                   '<h2>编辑：示例</h2><h2>审核：示例</h2></div>') == []
    assert outline('<div class="body-web-import"><h2>审核程序</h2><p>正文。</p>'
                   '<h2>编辑权与著作权</h2><p>正文。</p></div>') == [("审核程序", 1), ("编辑权与著作权", 1)]
    assert outline('<div class="body-web-import"><h2>履行</h2><p>正文。</p>'
                   '<h3>建议您：</h3><p>关注履行期限和交付地点。</p></div>') == [("履行", 1), ("建议您：", 2)]
    assert outline('<div class="body-web-import"><p>【案情】<br>事实。<br>【评析】<br>'
                   '<strong>一、如何履行？<br>（一）履行期限<br></strong>（二）普通列举<br>'
                   '2.普通问题？<br>正文。</p><h2>二、责任如何确定？</h2></div>') == [
        ("【案情】", 1), ("【评析】", 1), ("一、如何履行？", 2), ("（一）履行期限", 3), ("二、责任如何确定？", 2)]
    assert outline(''.join(f'<p class="body-label-heading">{label}</p><p>正文。</p>'
                           for label in labels[:3])) == [(label, 1) for label in labels[:3]]


def verify_editor_outline(page, article):
    # Imported reports often mix heading tags, bold paragraphs and promotional headings.
    blocks = ['<h3>前言</h3>']
    labels = ['前言']
    for chapter, count in zip('一二三四', (5, 3, 3, 3)):
        labels.append(f'{chapter}、资料梳理')
        blocks.append(f'<h2>{labels[-1]}</h2>')
        for part in '一二三四五'[:count]:
            labels.append(f'（{part}）核对第{chapter}章资料，整理争议和各方意见')
            tag = 'p' if chapter == '二' else 'h3'
            blocks.append(f'<{tag}><strong><span style="font-size:16px">{labels[-1]}</span></strong></{tag}>')
            blocks.append('<p><strong>第一，核对资料。</strong>' + '示例内容。' * 45 + '</p>')
        for item in range({'一': 2, '三': 3}.get(chapter, 0)):
            labels.append(f'{item + 1}.核对步骤')
            blocks.append(f'<h3>{labels[-1]}</h3>')
    blocks.extend(f'<h2>{title}</h2>' for title in ('新书推荐：《示例》', '读者福利', '欢迎关注', '刊登申明', '版权声明'))
    html = '<div class="body-web-import">' + ''.join(blocks) + '</div>'
    assert page.evaluate("html=>renderBodyContentWithToc(html,true).toc.map(x=>x.text)", html) == labels
    page.evaluate("a=>enableEditBody(a)", dict(article, content=html))
    links = page.locator('.body-editor-outline-link')
    assert links.all_text_contents() == labels
    assert page.locator('#body-editor-heading-count').text_content() == '24 个标题'
    assert page.locator('#body-editor h2').last.text_content() == '版权声明'
    links.nth(12).click()
    page.wait_for_function("""label=>{
      const host = document.getElementById('content-editor-wrapper').getBoundingClientRect();
      const target = [...document.querySelectorAll('#body-editor p')].find(p=>p.textContent===label);
      const rect = target.getBoundingClientRect();
      return rect.top >= host.top && rect.bottom <= host.bottom;
    }""", arg=labels[12])
    assert page.evaluate("!_bodyEditorHasChanges()")
    page.evaluate("closeEditBodyModal(true)")

    # A line may have no element of its own. Refreshing the outline must leave the
    # editable DOM untouched, including the empty line after the heading.
    multi = '<div class="body-web-import"><p>【案情】<br><br>' + '事实。' * 700 + '<br>【评析】<br>结论。</p></div>'
    page.evaluate("a=>enableEditBody(a)", dict(article, content=multi))
    assert links.all_text_contents() == ['【案情】', '【评析】']
    assert page.evaluate("""()=>{
      const before = _bodyEditorContentHtml();
      updateBodyEditorOutline();
      return !_bodyEditorHasChanges() && _bodyEditorContentHtml()===before &&
        !document.querySelector('#body-editor :is([data-reader-line-anchor],[data-reader-spacer],[data-reader-line-title],[data-editor-heading-id])');
    }""")
    links.last.click()
    page.wait_for_function("document.getElementById('content-editor-wrapper').scrollTop > 500")
    page.evaluate("closeEditBodyModal(true)")


def verify_editor_frame(page):
    def unobstructed(selector):
        return page.locator(selector).first.evaluate("""el=>{
          const r = el.getBoundingClientRect();
          return r.width > 0 && r.right <= innerWidth + 1 && r.left >= 0 &&
            el.contains(document.elementFromPoint(r.left + 3, r.top + r.height / 2));
        }""")

    for width in (1470, 960, 769):
        page.set_viewport_size({"width": width, "height": 923})
        assert page.evaluate("""()=>{
          const frame = document.querySelector('.body-editor-modal').getBoundingClientRect();
          const rail = document.getElementById('sidebar').getBoundingClientRect();
          const tabs = document.getElementById('tab-bar').getBoundingClientRect();
          return rail.width > 0 && frame.left===rail.right && frame.top===tabs.bottom && frame.right===innerWidth;
        }"""), width
        for selector in ('.body-editor-document-icon', '.format-toolbar-row', '.body-editor-outline-header span',
                         '.body-editor-outline-link', '#body-editor-word-count', '.editor-save-btn'):
            assert unobstructed(selector), (width, selector)
        if width == 1470:
            assert unobstructed('.format-toolbar-label')
    page.locator('#body-editor-focus-toggle').click()
    assert not page.locator('#body-editor-outline').is_visible()
    page.locator('#body-editor-outline-toggle').click()
    assert unobstructed('.body-editor-outline-header span')
    page.locator('#body-editor-view-continuous').click()
    assert page.locator('.body-editor-page.continuous-mode').is_visible()
    page.evaluate("document.body.classList.remove('work-sidebar-enabled')")
    assert page.locator('.body-editor-modal').bounding_box()['x'] == 0
    page.evaluate("document.body.classList.add('work-sidebar-enabled','dark-mode')")
    for width in (430, 320):
        page.set_viewport_size({"width": width, "height": 760})
        assert unobstructed('.editor-save-btn') and unobstructed('#body-editor-word-count'), width
        assert unobstructed('#body-editor-reading-time') and unobstructed('.editor-export-btn'), width
        assert unobstructed('#body-editor-outline-toggle') and unobstructed('.format-toolbar-row'), width
    page.locator('.body-editor-outline-link').first.click()
    assert page.locator('#body-editor-outline-toggle').get_attribute('aria-expanded') == 'false'
    page.set_viewport_size({"width": 1470, "height": 923})
    page.evaluate("document.body.classList.remove('dark-mode')")
    page.locator('#body-editor-view-paged').click()
    page.locator('#body-editor-outline-toggle').click()
    assert page.evaluate("!_bodyEditorHasChanges()")


def verify_reader_annotations(page):
    page.evaluate(r"""() => {
      const check = (value, message) => { if (!value) throw new Error(message); };
      const root = document.createElement('div');
      const original = '<p>📎第一次：交付凭证。</p><p>第二次：交 付凭证<em>及附件</em>。</p><p>完毕。</p>';
      root.innerHTML = original;
      const paragraph = root.children[1];
      const range = document.createRange();
      range.setStart(paragraph.firstChild, 4);
      range.setEnd(paragraph.firstChild, 9);
      const selection = {rangeCount:1, getRangeAt:()=>range, toString:()=>range.toString()};
      const anchor = captureNoteSelectionAnchor(root, selection);
      check(anchor.quote === '交付凭证' && anchor.block_index === 1 && anchor.block_start === 4, 'UTF-16 / whitespace offsets');
      const notes = [
        {id:1, selected_text:'交付凭证', selection_anchor:JSON.stringify(anchor)},
        {id:2, selected_text:'凭证及附件'}, {id:3, selected_text:'交付凭证', selection_anchor:anchor},
      ];
      const prepended = document.createElement('p');
      prepended.textContent = '后补材料。';
      root.prepend(prepended);
      const text = root.textContent;
      const expected = normalizeNoteLocatorText(text);
      const image = root.appendChild(document.createElement('img'));
      const frame = root.appendChild(document.createElement('iframe'));
      const marks = highlightVisibleText(root, '凭证及');
      check(marks.length === 1 && marks[0]._searchParts.length === 2, 'cross-element search');
      for (let i=0; i<2; i++) {
        applyArticleNoteAnchors(root, notes);
        check(root.querySelectorAll('.note-anchor-badge').length === 3, 'one badge per note');
        check(paragraph.querySelectorAll('.note-anchor-badge').length === 3, 'repeated quote context');
        check(paragraph.querySelectorAll('.note-anchor[tabindex="0"]').length === 3, 'one keyboard stop per quote');
        check(marks[0].parentNode && root.contains(marks[0]), 'lost active result on note update');
      }
      range.selectNodeContents(paragraph);
      const selected = captureNoteSelectionAnchor(root, selection);
      check(selected.quote === '第二次：交付凭证及附件。', 'nested notes contaminated anchor');
      check(readerSelectionText(selection, selected) === '第二次：交 付凭证及附件。', 'badge digits in quote');
      unwrapDetailSearchMarks(root);
      check(root.querySelectorAll('.note-anchor-badge').length === 3, 'clear search retained notes');
      check(buildNoteTextLocator(root).normalized === expected, 'overlapping quotes changed content');
      applyArticleNoteAnchors(root, []);
      check(image.parentNode === root && frame.parentNode === root && paragraph === root.children[2], 'body replaced');
      image.remove(); frame.remove(); prepended.remove();
      check(root.innerHTML === original, 'last note cleanup');
      root.innerHTML = '<p>甲方签约与乙方签约，甲方签约。</p><p>履行情况</p><button>不予匹配</button>';
      const mentions = ['乙方签约','甲方签约','签约','履行情况','不予匹配'].map((mention_text, i) =>
        ({source_kind:'content',mention_text,target_node_id:i+1,status:'confirmed'}));
      applyRelationHighlights(root, mentions);
      applyRelationHighlights(root, mentions);
      check([...root.querySelectorAll('mark')].map(el=>el.dataset.nodeId).join() === '2,1,3,4', 'relation precedence or duplicates');
      highlightVisibleText(root, '乙方签约，甲方');
      applyArticleNoteAnchors(root, [{id:9, selected_text:'乙方签约，甲方'}]);
      const saved = sanitizeBodyHtml(root.innerHTML);
      check(!saved.includes('<mark') && saved.includes('甲方签约与乙方签约，甲方签约。'), 'reader marks persisted');
      // Restoring HTML after a formatting undo must retain both kinds of actions.
      const actions = [];
      const openNode = window.openKnowledgeNode;
      try {
        window.openKnowledgeNode = id=>actions.push('relation'+id);
        applyArticleNoteAnchors(root, [{id:9, selected_text:'乙方签约，甲方'}], {onClickNote:id=>actions.push('note'+id)});
        root.innerHTML = root.innerHTML;
        root.querySelector('.note-anchor-badge').click();
        root.querySelector('mark.knowledge-relation-mark').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
        check(actions.join() === 'note9,relation2', 'stale, missing or duplicate annotation handlers');
      } finally {
        window.openKnowledgeNode = openNode;
      }
      applyRelationHighlights(root, []);
      check(root.querySelector('.note-anchor') && root.querySelector('.detail-search-mark'), 'clearing relations erased other annotations');
      root.innerHTML = '<p>İ A+B[1]，a+b[1]</p>';
      check(highlightVisibleText(root, 'a+b[1]').map(el=>el.textContent).join() === 'A+B[1],a+b[1]', 'literal search / Unicode offsets');
    }""")


def verify_reader_controls(page, article):
    # A second article makes accidental writes to the first tab observable.
    second = dict(article, id=2, title="第二篇测试文章", summary="第二篇的摘要", tags=["作者:示例"],
                  domains=["公司法", "合同法", "诉讼法", "执行程序"])
    sections = ["【案情】", "【分歧】", "【评析】"]
    second["content"] = '<div class="body-web-import"><p>' + ''.join(
        f'<strong>{label}</strong><br>第{i}处核对<em>合同</em>条款。' + "检查交付日期与交易记录。" * 110 + '<br><br>'
        for i, label in enumerate(sections, 1)) + '</p><h2>审核：示例</h2></div>'
    first = page.locator(".tab-page[data-article-id='1']")
    first_summary = first.locator(".summary-text").text_content()
    first_title = first.locator(".tab-article-title").text_content()
    page.evaluate("""article=>{
      const original = window.apiFetch;
      window.readerTest = {original, notesLoads:0, notes:[{id:5, selected_text:'第2处核对合同条款', content:'核对记录', created_at:'2026-01-01'}]};
      window.apiFetch = async (path, opts) => {
        if (path === '/api/articles/2') return article;
        if (path === '/api/articles/2/knowledge') return {claims:Array.from({length:22},(_,i)=>({
          id:i+1, issue_title:'测试问题'+i, statement:'结论'+i, review_status:'pending',
          evidence:[{char_start:0,paragraph_index:1,quote:'第1处核对合同条款'}]
        }))};
        if (path === '/api/notes/2') {readerTest.notesLoads++; if (readerTest.holdNotes) await new Promise(resolve => {readerTest.releaseNotes = resolve;}); return readerTest.notes;}
        if (path === '/api/articles/2/title') return {title:opts.body.get('title')};
        if (path === '/api/articles/2/summary') return {};
        return original(path,opts);
      };
      readerTest.holdNotes = true;
      setSavedArticleReadPosition(2, 600);
      openArticleInTab(2, article.title);
    }""", second)
    tab = page.locator(".tab-page.active[data-article-id='2']")
    search = tab.locator(".detail-search-input")
    search.wait_for()
    page.wait_for_function("typeof readerTest.releaseNotes === 'function'")
    search.evaluate("""el => {
      el.value = '核对合同条款';
      el.dispatchEvent(new InputEvent('input', {bubbles:true, isComposing:true}));
      el.dispatchEvent(new CompositionEvent('compositionend', {bubbles:true, data:el.value}));
    }""")
    assert tab.locator(".detail-search-dropdown-item").count() == 3
    page.evaluate("readerTest.holdNotes = false; readerTest.releaseNotes()")
    tab.locator(".note-anchor-badge").wait_for()
    assert tab.locator(".detail-search-mark.scroll-anchor").count() > 0
    search.press("Escape")
    tab.locator(".article-knowledge-toggle").wait_for()
    assert tab.locator(".article-knowledge-item").count() == 1
    tab.locator(".article-knowledge-toggle").click()
    assert tab.locator(".article-knowledge-item:visible").count() == 22
    tab.locator(".article-knowledge-toggle").click()
    assert tab.locator(".article-knowledge-item:visible").count() == 1
    assert tab.locator(".sidebar-toc-link").all_text_contents() == sections
    tab.locator(".sidebar-toc-link").last.click()
    page.wait_for_function("document.querySelector('.tab-page.active .sidebar-toc-link[aria-current]')?.textContent === '【评析】'")
    assert tab.locator(".tab-article-body").evaluate("el=>el.scrollTop > 600 && el.getBoundingClientRect().bottom <= el.nextElementSibling.getBoundingClientRect().top")
    tab.locator(".article-back-to-top").click()
    page.wait_for_function("document.querySelector('.tab-page.active .reader-progress')?.textContent === '0%'")
    tab.locator(".sidebar-pane-title[data-pane='summary']").click()
    assert not tab.locator(".sidebar-toc-list").is_visible()
    page.keyboard.press("Escape")
    assert tab.locator(".sidebar-toc-list").is_visible()
    tab.locator(".reader-sidebar-toggle").click()
    assert not tab.locator(".tab-article-summary").is_visible()
    tab.locator(".reader-sidebar-toggle").click()
    tab.locator(".reader-notes-toggle").click()
    assert not tab.locator(".tab-article-notes").is_visible()
    tab.locator(".reader-notes-toggle").click()
    search = tab.locator(".detail-search-input")
    search.fill("核对合同条款")
    assert tab.locator(".detail-search-dropdown-item").count() == 3
    search.press("ArrowDown")
    search.press("ArrowDown")
    assert tab.locator(".detail-search-dropdown-item.active").get_attribute("data-idx") == "1"
    search.press("Enter")
    assert tab.locator(".note-anchor .scroll-anchor").count() >= 2
    search.press("Shift+Enter")
    assert tab.locator(".note-anchor .scroll-anchor").count() == 0
    search.press("Escape")
    assert not tab.locator(".detail-search-mark").count()
    assert tab.locator(".note-anchor-badge").count() == 1
    loads = page.evaluate("readerTest.notesLoads")
    tab.locator(".note-card-index").press("Enter")
    assert tab.locator(".note-anchor.active").count() > 0
    assert page.evaluate("readerTest.notesLoads") == loads
    page.evaluate("""async()=>{
      const id = tabState.activeTabId;
      const api = window.apiFetch;
      let release;
      window.apiFetch = () => new Promise(r=>{ release=r; });
      const stale = loadNotesForTab(id,2);
      window.apiFetch = api;
      await loadNotesForTab(id,2);
      release([]);
      await stale;
    }""")
    assert tab.locator(".note-anchor-badge").count() == 1
    tab.locator(".note-item").first.hover()
    tab.locator(".note-edit-btn[title='编辑笔记']").click()
    tab.locator(".note-edit-textarea").click()
    assert not tab.locator(".note-anchor.active").count()
    assert tab.locator(".note-edit-textarea").evaluate("el=>el===document.activeElement")
    tab.locator(".note-edit-cancel").click()
    tab.locator(".note-card-index").wait_for()
    tab.locator(".tab-summary-edit-btn").click()
    page.locator("#edit-summary-input").fill("改写第二篇摘要")
    page.evaluate("saveSummary()")
    tab.locator(".article-title-edit-btn").click()
    page.locator("#edit-title-input").fill("改写第二篇标题")
    page.evaluate("saveTitle()")
    assert "改写第二篇摘要" in tab.locator(".summary-text").text_content()
    assert tab.locator(".tab-article-title").text_content() == "改写第二篇标题"
    assert first.locator(".summary-text").text_content() == first_summary
    assert first.locator(".tab-article-title").text_content() == first_title
    # Desktop panel preferences must not make narrow overlays inaccessible.
    tab.locator(".reader-notes-toggle").click()
    tab.locator(".reader-sidebar-toggle").click()
    close_article = tab.get_by_role("button", name="关闭文章", exact=True)
    for width in (1024, 769, 375, 320):
        page.set_viewport_size({"width": width, "height": 760})
        close = close_article.bounding_box()
        title = tab.locator(".tab-article-title").bounding_box()
        assert close["width"] >= 32 and close["height"] >= 32
        assert close["x"] + close["width"] <= title["x"], "single close belongs beside the title"
        assert tab.locator(".tab-article-toolbar").evaluate("el=>el.scrollWidth<=el.clientWidth+1")
        if width in (769, 320):
            search.fill("核对合同条款")
            results = tab.locator(".detail-search-dropdown")
            bounds = results.bounding_box()
            assert 0 <= bounds["x"] and bounds["x"] + bounds["width"] <= width
            assert results.locator(".result-context mark").last.evaluate("""el => {
              const hit = el.getBoundingClientRect(), row = el.parentElement.getBoundingClientRect();
              return hit.left >= row.left - 1 && hit.right <= row.right + 1;
            }""")
            search.press("Escape")
        assert not tab.locator(".tab-article-summary").is_visible()
        tab.locator(".reader-sidebar-toggle").click()
        tab.locator(".reader-close-sidebar").wait_for()
        tab.locator(".sidebar-toc-link").last.click()
        assert not tab.locator(".tab-article-summary").is_visible()
        assert tab.locator(".tab-article-body").evaluate("el=>el.scrollTop > 0")
        for css in (".article-reader-provenance", ".article-reading-actions", ".tab-article-body"):
            assert tab.locator(css).evaluate("el=>el.scrollWidth<=el.clientWidth+1"), (css, width)
    tab.locator(".reader-notes-toggle").click()
    tab.locator(".reader-close-notes").wait_for()
    tab.locator(".note-card-index").click()
    assert not tab.locator(".tab-article-notes").is_visible()
    assert tab.locator(".tab-article-body").evaluate("el=>el===document.activeElement")
    tab.locator(".reader-sidebar-toggle").click()
    page.keyboard.press("Escape")
    assert tab.locator(".reader-sidebar-toggle").evaluate("el=>el===document.activeElement")
    page.set_viewport_size({"width": 844, "height": 390})
    tab.locator(".article-back-to-top").click()
    page.wait_for_function("document.querySelector('.tab-page.active .tab-article-body').scrollTop===0")
    assert not tab.locator(".article-knowledge-list").is_visible()
    assert tab.locator(".tab-article-body").evaluate("""body=>
      body.querySelector('[data-article-toc-anchor]').getBoundingClientRect().top + 32 <
      body.getBoundingClientRect().bottom""")
    tab.locator(".article-knowledge-toggle").click()
    assert tab.locator(".article-knowledge-item:visible").count() == 22
    tab.locator(".article-knowledge-toggle").click()
    page.set_viewport_size({"width": 1440, "height": 900})
    assert tab.locator(".article-knowledge-item:visible").count() == 1
    assert not tab.locator(".tab-article-notes").is_visible()
    assert not tab.locator(".tab-article-summary").is_visible()
    verify_modal_reader(page, second)
    page.get_by_role("button", name="关闭所有已打开标签页").click()
    page.locator("#tab-close-all-confirm-popover [data-close-all-cancel]").click()
    assert tab.is_visible() and first.count() == 1
    closing_id = page.evaluate("""()=>{
      window.apiFetch = readerTest.original;
      const id = tabState.activeTabId;
      state.noteSelectedTextsByTab.set(id, '第二篇');
      state.noteSelectionAnchorsByTab.set(id, {start:0,end:3});
      delete window.readerTest;
      return id;
    }""")
    close_article.click()
    first.wait_for()
    assert page.evaluate("""id => !document.getElementById(id) &&
      !state.noteSelectedTextsByTab.has(id) && !state.noteSelectionAnchorsByTab.has(id)""", closing_id)


def verify_modal_reader(page, article):
    content = article["content"].replace("</div>", "<h2>履行建议</h2><p>建议内容。</p><h2>结语</h2><p>总结。</p></div>")
    page.evaluate("""async article=>{
      const api = window.apiFetch;
      let release;
      window.apiFetch = async path => {
        if (path === '/api/articles/3') return new Promise(r=>{release=r;});
        if (path === '/api/articles/4') return article;
        if (path === '/api/notes/4') return [];
        if (path === '/api/notes') {
          readerTest.saves++;
          return new Promise(r=>{readerTest.releaseSave=r;});
        }
        return {};
      };
      readerTest.api = api;
      const first = openDetail(3);
      await openDetail(4);
      release({...article, id:3, title:'较早的请求'});
      await first;
    }""", dict(article, id=4, title="弹窗阅读", content=content))
    modal = page.locator("#detail-modal.open")
    assert modal.locator("#detail-title").text_content() == "弹窗阅读"
    assert modal.locator(".sidebar-toc-link").count() == 5
    modal.locator(".sidebar-pane-title[data-pane='summary']").click()
    page.keyboard.press("Escape")
    assert modal.locator(".sidebar-toc-list").is_visible()
    page.emulate_media(reduced_motion="no-preference")
    modal.locator(".sidebar-toc-link").nth(-2).click()
    page.wait_for_function("""()=>{
      const body = document.querySelector('#detail-body');
      return body.scrollTop>500 && body.scrollTop+body.clientHeight>=body.scrollHeight-2;
    }""")
    assert modal.locator(".sidebar-toc-link[aria-current]").all_text_contents() == ["履行建议"]
    page.emulate_media(reduced_motion="reduce")
    modal.locator("#detail-body").evaluate("body=>{body.scrollTop=0;}")
    page.wait_for_function("document.querySelector('#detail-modal .sidebar-toc-link[aria-current]')?.textContent==='【案情】'")
    modal.locator("#detail-body").evaluate("body=>{body.scrollTop=body.scrollHeight;}")
    page.wait_for_function("document.querySelector('#detail-modal .sidebar-toc-link[aria-current]')?.textContent==='结语'")
    assert page.evaluate("""async()=>{
      readerTest.saves = 0;
      const input = document.querySelector('#note-input');
      input.value = '第一条';
      const save = addNote();
      const duplicate = addNote();
      input.value = '新草稿';
      if (readerTest.saves !== 1) return false;
      readerTest.releaseSave({});
      await Promise.all([save,duplicate]);
      return input.value === '新草稿';
    }""")
    assert page.evaluate("""()=>{
      window.apiFetch = readerTest.api;
      closeDetailModal();
      return Number(currentArticleId)===2 && state.currentArticle?.id===2;
    }""")


def verify_search_result_opening(page, article):
    filler = '<p>此段在屏幕外，用来验证只滚动文章正文。</p>' * 45
    article.update(title="匿名财产查询", content=(
        '<div class="body-web-import"><p>第一处测试钱包命中。</p>' + filler
        + '<h2>第二处<strong>测试钱包</strong>命中</h2>' + filler + '</div>'
    ))
    snippets = [{"text": "第一处测试钱包命中。", "offset": 3},
                {"text": "第二处测试钱包命中", "offset": len("第一处测试钱包命中。") + 45 * len("此段在屏幕外，用来验证只滚动文章正文。") + 3}]
    result = {**article, "content_snippets": snippets}
    page.evaluate("""result => {
      goToMainView();
      state.q = '测试钱包';
      state.fuzzy = true;
      state.searchScope = 'content';
      renderArticles([result]);
    }""", result)
    card = page.locator(".article-card[data-article-id='1']")
    card.locator(".card-content-snippet").nth(1).click()
    matching = page.locator(".tab-article-body-text .citation-target-highlight")
    assert matching.inner_text() == "第二处测试钱包命中"
    assert page.locator("#detail-modal.open").count() == 0
    assert page.locator(".tab-article-body").first.evaluate("el => el.scrollTop") > 0
    assert page.evaluate("window.scrollY") == 0

    result["content_snippets"] = []
    result["search_match"] = {"field": "content", "label": "正文", "offset": 0, "text": "第一处测试钱包命中。"}
    page.evaluate("result => { goToMainView(); renderArticles([result]); }", result)
    card.locator("[data-search-evidence]").click()
    assert matching.inner_text() == "第一处测试钱包命中。"
    assert page.locator("#detail-modal.open").count() == 0

    page.evaluate("result => { goToMainView(); renderArticles([result]); }", result)
    card.get_by_text("匿名财产查询", exact=True).click()
    page.locator(".tab-article-body-text").get_by_text("第一处测试钱包命中。").wait_for()
    assert page.locator("#detail-modal.open").count() == 0
    assert matching.count() == 0


def verify_reader_author_updates(page, article):
    page.evaluate("""article => {
      const api = window.apiFetch;
      let author = '未知？';
      window.apiFetch = async (path, opts) => {
        if (path === '/api/articles/3') return {...article, tags:['作者:' + author, '保留标签']};
        if (path === '/api/articles/3/summary') {
          author = '法研示例号';
          return {summary:'导入后的摘要', author};
        }
        if (path === '/api/articles/3/summary/regenerate') {
          author = '示例研究院';
          return {summary:'新的文章摘要', author};
        }
        if (path.startsWith('/api/articles/3/knowledge-extract')) {
          author = '张明、李红';
          return {success:true};
        }
        if (path === '/api/articles/3/knowledge') return {claims:[], author};
        if (path === '/api/authors') return [{author,count:1}];
        return api(path,opts);
      };
      openArticleInTab(3, article.title);
    }""", dict(article, id=3))
    tab = page.locator(".tab-page.active[data-article-id='3']")
    tab.locator(".article-knowledge-empty").filter(has_text="暂无关联结论").wait_for()
    tab.locator('.tab-article-meta [data-author="未知？"]').wait_for()
    page.evaluate("""async () => {
      state.articles = [await apiFetch('/api/articles/3')];
      renderArticles(state.articles);
      window.originalBody = document.querySelector('.tab-page.active .tab-article-body-text');
    }""")
    page.evaluate("refreshImportedSummary({id:3, summary:'初步摘要', ai_summary_pending:true})")
    tab.locator('.tab-article-meta [data-author="法研示例号"]').wait_for()
    assert page.locator("#article-grid .card-summary").text_content().strip() == "导入后的摘要"
    if not tab.locator(".tab-summary-ai-btn").is_visible():
        tab.locator(".sidebar-pane-title[data-pane='summary']").click()
    for button, name in [(".tab-summary-ai-btn", "示例研究院"), (".article-knowledge-refresh", "张明、李红")]:
        tab.locator(button).click()
        tab.locator(f'.tab-article-meta [data-author="{name}"]').wait_for()
        page.locator("#author-list .directory-label").filter(has_text=name).wait_for(state="attached")
        assert page.locator("#article-grid .meta-tag.author span").text_content() == name
        assert page.evaluate("state.articles[0].tags") == ["作者:" + name, "保留标签"]
        assert page.evaluate("originalBody === document.querySelector('.tab-page.active .tab-article-body-text')")
    assert page.locator("#article-grid .card-summary").text_content().strip() == "新的文章摘要"


def verify_url_import_progress(page):
    page.evaluate(r"""() => {
      const original = window.fetch;
      window.urlImportRequests = 0;
      window.fetch = (url, options) => {
        if (url !== '/api/submit/url') return original(url, options);
        window.urlImportRequests++;
        if (options.headers.Accept !== 'application/x-ndjson') throw Error('missing progress negotiation');
        const stream = new ReadableStream({start(controller) { window.urlImportController = controller; }});
        return Promise.resolve(new Response(stream, {headers: {'Content-Type': 'application/x-ndjson'}}));
      };
      window.emitImport = (event, done = false) => {
        const line = new TextEncoder().encode(JSON.stringify(event) + '\n');
        const at = Math.floor(line.length / 2);
        urlImportController.enqueue(line.slice(0, at));
        urlImportController.enqueue(line.slice(at));
        if (done) urlImportController.close();
      };
      openSubmitModal();
    }""")
    page.locator("#url-input").fill("https://example.com/anonymous")
    page.locator("#btn-submit-url").click()
    status = page.locator("#submit-progress .summary-glow-text")
    status.wait_for()
    page.wait_for_function("window.urlImportRequests === 1")
    assert status.inner_text() == "正在提交网页链接…"
    progress = page.locator("#submit-progress")
    background = progress.get_by_role("button", name="在后台继续")
    assert "关闭此窗口" in progress.inner_text()
    assert not page.locator("#url-input").is_visible()
    assert progress.evaluate("""el => {
        const panel = el.parentElement.getBoundingClientRect();
        const canvas = el.querySelector('canvas').getBoundingClientRect();
        return Math.abs(panel.width - canvas.width) <= 1 && Math.abs(panel.height - canvas.height) <= 1
            && !el.getAnimations({subtree: true}).some(a => a.effect.getTiming().iterations === Infinity);
    }""")
    page.evaluate("submitUrl()")
    background.click()
    assert not page.locator("#submit-modal").is_visible()
    page.evaluate("emitImport({phase:'web'}); openSubmitModal()")
    page.get_by_text("正在读取网页并提取正文…", exact=True).wait_for()
    assert page.evaluate("window.urlImportRequests") == 1
    for phase, expected in [
        ("wechat", "正在读取公众号页面并提取正文…"),
        ("wechat_fallback", "正在用备用方式读取公众号正文…"),
        ("check_content", "正在检查提取到的正文…"),
        ("prepare", "正在生成初步摘要并判定专业领域…"),
        ("save", "正在保存到知识库…"),
    ]:
        page.evaluate("phase => emitImport({phase})", phase)
        page.wait_for_function("text => document.querySelector('#submit-progress .summary-glow-text')?.textContent === text", arg=expected)
    page.evaluate("emitImport({result:{success:true,title:'匿名结果',domains:[],summary:'摘要',ai_summary_pending:true}}, true)")
    result = page.locator("#submit-result")
    result.get_by_text("收录成功", exact=False).wait_for()
    assert "AI 摘要已安排在后台生成" in result.inner_text()
    assert progress.locator(".summary-generation-glow").count() == 0
    assert page.locator("#url-input").is_visible()
    assert page.locator("#url-input").evaluate("el => el === document.activeElement")

    for event, notice in [
        ({"result": {"success": True, "title": "后台收录"}}, "网页已收录到知识库"),
        ({"error": "无法读取正文"}, "网页收录失败：无法读取正文"),
    ]:
        page.evaluate("openSubmitModal()")
        page.locator("#url-input").fill("https://example.com/background")
        page.locator("#btn-submit-url").click()
        background.click()
        page.evaluate("event => emitImport(event, true)", event)
        page.locator("#toast-container").get_by_text(notice, exact=True).wait_for()
        assert not page.locator("#submit-modal").is_visible()
        assert progress.locator(".summary-generation-glow").count() == 0


def run(browser, screenshots, baseline, baseline_frontend):
    article = dict(import_fixture(), id=1, source_type="url", source_url=URL, tags=[],
                   domains=[], summary="", created_at="2026-01-01")
    context = browser.new_context(viewport={"width": 1600, "height": 900}, service_workers="block",
                                  reduced_motion="reduce")
    context.add_init_script("if (window === top) localStorage.setItem('stella.welcome.dismissed.v1', '1')")
    page = context.new_page()
    saves = []
    frontend = FRONTEND

    def route_request(route):
        path = route.request.url[len(ORIGIN):].split("?")[0]
        if path == "/" or path.startswith("/static/"):
            target = frontend / ("index.html" if path == "/" else path[len("/static/"):])
            if target.is_file():
                return route.fulfill(path=target, content_type=mimetypes.guess_type(target)[0])
            return route.fulfill(status=404, body="")
        data = {}
        if path == "/api/articles/1":
            data = article
        if path == "/api/articles":
            data = {"articles": [], "total": 0, "page": 1, "page_size": 20}
        if path in {"/api/notes/1", "/api/domains", "/api/tag-categories"}:
            data = []
        if path == "/api/articles/1/editor":
            data = json.loads(route.request.post_data)
            assert data["base_content"] == article["content"]
            article.update(title=data["title"], content=data["content"])
            saves.append(article["content"])
        return route.fulfill(json=data)

    page.route(ORIGIN + "/**", route_request)
    page.route("**/*", lambda route: route.fallback() if route.request.url.startswith(ORIGIN) else route.abort())
    page.goto(ORIGIN)
    page.wait_for_function("appStartupComplete")
    page.evaluate("openArticleInTab(1, '匿名公司回购实务笔记')")
    body = page.locator(".tab-article-body-text").first
    web = body.locator(".body-web-import")
    web.locator("h2").first.wait_for()
    assert web.evaluate("""root => {
        const outer = root.firstElementChild;
        const inner = outer.firstElementChild;
        const width = root.getBoundingClientRect().width;
        return width > 680
            && Math.abs(outer.getBoundingClientRect().width - width) <= 1
            && Math.abs(inner.getBoundingClientRect().width - width) <= 1
            && root.querySelector('figure').getBoundingClientRect().width === 240;
    }"""), "reader must fill its paper without widening the figure"
    entries = web.locator(".body-web-toc-entry")
    assert entries.count() == 6
    assert web.locator(".body-web-toc").is_hidden()
    assert "目录" not in web.inner_text()
    assert entries.nth(2).locator("strong").evaluate("(el) => getComputedStyle(el).color") == "rgb(16, 79, 133)"
    assert web.locator(".body-web-toc").evaluate("(el) => getComputedStyle(el).borderTopWidth") == "1px"
    assert web.locator("h2").first.evaluate("(el) => getComputedStyle(el.parentElement).backgroundColor") == "rgb(236, 245, 255)"
    assert web.locator("h3").evaluate("(el) => getComputedStyle(el.parentElement).borderLeftWidth") == "3px"
    assert body.locator("p:has(br)").first.evaluate("(el) => [getComputedStyle(el).textIndent,getComputedStyle(el).marginBottom]") == ["0px", "24px"]
    sidebar = page.locator(".sidebar-toc-link")
    assert sidebar.count() == 7
    assert sum("交易条款的效力与履行" in label for label in sidebar.all_text_contents()) == 1
    assert page.evaluate("(html) => renderBodyContentWithToc(html).toc.map(x => x.level)", article["content"]) == [1, 2, 1, 1, 1, 1, 1]
    if screenshots:
        page.screenshot(path=screenshots / "reader-after.png")

    sidebar.filter(has_text="交易条款的效力与履行").click()
    flash = web.locator("h2.body-toc-target-flash")
    assert "交易条款的效力与履行" in flash.inner_text()
    web.get_by_role("link", name="查看条款小节").click()
    assert web.locator('[data-web-anchor="web-source-1"].body-toc-target-flash').count() == 1
    page.evaluate("document.body.classList.add('dark-mode')")
    assert web.evaluate("(el) => getComputedStyle(el).backgroundColor") == "rgb(255, 255, 255)"
    page.set_viewport_size({"width": 430, "height": 760})
    assert web.evaluate("(el) => el.scrollWidth <= el.clientWidth + 1")
    page.set_viewport_size({"width": 1440, "height": 900})
    page.evaluate("document.body.classList.remove('dark-mode')")

    page.evaluate("openEditBodyModalInTab(tabState.activeTabId)")
    verify_editor_frame(page)
    editor = page.locator("#body-editor .body-web-import")
    editor.locator("h3").wait_for()
    assert editor.evaluate("(el) => el.firstElementChild.style.maxWidth") == "680px"
    assert editor.locator(".body-web-reader-column").count() == 0
    assert editor.locator("ol").get_attribute("start") == "3"
    assert editor.locator("ol").get_attribute("type") == "A"
    assert editor.locator(".body-web-toc-entry a").count() == 0
    assert editor.locator(".body-web-toc").is_visible()
    editor.locator("p").last.evaluate("(el) => el.append('补记。')")
    assert page.evaluate("saveBody()")
    assert len(saves) == 1 and "补记。" in saves[0] and 'data-article-toc-target' not in saves[0]
    assert "680px" in saves[0] and "body-web-reader-column" not in saves[0]
    assert "data-editor-heading-id" not in saves[0] and "data-reader-line-" not in saves[0]
    page.reload()
    page.wait_for_function("appStartupComplete")
    page.evaluate("openArticleInTab(1, '匿名公司回购实务笔记')")
    assert web.locator(".body-web-toc-entry").count() == 6
    assert web.locator(".body-web-toc").is_hidden()
    assert web.locator("tr").count() == 2

    # Existing flattened imports retain text and suppress matching TOC rows.
    legacy = ('<p>目录</p><p>一第一章议题</p><p class="body-heading">二第二章议题</p>'
              '<p>三第三章议题</p><p>· · ·</p><p class="body-heading">第一章议题</p><p>正文一。</p>'
              '<p class="body-heading">第二章议题</p><p>正文二。</p><p class="body-heading">第三章议题</p><p>正文三。</p>')
    old = page.evaluate("(html) => renderBodyContentWithToc(html, true)", legacy)
    assert len(old["toc"]) == 3 and old["html"].count('body-web-toc-entry') == 3
    assert page.evaluate("""html => {
      const body = document.createElement('div');
      body.className = 'detail-body';
      document.body.append(body);
      body.innerHTML = html;
      const visible = body.innerText;
      body.remove();
      return !visible.includes('目录') && !visible.includes('一第一章') && visible.includes('第一章议题');
    }""", old["html"])
    cleaned = page.evaluate("""() => sanitizeBodyHtml(`<div class="body-web-import">
      <custom><p style="position:fixed;background:url(https://example.invalid/pixel);color:blue">保留</p>
      <script>忽略</script><img onerror="ignored" src="invalid:source"><b>后续内容</b></custom>
      <a href="https://example.invalid" onclick="ignored">链接</a></div>`)""")
    assert "position" not in cleaned and "example.invalid/pixel" not in cleaned
    assert "忽略" not in cleaned and "onerror" not in cleaned and "onclick" not in cleaned
    assert "color:blue" in cleaned and "后续内容" in cleaned
    verify_reader_outline(page)
    verify_editor_outline(page, article)
    verify_reader_annotations(page)
    verify_reader_controls(page, article)
    verify_workbuddy_outline(page, article)
    verify_case_collection(page, article)
    verify_legacy_scroll_cards(page, article)
    verify_search_result_opening(page, article)
    verify_reader_author_updates(page, article)
    if baseline and screenshots:
        article["content"] = baseline.read_text()
        if baseline_frontend:
            frontend = baseline_frontend
        page.reload()
        page.evaluate("openArticleInTab(1, '匿名公司回购实务笔记')")
        body.get_by_text("目录", exact=True).first.wait_for()
        page.screenshot(path=screenshots / "reader-before.png")
    verify_url_import_progress(page)
    context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", choices=["chromium", "webkit"], default="chromium")
    parser.add_argument("--executable")
    parser.add_argument("--screenshots", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--baseline-frontend", type=Path)
    args = parser.parse_args()
    launch = {"executable_path": args.executable} if args.executable else {}
    if args.browser == "chromium":
        asyncio.run(verify_dynamic_wechat_import(launch))
    with sync_playwright() as playwright:
        browser = getattr(playwright, args.browser).launch(**launch)
        run(browser, args.screenshots, args.baseline, args.baseline_frontend)
        print(f"{args.browser}: web import reader, editor round trip, and compatibility passed")
