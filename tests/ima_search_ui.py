"""Opt-in, isolated task center. No live accounts, native applications or external traffic."""
from contextlib import ExitStack
import os
import re
from pathlib import Path
import socket
import threading
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import sync_playwright, expect
import uvicorn

from backend import case_embeddings, ima_client, ima_native, ima_pdf, ima_routes
from backend.workbuddy_connector import SCOPES
from tests import test_ima_pdf, test_codex_tasks, test_harness_tasks, test_kimi_tasks

FRONT = Path(__file__).resolve().parents[1] / 'frontend'


def settings_ui(page, origin, shot):
    """Exercise the shared connection through each center with synthetic grants."""
    el=page.locator
    dialog=el('#ima-settings')
    status=el('#imas-status')
    card=el('.wb-connection:visible .ima-settings-card')
    scope=el('[data-pref="scope"] [data-value="shared"]')
    semantic=el('#imas-semantic')
    secrets=('fixture-client','fixture-rejected-key','fixture-accepted-key')

    def request(button, operation, expected=200):
        expect(dialog).not_to_have_attribute('aria-busy','true')
        with page.expect_response(lambda r:r.url==origin+'/api/ima/'+operation) as response:
            button.click()
        reply=response.value
        assert reply.status==expected,(operation,reply.status)
        assert not any(value in reply.text() for value in secrets)
        expect(dialog).not_to_have_attribute('aria-busy','true')
        return reply.json()

    def open_settings(agent):
        if agent!='codex':
            el('.ai-switch[data-agent="'+agent+'"]').click()
        expect(el('body')).to_have_attribute('data-agent',agent)
        el('.wb-nav a[href="#wb-connect-title"]').click()
        expect(card).to_be_visible()
        card.click()
        expect(dialog).to_be_visible()
        expect(status).to_have_text('已连接')

    def close_settings():
        el('#imas-close').click()
        expect(dialog).to_be_hidden()

    def assert_fits():
        assert dialog.evaluate("""d=> {
          const r=d.getBoundingClientRect();
          return r.left>=-1 && r.top>=-1 && r.right<=innerWidth+1 && r.bottom<=innerHeight+1
            && d.scrollWidth<=d.clientWidth+2;
        }""")

    page.goto(origin+'/workbuddy-manager')
    open_settings('codex')
    expect(el('#imas-source')).to_contain_text('已复用本机')
    expect(el('#imas-editor')).to_be_hidden()
    expect(el('#imas-authorize')).to_have_attribute('href','https://ima.qq.com/agent-interface')
    result=request(el('#imas-check'),'check')
    assert result['source']=='local' and result['verified']
    expect(status).to_contain_text('已连接')
    assert_fits()
    shot('settings')
    el('body').evaluate("b=>[b,b.parentElement].forEach(n=>n.classList.add('dark-mode'))")
    shot('settings-dark')
    el('body').evaluate("b=>[b,b.parentElement].forEach(n=>n.classList.remove('dark-mode'))")
    page.set_viewport_size({'width':390,'height':740})
    assert_fits()
    shot('settings-mobile')
    page.set_viewport_size({'width':1320,'height':840})
    el('#imas-pref-tab').click()
    scope.click()
    expect(semantic).to_have_attribute('aria-checked','true')
    semantic.click()
    expect(semantic).to_have_attribute('aria-checked','false')
    shot('preferences')
    result=request(el('#imas-save-prefs'),'preferences')
    assert result['preferences']['scope']=='shared' and result['preferences']['semantic'] is False
    assert request(el('#imas-clear'),'clear-cache')['cleared']
    close_settings()

    card.click()
    el('#imas-edit').click()
    expect(el('#imas-key')).to_have_attribute('type','password')
    shot('setup')
    for key,expected in [('fixture-rejected-key',401),('fixture-accepted-key',200)]:
        el('#imas-client').fill('fixture-client')
        el('#imas-key').fill(key)
        result=request(el('#imas-save'),'configure',expected)
        if expected==401:
            assert ima_client.status()['source']=='local'
            expect(dialog).to_contain_text('测试凭证未通过验证')
        else:
            assert result['source']=='stella' and result['verified']
            expect(el('#imas-key')).to_have_value('')
            expect(el('#imas-client')).to_have_value('')
    close_settings()
    # No credential entry in another center and no client-side secret persistence.
    for agent in ('workbuddy','kimi','harness'):
        open_settings(agent)
        expect(el('#imas-source')).to_contain_text('Stella 专用')
        el('#imas-pref-tab').click()
        expect(scope).to_have_attribute('aria-pressed','true')
        expect(semantic).to_have_attribute('aria-checked','false')
        close_settings()
    values=page.evaluate('JSON.stringify([localStorage,sessionStorage])')
    assert not any(value in values for value in secrets)

    el('.wb-nav a[href="#wb-quick-title"]').click()
    el('#wb-ima').click()
    expect(el('#ima-semantic')).to_have_attribute('aria-checked','false')
    expect(el('#ima-list')).to_contain_text('示例共享库')
    expect(el('#ima-list')).not_to_contain_text('个人阅读笔记')
    expect(el('#ima-query')).to_be_enabled()
    el('#ima-list [aria-label="设为常用 · 示例共享库"]').click()
    expect(el('#ima-list [aria-label="取消常用 · 示例共享库"]')).to_have_attribute('aria-pressed','true')
    el('#ima-query').fill('仅用于验证打开设置后保留草稿')
    expect(el('#ima-query')).to_have_value('仅用于验证打开设置后保留草稿')
    el('#ima-open-settings').click()
    expect(dialog).to_be_visible()
    expect(status).to_contain_text('已连接')
    el('#imas-pref-tab').click()
    el('[data-pref="scope"] [data-value="favorites"]').click()
    request(el('#imas-save-prefs'),'preferences')
    close_settings()
    expect(el('#ima-default-scope')).to_contain_text('常用知识库')
    expect(el('#ima-list')).to_contain_text('示例共享库')
    expect(el('#ima-query')).to_have_value('仅用于验证打开设置后保留草稿')
    el('#ima-close').click()
    el('.wb-nav a[href="#wb-connect-title"]').click()
    card.click()
    el('#imas-disconnect').click()
    assert ima_client.status()['source']=='stella'
    disconnected=request(el('#imas-confirm'),'configure')
    assert disconnected['source']=='disabled' and not disconnected['configured']
    expect(status).to_have_text('已断开')
    expect(el('#imas-wb')).to_have_text('已配置')
    expect(el('#imas-auto')).to_be_visible()
    shot('disconnected')
    restored=request(el('#imas-auto'),'configure')
    assert restored['source']=='local' and restored['verified']
    expect(status).to_contain_text('已连接')
    close_settings()
    ima_client.status.return_value={'source':'incomplete','configured':False}
    card.click()
    expect(el('#imas-auto')).to_be_visible()
    expect(el('#imas-disconnect')).to_be_visible()
    el('#imas-auto').click()
    assert request(el('#imas-confirm'),'configure')['verified']
    close_settings()
    # Starting with no credentials, connect from the search window and keep
    # the in-progress question through session rotation and directory reload.
    ima_client.status.return_value={'source':'missing','configured':False}
    ima_client.fingerprint.return_value=''
    el('.wb-nav a[href="#wb-quick-title"]').click()
    el('#wb-ima').click()
    expect(el('#ima-configure')).to_be_visible()
    el('#ima-query').fill('请保留首次设置时已输入的问题')
    el('#ima-configure').click()
    expect(el('#imas-status')).to_have_text('待配置')
    expect(el('#imas-authorize')).to_have_text('前往 ima 授权 ↗')
    el('#imas-edit').click()
    el('#imas-client').fill('fixture-client')
    el('#imas-key').fill('fixture-accepted-key')
    assert request(el('#imas-save'),'configure')['verified']
    close_settings()
    expect(el('#ima-configure')).to_be_hidden()
    expect(el('#ima-list')).to_contain_text('示例共享库')
    expect(el('#ima-query')).to_have_value('请保留首次设置时已输入的问题')
    el('#ima-close').click()


