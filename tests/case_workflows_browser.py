"""Real browser interactions against a disposable anonymous fixture server."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]


def check_amount_example(browser, base, output):
    """A different amount must stay a conflict when the lawyer agrees with the warning."""
    page = browser.new_page(viewport={'width':1440, 'height':940}, reduced_motion='reduce')
    page.set_default_timeout(8000)
    url = base + '/api/case-workflows/cases/1/tasks'
    res = page.request.post(url, data=dict(kind='fact_check',paths=['01_合同.pdf'],
        draft='合同约定价款为10万元。付款日期为2026年1月1日。已支付全部价款。'))
    assert res.ok, res.text()
    key = res.json()['id']
    page.goto(base + '/case-workflows?mode=fact&case_id=1')
    page.locator(f'[data-workspace-job="{key}"][aria-current=true]').wait_for(state='attached')
    page.get_by_text('建议先看这 2 处疑点',exact=True).wait_for()
    page.locator('[data-fact-filter="issues"]').click()
    assert page.locator('.fact-rail-item').count()==2
    page.locator('.fact-document-statement').get_by_text('合同约定价款为10万元。').wait_for()
    assert '相差 9 万元' in page.locator('.fact-reason').inner_text()
    assert '10000元' in page.locator('.fact-quote blockquote').inner_text().replace(' ', '')
    assert page.locator('[data-review=pending]').get_attribute('aria-pressed')=='true'
    page.screenshot(path=str(output/'金额疑点.png'))
    page.get_by_role('button',name='确认有矛盾',exact=True).click()
    page.locator('#saveReview').click()
    page.get_by_text('当前成果第 2 版',exact=True).wait_for()
    saved=next(job for job in page.request.get(url).json()['items'] if job['id']==key)
    assert [(r['status'],r['review_status']) for r in saved['results']]==[
        ('contradicted','confirmed'), ('supported','pending'), ('not_found','pending')]
    page.close()


def check_fact_reminders(browser, base, output):
    """A lawyer opts in once. A later review can compare but stays independent."""
    page = browser.new_page(viewport={'width':1120, 'height':860}, reduced_motion='reduce')
    page.set_default_timeout(6000)
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    url = base + '/api/case-workflows/cases/1/tasks'

    def fresh_review():
        response = page.request.post(url, data={'kind':'fact_check','paths':['03_草稿.txt'],'draft':'价款为10000元。'})
        assert response.ok, response.text()
        task_id = response.json()['id']
        page.goto(base + '/case-workflows?mode=fact&case_id=1')
        page.locator(f'[data-workspace-job="{task_id}"][aria-current=true]').wait_for(state='attached')
        page.locator('#saveReview').wait_for()
        return task_id

    origin = fresh_review()
    assert not page.locator('[data-remind]').count()
    page.locator('[data-review=rejected]').click()
    note = '请核对付款凭证，<b>价款</b>不能证明已支付。'
    page.locator('#factNote').fill(note)
    choice = page.locator('[data-remind]')
    assert choice.get_attribute('aria-pressed') == 'false'
    choice.press('Space')
    assert choice.get_attribute('aria-pressed') == 'true'
    page.locator('#saveReview').click()
    page.get_by_text('当前成果第 2 版', exact=True).wait_for()
    assert choice.get_attribute('aria-pressed') == 'true'
    fresh_review()
    compare = page.locator('[data-previous-correction]')
    compare.click()
    previous = page.locator('#factPreviousNote')
    previous.get_by_text(note, exact=True).wait_for()
    assert not previous.locator('b').count()
    assert page.locator('#factNote').input_value() == ''
    assert page.locator('[data-review=pending]').get_attribute('aria-pressed') == 'true'
    assert page.locator('#saveReview').is_disabled()
    page.locator('.fact-human-review').screenshot(path=str(output/'历史纠正.png'))
    page.set_viewport_size({'width':680, 'height':810})
    page.evaluate("window.postMessage({type:'theme',dark:true},location.origin)")
    page.wait_for_function("document.documentElement.classList.contains('dark-mode')")
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.locator('.fact-human-review').screenshot(path=str(output/'历史纠正-窄屏.png'))
    compare.click()
    assert previous.is_hidden()
    page.locator('#workspaceHistory > summary').click()
    page.locator(f'[data-workspace-job="{origin}"]').click()
    choice.click()
    page.locator('#saveReview').click()
    page.get_by_text('当前成果第 3 版', exact=True).wait_for()
    fresh_review()
    assert not compare.count()
    assert not errors, errors
    page.close()


def run(output):
    output.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='stella-workflow-browser-') as tmp:
        runtime=Path(tmp)
        with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
        process=subprocess.Popen([sys.executable,str(ROOT/'scripts/case_workflow_preview.py'),'--port',str(port),'--runtime',str(runtime)],cwd=ROOT,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        try:
            base=f'http://127.0.0.1:{port}'
            for _ in range(100):
                try:
                    urllib.request.urlopen(base+'/case-workflows',timeout=1).close();break
                except Exception:time.sleep(.1)
            else:raise RuntimeError('fixture server did not start')
            with sync_playwright() as p:
                if os.environ.get('STELLA_TEST_WEBKIT') == '1':
                    options={'headless':True}
                    if os.environ.get('STELLA_TEST_WEBKIT_PATH'):
                        options['executable_path']=os.environ['STELLA_TEST_WEBKIT_PATH']
                    browser=p.webkit.launch(**options)
                else:
                    browser=p.chromium.launch(headless=True, executable_path=os.getenv('STELLA_TEST_CHROMIUM'))
                page=browser.new_page(viewport={'width':1440,'height':900}, reduced_motion='reduce')
                errors=[]
                page.on('pageerror',lambda error:errors.append(str(error)))
                page.goto(base+'/case-workflows?case_id=1')
                frame=page.frame_locator('#filePicker')
                frame.locator('.file-row').first.wait_for(state='attached')
                assert page.locator('#timelineMode').get_attribute('aria-pressed')=='true'
                # Delay timeline classification until another composer is active for the same case.
                classifications=[]
                page.route('**/timeline-classify',lambda route:classifications.append(route))
                page.locator('#chooseTimelineEvidence').click()
                frame.locator('html.timeline-live-picker').wait_for(state='attached')
                with page.expect_request('**/timeline-classify'):
                    frame.locator('.file-row').filter(has_text='01_合同.pdf').click()
                assert page.locator('#submit').is_disabled()
                page.locator('#factMode').click()
                page.locator('#chooseDraft').wait_for()
                with page.expect_event('requestfinished',predicate=lambda request:request.url.endswith('/timeline-classify')):
                    classifications.pop().fulfill(json={'items':[{'path':'01_合同.pdf','party':'原告方'}]})
                page.evaluate('() => new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
                assert page.locator('#sources .source-row').count()==0, 'late timeline response changed the fact intake'
                page.unroute('**/timeline-classify')
                # Neither a hidden picker nor a message for another role may change this composer.
                page.evaluate("""() => {
                    window.waitingAssignment = new Promise(resolve => window.addEventListener('message', event => {
                        if (event.data?.type === 'apex:workflow-assign') resolve(true);
                    }));
                }""")
                frame.locator('html').evaluate("""() => parent.postMessage({type:'apex:workflow-assign',version:1,
                    caseId:1,itemCode:'source',paths:['01_合同.pdf']},location.origin)""")
                assert page.evaluate('window.waitingAssignment')
                assert page.locator('#sources .source-row').count()==0, 'closed picker assignment changed the fact intake'
                parent = browser.new_page(viewport={'width':1440,'height':900})
                parent.route(base+'/workbench-test-parent',lambda route:route.fulfill(content_type='text/html',body=
                             '<script>window.hubMessages=[];window.addEventListener("message",e=>window.hubMessages.push(e.data));</script>'
                             '<iframe id="hub-frame" style="width:100%;height:800px" src="/case-workflows?case_id=1"></iframe>'))
                parent.goto(base+'/workbench-test-parent')
                hub_frame=parent.frame_locator('#hub-frame')
                hub_frame.locator('#caseTitleSwitch').wait_for()
                hub_frame.locator('#knowledgePlus').click()
                parent.wait_for_function("window.hubMessages.some(x => x.type === 'apex:case-hub-knowledge')")
                message = parent.evaluate("window.hubMessages.find(x => x.type === 'apex:case-hub-knowledge')")
                assert message['caseId'] == 1 and not message.get('timelinePaths') and not message.get('scope')
                parent.close()
                # The default screen shows the two inputs, then opens a picker scoped to the chosen role.
                for width,height in [(1440,900),(1024,768)]:
                    page.set_viewport_size({'width':width,'height':height})
                    cards=[page.locator(selector).bounding_box() for selector in ['#factDraftMount','#factSourceMount']]
                    assert abs(cards[0]['y']-cards[1]['y'])<1
                    assert abs(cards[0]['width']-cards[1]['width'])<1
                    assert page.locator('#materialsPicker').is_hidden()
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    for dark in [False,True]:
                        page.evaluate("dark=>window.postMessage({type:'theme',dark},location.origin)",dark)
                        page.wait_for_function('dark=>document.documentElement.classList.contains("dark-mode")===dark',arg=dark)
                        page.screenshot(path=str(output/f'核对准备-{width}-{"dark" if dark else "light"}.png'))
                page.evaluate("window.postMessage({type:'theme',dark:false},location.origin)")
                page.wait_for_function("!document.documentElement.classList.contains('dark-mode')")
                page.set_viewport_size({'width':1440,'height':900})
                page.locator('#chooseDraft').click()
                frame.locator('.file-row').filter(has_text='01_合同.pdf').click()
                frame.locator('.file-row').filter(has_text='02_付款凭证.pdf').click(modifiers=['Meta'])
                frame.locator('#archiveAssignBtn').click()
                page.wait_for_function("document.getElementById('toast').textContent.includes('请选择一份法律文书')")
                assert '2' in frame.locator('#archiveSelectionCount').inner_text()
                frame.locator('.file-row').filter(has_text='03_草稿.txt').click()
                frame.locator('#archiveAssignBtn').click()
                page.get_by_text('03_草稿.txt',exact=True).wait_for()
                assert page.locator('#draftFile').inner_text()=='03_草稿.txt'
                page.locator('#materialsPicker').wait_for(state='hidden')
                page.locator('#chooseSources').click()
                frame.locator('.file-row').filter(has_text='03_草稿.txt').click()
                frame.locator('#archiveAssignBtn').click()
                page.locator('#toast').filter(has_text='不能用文书本身').wait_for()
                assert page.locator('#sources .source-row').count()==0
                page.locator('#closeMaterials').click()
                page.locator('#clearDraftFile').click()
                page.locator('#factExample').wait_for()
                page.locator('#chooseSources').click()
                frame.locator('.file-row').filter(has_text='01_合同.pdf').click()
                frame.locator('.file-row').filter(has_text='02_付款凭证.pdf').click(modifiers=['Meta'])
                frame.locator('#archiveAssignBtn').click()
                page.locator('#sources .source-row').nth(1).wait_for()
                page.locator('#closeMaterials').click()
                page.locator('#draftOptions > summary').click()
                pasted='价款为10000元。付款日期为2026年1月1日。已支付全部价款。'
                page.locator('#draft').fill(pasted)
                page.locator('#chooseDraft').click()
                frame.locator('.file-row').filter(has_text='03_草稿.txt').click()
                frame.locator('#archiveAssignBtn').click()
                page.locator('#clearDraftFile').click()
                assert page.locator('#draft').is_visible()
                assert page.locator('#draft').input_value()==pasted
                page.locator('#bookMode').click()
                page.locator('#chooseDraft').wait_for()
                assert not page.locator('#sources .source-row').count()
                page.locator('#factMode').click()
                page.locator('#sources .source-row').nth(1).wait_for()
                assert '10000元' in page.locator('#draft').input_value()
                page.locator('#submit').click()
                page.locator('#saveReview').wait_for(timeout=20000)
                assert page.locator('.fact-rail [data-fact-select]').count()==3
                assert page.locator('#inputStage').is_hidden()
                page.locator('.fact-review-header').get_by_text('建议先看这 1 处疑点').wait_for()
                page.locator('[data-fact-filter="issues"]').click()
                assert page.locator('.fact-rail .fact-rail-item').count() == 1
                assert page.locator('[data-review=confirmed]').inner_text()=='未找到依据'
                page.evaluate("Object.defineProperty(navigator,'clipboard',{value:{writeText:async t=>window.issueText=t}})")
                page.locator('#copyFactIssues').click()
                copied = page.evaluate('window.issueText')
                assert '已支付全部价款' in copied and '未找到依据' in copied and '价款为10000元' not in copied
                assert page.locator('#saveReview').is_disabled()
                page.locator('[data-fact-filter="missing"]').click()
                assert page.locator('[data-result="3"]').is_visible()
                page.locator('[data-fact-filter="all"]').click()
                page.locator('.fact-rail [data-fact-select="1"]').click()
                assert page.locator('[data-review=confirmed]').inner_text()=='确认原文支持'
                page.locator('[data-review="amended"]').click()
                assert page.locator('#factNote').get_attribute('aria-required')=='true'
                page.locator('#saveReview').click()
                assert page.locator('#factNote').evaluate('(element)=>element===document.activeElement')
                page.locator('#factNote').fill('核对付款与合同约定。')
                page.locator('.fact-rail [data-fact-select="2"]').click()
                page.locator('.fact-rail [data-fact-select="1"]').click()
                assert page.locator('#factNote').input_value()=='核对付款与合同约定。'
                page.locator('#restoreFactReview').click()
                page.wait_for_function("!document.getElementById('factNote').value")
                page.locator('[data-review="confirmed"]').click()
                page.locator('#saveReview').click()
                page.get_by_text('当前成果第 2 版',exact=True).wait_for()
                tasks_url=base+'/api/case-workflows/cases/1/tasks'
                fact_job=next(row for row in page.request.get(tasks_url).json()['items'] if row['kind']=='fact_check')
                assert [r['review_status'] for r in fact_job['results']]==['confirmed','pending','pending']
                page.locator('#workflowNew').click()
                page.locator('#reuseCheckFiles').click()
                assert page.locator('#sources .source-row').count()==2
                assert not page.locator('#draft').input_value()
                page.locator('#workflowBack').click()
                page.locator('.fact-rail [data-fact-select="1"]').click()
                # A second window has saved a newer revision. A rejected save retains the local draft,
                # and explicit restore reloads the authoritative server version.
                review_url=f"{tasks_url}/{fact_job['id']}/review"
                updates=[{'id':row['id'],'status':row['review_status'],'note':'另一窗口保存的意见' if row['id']=='1' else row['review_note']}
                         for row in fact_job['results']]
                assert page.request.put(review_url,data={'revision':fact_job['revision'],'reviews':updates}).ok
                page.locator('#factNote').fill('本窗口尚未保存的意见')
                page.locator('#saveReview').click()
                page.get_by_text('核对表已有新版。当前意见已保留',exact=False).wait_for()
                assert page.locator('#factNote').input_value()=='本窗口尚未保存的意见'
                page.locator('#restoreFactReview').click()
                page.get_by_text('当前成果第 3 版',exact=True).wait_for()
                assert page.locator('#factNote').input_value()=='另一窗口保存的意见'
                page.locator('[data-source]').first.click()
                assert page.locator('#preview').is_visible()
                assert '文书事项' in page.locator('#previewEvent').inner_text()
                page.keyboard.press('Escape')
                assert not page.locator('#preview').is_visible()
                page.screenshot(path=str(output/'事实核对-1440-light.png'),full_page=True)
                page.locator('.fact-exports > summary').click()
                downloads=page.locator('.fact-export-links > .downloads:first-child a').evaluate_all('(links)=>links.map(link=>({url:link.getAttribute("href"),name:link.textContent.trim()}))')
                assert downloads
                for download in downloads:
                    assert download['name']
                    response=page.request.get(base+download['url']);assert response.ok
                    (output/download['name']).write_bytes(response.body())
                # The evidence page offers the latest checked document without going back through the result.
                page.locator('#bookMode').click()
                page.locator('#reuseFactForEvidence').wait_for()
                page.locator('#reuseFactForEvidence').click()
                assert page.locator('#evidenceIntake').is_visible()
                assert page.locator('#evidenceDraftMount #draft').input_value().startswith('价款为')
                assert page.locator('#evidenceSourceMount .source-row').count()==2
                assert page.locator('#evidenceReuseState').is_visible()
                page.screenshot(path=str(output/'证据目录准备-1440-light.png'))
                # Carrying a review into evidence preparation keeps a previous unsent version recoverable.
                page.locator('#draftOptions > summary').click()
                page.locator('#draft').fill('用户已经编辑的拟提交文书。')
                page.locator('#factMode').click()
                page.locator('#useForBook').click()
                page.locator('#restoreEvidenceIntake').click()
                assert page.locator('#draft').input_value()=='用户已经编辑的拟提交文书。'
                assert page.locator('#sources .source-row').count()==2
                page.locator('#factMode').click()
                page.locator('#useForBook').click()
                assert page.locator('#bookMode').get_attribute('aria-pressed')=='true'
                page.locator('#submit').click()
                page.locator('#planPanel:not([hidden])').wait_for(timeout=20000)
                page.locator('[data-entry-select="1"]').wait_for()
                # AI has drafted objective summaries; the lawyer adjusts purposes/source/group.
                assert page.locator('[data-entry="0"] [data-field="summary"]').input_value()
                page.locator('[data-entry="0"] [data-field="purpose"]').fill('证明合同价款及付款日期')
                page.get_by_text('证据来源与分组',exact=True).click()
                page.locator('[data-entry="0"] [data-field="origin"]').fill('当事人提供')
                page.locator('[data-entry="0"] [data-field="group"]').fill('合同与履行')
                page.locator('[data-entry-select="1"]').click()
                page.locator('[data-entry="1"] [data-field="purpose"]').fill('证明履行付款义务')
                page.locator('[data-entry-select="0"]').click()
                assert page.locator('[data-entry="0"] [data-field="purpose"]').input_value()=='证明合同价款及付款日期'
                page.locator('[data-entry="0"] [data-preview-material]').click()
                assert page.locator('#inlinePreview').get_attribute('src')
                original=page.frame_locator('#inlinePreview')
                original.locator('#page').wait_for()
                original.locator('#page').evaluate('(image)=>image.decode()')
                assert original.locator('#page').evaluate('(image)=>image.naturalWidth')>0
                page.locator('#entries .evidence-more > summary').click()
                page.locator('[data-entry="0"] [data-entry-action="merge"]').click()
                assert page.locator('[data-entry-select]').count()==1
                assert page.locator('[data-entry="0"] [data-material]').count()==2
                page.locator('#entries .evidence-more > summary').click()
                page.locator('[data-entry="0"] [data-entry-action="split"]').click()
                assert page.locator('[data-entry-select]').count()==2
                assert page.locator('[data-entry="0"] [data-field="purpose"]').input_value()==''
                page.locator('[data-entry="0"] [data-field="purpose"]').fill('证明合同约定')
                page.locator('[data-edit-book-claims]').click()
                page.locator('#basisItems [data-book-claim="1"]').check()
                page.locator('#basisItems [data-book-claim="2"]').check()
                page.locator('[data-entry-select="1"]').click()
                page.locator('[data-entry="1"] [data-field="summary"]').fill('付款凭证载明付款金额与日期')
                page.locator('[data-entry="1"] [data-field="purpose"]').fill('证明履行付款义务')
                page.locator('[data-edit-book-claims]').click()
                page.locator('#basisItems [data-book-claim="3"]').check()
                grips = page.locator('#evidenceRail .apex-reorder-grip')
                grips.nth(1).drag_to(grips.first)
                assert '02_付款凭证.pdf' in page.locator('[data-entry="0"]').inner_text()
                assert page.locator('[data-entry="0"] [data-field="purpose"]').input_value() == '证明履行付款义务'
                # Moving an inactive entry keeps the editor on the same material.
                grips.nth(1).press('Home')
                assert '02_付款凭证.pdf' in page.locator('[data-entry="1"]').inner_text()
                assert grips.first.evaluate('el => el === document.activeElement')
                grips.first.press('End')
                assert page.locator('[data-entry="0"] [data-field="summary"]').input_value() == '付款凭证载明付款金额与日期'
                page.locator('[data-entry="0"] [data-pages]').fill('99')
                assert page.locator('#reviewBook').is_disabled()
                page.locator('[data-entry="0"] [data-pages]').fill('1')
                page.locator('[data-entry-select="1"]').click()
                page.locator('[data-entry="1"] [data-pages]').fill('99')
                page.locator('[data-entry-select="0"]').click()
                assert page.locator('#reviewBook').is_disabled()  # Invalid pages in an inactive item still block export.
                page.locator('[data-entry-select="1"]').click()
                page.locator('[data-entry="1"] [data-pages]').fill('')
                page.locator('[data-entry-select="0"]').click()
                page.locator('#savePlan').click()
                page.wait_for_function("document.getElementById('toast').textContent.includes('编排草稿已保存')")
                page.locator('[data-entry="0"] [data-field="summary"]').fill('这条修改不应保留')
                page.locator('#restorePlan').click()
                page.wait_for_function("document.getElementById('toast').textContent.includes('已载入最后保存')")
                assert page.locator('[data-entry="0"] [data-field="summary"]').input_value()=='付款凭证载明付款金额与日期'
                page.screenshot(path=str(output/'证据编排-1440-light.png'),full_page=True)
                page.locator('#planPanel').scroll_into_view_if_needed()
                page.screenshot(path=str(output/'证据编排-阅读视图.png'))
                # Persisted editing survives an actual page reload.
                page.reload()
                frame=page.frame_locator('#filePicker')
                page.locator('#planPanel:not([hidden])').wait_for()
                assert page.locator('[data-entry="0"] [data-field="summary"]').input_value()=='付款凭证载明付款金额与日期'
                page.wait_for_function("!document.getElementById('reviewBook').disabled")
                # A confirmation open in this window is invalid once another window saves a newer plan.
                page.locator('#reviewBook').click()
                page.locator('#bookConfirmed').check()
                plan_endpoint=base+'/api/case-workflows/cases/1/tasks'
                plan=next(row for row in page.request.get(plan_endpoint).json()['items'] if row['kind']=='evidence_plan')
                entries=plan['plan_entries']
                entries[0]['title']='另一个窗口已核对的付款凭证'
                updated=page.request.put(f'{plan_endpoint}/{plan["id"]}/plan',data={'revision':plan['revision'],'entries':entries})
                assert updated.ok,updated.text()
                page.evaluate("window.postMessage({type:'apex:page-visibility',version:1,active:false}, location.origin)")
                page.wait_for_function('window.ApexLifecycle.active===false')
                page.evaluate("window.postMessage({type:'apex:page-visibility',version:1,active:true}, location.origin)")
                page.locator('#bookCompileDialog').wait_for(state='hidden')
                assert page.locator('[data-entry="0"] [data-field="title"]').input_value()==entries[0]['title']
                assert not page.locator('#bookConfirmed').is_checked()
                page.wait_for_function("!document.getElementById('reviewBook').disabled")
                page.locator('#reviewBook').click()
                page.locator('#bookConfirmed').check()
                page.locator('#gapsAcknowledged').check()
                page.locator('#compileBook').click()
                page.locator('#evidenceDeliveryTitle').wait_for(timeout=20000)
                page.screenshot(path=str(output/'证据册-1440-light.png'),full_page=True)
                # Download artifacts through actual registered routes.
                downloads=page.locator('.evidence-delivery-links a').evaluate_all('(links)=>links.map(link=>({url:link.getAttribute("href"),name:link.textContent.trim()}))')
                for download in downloads:
                    assert download['name']
                    response=page.request.get(base+download['url']);assert response.ok
                    (output/download['name']).write_bytes(response.body())
                page.set_viewport_size({'width':1024,'height':768})
                page.evaluate("window.postMessage({type:'theme',dark:true},location.origin)")
                page.wait_for_function("document.documentElement.classList.contains('dark-mode')")
                frame.locator('html.dark-mode').wait_for(state='attached')
                page.wait_for_function("getComputedStyle(document.getElementById('refresh')).backgroundColor === 'rgb(25, 31, 42)'")
                page.screenshot(path=str(output/'证据册-1024-dark.png'),full_page=True)
                page.set_viewport_size({'width':1440,'height':900})
                page.screenshot(path=str(output/'证据册-1440-dark.png'),full_page=True)
                page.locator('#factMode').click()
                page.locator('.fact-workbench').wait_for()
                assert page.locator('#planPanel').is_hidden()
                assert page.locator('#factMode').get_attribute('aria-pressed')=='true'
                page.locator('#workflowNew').click()
                assert page.locator('#inputStage').is_visible()
                assert not page.locator('#sources .source-row').count()
                page.locator('#workflowBack').click()
                assert page.locator('#inputStage').is_hidden()
                page.locator('#workspaceHistory > summary').click()
                assert page.locator('#workspaceTasks [aria-current="true"]').count()==1
                page.keyboard.press('Escape')
                page.screenshot(path=str(output/'事实核对-1440-dark.png'),full_page=True)
                page.set_viewport_size({'width':1024,'height':768})
                page.screenshot(path=str(output/'事实核对-1024-dark.png'),full_page=True)
                page.evaluate("window.postMessage({type:'theme',dark:false},location.origin)")
                page.wait_for_function("!document.documentElement.classList.contains('dark-mode')")
                frame.locator('html:not(.dark-mode)').wait_for(state='attached')
                page.wait_for_function("getComputedStyle(document.getElementById('refresh')).backgroundColor === 'rgb(255, 255, 255)'")
                page.screenshot(path=str(output/'事实核对-1024-light.png'),full_page=True)
                page.locator('#bookMode').click()
                page.locator('#evidenceDeliveryTitle').wait_for()
                page.screenshot(path=str(output/'证据册-1024-light.png'),full_page=True)
                page.locator('[data-open-evidence-plan]').click()
                page.wait_for_function("!document.getElementById('reviewBook').disabled")
                page.emulate_media(reduced_motion='reduce')
                page.evaluate("window.postMessage({type:'theme',dark:true},location.origin)")
                page.wait_for_function("document.documentElement.classList.contains('dark-mode')")
                page.locator('#planPanel').scroll_into_view_if_needed()
                page.frame_locator('#inlinePreview').locator('#page').evaluate('(image)=>image.decode()')
                page.evaluate('()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
                page.screenshot(path=str(output/'证据编排-1024-dark.png'),animations='disabled')
                page.set_viewport_size({'width':1440,'height':900})
                page.evaluate('()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
                page.screenshot(path=str(output/'证据编排-1440-dark.png'),animations='disabled')
                # Material-only chronology, source viewing, reviewed versions and manual additions.
                page.locator('#timelineMode').click()
                page.locator('#timelineDiscovery').wait_for()
                page.locator('#chooseTimelineEvidence').click()
                frame.locator('html.timeline-live-picker').wait_for(state='attached')
                assert frame.locator('#archiveAssignBtn').is_hidden()
                assert page.locator('#submit').is_disabled()
                frame.locator('.file-row').filter(has_text='01_合同.pdf').click()
                frame.locator('.file-row').filter(has_text='02_付款凭证.pdf').click(modifiers=['Meta'])
                page.locator('.timeline-source-choice').nth(1).wait_for()
                page.locator('#submit').click()
                page.locator('#saveTimeline').wait_for(state='attached',timeout=20000)
                parent = browser.new_page(viewport={'width':1440,'height':900})
                parent.route(base+'/workbench-test-parent',lambda route:route.fulfill(content_type='text/html',body=
                             '<script>window.hubMessages=[];window.addEventListener("message",e=>window.hubMessages.push(e.data));</script>'
                             '<iframe id="hub-frame" style="width:100%;height:800px" src="/case-workflows?case_id=1"></iframe>'))
                parent.goto(base+'/workbench-test-parent')
                hub_frame=parent.frame_locator('#hub-frame')
                hub_frame.locator('#saveTimeline').wait_for(state='attached',timeout=20000)
                hub_frame.locator('#knowledgePlus').click()
                parent.wait_for_function("window.hubMessages.some(x => x.type === 'apex:case-hub-knowledge')")
                message=parent.evaluate("window.hubMessages.find(x => x.type === 'apex:case-hub-knowledge')")
                assert set(message['timelinePaths'])=={'01_合同.pdf','02_付款凭证.pdf'}
                parent.close()
                page.locator('.timeline-delivery > summary').click()
                assert page.locator('[data-time-event]').count()==2
                assert page.locator('.timeline-fact.has-conflict').count()==2
                page.locator('#refresh').click()
                duplicates=page.locator('.timeline-duplicates')
                duplicates.locator('summary').click()
                assert '不会自动合并' in duplicates.inner_text()
                assert duplicates.locator('[data-duplicate-event]').count()==2
                page.screenshot(path=str(output/'时间轴-可能重复记录.png'))
                duplicates.locator('[data-duplicate-event]').first.click()
                assert page.locator('.timeline-editor').is_visible()
                page.locator('#closeTimelineReview').click()
                comparison=page.locator('.timeline-comparison').first
                comparison.locator('summary').click()
                assert '匿名测试：不同文件对同一付款事项的说法待核对' in comparison.inner_text()
                assert comparison.locator('.timeline-comparison-peer').count()>=1
                comparison.locator('[data-time-source]').first.click()
                assert page.locator('#preview').is_visible()
                page.keyboard.press('Escape')
                comparison.locator('summary').click()
                page.locator('#refresh').click()
                page.locator('[data-time-category="履行付款"]').click()
                assert page.locator('[data-time-event]').count()==1
                page.locator('[data-time-category="*"]').click()
                assert page.locator('[data-time-event]').count()==2
                page.locator('#refresh').click()
                page.locator('[data-time-event]').first.click()
                assert page.locator('.timeline-review-reference .quote').inner_text()
                page.locator('[data-time-status="confirmed"]').click()
                page.locator('#saveTimelineReview').click()
                page.get_by_text('当前成果版本：2',exact=False).wait_for()
                assert page.locator('.timeline-badge.status-confirmed').first.inner_text()=='已确认'
                page.locator('[data-time-field="date_text"]').fill('2026年1月2日')
                page.locator('[data-time-field="review_note"]').fill('匿名复核：日期修订测试')
                page.locator('#saveTimelineReview').click()
                page.get_by_text('当前成果版本：3',exact=False).wait_for()
                page.locator('.timeline-editor [data-time-source]').first.click()
                page.frame_locator('#sourcePreview').locator('#page').wait_for()
                page.keyboard.press('Escape')
                page.locator('[data-time-field="description"]').fill('未保存修改')
                assert page.locator('#timelineUnsaved').is_visible()
                assert page.locator('#restoreTimeline').is_visible()
                page.locator('#restoreTimeline').click()
                page.wait_for_function("document.querySelector('[data-time-field=description]').value !== '未保存修改'")
                page.locator('#closeTimelineReview').click()
                assert page.locator('#manualTimeline').count()==0
                page.locator('#timelineMore').click();page.locator('#topTimelineManual').click()
                picker=page.frame_locator('#manualEventPicker')
                picker.locator('.file-row').filter(has_text='03_草稿.txt').click()
                picker.locator('#archiveAssignBtn').click()
                page.get_by_text('已关联文件：03_草稿.txt').wait_for()
                page.locator('#manualEventQuoteOptions > summary').click()
                page.locator('#manualEventQuote').fill('价款为10000元。')
                page.locator('#manualEventDescription').fill('人工补录匿名事件')
                page.locator('#manualEventSave').click()
                page.locator('#manualEventDialog').wait_for(state='hidden')
                page.get_by_text('当前成果版本：4',exact=False).wait_for()
                assert page.locator('[data-time-event]').count()==3
                # Switch styles and hide/show citations before producing immutable exports.
                page.locator('[data-export-style="cards"]').click()
                page.locator('#timelineEvidence').uncheck()
                assert page.locator('.export-preview').get_attribute('open') is not None
                image=page.locator('.export-paper img')
                image.evaluate('(image)=>image.decode()')
                assert image.evaluate('(image)=>image.naturalWidth')>0
                assert 'style=cards' in image.get_attribute('src')
                assert 'include_evidence=false' in image.get_attribute('src')
                export_calls=[]
                def fake_export(route):
                    export_calls.append(route.request.post_data_json)
                    route.fulfill(status=200,content_type='application/json',body=json.dumps({'records':[{'id':'fixture-export','name':'事实时间轴.pdf'}]},ensure_ascii=False))
                page.route('**/timeline-export-files',fake_export)
                page.locator('[data-timeline-format="svg"]').uncheck()
                page.locator('#saveTimeline').click()
                page.get_by_text('已导出：事实时间轴.pdf',exact=False).wait_for()
                assert export_calls[-1]['revision']==4 and 'svg' not in export_calls[-1]['formats']
                page.locator('#timelineSelectAllFormats').click()
                assert page.locator('[data-timeline-format]:checked').count()==5
                page.locator('[data-export-style="dual"]').click()
                page.evaluate("""() => {
                    const fetchOriginal = window.fetch;
                    let resume;
                    const paused = new Promise(resolve => { resume = resolve; });
                    window.timelinePortraitRequests = 0;
                    window.finishTimelinePreviewFixture = () => {
                        window.fetch = fetchOriginal;
                        resume();
                    };
                    window.fetch = (input, options) => {
                        const url = String(input);
                        if (!url.includes('/timeline-preview?') || !url.includes('orientation=portrait')) {
                            return fetchOriginal(input, options);
                        }
                        window.timelinePortraitRequests++;
                        return paused.then(() => fetchOriginal(input, options));
                    };
                }""")
                try:
                    page.locator('[data-timeline-orientation="portrait"]').click()
                    page.evaluate("""() => {
                        const preview = document.querySelector('.timeline-delivery .export-preview');
                        preview.dispatchEvent(new Event('toggle'));
                        preview.dispatchEvent(new Event('toggle'));
                    }""")
                    assert page.evaluate('window.timelinePortraitRequests') == 1, 'one preview should make only one request'
                finally:
                    page.evaluate('window.finishTimelinePreviewFixture()')
                page.wait_for_function("document.querySelector('.export-paper img')?.getAttribute('src')?.startsWith('blob:')")
                page.wait_for_function("""() => {
                    const image = document.querySelector('.export-paper img');
                    return image && !image.hidden && image.complete && image.naturalWidth > 0;
                }""")
                assert 'orientation=portrait' in page.locator('.export-paper img').get_attribute('data-preview-src')
                page.locator('#saveTimeline').click()
                page.wait_for_function("document.getElementById('toast').textContent.includes('已保存')")
                assert export_calls[-1]['style']=='dual' and export_calls[-1]['formats']==['pdf'] and export_calls[-1]['orientation']=='portrait'
                assert page.locator('#timelineExportFolder').is_visible()
                assert page.locator('.export-preview').get_attribute('open') is not None
                page.wait_for_function("""() => {
                    const image = document.querySelector('.export-paper img');
                    return image && !image.hidden && image.complete && image.naturalWidth > 0;
                }""")
                page.screenshot(path=str(output/'时间轴-样式选择与预览.png'),full_page=True)
                page.evaluate('window.scrollTo(0,0)');page.screenshot(path=str(output/'时间轴-1440-dark.png'),full_page=True)
                page.evaluate("window.postMessage({type:'theme',dark:false},location.origin)")
                page.wait_for_function("!document.documentElement.classList.contains('dark-mode')")
                page.set_viewport_size({'width':1440,'height':900})
                page.locator('#detailPanel').scroll_into_view_if_needed()
                page.evaluate('window.scrollTo(0,0)');page.screenshot(path=str(output/'时间轴-1440-light.png'),full_page=True)
                downloads=page.locator('#detail .timeline-delivery > .downloads a').evaluate_all('(links)=>links.map(link=>({url:link.getAttribute("href"),name:link.textContent.trim()}))')
                assert len(downloads)==5 and all(not item['name'].endswith('.json') for item in downloads)
                for download in downloads:
                    response=page.request.get(base+download['url']);assert response.ok
                    (output/download['name']).write_bytes(response.body())
                page.set_viewport_size({'width':1024,'height':768})
                page.evaluate('window.scrollTo(0,0)');page.screenshot(path=str(output/'时间轴-1024-light.png'),full_page=True)
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                page.locator('#detailPanel').scroll_into_view_if_needed()
                assert page.locator('.case-bar').bounding_box()['y']<30
                page.screenshot(path=str(output/'时间轴-1024-阅读视图.png'))
                page.reload()
                page.locator('#timelineMode').hover()
                page.locator('#tasks [data-job]').first.wait_for()
                page.locator('#tasks [data-job]').first.click()
                page.locator('#saveTimeline').wait_for(state='attached');page.locator('.timeline-delivery > summary').click()
                assert page.locator('[data-time-event]').count()==3
                (runtime/'匿名材料'/'证据子目录').mkdir(exist_ok=True)
                page.locator('#timelineMore').click();page.locator('#topTimelineManual').click()
                assert page.locator('#manualEventDialog').is_visible()
                picker=page.frame_locator('#manualEventPicker')
                page.route('**/timeline-select-file',lambda route:route.fulfill(status=200,content_type='application/json',body=json.dumps({'token':'a'*32,'path':'/tmp/匿名文件.pdf','name':'匿名文件.pdf'},ensure_ascii=False)))
                page.locator('#manualEventNative').click()
                page.get_by_text('已关联文件：/tmp/匿名文件.pdf').wait_for()
                page.unroute('**/timeline-select-file')
                picker.locator('.file-row').filter(has_text='证据子目录').wait_for()
                picker.locator('.file-row').filter(has_text='证据子目录').click()
                picker.locator('#archiveAssignBtn').click()
                page.get_by_text('已关联文件夹：证据子目录').wait_for()
                assert page.locator('#manualEventQuote').is_disabled()
                assert picker.locator('#hideAnalyzedControl').is_hidden()
                page.locator('#manualEventPartyLabel').click()
                page.locator('[data-manual-party=原告方]').click()
                assert page.locator('#manualEventPartyLabel').inner_text()=='原告方'
                page.screenshot(path=str(output/'手动添加事件-关联文件夹.png'))
                page.locator('#manualEventDate').fill('2026年9月1日')
                page.locator('#manualEventDescription').fill('手动添加的10元事件')
                page.locator('#manualEventSave').click()
                page.locator('#manualEventDialog').wait_for(state='hidden')
                page.get_by_text('手动添加的10元事件').first.wait_for()
                manual_card=page.locator('.timeline-fact').filter(has_text='手动添加的10元事件')
                assert '数值与引文不一致' not in manual_card.inner_text()
                assert '打开关联文件夹' in manual_card.inner_text()
                page.locator('#timelineMore').click();page.locator('#topTimelineAdd').click()
                assert frame.locator('.file-row').filter(has_text='Stella办案成果').count()==0
                frame.locator('#fileSearch').fill('task.json')
                frame.locator('.search-head').wait_for()
                assert frame.locator('.search-row[data-path^="Stella办案成果/"]').count()==0
                frame.locator('#fileSearch').fill('')
                frame.locator('.file-row').filter(has_text='01_合同.pdf').wait_for()
                prior = frame.locator('.file-row').filter(has_text='01_合同.pdf')
                assert '已分析' in prior.inner_text() and not prior.locator('input').count()
                prior.click()
                assert page.locator('#submit').is_disabled()
                assert page.locator('#sourceCount').inner_text() == '0 / 38'
                assert frame.locator('#hideAnalyzedControl').is_visible()
                frame.locator('#hideAnalyzed').check()
                frame.locator('.file-row').filter(has_text='01_合同.pdf').wait_for(state='detached')
                assert frame.locator('.file-row').filter(has_text='03_草稿.txt').is_visible()
                width=frame.locator('.column').last.bounding_box()['width']
                area=frame.locator('#workspace').bounding_box()['width']
                assert width>=area-3, (width,area)
                frame.locator('#fileSearch').fill('01_合同')
                frame.locator('.search-head').wait_for()
                assert frame.locator('.search-row').count()==0
                frame.locator('#hideAnalyzed').uncheck()
                frame.locator('.search-row').filter(has_text='01_合同.pdf').wait_for()
                frame.locator('#fileSearch').fill('')
                frame.locator('.file-row').filter(has_text='03_草稿.txt').wait_for()
                frame.locator('.file-row').filter(has_text='03_草稿.txt').click()
                page.locator('#sources').get_by_text('03_草稿.txt').wait_for()
                picker=page.locator('#filePicker').bounding_box()
                selected=page.locator('#sources').bounding_box()
                submit=page.locator('#submit').bounding_box()
                assert selected['x'] >= picker['x'] + picker['width'] - 1
                assert submit['y'] >= picker['y'] + picker['height'] and submit['x'] > selected['x']
                page.locator('#sources details > summary').click()
                page.locator('#sources [data-source-party="被告方"]').click()
                assert '被告方' in page.locator('#sources summary').inner_text()
                page.locator('#submit').click()
                page.locator('#saveTimeline').wait_for(state='attached',timeout=20000)
                page.wait_for_function("document.querySelectorAll('[data-time-event]').length===5")
                page.locator('[data-time-select]').first.check()
                assert page.locator('#timelineSelectionBar').is_visible()
                assert page.locator('#timelineSelectionCount').inner_text()=='已选择 1 项'
                assert page.locator('#removeTimelineSelected').is_visible()
                page.locator('#clearTimelineSelection').click()
                assert page.locator('#timelineSelectionBar').is_hidden()
                page.locator('[data-time-select]').first.check()
                page.locator('[data-time-select]').nth(1).check()
                assert page.locator('#timelineSelectionCount').inner_text()=='已选择 2 项'
                page.screenshot(path=str(output/'时间轴-批量操作.png'))
                page.locator('#removeTimelineSelected').click()
                page.wait_for_function("document.querySelectorAll('[data-time-event]').length===3")
                page.locator('#refresh').click()
                assert page.locator('#timelineTopFilters').get_by_text('可能重复的事件',exact=False).count()==0
                assert page.locator('#timelineTopFilters').get_by_text('放弃修改',exact=False).count()==0
                page.locator('[data-time-filter="excluded"]').click()
                assert page.locator('[data-time-event]').count()==2
                page.locator('#refresh').click()
                page.locator('[data-mini-target]').first.click()
                page.locator('[data-restore-event]').first.click()
                page.wait_for_function("document.querySelectorAll('[data-time-event]').length===1")
                page.locator('[data-time-select]').first.check()
                assert page.locator('#restoreTimelineSelected').is_visible()
                assert page.locator('#purgeTimelineSelected').is_visible()
                page.locator('#purgeTimelineSelected').click()
                assert page.locator('#timelinePurgeDialog').is_visible()
                assert '历史成果' in page.locator('#timelinePurgeDialog').inner_text()
                page.locator('#timelinePurgeCancel').click()
                assert page.locator('[data-time-event]').count()==1
                page.locator('#purgeTimelineSelected').click()
                page.locator('#timelinePurgeConfirm').click()
                page.wait_for_function("document.querySelectorAll('[data-time-event]').length===0")
                assert page.locator('#timelineSelectionBar').is_hidden()
                page.locator('#refresh').click()
                page.locator('[data-time-filter="all"]').click()
                assert page.locator('[data-time-event]').count()==4
                # The same menu still accepts archive categories without descriptions.
                page.locator('#inputStage').evaluate('(el)=>el.open=true')
                archive=page.locator('#filePicker')
                archive.evaluate('(el)=>el.src=el.src.replace("workflow_picker=1","archive_picker=1")')
                page.wait_for_function("document.querySelector('#filePicker').contentWindow.location.search.includes('archive_picker=1')")
                frame.locator('.file-row').first.wait_for()
                archive.evaluate('(el)=>el.contentWindow.postMessage({type:"apex:archive-status",version:1,caseId:1,statuses:{},categories:[{code:"evidence",name:"证据材料"},{code:"pleading",name:"诉讼文书"}]},location.origin)')
                frame.locator('.file-row').filter(has_text='01_合同.pdf').click()
                frame.locator('#archiveAssignBtn').click()
                assert frame.locator('[data-code="evidence"] strong').inner_text()=='证据材料'
                assert frame.locator('#archiveAssignmentMenu').evaluate('(el)=>{const r=el.getBoundingClientRect();return r.left>=7&&r.right<=innerWidth-7}')
                page.evaluate('window.archiveAssignment=null;window.addEventListener("message",event=>{if(event.origin===location.origin&&event.data?.type==="apex:archive-assign")window.archiveAssignment=event.data})')
                frame.locator('[data-code="evidence"]').press('Enter')
                page.wait_for_function('window.archiveAssignment!==null')
                assert page.evaluate('window.archiveAssignment.itemCode')=='evidence'
                assert page.evaluate('window.archiveAssignment.paths')==['01_合同.pdf']
                assert not errors,errors
                check_fact_reminders(browser, base, output)
                check_amount_example(browser, base, output)
                browser.close()
            (output/'browser-result.json').write_text(json.dumps({'passed':True,'console_errors':errors,'fixture_model':True,'scenarios':['真实文件选择','事实初核','人工复核及版本','原文打开','定稿文书与证据关联','AI摘要建议','合并与拆分','选页边界','草稿保存及刷新恢复','证据顺序调整','PDF和Office导出','1440和1024明暗页面','时间轴逐字出处及修订保存','时间轴补录与刷新恢复','六种时间轴导出','三种导出样式及实际预览','隐藏依据后保存与刷新恢复']},ensure_ascii=False,indent=2))
            print('Browser workflow scenarios passed; screenshots and artifacts:',output)
        finally:
            process.terminate()
            try:process.wait(timeout=5)
            except subprocess.TimeoutExpired:process.kill();process.wait()

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,default=Path(tempfile.gettempdir())/'stella-workflow-ui-qa');args=parser.parse_args();run(args.output)
