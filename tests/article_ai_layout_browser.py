"""Run with python -m tests.article_ai_layout_browser on a machine with Playwright."""
import base64
import json
import mimetypes
from pathlib import Path

from playwright.sync_api import sync_playwright

from tests.test_article_ai_layout import ARTICLE, QUOTE, choice, layout_fixture


FRONTEND = Path(__file__).resolve().parents[1] / 'frontend'
ORIGIN = 'http://127.0.0.1:17880'


def run(browser, screens=None):
    with layout_fixture() as (client, connect, model, _):
        initial = [[1, 'h2'], [2, 'p'], [4, 'p'], [6, 'p']]
        retry = [[1, 'h2'], [2, 'p'], [4, 'item'], [5, 'item'], [6, 'p']]
        saved_layout = [[1, 'h2'], [2, 'p'], [3, 'item'], [4, 'item'], [5, 'p']]
        model.side_effect = [choice(initial), choice(retry), choice(saved_layout), choice(saved_layout)]
        context = browser.new_context(viewport={'width': 1440, 'height': 900}, service_workers='block')
        context.add_init_script("if (window === top) localStorage.setItem('stella.welcome.dismissed.v1', '1')")
        page = context.new_page()

        def route_request(route):
            path = route.request.url[len(ORIGIN):].split('?')[0]
            if path == '/' or path.startswith('/static/'):
                target = FRONTEND / ('index.html' if path == '/' else path[len('/static/'):])
                if target.is_file():
                    return route.fulfill(path=target, content_type=mimetypes.guess_type(target)[0])
                return route.fulfill(status=404, body='')
            if path in {'/api/articles/1', '/api/notes/1', '/api/articles/1/layout/preview', '/api/articles/1/content'}:
                response = client.request(route.request.method, path, content=route.request.post_data,
                                          headers={'Content-Type': 'application/json'})
                return route.fulfill(status=response.status_code, content_type='application/json', body=response.content)
            return route.fulfill(status=200, content_type='application/json', body='{}')

        page.route(ORIGIN + '/**', route_request)
        page.route('**/*', lambda route: route.fallback() if route.request.url.startswith(ORIGIN) else route.abort())
        page.goto(ORIGIN)
        verify_word_statute(page)
        verify_source_toc(page)
        verify_numbered_layout(page)
        verify_layout_boundaries(page)
        # A short announcement heading must not suppress an otherwise valid statute outline.
        outline = page.evaluate("""() => enhanceArticleTocHtml(
          '<h2>公告</h2><p>发布说明。</p>' +
          ['一', '二', '三'].map(n => `<p><strong>第${n}条</strong> 人民法院应当依法处理相关事项。</p>`).join('')
        )""")
        assert len(outline['toc']) == 3
        assert all(item['targetKey'].startswith('statute-') for item in outline['toc'])
        page.evaluate("openArticleInTab(1, '匿名排版示例')")
        button = page.get_by_role('button', name='AI 排版', exact=True)
        body = page.locator('.tab-article-body-text').first
        dialog = page.get_by_role('dialog', name='AI 排版预览')
        confirm = dialog.get_by_role('button', name='确认替换正文格式')
        preview = dialog.get_by_label('排版后的正文')
        original_notes = client.get('/api/notes/1').json()
        body.locator('.note-anchor[data-note-id="1"]').wait_for()
        button.click()
        preview.locator('h2').wait_for()
        assert '本段被错误切开。' in preview.locator('p').first.inner_text()
        assert client.get('/api/articles/1').json()['content'] == ARTICLE
        assert preview.locator('table td').text_content().strip() == '原表格'
        dialog.get_by_role('button', name='重新排版').click()
        preview.locator('.body-list-item').nth(1).wait_for()
        assert preview.locator('.body-list-item').nth(1).locator('.note-anchor[data-note-id="1"]').inner_text().startswith(QUOTE)
        assert preview.locator('.body-list-item').first.locator('.note-anchor[data-note-id="1"]').count() == 0
        assert_highlights(preview)
        assert model.await_count == 2
        assert client.get('/api/articles/1').json()['content'] == ARTICLE

        # Changing typography is local and must have no effect on the original.
        def indent(container):
            return container.locator('p.body-ai-paragraph').first.evaluate(
                '(p)=>parseFloat(getComputedStyle(p).textIndent)/parseFloat(getComputedStyle(p).fontSize)')

        settings = dialog.get_by_role('button', name='排版设置')
        settings.click()
        panel = dialog.get_by_role('region', name='正文排版设置')
        assert indent(preview) == 2
        panel.get_by_role('button', name='不缩进').click()
        assert indent(preview) == 0
        panel.get_by_role('button', name='1 字符').click()
        panel.get_by_role('button', name='1.5 倍').click()
        panel.get_by_role('button', name='宽松').click()
        panel.get_by_role('button', name='左对齐').click()
        dialog.locator('[data-edition="book"]').click()
        panel.get_by_role('button', name='设为默认').click()
        panel.get_by_text('已设为本机默认排版').wait_for()
        assert indent(preview) == 1
        assert preview.locator('.body-list-item').first.evaluate('(p)=>parseFloat(getComputedStyle(p).textIndent)<0')
        assert preview.locator('h2,table p').evaluate_all('(rows)=>rows.every(p=>!p.style.textIndent)')
        dialog.locator('[data-view="original"]').click()
        assert panel.is_hidden() and settings.is_hidden() and confirm.is_disabled()
        assert dialog.get_by_label('文章原文').locator('.body-ai-paragraph').count() == 0
        dialog.locator('[data-view="local"]').click()
        assert indent(preview) == 1
        dialog.locator('[data-view="ai"]').click()
        settings.click()
        panel.get_by_role('button', name='2 字符').click()
        assert indent(preview) == 2
        dialog.locator('[data-edition="column"]').click()
        assert model.await_count == 2
        assert client.get('/api/articles/1').json()['content'] == ARTICLE

        # Check dialog geometry on a small dark reader before applying.
        page.set_viewport_size({'width': 420, 'height': 760})
        page.evaluate("document.body.classList.add('dark-mode')")
        assert dialog.evaluate('(el) => {const r=el.getBoundingClientRect(); return r.left>=0 && r.right<=innerWidth && r.bottom<=innerHeight;}')
        confirm.click()
        dialog.wait_for(state='hidden')
        body.locator('.body-list-item').nth(1).locator('.note-anchor[data-note-id="1"]').wait_for()
        assert_highlights(body)
        assert client.get('/api/notes/1').json() == original_notes
        saved = client.get('/api/articles/1').json()['content']
        assert 'body-ai-layout' in saved and 'note-anchor' not in saved

        page.set_viewport_size({'width': 1440, 'height': 900})
        page.reload()
        page.evaluate("openArticleInTab(1, '匿名排版示例')")
        body.locator('.body-list-item').nth(1).locator('.note-anchor[data-note-id="1"]').wait_for()
        assert body.locator('h2').inner_text() == '第一部分'
        assert body.locator('h2.body-edition-column').evaluate(
            'h=>getComputedStyle(h).backgroundImage.includes("gradient")')
        assert indent(body) == 2
        assert body.locator('.body-ai-paragraph').first.evaluate(
            'p=>[p.style.lineHeight,p.style.marginBottom,p.style.textAlign]') == ['1.5','1.1em','left']
        assert body.locator('.note-anchor[data-note-id="2"]').inner_text().startswith('本段被错误')
        assert_highlights(body)
        button.click()
        preview.wait_for()
        assert indent(preview) == 1  # Saved default, independent of the last one-off adjustment.
        assert dialog.locator('[data-edition="book"]').get_attribute('aria-pressed') == 'true'
        dialog.locator('[data-edition="journal"]').click()
        settings.click()
        panel.get_by_role('button', name='2 字符').click()
        panel.get_by_role('button', name='设为默认').click()
        dialog.get_by_role('button', name='取消').click()
        dialog.wait_for(state='hidden')
        assert client.get('/api/articles/1').json()['content'] == saved

        button.click()
        preview.wait_for()
        concurrent = saved + '<p>其他窗口新增的文字。</p>'
        with connect() as conn:
            conn.execute('UPDATE articles SET content=? WHERE id=1', (concurrent,))
        confirm.click()
        dialog.get_by_text('正文已修改，请重新排版后再确认').wait_for()
        assert confirm.is_disabled()
        assert client.get('/api/articles/1').json()['content'] == concurrent
        assert client.get('/api/notes/1').json() == original_notes
        dialog.locator('[data-cancel]').click()
        verify_web_layout(page, client, connect, model, screens)
        verify_layout_editions(page, client, connect, model)
        verify_layout_media(page, client, connect, model, screens)
        verify_long_layout(page, client, connect, model)
        context.close()