def ui(p, engine, origin, test, launch, media):
    assert engine in ('chromium','webkit')
    webkit = os.getenv('STELLA_TEST_BROWSER_PATH') if engine=='webkit' else None
    if webkit:
        assert Path(webkit).resolve().name=='pw_run.sh'
    browser = getattr(p, engine).launch(headless=True, executable_path=webkit)
    errors, creates = [], []
    def fresh_page():
        page = browser.new_page(viewport={'width':1320,'height':840}, reduced_motion='reduce')
        page.set_default_timeout(6000)
        page.on('pageerror', lambda e:errors.append(str(e)))
        page.on('request', lambda r: creates.append(r.post_data) if r.method == 'POST' and r.url.endswith('/workbuddy/tasks') else None)
        page.route('**/*', lambda r:r.continue_() if r.request.url.startswith((origin + '/','blob:'+origin+'/')) else r.abort())
        page.add_init_script("localStorage.setItem('stella.taskAgent','codex')")
        page.add_init_script("Object.defineProperty(navigator,'clipboard',{value:{writeText: async t=>window.copied=t}})")
        return page
    page = fresh_page()
    def shot(name):
        folder=os.getenv('STELLA_UI_CAPTURE')
        if folder:
            page.screenshot(path=str(Path(folder)/('ima-'+engine+'-'+name+'.png')))
    def by_id(name):
        return page.locator('#ima-'+name)
    try:
        if os.getenv('STELLA_IMA_SETTINGS_ONLY')=='1':
            settings_ui(page,origin,shot)
            assert not errors and not creates,errors
            print(engine,'settings OK')
            return
        page.goto(origin+'/workbuddy-manager')
        draft=page.locator('#wb-request')
        draft.fill('匿名任务草稿，只留在原任务')
        # A stalled directory must not block history. Late responses cannot
        # replace the new pane or leave the stop/refresh controls spinning.
        page.evaluate('''() => {
          const original=window.fetch;
          window.fetch=(url, options)=>{
            if (!String(url).endsWith('/ima/libraries')) return original(url, options);
            window.fetch=original;
            window.directoryRequest=options.signal;
            return new Promise(resolve=>window.finishDirectory=()=>resolve(new Response('{"items":[]}')));
          };
        }''')
        page.locator('#wb-ima').click()
        page.wait_for_function('!!window.directoryRequest')
        by_id('recent').click()
        expect(by_id('receipts')).to_contain_text('暂无提问')
        assert page.evaluate('window.directoryRequest.aborted')
        page.evaluate('window.finishDirectory()')
        expect(by_id('history')).to_be_visible()
        by_id('library').click()
        sources=by_id('list')
        expect(sources.get_by_text('个人知识库',exact=True)).to_be_visible()
        expect(sources.get_by_text('共享知识库',exact=True)).to_be_visible()
        expect(sources.get_by_text('订阅知识库',exact=True)).to_have_count(1)
        assert page.locator('dialog.ima-search').bounding_box()['width'] >= 1318
        shot('sources')
        expect(by_id('semantic')).to_have_role('switch')
        expect(by_id('semantic-hint')).to_be_visible()
        headers=sources.locator('.ima-group-title[data-type]')
        expect(headers.locator('svg')).to_have_count(3)
        assert len(set(headers.evaluate_all('rows=>rows.map(b=>getComputedStyle(b).backgroundColor)')))==3
        headers.first.click()
        expect(headers.first).to_have_attribute('aria-expanded','false')
        headers.first.click()
        page.emulate_media(color_scheme='dark')
        shot('sources-dark')
        page.emulate_media(color_scheme='light')
        page.set_viewport_size({'width':390,'height':844})
        assert by_id('semantic-row').evaluate('n=>n.scrollWidth<=n.clientWidth')
        shot('sources-mobile')
        page.set_viewport_size({'width':1320,'height':840})
        by_id('group').get_by_text('按主题').click()
        expect(sources.get_by_text('共享',exact=True)).to_be_visible()
        expect(sources.get_by_text('建设工程与房地产',exact=True)).to_be_visible()
        shot('topics')
        sources.get_by_text('建设工程与房地产',exact=True).click()
        expect(sources.get_by_text('工程款案例选读').first).to_be_hidden()
        by_id('group').get_by_text('按来源').click()
        expect(sources.get_by_text('工程款案例选读')).to_have_count(2)
        expect(sources.get_by_text('同名 2')).to_be_visible()
        # A late title batch must not replace the list or an active book selection.
        page.evaluate("""() => {
          const original = window.fetch;
          window.fetch = (url, options) => {
            if (!String(url).endsWith('/ima/titles')) return original(url, options);
            window.fetch = original;
            return new Promise(resolve => {
              window.catalogCancelled = () => options.signal.aborted;
              window.finishCatalog = () => resolve(new Response(JSON.stringify(
                {items:[], failed:8, truncated:true})));
            });
          };
        }""")
        by_id('filter').fill('建工合同纠纷司法解释')
        by_id('filter').press('Enter')
        expect(by_id('catalog-dots').locator('canvas')).to_be_visible()
        by_id('pause').click()
        expect(by_id('catalog-dots').locator('canvas')).to_have_count(0)
        assert page.evaluate('window.catalogCancelled()')
        expect(by_id('pause')).to_have_text('继续查找')
        by_id('filter').fill('更换书名')
        expect(by_id('pause')).to_be_disabled()
        by_id('filter').fill('建工合同纠纷司法解释')
        expect(by_id('pause')).to_be_enabled()
        by_id('pause').click()
        expect(by_id('progress')).to_contain_text('已查 2 个库')
        expect(by_id('subscriptions')).to_be_visible()
        expect(sources.locator('.ima-meta').filter(has_text='工程款案例选读').locator('.ima-source-tag').filter(has_text='订阅')).to_have_count(0)
        by_id('subscriptions').click()
        expect(by_id('sub-run')).to_be_disabled()
        expect(by_id('sub-list').locator('input')).to_have_count(11)
        by_id('sub-filter').fill('工程款案例')
        expect(by_id('sub-list').locator('input:visible')).to_have_count(2)
        expect(by_id('sub-list').get_by_text('同名 2')).to_be_visible()
        by_id('sub-list').locator('input:visible').last.check()
        shot('subscriptions')
        by_id('sub-run').click()
        expect(by_id('progress')).to_contain_text('已查 3 个库')
        expect(by_id('subscriptions')).to_contain_text('10')
        page.evaluate('window.finishCatalog()')
        expect(by_id('progress')).not_to_contain_text('未响应')
        expect(sources.locator('.ima-meta').filter(has_text='示例共享库').locator('.ima-source-tag').filter(has_text='共享')).to_have_count(2)
        expect(sources.locator('.ima-meta').filter(has_text='工程款案例选读').locator('.ima-source-tag').filter(has_text='订阅')).to_have_count(1)
        shot('all-books')
        by_id('facets').get_by_text('共享',exact=True).click()
        expect(sources.locator('.ima-meta').filter(has_text='工程款案例选读').locator('.ima-source-tag').filter(has_text='订阅')).to_have_count(0)
        by_id('filter').fill('建工 解释 二')
        by_id('filter').press('Enter')
        expect(by_id('progress')).to_contain_text('已查 2 个库')
        expect(by_id('progress')).to_contain_text('复用 2 个库的缓存')
        expect(sources.get_by_text(re.compile('司法解释（一）'))).to_have_count(0)
        sources.get_by_text(re.compile('司法解释（二）')).click()
        expect(by_id('picked')).to_contain_text('解释（二）')
        by_id('picked').get_by_role('button').click()
        expect(by_id('expand')).to_have_count(0)
        expect(page.locator('dialog.ima-search header').get_by_role(
            'button',name=re.compile('还原窗口|最大化窗口'))).to_have_count(0)
        expect(by_id('close')).to_be_visible()
        expect(by_id('open-settings')).to_be_visible()
        assert page.locator('dialog.ima-search').evaluate(
            'd=>d.clientWidth===innerWidth && d.clientHeight===innerHeight')
        # An explicit subscription lookup still starts if remote results are
        # ready but the optional local model is slow. Late hints are ignored.
        page.evaluate("""() => {
          const original=window.fetch;
          window.fetch=(url, options)=>{
            if (!String(url).endsWith('/ima/title-hints')) return original(url,options);
            window.fetch=original;
            window.hintSignal=options.signal;
            return new Promise(resolve=>window.finishHints=()=>resolve(new Response(
              JSON.stringify({items:[],libraries:[],semantic:'unavailable'}))));
          };
        }""")
        by_id('filter').fill('建工 解释 二')
        by_id('filter').press('Enter')
        expect(by_id('progress')).to_contain_text('已查 2 个库 · 查找中')
        by_id('subscriptions').click()
        by_id('sub-list').locator('input').first.check()
        by_id('sub-run').click()
        expect(by_id('progress')).to_contain_text('已查 3 个库')
        assert page.evaluate('window.hintSignal.aborted')
        page.evaluate('window.finishHints()')
        # A limit on the shared query must not disable all subscription choices.
        page.route('**/api/ima/titles',lambda r:r.fulfill(status=429,json={
            'code':'quota','subscriptionPaused':'','detail':'共享查询达到上限'}),times=1)
        by_id('filter').fill('不同限额')
        by_id('filter').press('Enter')
        expect(by_id('progress')).to_contain_text('共享查询达到上限')
        expect(by_id('subscriptions')).to_be_enabled()
        expect(by_id('subscriptions')).to_be_visible()
        # Previously seen titles can reappear without another remote hit.
        page.route('**/api/ima/titles',lambda r:r.fulfill(json=dict(items=[],failed=0,truncated=False,semantic='skipped')))
        by_id('filter').fill('建工 解释 一')
        by_id('filter').press('Enter')
        expect(sources.get_by_text(re.compile('司法解释（一）'))).to_have_count(2)
        expect(by_id('semantic')).to_have_attribute('aria-checked','true')
        by_id('semantic').click()
        expect(by_id('semantic')).to_have_attribute('aria-checked','false')
        expect(sources.get_by_text(re.compile('司法解释（一）'))).to_have_count(0)
        by_id('filter-clear').click()
        page.unroute('**/api/ima/titles')
        by_id('semantic').click()
        if case_embeddings.model_files_present():
            # Use the installed homepage model against anonymous titles, with no remote service.
            by_id('filter').fill('工程款能否优先拿到')
            by_id('filter').press('Enter')
            expect(by_id('progress')).to_contain_text('已查 2 个库')
            related=sources.get_by_text(re.compile('承包人工程款优先受偿权的范围'))
            expect(related).to_be_visible()
            expect(sources).to_contain_text('语义相关')
            shot('semantic')
            by_id('subscriptions').click()
            by_id('sub-list').locator('input').first.check()
            by_id('sub-list').locator('input').nth(1).check()
            by_id('sub-run').click()
            expect(by_id('progress')).to_contain_text('上限')
            expect(by_id('pause')).to_be_hidden()
            expect(by_id('subscriptions')).to_be_hidden()
            expect(related).to_be_visible()
            by_id('filter').press('Enter')
            expect(by_id('progress')).to_contain_text('复用 2 个库的缓存')
            expect(by_id('progress')).to_contain_text('明天可再试')
            expect(by_id('subscriptions')).to_be_hidden()
            expect(related).to_be_visible()
            shot('quota')
        by_id('filter').fill('示例共享库')
        by_id('filter').press('Enter')
        expect(sources.get_by_text('工程款案例选读')).to_have_count(0)
        by_id('filter-clear').click()
        expect(sources.get_by_text('工程款案例选读')).to_have_count(2)
        sources.get_by_text('示例共享库').click()
        expect(sources.get_by_text('文件夹',exact=True)).to_be_visible()
        expect(sources.get_by_text('其他资料',exact=True)).to_be_visible()
        expect(sources.get_by_text('PDF 文档',exact=True)).to_be_visible()
        shot('folder')
        by_id('list').get_by_text('示例文件夹').click()
        book=by_id('list').get_by_text('示例著作（上册）.pdf')
        book.click()
        expect(by_id('whole')).to_have_attribute('aria-pressed','false')
        shot('single')
        by_id('query').fill('附加条件')
        expect(by_id('ask')).to_be_visible()
        by_id('reader').locator('summary').click()
        by_id('prefill').click()
        expect(by_id('capture')).to_be_visible()
        other=by_id('list').get_by_text('示例著作（下册）.pdf')
        other.click()
        book.click()
        expect(by_id('capture')).to_be_hidden()
        other.click()
        book.click()
        by_id('capture').click()
        expect(by_id('results')).to_contain_text('模拟客户端回答')
        assert draft.input_value()=='匿名任务草稿，只留在原任务'
        other.click()
        expect(by_id('assist')).to_be_hidden()
        by_id('mode').get_by_text('深度研究').click()
        by_id('assist').click()
        expect(by_id('prompt')).to_contain_text('上册')
        expect(by_id('prompt')).to_contain_text('下册')
        by_id('back').click()
        by_id('mode').get_by_text('快速检索').click()
        # A fetch that resolves even after the user cancels must not insert stale rows.
        page.evaluate("""() => {
          const original = window.fetch;
          window.fetch = (url, options) => {
            if (!String(url).endsWith('/ima/search')) return original(url, options);
            window.fetch = original;
            return new Promise(resolve => {
              window.searchWasStopped = () => options.signal.aborted;
              window.finishSearch = () => resolve(new Response(JSON.stringify(
                {items:[{title:'迟到结果', snippet:'不应显示的片段'}]})));
            });
          };
        }""")
        by_id('run').click()
        by_id('stop').click()
        assert page.evaluate('window.searchWasStopped()')
        page.evaluate('window.finishSearch()')
        expect(by_id('message')).to_contain_text('已停止等待')
        by_id('run').click()
        expect(by_id('results')).to_contain_text('本批未检出')
        expect(by_id('results')).to_contain_text('片段正文')
        expect(by_id('results')).not_to_contain_text('不应显示的片段')
        assert not media.called and not launch.called and not creates
        inline=by_id('results').locator('.ima-page-link')
        expect(inline).to_have_count(3)
        inline.first.click()
        expect(by_id('location')).to_contain_text('印刷页 41 · PDF 第 2 页')
        expect(by_id('marks').locator('span')).to_have_count(1)
        inline.last.click()
        expect(by_id('location')).to_contain_text('印刷页 42 · PDF 第 3 页')
        by_id('return').click()
        media.reset_mock()
        by_id('list').get_by_text('示例著作（下册）.pdf').click()
        by_id('mode').get_by_text('精准检索').click()
        by_id('numbering').get_by_text('印刷页').click()
        by_id('start').fill('41')
        by_id('end').fill('51')
        by_id('run').click()
        expect(by_id('message')).to_contain_text('10 页')
        assert not media.called
        by_id('end').fill('42')
        by_id('run').click()
        expect(by_id('results')).to_contain_text('书签 41')
        card=by_id('results').locator('article').filter(has_text='书签 41')
        card.get_by_text('查看原页').click()
        page.wait_for_function('document.querySelector("#ima-view img").naturalWidth > 100')
        expect(by_id('marks').locator('span')).to_have_count(1)
        shot('preview')
        by_id('plus').click()
        expect(by_id('fit')).to_have_text('120%')
        # An invalid jump or failed turn must not leave a false page number
        # or discard the last verified quotation. A retry should still work.
        by_id('page').fill('9999')
        by_id('page').press('Enter')
        expect(by_id('location')).to_contain_text('超出范围')
        expect(by_id('page')).to_have_value('2')
        page.route('**/api/ima/read-page',lambda r:r.fulfill(status=503,json={'detail':'读取失败'}),times=1)
        by_id('next').click()
        expect(by_id('location')).to_contain_text('读取失败')
        expect(by_id('location')).to_contain_text('仍显示 PDF 第 2 页')
        expect(by_id('sheet')).to_be_visible()
        expect(by_id('marks').locator('span')).to_have_count(1)
        expect(by_id('fit')).to_have_text('120%')
        expect(by_id('page')).to_have_value('2')
        by_id('page-kind').click()
        page.route('**/api/ima/read-page',lambda r:r.fulfill(status=422,json={
            'detail':'数字书签与原页页脚不一致，请改用 PDF 页序核对。'}),times=1)
        by_id('page').fill('４２')
        by_id('page').press('Enter')
        expect(by_id('location')).to_contain_text('数字书签与原页页脚不一致')
        expect(by_id('location')).to_contain_text('仍显示 PDF 第 2 页')
        expect(by_id('marks').locator('span')).to_have_count(1)
        by_id('next').click()
        expect(by_id('location')).to_contain_text('PDF 第 3 页')
        expect(by_id('marks').locator('span')).to_have_count(0)
        by_id('page-kind').click()
        by_id('page').fill('41')
        by_id('page').press('Enter')
        expect(by_id('location')).to_contain_text('PDF 第 2 页')
        expect(by_id('location')).to_contain_text('印刷页 41')
        by_id('return').click()
        card.get_by_text('选用',exact=True).click()
        shot('book')
        page.set_viewport_size({'width':390,'height':740})
        page.evaluate("document.body.classList.add('dark-mode')")
        shot('mobile')
        assert page.locator('dialog.ima-search').evaluate('(d)=>[d,...d.querySelectorAll("aside,.ima-main")].every(n=>n.scrollWidth<=n.clientWidth+2)')
        page.set_viewport_size({'width':1320,'height':840})
        page.evaluate("document.body.classList.remove('dark-mode')")
        by_id('add').click()
        expect(page.locator('.ima-search')).to_be_hidden()
        assert draft.input_value().startswith('匿名任务草稿，只留在原任务')
        assert '书签 41' in draft.input_value() and '书签 42' not in draft.input_value()
        before=draft.input_value()
        page.locator('#wb-ima').click()
        by_id('mode').get_by_text('深度研究').click()
        by_id('assist').click()
        expect(by_id('prompt')).to_contain_text('附加条件')
        assert not creates and not launch.called
        with page.expect_response(lambda r:r.url.endswith('/workbuddy/tasks') and r.request.method=='POST') as recorded:
            by_id('send').click()
        payload=recorded.value.json()
        expect(by_id('message')).to_contain_text('确认发送')
        assert payload['kind']=='custom' and len(creates)==1 and launch.called
        assert payload['keep']=='always' and payload['title']=='ima 知识检索'
        assert '只留在原任务' not in creates[0] and '示例著作（下册）' not in creates[0]
        call=test.fixture.call
        key=payload['id']
        assignment=call('stella_read_task',{'task_id':key,'page':1})
        assert assignment.status_code==200 and '附加条件' in assignment.text
        submit=call('stella_submit_task',{'task_id':key,'result':'示例检索回复\n索引在 PDF 第 3 页中断，未进入相关章节。'})
        assert submit.status_code==200,submit.text[:80]
        by_id('close').click()
        page.locator('#wb-ima').click()
        expect(by_id('results')).to_contain_text('示例检索回复',timeout=10000)
        answer=by_id('results').locator('article').filter(has_text='示例检索回复')
        answer.get_by_role('button',name=re.compile('查看原文.*从首页打开')).click()
        expect(by_id('location')).to_contain_text('PDF 第 1 页')
        by_id('return').click()
        assert draft.input_value()==before
        by_id('close').click()
        assert page.evaluate('document.body.dataset.agent')=='codex'
        test.start()
        page.evaluate('id=>window.StellaWorkBuddy.tasks.jump(id)',test.key)
        page.locator('#wb-detail').get_by_text('ima 检索',exact=True).click()
        by_id('manual').locator('summary').click()
        by_id('manual').locator('textarea').fill('执行中新增的摘录')
        by_id('include').click()
        by_id('add').click()
        expect(page.locator('#wb-detail .cx-reply textarea')).to_have_value(re.compile('执行中新增的摘录'))
        assert draft.input_value()==before and len(creates)==1
        page.locator('#wb-ima').click()
        expect(by_id('query')).to_have_value('附加条件')
        page.route('**/api/ima/status',lambda r:r.fulfill(json={'session':'another','configured':True}))
        by_id('add').click()
        expect(by_id('message')).to_contain_text('账号已变更')
        assert draft.input_value()==before
        by_id('close').click()
        page.unroute('**/api/ima/status')
        page.route('**/api/ima/libraries', lambda r:r.fulfill(status=401,json={'code':'auth','detail':'授权已过期'}))
        page.locator('#wb-ima').click()
        expect(by_id('message')).to_contain_text('授权已过期')
        expect(by_id('config')).to_be_visible()
        by_id('query').fill('请在示例库查原文')
        expect(by_id('assist')).to_be_hidden()
        expect(by_id('ask')).to_be_visible()
        by_id('close').click()
        assert len(creates)==1 and not errors,errors
        page.unroute('**/api/ima/libraries')
        page.locator('#wb-ima').click()
        by_id('list').get_by_text('示例共享库').click()
        by_id('list').get_by_text('示例文件夹').click()
        book.click()
        other.click()
        by_id('query').fill('比较两个版本的观点')
        shot('ask')
        with page.expect_response(lambda r:r.url.endswith('/workbuddy/tasks') and r.request.method=='POST') as second:
            by_id('ask').click()
        key2=second.value.json()['id']
        expect(by_id('message')).to_contain_text('确认发送')
        assert len(creates)==2 and key2!=key
        expect(by_id('claim')).to_be_hidden()
        saved=page.evaluate("sessionStorage.getItem('stella.ima.lastReceipt')")
        assert saved and all(t not in saved for t in (key2,'示例著作','比较两个版本'))
        entry=call('stella_read_task',{'task_id':key2,'page':1})
        assert all(x in entry.text for x in ['比较两个版本','上册','下册']) and '只留在原任务' not in entry.text
        page.evaluate("window.dispatchEvent(new Event('pageshow'))")
        expect(by_id('job-state')).to_contain_text('正在检索',timeout=4000)
        expect(by_id('flow-dots').locator('canvas')).to_be_visible()
        page.emulate_media(reduced_motion='no-preference')
        assert by_id('flow-dots').locator('canvas').evaluate("""async canvas=>{
          const first=canvas.toDataURL();
          await new Promise(resolve=>setTimeout(resolve,420));
          return first!==canvas.toDataURL();
        }""")
        shot('working')
        page.emulate_media(reduced_motion='reduce')
        checks=media.call_count
        reply=('## 示例两册回复\n**两册的侧重点**\n上册提到应核实附加条件。下册的对应段落需要结合上下文核对。'
               '\n## 示例著作（上册）.pdf\n见 PDF 第 1 页。'
               '\n## 示例著作（下册）.pdf\n见 PDF 第 1 页。'
               '\n## 比较\n见 PDF 第 1 页。'
               '\n出处：｜《示例著作 (上册).PDF》｜推算印刷页 第 41—42 页｜“附加条件需要核实”'
               '\n- **出处** | 示例著作（下册）.pdf | PDF 页序：第 3 页 | “two words”'
               '\n出处｜示例著作（下册）.pdf｜第 2 页｜“无明确编号类型”'
               '\n\n## 核对提示\n两册采用不同的编排方式，核对时请分别查看原书。上册的页码由目录推算，需对照页面正文。'
               '\n\n**上册**\n请核对引文前段是否列明条件的适用范围，以及后段是否列出例外。'
               '\n\n**下册**\n请核对下册对应章节的定义和示例，确认两册讨论的情形相同。'
               '\n\n## 其他资料\n以下资料不在选择范围内，未用于本次比较。'
               '\n出处｜范围外.pdf｜印刷页 41｜“附加条件”')
        assert call('stella_submit_task',{'task_id':key2,'result':reply}).status_code==200
        expect(by_id('results').locator('b').first).to_contain_text('两册的侧重点',timeout=12000)
        links=by_id('results').get_by_role('button',name=re.compile('打开原文'))
        expect(links).to_have_count(3)
        originals=by_id('results').locator('.ima-doc')
        expect(originals).to_have_count(2)
        assert media.call_count==checks
        # Identical page text following different titles must not point to the same volume.
        refs=by_id('results').locator('.ima-page-link')
        expect(refs).to_have_count(2)
        expect(refs.first).to_have_attribute('title',re.compile('上册'))
        expect(refs.last).to_have_attribute('title',re.compile('下册'))
        shot('receipt')
        originals.first.click()
        expect(by_id('location')).to_contain_text('推算印刷页 41 · PDF 第 2 页 · 文字命中')
        expect(by_id('marks').locator('span')).to_have_count(2)
        expect(by_id('results')).to_be_visible()
        page.wait_for_function('document.querySelector("#ima-view img").naturalWidth > 100')
        shot('compare')
        assert media.call_args.args[0]=='上'
        links.nth(1).click()
        expect(by_id('location')).to_contain_text('推算印刷页 42 · PDF 第 3 页')
        links.last.click()
        expect(by_id('location')).to_contain_text('PDF 第 3 页 · 文字命中')
        by_id('return').click()
        by_id('focus').click()
        expect(by_id('query')).to_be_hidden()
        expect(by_id('results')).to_be_visible()
        by_id('focus').click()
        assert media.call_args.args[0]=='下'
        expect(by_id('query')).to_have_value('比较两个版本的观点')
        assert draft.input_value()==before
        by_id('close').click()
        page.reload()
        page.locator('#wb-ima').click()
        expect(by_id('results')).to_contain_text('示例两册回复',timeout=9000)
        expect(links).to_have_count(3)
        expect(originals).to_have_count(2)
        originals.first.click()
        expect(by_id('location')).to_contain_text('PDF 第 2 页')
        by_id('return').click()
        expect(by_id('results')).to_contain_text('比较两个版本的观点')
        expect(by_id('results')).not_to_contain_text('示例检索回复')
        # An older answer with a path and no binding needs an explicit version choice.
        by_id('close').click()
        page.route('**/api/ima/recall-books',lambda r:r.fulfill(json={'items':[]}))
        page.reload()
        page.locator('#wb-ima').click()
        expect(by_id('results')).to_contain_text('示例两册回复',timeout=9000)
        expect(links).to_have_count(0)
        before_lookup=media.call_count
        originals.filter(has_text='找回原文').first.click()
        choose=by_id('results').get_by_role('button',name=re.compile('打开此版本'))
        expect(choose).to_be_visible()
        assert media.call_count==before_lookup
        choose.click()
        expect(by_id('location')).to_contain_text('PDF 第 2 页')
        by_id('return').click()
        # Returning to this receipt keeps the one version explicitly confirmed
        # in this editor. The other book still needs an explicit choice.
        by_id('recent').click()
        recent=by_id('receipts').locator('button')
        recent.filter(has_text='附加条件').click()
        expect(by_id('results')).to_contain_text('示例检索回复')
        recent.filter(has_text='比较两个版本').click()
        expect(originals.filter(has_text='查看原文')).to_have_count(1)
        expect(originals.filter(has_text='找回原文')).to_have_count(1)
        expect(links).to_have_count(2)
        by_id('compose').click()
        page.unroute('**/api/ima/recall-books')
        by_id('clear').click()
        expect(by_id('results')).to_be_empty()
        by_id('recent').click()
        expect(by_id('receipts').locator('button')).to_have_count(2)
        expect(by_id('receipts')).to_contain_text('比较两个版本的观点')
        expect(by_id('storage')).to_contain_text('本机长期保留 · 2 条')
        expect(by_id('receipts').locator('[data-saved]')).to_have_count(2)
        by_id('history-search').fill('示例著作下册')
        expect(by_id('receipts').locator('button:visible')).to_have_count(1)
        expect(by_id('receipts').locator('button:visible')).to_contain_text('比较两个版本')
        by_id('history-search').fill('下 册')
        expect(by_id('receipts').locator('button:visible')).to_have_count(1)
        expect(by_id('receipts').locator('button:visible')).to_contain_text('比较两个版本')
        page.route('**/api/workbuddy/tasks/history',lambda r:r.fulfill(status=503,json={'detail':'暂不可用'}))
        by_id('history-refresh').click()
        expect(by_id('history-status')).to_contain_text('更新失败')
        expect(by_id('receipts').locator('button:visible')).to_have_count(1)
        page.unroute('**/api/workbuddy/tasks/history')
        by_id('history-status').get_by_text('重试').click()
        expect(by_id('history-status')).to_be_hidden()
        expect(by_id('history-search')).to_have_value('下 册')
        by_id('history-search').fill('附加')
        expect(by_id('receipts').locator('button:visible')).to_have_count(1)
        by_id('receipts').locator('button').filter(has_text='附加条件').click()
        expect(by_id('results')).to_contain_text('示例检索回复')
        expect(by_id('results')).not_to_contain_text('示例两册回复')
        by_id('history-search').fill('')
        expect(by_id('query')).to_be_hidden()
        shot('history')
        # Open refresh must restore the matching answer independently of the directory.
        page.route('**/api/ima/libraries',lambda r:r.fulfill(status=503,json={'detail':'目录暂不可用'}))
        count_before=media.call_count
        page.reload()
        expect(by_id('history')).to_be_visible()
        expect(recent).to_have_count(2)
        expect(by_id('results')).to_contain_text('示例检索回复')
        expect(by_id('results')).not_to_contain_text('示例两册回复')
        expect(by_id('receipts').locator('[aria-pressed=true]')).to_contain_text('附加条件')
        assert media.call_count==count_before and len(creates)==2
        assert page.evaluate('''() => Object.keys(sessionStorage).filter(k=>k.startsWith('stella.ima.'))
          .every(k=>!/(附加条件|示例检索回复|示例著作)/.test(sessionStorage[k]))''')
        expect(by_id('results').locator('.ima-page-link')).to_have_count(0)
        shot('restored')
        # The native desktop refreshes by navigating to a URL with a timestamp.
        page.evaluate("location.search='?reload='+Date.now()")
        page.wait_for_url('**/workbuddy-manager?reload=*')
        expect(by_id('history')).to_be_visible()
        expect(by_id('results')).to_contain_text('示例检索回复')
        assert media.call_count==count_before and len(creates)==2
        page.unroute('**/api/ima/libraries')
        by_id('compose').click()
        expect(by_id('query')).to_be_focused()
        assert len(creates)==2 and '示例检索回复' not in draft.input_value()
        # A bounded chapter is a lookup hint. Only the best matching page
        # should open, not the incidental page where parsing stopped.
        by_id('clear').click()
        sources.get_by_text('示例共享库',exact=True).click()
        sources.get_by_text('示例文件夹',exact=True).click()
        book.click()
        other.click()
        question='附加条件应如何核实？'
        by_id('query').fill(question)
        with page.expect_response(lambda r:r.url.endswith('/workbuddy/tasks') and r.request.method=='POST') as third:
            by_id('ask').click()
        key3=third.value.json()['id']
        expect(by_id('message')).to_contain_text('确认发送')
        before_pending=media.call_count
        page.reload()
        expect(by_id('job-state')).to_contain_text('待确认发送')
        assert len(creates)==3 and media.call_count==before_pending
        assert call('stella_read_task',{'task_id':key3,'page':1}).status_code==200
        chapter=('索引在 PDF 第 1 页中断，未进入相关章节。'
                 '\n章节范围｜示例著作（上册）.pdf｜印刷页 41–42｜附加条件'
                 '\n- 真实书名：示例著作下卷，完整文件名：示例著作（下册）.pdf。'
                 '\n- 目标章节：目录载明甲印刷页51、乙印刷页53，该51—52页区间仅为目录信息。')
        # Expiry of the handoff must fall back to the saved answer without
        # creating another request. Only this task's live details are unavailable.
        def expired(route):
            if route.request.post_data_json.get('id')==key3:
                route.fulfill(status=404,json={'detail':'临时任务已到期'})
            else:
                route.continue_()
        assert call('stella_submit_task',{'task_id':key3,'result':chapter}).status_code==200
        page.route('**/api/workbuddy/tasks/details',expired)
        expect(originals).to_have_count(2,timeout=12000)
        page.unroute('**/api/workbuddy/tasks/details',expired)
        expect(by_id('message')).to_contain_text('已打开本机保存的回答')
        expect(originals.first).to_contain_text('印刷页 41–42 · 查找相关段落')
        expect(originals.last).to_contain_text('推算印刷页 51–52 · 查找相关段落')
        expect(links).to_have_count(0)
        # Control ranking only. Rendering and quote highlighting use the real fixture PDF.
        def ranked_pages(route):
            route.fulfill(json={'pages':[
                dict(page=2,printed='41',matched=True,score=1,quote='附加条件需要核实',snippet='附加条件需要核实'),
                dict(page=3,printed='42',matched=True,score=2,quote='two words',snippet='two words'),
            ]})
        page.route('**/api/ima/verify',ranked_pages)
        with page.expect_response('**/api/ima/verify') as lookup:
            originals.first.click()
        req=lookup.value.request.post_data_json
        assert (req['match'],req['numbering'],req['start'],req['end'],req['query'])==('related','print',41,42,question)
        page.unroute('**/api/ima/verify',ranked_pages)
        candidates=by_id('related').locator('button')
        expect(candidates).to_have_count(2)
        expect(by_id('location')).to_contain_text('PDF 第 3 页 · 文字命中')
        expect(candidates.first).to_have_attribute('aria-pressed','true')
        expect(candidates.first).to_contain_text('two words')
        candidates.last.click()
        expect(by_id('location')).to_contain_text('PDF 第 2 页 · 文字命中')
        expect(by_id('marks').locator('span')).to_have_count(2)
        expect(candidates.first).to_have_attribute('aria-pressed','false')
        expect(candidates.last).to_have_attribute('aria-pressed','true')
        page.route('**/api/ima/read-page',lambda r:r.fulfill(status=409,json={
            'detail':'选材已变化，请重新选择。'}),times=1)
        by_id('next').click()
        expect(by_id('location')).to_contain_text('选材已变化')
        expect(by_id('sheet')).to_be_hidden()
        expect(by_id('page')).to_have_value('')
        expect(by_id('next')).to_be_disabled()
        expect(by_id('related')).to_be_hidden()
        by_id('return').click()
        expect(by_id('related')).to_be_hidden()
        expect(candidates).to_have_count(0)
        by_id('close').click()
        # Real shell reloads navigate the parent, not the task iframe. Verify
        # that a matching task editor is restored and that the new-task receipt
        # remains separate even though both editors use the same WorkBuddy grant.
        page.route('**/ima-shell*',lambda r:r.fulfill(content_type='text/html',
            body='<div class="tab-page active"><iframe class="workbuddy-frame" width="1200" height="760" src="/workbuddy-manager"></iframe></div>'))
        page.goto(origin+'/ima-shell')
        frame=page.frame_locator('.workbuddy-frame')
        frame.locator('#wb-ima').click()
        expect(frame.locator('#ima-results')).to_contain_text('章节范围')
        frame.locator('#ima-close').click()
        frame.locator('#wb-detail').get_by_text('ima 检索',exact=True).click()
        expect(frame.locator('#ima-list')).to_contain_text('示例共享库')
        expect(frame.locator('#ima-results')).to_be_empty()
        frame.locator('#ima-recent').click()
        frame.locator('#ima-receipts button').filter(has_text='比较两个版本').click()
        expect(frame.locator('#ima-results')).to_contain_text('示例两册回复')
        before_shell=media.call_count
        page.evaluate("location.search='?reload='+Date.now()")
        page.wait_for_url('**/ima-shell?reload=*')
        expect(frame.locator('#ima-history')).to_be_visible()
        expect(frame.locator('#ima-results')).to_contain_text('示例两册回复')
        expect(frame.locator('#ima-results')).not_to_contain_text('章节范围')
        assert media.call_count==before_shell and len(creates)==3
        frame.locator('#ima-close').click()
        page.reload()
        frame.locator('#wb-ima').click()
        expect(frame.locator('#ima-results')).to_contain_text('章节范围')
        assert len(creates)==3
        # Ordinary follow-ups belong to the same saved record. Surface the
        # deletion scope while keeping that reply out of the original answer.
        follow=test.client.post('/api/workbuddy/tasks/continue',headers=test.headers,
            json={'source_id':key2,'text':'普通后续对话'})
        assert follow.status_code==200,follow.status_code
        follow_id=follow.json()['id']
        assert call('stella_read_task',{'task_id':follow_id,'page':1}).status_code==200
        assert call('stella_submit_task',{'task_id':follow_id,'result':'普通后续回复'}).status_code==200
        # Removing a saved result while its temporary task is still live must
        # not resurrect it in the ima list after reload.
        frame.locator('#ima-recent').click()
        original=frame.locator('#ima-receipts button').filter(has_text='比较两个版本')
        expect(original).to_contain_text('含后续对话')
        original.click()
        expect(frame.locator('#ima-results')).to_contain_text('示例两册回复')
        expect(frame.locator('#ima-results')).not_to_contain_text('普通后续回复')
        frame.locator('#ima-receipts button').filter(has_text=question).click()
        expect(frame.locator('#ima-results')).to_contain_text('章节范围')
        expect(frame.locator('#ima-storage')).to_contain_text('3 条')
        frame.locator('#ima-history-search').fill('比较两个版本')
        frame.locator('#ima-manage').click()
        frame.locator('#ima-select-all').click()
        expect(frame.locator('#ima-selection')).to_contain_text('1 条')
        frame.locator('#ima-remove').click()
        expect(frame.locator('#ima-confirm-title')).to_contain_text('删除 1 条提问和回答')
        expect(frame.locator('#ima-remove-summary')).to_contain_text('比较两个版本')
        expect(frame.locator('#ima-remove-followups')).to_be_visible()
        shot('confirm')
        frame.locator('#ima-keep').click()
        expect(frame.locator('#ima-confirm-clear')).to_be_hidden()
        expect(frame.locator('#ima-storage')).to_contain_text('3 条')
        frame.locator('#ima-remove').click()
        frame.locator('#ima-delete').click()
        expect(frame.locator('#ima-storage')).to_contain_text('2 条')
        frame.locator('#ima-history-search').fill('')
        if frame.locator('#ima-earlier').is_visible():
            frame.locator('#ima-earlier').click()
        expect(frame.locator('#ima-receipts button')).to_have_count(2)
        page.reload()
        expect(frame.locator('#ima-receipts button')).to_have_count(2)
        expect(frame.locator('#ima-receipts')).not_to_contain_text('比较两个版本')
        page.route('**/api/workbuddy/tasks/search',lambda r:r.fulfill(status=503,json={'detail':'暂不可用'}))
        frame.locator('#ima-history-refresh').click()
        expect(frame.locator('#ima-history-status')).to_contain_text('仅显示已保存的提问')
        expect(frame.locator('#ima-receipts button')).to_have_count(2)
        page.unroute('**/api/workbuddy/tasks/search')
        expect(frame.locator('#ima-results')).to_contain_text('章节范围')
        assert len(creates)==3
        test.server.complete()
        page.close()
        page=fresh_page()
        settings_ui(page,origin,shot)
        assert len(creates)==3
        assert not errors,errors
        print(engine, 'OK')
    except Exception:
        print(engine,errors,by_id('message').text_content(timeout=1200),flush=True)
        shot('failed')
        raise
    finally:
        browser.close()