RICH_ARTICLE = """
<div class="body-web-import body-web-palette">
  <p style="line-height:40px"><span><br></span></p>
  <h2 style="font-size:23px;color:#17375e;text-align:center">合同管理实务问答</h2>
  <p style="text-align:center;font-size:12px">从材料交接到归档</p>
  <div class="body-web-block" style="display:flex;margin-bottom:42px">
    <div class="body-web-block" style="display:inline-block;background:#4460ce;padding:7px">
      <h2 data-web-anchor="web-source-1" style="margin:0"><span style="color:white;font-size:12px">一、材料交接</span></h2>
    </div>
  </div>
  <div class="body-web-block" style="display:flex"><div class="body-web-block" style="background:#4460ce;width:680px">
    <p style="margin:0"><span style="color:white;font-weight:bold">问题1：交接时要核对哪些材料？如果清单和实物不一致，如何记录？</span></p>
  </div></div>
  <p style="font-size:11px;line-height:3;margin-bottom:36px">答疑意见：收到材料后，先核对每份材料的名称、日期和份数。<strong>当面确认差异</strong>，在
交接清单上<mark>标注缺件</mark>，并保留<a href="https://example.org/file">签收凭证</a>。</p>
  <div class="body-web-block body-web-table"><table><tbody>
    <tr><td><p>咨询人</p></td><td><p>资料管理员</p></td></tr>
    <tr><td><p>答疑专家</p></td><td><p>项目负责人</p></td></tr>
  </tbody></table></div>
  <div class="body-web-block"><p style="margin:0">问题2：怎样保存交接记录？</p></div>
  <p style="text-indent:2em">答：可以分两步处理：<br>（一）核对原件；（二）保存电子副本。</p>
  <p><img alt="交接图" src="/static/anonymous-test.png"></p>
  <ol start="3" class="body-web-native-list"><li>附件清单</li></ol>
  <p style="text-align:right">编辑 | 资料组</p>
</div>""".strip()


def verify_web_layout(page, client, connect, model, screens=None):
    with connect() as db:
        db.execute("ALTER TABLE articles ADD COLUMN source_type TEXT DEFAULT 'url'")
        db.execute("UPDATE articles SET content=? WHERE id=1", (RICH_ARTICLE,))
        db.execute("DELETE FROM notes")
        db.execute("INSERT INTO notes VALUES(1,1,'核对','标注缺件',NULL,'2026-01-01')")
    model.reset_mock()
    requests = []

    def excessive_headings(_, messages, **options):
        runs = json.loads(messages[1]['content'])
        requests.append(runs)
        return choice([[unit[0], 'h2'] for run in runs for unit in run])

    model.side_effect = excessive_headings
    page.reload()
    page.evaluate("openArticleInTab(1, '匿名排版示例')")
    button = page.get_by_role('button', name='AI 排版', exact=True)
    button.click()
    dialog = page.get_by_role('dialog', name='AI 排版预览')
    confirm = dialog.locator('[data-apply]')
    preview = dialog.get_by_label('排版后的正文')
    dialog.locator('[data-view="ai"][aria-pressed="true"]').wait_for(timeout=6000)
    assert len(requests) == 1
    units = [unit for run in requests[0] for unit in run]
    assert [u[2] for u in units if u[1].startswith('问题')] == ['question', 'question']
    assert all(not any(x in unit[1] for x in ['资料管理员', '附件清单', 'https:', '<span', '交接图']) for unit in units)
    assert preview.locator('h2').all_text_contents() == ['合同管理实务问答', '一、材料交接']
    assert preview.locator('h3').all_text_contents() == [
        '问题1：交接时要核对哪些材料？如果清单和实物不一致，如何记录？', '问题2：怎样保存交接记录？']
    assert preview.locator('mark .note-anchor').count() == 1
    assert preview.locator('.body-list-item').all_text_contents() == ['（一）核对原件；', '（二）保存电子副本。']
    assert preview.locator('table td').count() == 4 and preview.locator('ol[start="3"] li').count() == 1
    assert preview.locator('a[href]').count() == 0
    assert preview.locator('img[alt="交接图"]').count() == 1
    assert preview.locator('h3 span').first.evaluate('(e)=>getComputedStyle(e).color!== "rgb(255, 255, 255)"')
    dialog.locator('[data-layout-settings]').click()
    assert dialog.get_by_role('button', name='2 字符').get_attribute('aria-pressed') == 'true'
    assert preview.locator('.body-ai-answer').first.evaluate('(p)=>p.style.textIndent') == '2em'
    assert not preview.locator('table [style*="text-indent"],.body-ai-meta[style*="text-indent"]').count()
    for width, height, dark in [(1440, 900, False), (420, 760, True)]:
        page.set_viewport_size({'width': width, 'height': height})
        page.evaluate("""dark => [document.body, document.documentElement].forEach(
            el => el.classList.toggle('dark-mode', dark))""", dark)
        assert dialog.evaluate("""el => {
            const b=el.querySelector('.case-timeline-modal-body'), r=el.getBoundingClientRect();
            const panel=el.querySelector('.layout-style-panel');
            return panel.scrollWidth<=panel.clientWidth+1 && panel.scrollHeight<=panel.clientHeight+1
              && b.clientHeight>100 && b.scrollWidth <= b.clientWidth+1 && r.left>=0 && r.right<=innerWidth && r.bottom<=innerHeight;
        }""")
        if screens:
            dialog.screenshot(path=screens / f'layout-{width}.png')
    page.evaluate("[document.body,document.documentElement].forEach(el=>el.classList.remove('dark-mode'))")
    page.set_viewport_size({'width': 1440, 'height': 900})
    dialog.locator('[data-view="original"]').click()
    assert confirm.is_disabled() and dialog.locator('.body-ai-layout').count() == 0
    dialog.locator('[data-view="local"]').click()
    assert confirm.is_enabled() and preview.locator('h3').count() == 2
    assert client.get('/api/articles/1').json()['content'] == RICH_ARTICLE
    # An unusable proposal still leaves a checked, explicitly local candidate.
    model.side_effect = [choice([[1, 'p']])]
    dialog.locator('[data-retry]').click()
    dialog.get_by_text('可选用本地排版', exact=False).wait_for(timeout=6000)
    assert dialog.locator('[data-view="ai"]').is_disabled()
    assert preview.locator('h3').count() == 2
    confirm.click()
    dialog.wait_for(state='hidden')
    saved = client.get('/api/articles/1').json()['content']
    for preserved in ('https://example.org/file', 'web-source-1', 'anonymous-test.png', '标注缺件', '当面确认差异'):
        assert preserved in saved
    assert 'note-anchor' not in saved and 'data-layout-' not in saved
    page.reload()
    page.evaluate("openArticleInTab(1, '匿名排版示例')")
    reader = page.locator('.tab-article-body-text').first
    reader.locator('mark .note-anchor').wait_for()
    assert reader.locator('h3').count() == 2 and reader.locator('table').count() == 1
    assert reader.locator('a[href="https://example.org/file"]').count() == 1
    page.locator('.sidebar-toc-link').last.click()
    assert reader.locator('h3.body-toc-target-flash').text_content().startswith('问题2')


def verify_layout_editions(page, client, connect, model):
    source = (
        '<div class="body-web-import"><p>这里是栏目导语。</p><h2>观察</h2>'
        '<h2>交接清单的逐项审查方法</h2><p><img src="/static/author.png"></p>'
        '<h2>甲乙</h2><p style="text-align:center">某大学法学院教授</p>'
        '<h2>（本文仅代表作者个人观点）</h2>'
        '<h2><span style="color:#c00000;background-color:#fff">一、核对材料</span></h2>'
        '<p><span style="color:#333">第</span><span>一层，核对原件。</span>'
        '<span style="color:#333333">逐份清点，记录差异。</span></p>'
        '<p>第二，<a href="https://example.org/check">完整清单</a>。需逐项核对。</p></div>')
    with connect() as db:
        db.execute("UPDATE articles SET title=?, content=? WHERE id=1", ('【观察】甲乙：交接清单的逐项审查方法', source))
        db.execute("DELETE FROM notes")
        db.execute("INSERT INTO notes VALUES(1,1,'原件','逐份清点',NULL,'2026-01-01')")
    model.reset_mock()
    model.side_effect = lambda _, messages, **kw: choice([
        [unit[0], 'p'] for run in json.loads(messages[1]['content']) for unit in run])
    page.reload()
    page.evaluate("openArticleInTab(1, '匿名排版示例')")
    button = page.get_by_role('button', name='AI 排版', exact=True)
    button.click()
    dialog = page.locator('#article-layout-preview')
    dialog.locator('[data-view="ai"][aria-pressed="true"]').wait_for()
    preview = dialog.get_by_label('排版后的正文')
    text = preview.text_content()
    assert preview.locator('h2').all_text_contents() == ['交接清单的逐项审查方法', '一、核对材料']
    assert preview.locator('.body-ai-byline .body-ai-author').text_content() == '甲乙'
    assert preview.locator('.body-ai-cue').all_text_contents() == ['第', '一层，核对原件。']
    heading = preview.locator('h2').last
    for edition in ('plain', 'book', 'column', 'journal', 'study'):
        dialog.locator(f'[data-edition="{edition}"]').click()
        assert dialog.locator('[data-edition][aria-pressed="true"]').count() == 1
        assert preview.text_content() == text and preview.locator('.note-anchor').count() == 1
        assert preview.locator('.body-ai-paragraph').last.evaluate('p=>p.style.textIndent') == '2em'
        if edition == 'column':
            assert heading.locator('span').first.evaluate('e=>getComputedStyle(e).color') == 'rgb(255, 255, 255)'
        elif edition == 'book':
            assert 'Songti' in heading.evaluate('e=>getComputedStyle(e).fontFamily')
        elif edition == 'study':
            assert 'gradient' in preview.locator('.body-ai-cue').first.evaluate('e=>getComputedStyle(e).backgroundImage')
    assert model.await_count == 1 and client.get('/api/articles/1').json()['content'] == source
    page.evaluate("document.body.classList.add('dark-mode')")
    assert preview.locator('span[style*="333333"]').last.evaluate(
        'e=>getComputedStyle(e).color===getComputedStyle(e.closest("p")).color')
    page.evaluate("document.body.classList.remove('dark-mode')")
    dialog.locator('[data-apply]').click()
    dialog.wait_for(state='hidden')
    saved = client.get('/api/articles/1').json()['content']
    assert 'body-edition-study' in saved and 'data-edition' not in saved and 'https://example.org/check' in saved
    button.click()
    dialog.locator('[data-view="ai"][aria-pressed="true"]').wait_for()
    assert preview.locator('.body-ai-byline').count() == 1 and preview.locator('.body-ai-cue .body-ai-cue').count() == 0
    assert preview.text_content() == text
    dialog.locator('[data-cancel]').click()
    with connect() as db:
        db.execute("UPDATE articles SET title='匿名排版示例' WHERE id=1")