def run():
    assert os.getenv('STELLA_RUN_BROWSER_TESTS')=='1'
    with ExitStack() as stack, socket.socket() as sock:
        test=test_codex_tasks.CodexTests()
        test.setUp()
        stack.callback(test.doCleanups)
        app=test.client.app
        app.mount('/static',StaticFiles(directory=FRONT))
        app.get('/workbuddy-manager')(lambda: FileResponse(FRONT/'workbuddy-manager.html'))
        sock.bind(('127.0.0.1',0))
        origin='http://127.0.0.1:'+str(sock.getsockname()[1])
        test.fixture.origin=origin
        test.client.base_url=origin
        test.headers['Origin']=origin
        test.fixture.enable(**dict.fromkeys(SCOPES,True))
        test.grant()
        stack.enter_context(patch('backend.kimi_tasks.KimiServer',return_value=test_kimi_tasks.KimiFixture()))
        stack.enter_context(patch('backend.kimi_profile.command',return_value=['fixture']))
        stack.enter_context(patch('backend.kimi_profile.account_id',return_value='fixture-account'))
        stack.enter_context(patch('backend.harness_tasks.HarnessTasks.installed',return_value=True))
        stack.enter_context(patch('backend.harness_profile.stella_key',return_value='fixture-only'))
        stack.enter_context(patch('backend.harness_setup.local_dir',return_value=test.fixture.runtime/'runtime'))
        stack.enter_context(patch('backend.harness_client.HarnessServer',return_value=test_harness_tasks.HarnessFixture()))
        for agent in ('kimi','harness'):
            grant=test.client.put('/api/'+agent+'/settings',headers=test.headers,json={})
            assert grant.status_code==200 and grant.json()['registered'],agent
        def mock(module,name,value):
            return stack.enter_context(patch.object(module,name,return_value=value))
        def listing(*items):
            return dict(items=list(items),cursor='',more=False)
        def book(name):
            return dict(id=name,media_id=name,kind='file',media_type=1,title='示例著作（'+name+'册）.pdf',snippet='片段正文')
        launch=stack.enter_context(patch('backend.workbuddy_connector._open_workbuddy'))
        mock(ima_native,'available',True)
        mock(ima_native,'prefill',{'filled':True})
        mock(ima_native,'capture',{'answer':'模拟客户端回答\n一、直接回答：示例观点\n【条文主旨】本段讨论“附加条件”（印刷页：第41页）。\n本书的其他内容（印刷页 41—42），第十七条。PDF 2021 年版本，第 8 页。'})
        status=mock(ima_client,'status',{'configured':True,'source':'local'})
        fingerprint=mock(ima_client,'fingerprint','fixture')
        def configure(action,client_id='',api_key='',*,before_save):
            if action=='save':
                if api_key=='fixture-rejected-key':
                    raise ima_client.ImaError('测试凭证未通过验证。','auth')
                assert (client_id,api_key)==('fixture-client','fixture-accepted-key')
            before_save()
            status.return_value=dict(configured=action!='disconnect',
                                     source=dict(save='stella',auto='local',disconnect='disabled')[action])
            fingerprint.return_value=dict(save='fixture-new',auto='fixture',disconnect='')[action]
            return status.return_value
        stack.enter_context(patch.object(ima_client,'configure',side_effect=configure,create=True))
        mock(ima_routes,'_quota_path',Path(stack.enter_context(TemporaryDirectory()))/'paused.json')
        mock(ima_routes,'_preferences_path',test.fixture.runtime/'preferences.json')
        def library(key,title,label='我加入的订阅知识库'):
            return dict(id=key,title=title,kind='library',base_type=label)
        def libraries(query,cursor):
            demo=library('k','示例共享库','共享知识库')
            if query:
                return listing(demo)
            if cursor:
                return listing(library('more','工程款案例选读'))
            names=['工程款案例选读','建设工程合同常见问题','诉讼证据资料汇编','仲裁规则与执行',
                   '公司治理专题','股权与融资','销售合同争议实务','知识产权研究',
                   '劳动法课堂','海外资料选编与比较研究（上册）' * 3]
            page=listing(*(library(str(i),name) for i,name in enumerate(names)),demo,
                         library('mine','个人阅读笔记','个人知识库'))
            return dict(page,cursor='next',more=True)
        mock(ima_client,'libraries',None).side_effect=libraries
        browse=mock(ima_client,'browse',None)
        browse.side_effect=lambda k,f,c:listing(book('上'),book('下')) if f else listing(
            book('附'),dict(kind='folder',title='示例文件夹',id='dir'),
            dict(kind='file',title='文献目录.docx',id='article'))
        def search(kb,query,cursor=''):
            if query=='工程款':
                if kb not in ('k','mine'):
                    raise ima_client.ImaError('订阅库已达上限','quota')
                return listing(dict(book('工程'),title='承包人工程款优先受偿权的范围.pdf')) if kb=='k' else listing()
            if query.startswith('建设工程'):
                def volume(key):
                    return dict(book(key),title='建设工程施工合同司法解释（'+key+'）理解与适用.pdf')
                if kb=='k':
                    return listing(volume('一'),volume('二'))
                if kb=='more':
                    return listing(volume('一'))
                return listing()
            return listing(book('上'))
        mock(ima_client,'search',None).side_effect=search
        media=mock(ima_client,'media',test_ima_pdf.MEDIA)
        mock(ima_pdf,'_connect',test_ima_pdf.Peer(test_ima_pdf.book()))
        server=uvicorn.Server(uvicorn.Config(app,proxy_headers=False,lifespan='off',log_level='error'))
        thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started: break
                time.sleep(.02)
            with sync_playwright() as p:
                ui(p,os.getenv('WB_ENGINE','chromium'),origin,test,launch,media)
        finally:
            server.should_exit=True
            thread.join(4)


if __name__=='__main__':
    run()