def verify_layout_boundaries(page):
    result = page.evaluate("""() => {
        const source=document.createElement('div');
        source.innerHTML='<p style="line-height:3">【裁判要旨】一方因故未能提交<br>材料，须说明理由。<br>举证期限<br>第一条 原文。第二条 记录如下：（一）甲；（二）乙。</p>' +
            '<p>金额为 1.25 万元，日期为 2026.01.02。</p><p>1. 核对份数；2. 核对金额。</p>' +
            '<p>本段引文：“' + '中'.repeat(120) + '。' + '文'.repeat(140) + '。”</p>' +
            '<p style="background-color:#fff2a8"><u>甲方</u>交接后，</p><p>乙方签收。</p>' +
            '<p>问题一：能否归档？答复：先核对。问题二：如何归档？答：按顺序装订。</p>' +
            '<p>图前说明。<br><a href="https://example.org"><img src="/static/figure.png"></a><br>图后说明。</p>';
        const text = normalizeNoteLocatorText(source.textContent);
        prepareArticleLayoutSource(source,false,[[0,2,2]]);
        const units=collectArticleLayoutRuns(source).flat();
        const html=sanitizeBodyHtml(applyArticleLayout(source,[[1,'p']]));
        const root=document.createElement('div');
        root.innerHTML=html;
        const image = root.querySelector('a img').closest('p');
        return {intact:normalizeNoteLocatorText(root.textContent)===text,
            image:[image.previousElementSibling.textContent,image.nextElementSibling.textContent],
            headings:[...root.querySelectorAll('h3')].map(n=>n.textContent.trim()),
            paragraphs:[...root.querySelectorAll('p')].map(n=>n.textContent.trim()),
            items:[...root.querySelectorAll('.body-list-item')].map(n=>n.textContent.trim()),
            highlight:root.querySelector('span[style*="background-color"] u')?.textContent,
            quote:units.some(u=>u.text.startsWith('本段引文') && u.text.endsWith('。”'))};
    }""")
    assert result['intact'] and result['quote'] and result['highlight'] == '甲方', result
    assert result['image'] == ['图前说明。', '图后说明。']
    assert result['headings'] == ['【裁判要旨】', '举证期限', '问题一：能否归档？', '问题二：如何归档？'], result
    assert result['items'] == ['（一）甲；', '（二）乙。', '1. 核对份数；', '2. 核对金额。'], result
    assert all(text in result['paragraphs'] for text in [
        '一方因故未能提交材料，须说明理由。', '第一条 原文。', '第二条 记录如下：', '金额为 1.25 万元，日期为 2026.01.02。',
        '甲方交接后，乙方签收。', '答复：先核对。', '答：按顺序装订。']), result


def layout_media_samples(page):
    # Deterministic local raster fixtures, with both continuous-tone regions
    # and a nearly blank diagram where a one-pixel line carries information.
    return page.evaluate("""() => {
      const c = document.createElement('canvas');
      c.width = 512; c.height = 320;
      const g = c.getContext('2d');
      g.fillStyle = '#17627a'; g.fillRect(0,0,512,320);
      const solid = c.toDataURL();
      g.fillStyle = '#18627a'; g.fillRect(0,155,512,1);
      const fine = c.toDataURL();
      g.fillStyle = '#0e2534'; g.fillRect(0,0,512,320);
      g.strokeStyle = '#98e7cd'; g.lineWidth = 3;
      g.fillStyle = 'white'; g.font = '20px sans-serif';
      [50,202,354].forEach((x,i) => {
        g.strokeRect(x,125,110,56); g.fillText(['归档','核对','移交'][i],x+34,159);
        if(i) {g.beginPath();g.moveTo(x-42,153);g.lineTo(x,153);g.stroke();}
      });
      const chart = c.toDataURL();
      const pixels = g.createImageData(512,320);
      let seed = 31;
      for(let y=0; y<320; y++) for(let x=0; x<512; x++) {
        seed = (1664525 * seed + 1013904223) >>> 0;
        const noise = (seed/4294967296-.5)*44;
        const sky = y < 172+30*Math.sin(x/52)+20*Math.sin(x/27);
        const sun = Math.max(0, 1-Math.hypot(x-338,y-90)/215);
        const rgb = sky ? [72+y*.7+sun*100,126+y*.33+sun*55,187-y*.04-sun*58]
                        : [26+x*.14+sun*86,36+y*.25+sun*63,96-y*.13+sun*26];
        pixels.data.set([...rgb.map(v=>v+noise),255],4*(x+512*y));
      }
      g.putImageData(pixels,0,0);
      const photo=c.toDataURL('image/jpeg',.89);
      g.lineWidth=5; g.strokeStyle='white';
      g.beginPath(); g.moveTo(45,35); g.lineTo(45,285); g.lineTo(465,285); g.stroke();
      return {solid,fine,chart,photo,axes:c.toDataURL()};
    }""")


def verify_layout_media(page, client, connect, model, screens=None):
    from unittest.mock import patch
    from backend import article_editor

    samples = layout_media_samples(page)

    def fixture_image(route):
        key = Path(route.request.url).stem.split('-')[-1]
        if key not in samples:
            return route.fulfill(status=404, body='')
        src = samples[key]
        return route.fulfill(content_type=src.split(';')[0][5:], body=base64.b64decode(src.split(',')[1]))

    page.route(ORIGIN + '/static/layout-*.jpg', fixture_image)
    cover = '<img alt="图片" src="/static/layout-photo.jpg">'
    diagram = '<img alt="图片" src="/static/layout-chart.jpg">'
    statement = ('<p>受理时核对材料名称和数量，记录原件及复印件的交接情况。'
                 '登记时间以实际收到材料的日期为准，交接双方各自保存一份清单。</p>')
    html = (f'''<div class="body-web-import body-web-palette"><p>材料交接实务</p>
      <div class="body-web-block body-web-table"><table><caption><p><br></p></caption><tbody><tr>
        <td style="border-style:none;background-color:#246d82"><div class="body-web-block" style="height:110px"><p><br></p></div></td>
        <td style="border-style:none;background-color:rgba(255,0,0,0)"><p>{cover}</p></td>
      </tr></tbody></table></div>
      <div class="body-web-block"><div class="body-web-block" style="background-color:teal;width:20px;height:5px"></div></div>
      <h2>一、接收材料</h2>{statement*3}
      <p>{cover}</p>{statement*3}
      <p>下图为交接流程。</p><p>{cover}</p><p>图1　交接记录</p>
      <figure>{cover}<figcaption>材料原件</figcaption></figure>
      <table><tbody><tr><td style="background-color:#216d82"></td><td>交接清单</td></tr></tbody></table>
      <p>二、复核</p>{statement*3}
      <p>声明：仅供交流。</p><div class="body-web-block" style="width:670px"><p>{cover}</p></div>
      <p>文章编辑：资料组</p><p>图片素材均来源于网络</p></div>''')
    with connect() as db:
        db.execute("UPDATE articles SET content=? WHERE id=1", (html,))
        db.execute("DELETE FROM notes")
        db.execute("INSERT INTO notes VALUES(1,1,'批注','图1　交接记录',NULL,'2026-01-01')")
    model.reset_mock()

    def decide(_, messages, **opts):
        payload = messages[1]['content']
        if isinstance(payload, str):
            assert 'data:image' not in payload and 'layout-photo' not in payload and 'mmbiz' not in payload
            return choice([[row[0][0], 'p'] for row in json.loads(payload)])
        assert len(payload) == 2 and payload[-1]['type'] == 'image_url'
        return ({'choices': [{'message': {'content': '{"role":"decorative"}'}, 'finish_reason':'stop'}]}, 'test')

    model.side_effect = decide
    page.reload()
    page.evaluate("openArticleInTab(1,'匿名排版示例')")
    button = page.get_by_role('button',name='AI 排版',exact=True)
    button.click()
    dialog = page.get_by_role('dialog',name='AI 排版预览')
    preview = dialog.get_by_label('排版后的正文')
    dialog.locator('[data-view="ai"][aria-pressed="true"]').wait_for(timeout=8000)
    assert preview.locator('img').count() == 3, dialog.inner_text()[:280]
    assert model.await_count == 1
    assert preview.locator('table').count() == 1 and preview.locator('table td').count() == 2
    assert not preview.locator('[style*="height:5px"]').count()
    assert preview.locator('figure img').count() == 1 and preview.locator('.note-anchor').count() == 1
    dialog.locator('[data-view="original"]').click()
    original = dialog.get_by_label('文章原文')
    assert original.locator('img').count() == 5 and original.locator('table').count() == 2
    assert dialog.locator('[data-apply]').is_disabled() and dialog.locator('.layout-media').is_hidden()
    dialog.locator('[data-view="local"]').click()
    assert dialog.locator('[data-media-review] img').count() == 2
    if screens:
        dialog.screenshot(path=screens / 'media-closed.png')
    dialog.locator('[data-media-review]').click()
    cards = dialog.locator('.layout-photo')
    assert cards.count() == 3 and dialog.locator('.will-remove').count() == 2
    for width,height,dark in [(1440,900,False),(420,760,True)]:
        page.set_viewport_size({'width':width,'height':height})
        page.evaluate("""dark => [document.body,document.documentElement].forEach(el=>el.classList.toggle('dark-mode',dark))""",dark)
        assert dialog.evaluate("""el => {
          const rect=el.getBoundingClientRect(), footer=el.querySelector('footer').getBoundingClientRect();
          return rect.left>=0 && rect.right<=innerWidth && rect.top>=0 && footer.bottom<=innerHeight
            && [...el.querySelectorAll('.layout-media,[data-media-list],.case-timeline-modal-body')].every(n=>n.scrollWidth<=n.clientWidth+1);
        }""")
        if screens:
            dialog.screenshot(path=screens / f'media-{width}.png')
    page.evaluate("[document.body,document.documentElement].forEach(el=>el.classList.remove('dark-mode'))")
    page.set_viewport_size({'width':1440,'height':900})
    cards.first.locator('[data-photo-toggle]').click()
    assert preview.locator('img').count() == 4 and preview.locator('table').count() == 1
    dialog.locator('[data-view="ai"]').click()
    assert preview.locator('img').count() == 4
    dialog.locator('[data-retry]').click()
    dialog.locator('[data-view="ai"][aria-pressed="true"]').wait_for(timeout=8000)
    assert preview.locator('img').count() == 4, dialog.inner_text()[:320]
    dialog.locator('[data-keep-images]').click()
    assert preview.locator('img').count() == 5
    dialog.locator('[data-media-paint]').click()
    assert preview.locator('table').count() == 2
    dialog.locator('[data-media-paint]').click()
    dialog.locator('[data-media-review]').click()
    with patch.object(article_editor.ai_config_module, 'effective_purpose_model', return_value='test-model'), \
            patch.object(article_editor.ai_capabilities, 'resolve_image_input', return_value=True):
        cards.nth(1).locator('[data-photo-check]').click()
        cards.nth(1).get_by_text('拟移除').wait_for(timeout=6000)
    assert model.await_count == 3 and preview.locator('img').count() == 4
    assert client.get('/api/articles/1').json()['content'] == html
    cards.first.locator('[data-photo-toggle]').click()
    dialog.locator('[data-apply]').click()
    dialog.wait_for(state='hidden',timeout=6000)
    saved = client.get('/api/articles/1').json()['content']
    assert saved.count('<img') == 3 and saved.count('<table') == 1
    assert 'data:image/jpeg' not in saved and 'layout-photo.jpg' in saved
    assert '交接清单' in saved and '文章编辑' in saved and 'note-anchor' not in saved
    page.reload()
    page.evaluate("openArticleInTab(1,'匿名排版示例')")
    # Tab restoration may temporarily replace the reader after notes first
    # appear. Check the mounted article with both saved content and anchors.
    body = page.locator('.tab-article-body-text:has(figure img):has(.note-anchor)').first
    body.locator('.note-anchor').wait_for()
    displayed = body.evaluate("""root=>Object.fromEntries(['img','figure img','table td','h2.body-ai-layout']
       .map(selector=>[selector,root.querySelectorAll(selector).length]))""")
    assert displayed['img'] == 3 and displayed['figure img'] == 1 and displayed['table td'] == 2, displayed

    # Put graphs and uncaptioned screenshots in exactly the same locations.
    # Data-bearing pixels, placement within a group and reference text win.
    result = page.evaluate("""async ({html, cover, diagram}) => {
      const root=document.createElement('div');
      const image=key=>cover.replace('layout-photo','layout-'+key);
      const inspect=async raw=>{
        root.replaceChildren(articleBodyTemplate(raw,true).content);
        prepareArticleLayoutSource(root,true);
        const media=await prepareArticleLayoutMedia(root,'测试样稿',()=>false);
        return media.photos.map(it=>[it.index,it.remove]);
      };
      const charts=await inspect(html.replaceAll(cover,diagram));
      const axes=await inspect(html.replaceAll(cover,image('axes')));
      const fine=await inspect(html.replaceAll(cover,image('fine')));
      const solid=await inspect(html.replaceAll(cover,image('solid')));
      const gallery=await inspect(html.replaceAll(cover,cover+cover));
      const marked=await inspect(html.replaceAll(cover,cover.replace('图片','持股关系图')));
      const broken=await inspect(html.replaceAll(cover,image('missing')));
      const captions=await inspect(html.replaceAll(cover,'<p>图 2　资金流向</p><p>'+cover+'</p>'));
      return {charts, axes, fine, solid, gallery, marked, broken, captions};
    }""",dict(html=html,cover=cover,diagram=diagram))
    assert result.pop('solid') == [[0,True],[1,True],[4,True]], result
    assert not any(result.values()), result
    assert page.evaluate("""async () => {
      const root=document.createElement('div');
      root.innerHTML='<div class="body-web-import"><div class="body-web-block" style="width:45%;height:5px;background:blue"></div>'+
        '<p><span style="background:#248877"></span>已办数量</p>'+
        '<div class="body-web-block" style="background:red"></div><div class="body-web-block" style="background:blue"></div>'+
        '<div class="body-web-block" data-web-anchor="web-source-5" style="height:6px;background:orange"></div></div>';
      const media=await prepareArticleLayoutMedia(root,'示例',()=>false);
      cleanArticleLayoutMedia(root,media);
      return root.querySelectorAll('[style]').length===5 && !media.decorations;
    }""")

    # A transparent initial frame must not turn an arbitrary GIF into
    # decoration. The same animation is also referenced in the article.
    from io import BytesIO
    from PIL import Image, ImageDraw

    first = Image.new('RGBA', (640, 56))
    divider = first.copy()
    ImageDraw.Draw(divider).line((10, 28, 630, 28), fill='gold', width=2)
    gif, banner, grid = BytesIO(), BytesIO(), BytesIO()
    first.save(gif, 'GIF', append_images=[divider], save_all=True, loop=0, duration=180)
    chart = Image.new('RGB', first.size, 'white')
    ImageDraw.Draw(chart).rectangle((10, 4, 630, 50), outline='black', width=2)
    chart.save(grid, 'GIF')
    Image.open(BytesIO(base64.b64decode(samples['photo'].split(',')[1]))).resize((540, 180)).save(banner, 'JPEG')

    def fixture_wechat(route):
        if 'grid' in route.request.url:
            return route.fulfill(content_type='image/gif', body=grid.getvalue())
        if 'mmbiz_gif' in route.request.url:
            return route.fulfill(content_type='image/gif', body=gif.getvalue())
        return route.fulfill(content_type='image/jpeg', body=banner.getvalue())

    page.route(ORIGIN + '/proxy/image**', fixture_wechat)
    ornament = '<img src="https://mmbiz.qpic.cn/mmbiz_gif/example/640?wx_fmt=gif" alt="">'
    promotion = ('<a href="https://mp.weixin.qq.com/s/example"><span>'
                 '<img src="https://mmbiz.qpic.cn/mmbiz_jpg/card/640?wx_fmt=jpeg"></span></a>')
    html = f'''<div class="body-web-import">
      <pre style="white-space:normal"><div class="body-web-block"><h1>来源：公开资料，仅供交流</h1>
        <h1><pre style="white-space:normal"><div class="body-web-block" style="height:180px">
          <p><strong><span>{ornament}</span></strong></p></div></pre></h1>
      </div></pre>
      <p>　<span>　材料交接应留有记录。</span></p>
      <p>2026-00-0-000-000 / 民事 / 示例法院 / 入库日期：2026.01.01</p>
      <h2>材料移交争议案</h2><p style="text-align:center">——材料交接的记录方式</p>
      <p>关键词 民事 材料交接</p><h3>裁判要旨</h3>{statement*5}
      <p>下图为举证演示。</p><p>{ornament}</p><p>图1 交接过程</p>{statement*5}
      <p>关联索引</p><p>一审：示例法院（2026）示例字第1号</p>
      <h2>全 文 完</h2><h2>欢迎分享到朋友圈</h2><h2>喜欢就“点赞”＋“在看” ↓</h2><p><strong>{promotion}</strong></p>
    </div>'''
    with connect() as db:
        db.execute("UPDATE articles SET content=? WHERE id=1", (html,))
        db.execute("DELETE FROM notes")
    model.reset_mock()
    button.click()
    dialog.locator('[data-view="ai"][aria-pressed="true"]').wait_for(timeout=8000)
    assert preview.locator('img').count() == 1 and not preview.locator('a,[style*="180px"]').count(), dialog.inner_text()[:300]
    assert not preview.locator('pre,h1').count()
    assert preview.locator('h2,h3').all_text_contents() == ['材料移交争议案','裁判要旨','关联索引']
    assert preview.locator('.body-ai-source,.body-ai-case-info,.body-ai-caption,.body-ai-keywords,.body-ai-reference').count() == 5
    assert preview.locator('.body-ai-closing').count() == 3
    assert preview.locator('.body-ai-paragraph').first.text_content() == '材料交接应留有记录。'
    assert '含 1 张动图' in dialog.locator('[data-media-summary]').inner_text()
    assert not dialog.locator('[data-media-review] img[src*="mmbiz_gif"]').count()
    dialog.locator('[data-layout-settings]').click()
    dialog.locator('[data-media-review]').click()
    assert dialog.locator('.layout-style-panel').is_hidden()
    assert cards.count() == 2 and '装饰动图' in cards.first.inner_text() and '推广横幅' in cards.last.inner_text()
    assert cards.first.locator('[data-photo-check]').is_hidden() and model.await_count == 1
    cards.first.locator('[data-photo-toggle]').click()
    assert preview.locator('img').count() == 2
    dialog.locator('[data-view="local"]').click()
    assert preview.locator('img').count() == 2
    dialog.locator('[data-keep-images]').click()
    assert preview.locator('img').count() == 3 and preview.locator('a img').count() == 1
    dialog.locator('[data-cancel]').click()
    assert client.get('/api/articles/1').json()['content'] == html

    assert page.evaluate("""async ({ornament,promotion,body})=>{
      for (const raw of [
        '<p>来源：公开资料</p><pre>'+ornament+'</pre>'+body,
        '<pre style="white-space:normal"><div class="body-web-block"><code>示例</code>'+ornament+'</div></pre>'+body,
        '<p>来源：公开资料</p><p>'+ornament.replace('example','grid')+'</p>'+body,
        '<p>来源：公开资料</p><p>'+ornament+'</p><p>图 1</p>'+body,
        body+'<p>'+ornament+'</p>'+body,
        body+'<p>全文完</p><p>'+promotion+'</p>',
        body+'<p>全文完　点赞＋在看</p><p>'+promotion.replace('mp.weixin.qq.com','example.org')+'</p>',
      ]) {
        const root=document.createElement('div');
        root.append(articleBodyTemplate('<div class="body-web-import">'+raw+'</div>', true).content);
        prepareArticleLayoutSource(root,true);
        const media=await prepareArticleLayoutMedia(root,'测试样稿',()=>false);
        if (media.photos.some(item=>item.remove)) return false;
        if (raw.startsWith(body+'<p>'+ornament) && !media.photos[0]?.animation) return false;
      }
      return true;
    }""", dict(ornament=ornament, promotion=promotion, body=statement*5))

    # Direct selection also works for images excluded from automatic review.
    # Identical source URLs do not identify which occurrence was selected.
    html = (f'<div class="body-web-import">{statement}<p><a href="https://example.org/post">{cover}</a></p>'
            f'<figure>{cover}<figcaption>原件</figcaption></figure>'
            f'<p>交接前<img src="/static/layout-missing.jpg" alt="失效图片">交接后</p>{statement}</div>')
    with connect() as db:
        db.execute("UPDATE articles SET content=? WHERE id=1", (html,))
    model.reset_mock()
    button.click()
    ai = dialog.locator('[data-view="ai"][aria-pressed="true"]')
    ai.wait_for(timeout=8000)
    remove = dialog.get_by_role('button', name='移除图片', exact=True)
    assert cards.count() == 0 and preview.locator('[data-layout-image]').count() == 3
    preview.locator('a img').click(button='right')
    remove.wait_for()
    if screens:
        dialog.screenshot(path=screens / 'media-select.png')
    page.keyboard.press('Escape')
    assert dialog.is_visible() and remove.is_hidden() and preview.locator('img').count() == 3
    preview.locator('a img').click()
    remove.click()
    assert not preview.locator('a').count() and preview.locator('figure img').count() == 1
    dialog.locator('[data-view="original"]').click()
    assert original.locator('img').count() == 3 and not original.locator('[data-layout-image]').count()
    dialog.locator('[data-view="local"]').click()
    preview.locator('img[alt="失效图片"]').click()
    remove.click()
    assert preview.locator('img').count() == 1 and '交接前交接后' in preview.inner_text()
    dialog.locator('[data-retry]').click()
    ai.wait_for(timeout=8000)
    assert preview.locator('img').count() == 1 and cards.count() == 2
    dialog.locator('[data-media-review]').click()
    assert not cards.locator('[data-photo-check]:visible').count()
    cards.first.locator('[data-photo-toggle]').click()
    assert preview.locator('a img').count() == 1 and preview.locator('figure img').count() == 1
    dialog.locator('[data-media-review]').click()
    preview.locator('figure img').press('Enter')
    remove.press('Enter')
    assert model.await_count == 2 and client.get('/api/articles/1').json()['content'] == html
    dialog.locator('[data-apply]').click()
    dialog.wait_for(state='hidden',timeout=6000)
    saved = client.get('/api/articles/1').json()['content']
    assert saved.count('<img') == 1 and 'example.org/post' in saved and '原件' in saved
    assert 'data-layout-image' not in saved and '移除图片' not in saved and 'layout-missing' not in saved

    # No text model or automatic classification for an image-only document.
    with connect() as db:
        db.execute("UPDATE articles SET content=?,source_type='file' WHERE id=1",
                   (f'<p>{cover}</p><figure>{diagram}</figure>{cover}',))
    model.reset_mock()
    button.click()
    preview.locator('img').first.press('Space')
    remove.click()
    assert preview.locator('img').count() == 2 and dialog.locator('[data-apply]').is_enabled()
    preview.locator('figure img').click()
    remove.click()
    assert preview.locator('img').count() == 1 and dialog.locator('[data-apply]').is_enabled()
    preview.locator('img').click()
    remove.click()
    assert dialog.locator('[data-apply]').is_disabled() and model.await_count == 0
    dialog.locator('[data-media-review]').click()
    cards.last.locator('[data-photo-toggle]').click()
    assert preview.locator('img').count() == 1 and dialog.locator('[data-apply]').is_enabled()
    dialog.locator('[data-apply]').click()
    dialog.wait_for(state='hidden',timeout=6000)
    assert client.get('/api/articles/1').json()['content'].startswith('<img')
    button.click()
    preview.locator('img').wait_for(timeout=6000)
    assert preview.locator('img').count() == 1 and model.await_count == 0
    dialog.locator('[data-cancel]').click()
    with connect() as db:
        db.execute("UPDATE articles SET source_type='url' WHERE id=1")


def verify_long_layout(page, client, connect, model):
    # Both old limits are exceeded. One failed part may not truncate the
    # preview, shift later paragraph IDs or cause repeated model calls.
    lines = [f'第{i}份材料应逐页核对，检查归档日期和收件单位，发现缺漏时记录对应材料的名称及所缺页码。'
             for i in range(1, 902)]
    html = ''.join(f'<p style="margin:0">{text}</p>' for text in lines)
    assert sum(map(len, lines)) > 36000
    with connect() as db:
        db.execute("UPDATE articles SET content=? WHERE id=1", (html,))
    model.reset_mock()
    model.side_effect = [choice([[1, 'p'], [2, 'item']]), choice([[1, 'p'], [2, 'item']]), RuntimeError('offline')]
    page.get_by_role('button', name='AI 排版', exact=True).click()
    dialog = page.get_by_role('dialog', name='AI 排版预览')
    dialog.get_by_text('其余使用本地排版', exact=False).wait_for(timeout=10000)
    preview = dialog.get_by_label('排版后的正文')
    assert preview.locator('p').all_text_contents() == lines
    batches = [json.loads(call.args[1][1]['content']) for call in model.await_args_list]
    assert len(batches) == 3
    assert all(len(batch[0]) <= 800 and sum(len(row[1]) for row in batch[0]) <= 36000 for batch in batches)
    assert preview.locator('.body-list-item').all_text_contents() == [lines[1], lines[len(batches[0][0]) + 1]]
    dialog.locator('[data-view="local"]').click()
    assert preview.locator('.body-list-item').count() == 0
    dialog.locator('[data-cancel]').click()
    assert client.get('/api/articles/1').json()['content'] == html
    with connect() as db:
        db.execute("UPDATE articles SET content='<p><img src=\"/static/image.png\"></p>' WHERE id=1")
    page.get_by_role('button', name='AI 排版', exact=True).click()
    dialog.get_by_text('可在本地处理图片', exact=False).wait_for(timeout=6000)
    assert dialog.locator('[data-apply]').is_disabled() and dialog.locator('.layout-editions').is_hidden()
    assert dialog.locator('[data-layout-image]').count() == 1 and model.await_count == 3
    dialog.locator('[data-cancel]').click()
    with connect() as db:
        db.execute("UPDATE articles SET content='<table><tr><td>原表</td></tr></table>' WHERE id=1")
    page.get_by_role('button', name='AI 排版', exact=True).click()
    dialog.get_by_text('未找到可调整的正文段落', exact=False).wait_for(timeout=6000)
    assert dialog.locator('[data-apply]').is_disabled() and model.await_count == 3
    page.keyboard.press('Escape')
    dialog.wait_for(state='hidden', timeout=3000)


def assert_highlights(root):
    highlights = root.locator('.body-list-item span[style*="background-color"]')
    assert highlights.evaluate_all('''elements => elements.map(element => {
        const clone = element.cloneNode(true);
        clone.querySelectorAll('.note-anchor-badge').forEach(node => node.remove());
        return [clone.textContent.trim(), getComputedStyle(element).backgroundColor];
    })''') == [[QUOTE, 'rgb(255, 242, 168)'], [QUOTE, 'rgb(255, 242, 168)']]


def verify_word_statute(page):
    html = ('<p class="body-toc-heading">目录</p>'
            '<p class="body-toc-entry">第一章 总 则</p><p class="body-toc-entry">第二章 登记程序</p>'
            '<p class="body-toc-entry">第一节 一般规定</p>'
            '<p class="body-centered">　总　则</p>'
            '<p><strong>第一条</strong>　适用范围。\n 第二条 依照第一条办理。\n 同条第二款。</p>'
            '<p class="body-heading-secondary">　登记程序</p><p class="body-centered">　一般规定</p>'
            '<p><strong>第三条</strong>　材料如下：\n <em>（一）纸质材料；\n （二）电子材料。</em>'
            '\n 第四条 <u>核对原件。</u>当场办结。</p>')
    result = page.evaluate("""raw => {
        const {fragment, toc} = renderStoredArticleBody({content: raw, source_type: 'national_law'});
        const root = document.createElement('div');
        root.className = 'tab-article-body-text';
        root.append(fragment);
        document.body.append(root);
        const texts = selector => [...root.querySelectorAll(selector)].map(n => n.textContent.trim());
        const source = articleBodyTemplate(raw).content;
        const links = root.querySelectorAll('.body-toc-link');
        links[1]?.click();
        const result = {
            intact: normalizeNoteLocatorText(source.textContent) === normalizeNoteLocatorText(root.textContent),
            labels: texts('strong'), items: texts('.body-list-item em'), inline: texts('u'),
            quote: findCitationQuoteNode(root, '第2条')?.textContent.trim(),
            paragraphs: texts('p'),
            targets: toc.map(t => t.targetKey), links: links.length,
            clicked: texts('.body-toc-target-flash'),
            numbers: [...root.querySelectorAll('[data-list-label]')].map(n => getComputedStyle(n, '::before').content),
            clean: !sanitizeBodyHtml(root.innerHTML).includes('data-list-label'),
        };
        root.remove();
        return result;
    }""", html)
    assert result['intact'] and result['clean']
    assert result['labels'] == ['第一条', '第二条', '第三条', '第四条'], result
    assert result['items'] == ['（一）纸质材料；', '（二）电子材料。']
    assert result['inline'] == ['核对原件。']
    assert result['quote'].startswith('第二条') and result['quote'].endswith('依照第一条办理。')
    assert '同条第二款。' in result['paragraphs']
    assert result['links'] == len(set(result['targets'])) == 3
    assert result['clicked'] == ['登记程序']
    assert len(result['numbers']) == 3 and '第二章' in result['numbers'][1]
    # A missing or divergent heading must not cause the next one to be renumbered.
    unmatched = html.replace('　登记程序</p>', '　登记材料</p>')
    assert 'data-list-label' not in page.evaluate("s => renderBodyContent(s)", unmatched)
    explicit = '<p class="body-ai-layout">第一条 保留已确认的排版。\n 第二条 原段不变。</p>'
    assert page.evaluate("s => renderBodyContent(s)", explicit) == explicit


def verify_source_toc(page):
    # Older Word imports continued marking headings until the first provision.
    titles = ['第一章　总　则', '第一节 一般规定', '第二章 登记程序', '第一节 一般规定', '第三章 附则']
    source = '<p>目　录</p>' + ''.join(
        f'<p class="body-toc-entry">{title}</p>' for title in titles)
    body = ('<p class="body-toc-entry"><strong>第一章 总则</strong></p>'
            '<p class="body-toc-entry">第一节 一般规定</p><p>第一条　示例条文。</p>'
            '<p>第二章 登记程序</p><p>第一节 一般规定</p><p>第二条　示例条文。</p>'
            '<p>第三章 附则</p><p>第三条　示例条文。</p>')
    for raw in (source + body, (source + body).replace(' class="body-toc-entry"', '')):
        result = page.evaluate("""raw => {
          const {fragment, toc} = renderStoredArticleBody({content: raw});
          const root = document.createElement('div');
          root.className = 'detail-body';
          root.id = 'test-statute';
          root.append(fragment);
          document.body.append(root);
          const nav = document.createElement('nav');
          nav.innerHTML = renderSidebarTocHtml(toc, root.id);
          document.body.append(nav);
          const targets = [...nav.querySelectorAll('a')].map(link => {
            link.click();
            const heading = root.querySelector('.body-toc-target-flash');
            heading?.classList.remove('body-toc-target-flash');
            return heading?.offsetHeight ? heading.nextElementSibling.textContent : null;
          });
          const result = {
            labels: toc.map(t => t.text), targets, visible: root.innerText,
            intact: root.textContent === articleBodyTemplate(raw).content.textContent,
            clean: !sanitizeBodyHtml(root.innerHTML).includes('data-reader-source-toc'),
            hits: highlightVisibleText(root, '第一章').length,
          };
          applyArticleNoteAnchors(root, [{id: 1, selected_text: '第一章 总则'}]);
          result.noteVisible = !!root.querySelector('.note-anchor')?.offsetHeight;
          highlightCitationTarget(root.querySelector('.body-toc-entry'), root);
          result.citationVisible = !!root.querySelector('.citation-target-highlight')?.offsetHeight;
          root.remove();
          nav.remove();
          return result;
        }""", raw)
        assert result['labels'] == titles and result['intact'] and result['clean'], result
        assert result['targets'] == ['第一节 一般规定', '第一条　示例条文。', '第一节 一般规定',
                                     '第二条　示例条文。', '第三条　示例条文。'], result
        assert result['visible'].startswith('第一章 总则') and result['hits'] == 1
        assert result['noteVisible'] and result['citationVisible'], result

    # Without any usable target, leave the source list available to the reader.
    assert 'data-reader-source-toc' not in page.evaluate("raw => renderBodyContent(raw)", source)


def verify_numbered_layout(page):
    html = ('<p><span><br></span></p><p>示例说明。</p>'
            '<span style="background-color:#fff2a8"><p>一、承办人员应完整记录材料。</p></span><p></p>'
            '<h2>二、下列材料应归档：</h2><p>（一）纸面记录；（二）电子记录。</p>'
            '<p>三、先核对原件；已核验的可以归档。</p><p>四、归档后及时通知。</p>'
            '<p>友情链接开始示例链接</p><p>示例网站 版权所有</p><p>End Code</p>'
            '<span>另一份文件的文字</span>')
    result = page.evaluate('''raw => {
        const source = document.createElement('div');
        source.innerHTML = articleBodyBaseHtml(raw, true);
        const originalText = normalizeNoteLocatorText(source.textContent);
        const extras = prepareArticleLayoutSource(source, true);
        const units = collectArticleLayoutRuns(source).flat();
        // Simulate a model that calls every fragment a heading and splits at
        // each semicolon. The structural corrections must still hold.
        const plan = units.map((_, index) => [index + 1, 'h2']);
        const rendered = renderBodyContentWithToc(applyArticleLayout(source, plan));
        const root = document.createElement('div');
        root.innerHTML = rendered.html;
        const texts = selector => [...root.querySelectorAll(selector)].map(node => node.textContent.trim());
        return {
            extras, intact: originalText === normalizeNoteLocatorText(root.textContent),
            clauses: texts('p.body-ai-clause'), items: texts('p.body-list-item'),
            headings: texts('h2'), toc: rendered.toc.length,
            highlighted: texts('.body-ai-clause span[style*="background-color"]'),
            footer: texts('.body-ai-extra'), tail: texts('.body-ai-extra-tail'),
            sentToModel: units.map(unit => unit.text).join(''),
        };
    }''', html)
    assert result['extras'] and result['intact']
    assert result['clauses'] == ['一、承办人员应完整记录材料。', '二、下列材料应归档：',
                                 '三、先核对原件；已核验的可以归档。', '四、归档后及时通知。']
    assert result['items'] == ['（一）纸面记录；', '（二）电子记录。']
    assert not result['headings'] and result['toc'] == 4
    assert result['highlighted'] == ['一、承办人员应完整记录材料。']
    assert result['footer'] == ['友情链接开始示例链接', '示例网站 版权所有', 'End Code', '另一份文件的文字']
    assert result['tail'] == ['另一份文件的文字'] and '友情链接' not in result['sentToModel']


if __name__ == '__main__':
    with sync_playwright() as playwright:
        with playwright.webkit.launch() as browser:
            run(browser)
    print('AI layout: preview, regenerate, confirm, reload, notes, highlight, cancel and conflict passed')
