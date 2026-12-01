"""Exercise knowledge-match UI only against the disposable anonymous preview."""
import argparse
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]


def run(output, engine='chromium'):
    output.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='stella-knowledge-browser-') as tmp:
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        process=subprocess.Popen([sys.executable,str(ROOT/'scripts/case_workflow_preview.py'),'--port',str(port),'--runtime',tmp],cwd=ROOT,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            base=f'http://127.0.0.1:{port}'
            for _ in range(80):
                try:urllib.request.urlopen(base+'/case-workflows',timeout=1).close();break
                except Exception:time.sleep(.1)
            else:raise RuntimeError('anonymous fixture server did not start')
            with sync_playwright() as p:
                options={'headless':True}
                if engine=='webkit' and os.environ.get('STELLA_TEST_WEBKIT_PATH'):
                    options['executable_path']=os.environ['STELLA_TEST_WEBKIT_PATH']
                try:browser=getattr(p,engine).launch(**options)
                except Exception:
                    if engine != 'chromium': raise
                    browser=p.chromium.launch(headless=True,channel='chrome')
                page=browser.new_page(viewport={'width':1440,'height':900});errors=[]
                page.on('pageerror',lambda error:errors.append(str(error)))
                page.goto(base+'/case-workflows?case_id=1')
                page.locator('#knowledgeMode').click()
                page.locator('#knowledgeFocus').wait_for()
                assert '文章片段' in page.locator('#analysisDisclosure').inner_text()
                assert not page.locator('#filePicker').is_visible()
                assert not page.locator('#chooseSources').is_visible()
                for width in (1440, 580):
                    page.set_viewport_size({'width': width, 'height':850})
                    page.evaluate('() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))')
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                    page.screenshot(path=str(output/f'案件问题入口-{width}.png'),animations='disabled')
                page.set_viewport_size({'width':1440,'height':900})
                page.locator('#knowledgeFocus').fill('合同约定价款与付款凭证如何核对？')
                page.locator('#submit').click()
                page.locator('.knowledge-card').wait_for(timeout=20000)
                assert page.locator('#knowledgeReadingTitle').inner_text() == '合同约定价款与付款凭证如何核对？'
                assert page.get_by_text('按问题筛选文章，未核对案件材料。',exact=True).is_visible()
                page.get_by_text('核对文章原文',exact=True).click()
                assert page.locator('.knowledge-evidence-side').count()==1
                assert not page.locator('[data-knowledge-source]').count()
                page.locator('.knowledge-index [data-knowledge-refine]').click()
                assert page.locator('#rerunKnowledge').inner_text() == '按新问题重新查找'
                page.locator('#knowledgeQuestions').fill('合同付款凭证的证明作用是什么？')
                page.locator('#rerunKnowledge').click()
                page.get_by_role('heading',name='合同付款凭证的证明作用是什么？').wait_for(timeout=20000)
                assert page.get_by_text('按问题筛选文章，未核对案件材料。',exact=True).is_visible()
                page.locator('#workflowNew').click()
                page.locator('#knowledgeFocus').wait_for()
                assert not page.locator('#knowledgeFocus').input_value()
                page.route('**/api/case-research/cases/1/articles?recommend=false', lambda route:route.fulfill(json={
                    'project':{'issues':'匿名案件要点：付款凭证有待核验。'},'articles':[],
                }))
                page.locator('#knowledgeLoadBrief').click()
                page.get_by_text('已带入，可删改为本次要查的问题。',exact=True).wait_for()
                assert page.locator('#knowledgeFocus').input_value() == '匿名案件要点：付款凭证有待核验。'
                assert not page.locator('#draft').input_value()
                page.unroute('**/api/case-research/cases/1/articles?recommend=false')
                # An old request must not insert the brief when returning to the same case and composer.
                page.evaluate("""() => {
                    const original = window.fetch;
                    window.fetch = (url, options) => {
                        if (!String(url).startsWith('/api/case-research/cases/1/articles?recommend=false')) {
                            return original(url, options);
                        }
                        window.fetch = original;
                        return new Promise(resolve => {window.releaseLateBrief = () => resolve(new Response(
                            JSON.stringify({project:{issues:'此旧请求的要点不应回填。'}}),
                            {headers:{'Content-Type':'application/json'}}
                        ));});
                    };
                }""")
                page.locator('#knowledgeLoadBrief').click()
                page.wait_for_function('Boolean(window.releaseLateBrief)')
                page.locator('#timelineMode').click()
                page.locator('#knowledgeMode').click()
                page.locator('#workflowNew').click()
                page.locator('#knowledgeFocus').fill('保留这次的新问题')
                page.evaluate('async () => { window.releaseLateBrief(); await new Promise(requestAnimationFrame); await new Promise(requestAnimationFrame); }')
                assert page.locator('#knowledgeFocus').input_value() == '保留这次的新问题'
                page.locator('#knowledgeFocus').fill('')
                page.locator('#knowledgeIntakeContext > summary').click()
                page.locator('#chooseSources').click()
                frame=page.frame_locator('#filePicker')
                frame.locator('.file-row').filter(has_text='01_合同.pdf').click()
                frame.locator('#archiveAssignBtn').click()
                page.locator('#sources .source-row').wait_for()
                page.locator('#knowledgePosition').fill('代理被告')
                page.locator('#submit').click()
                page.locator('.knowledge-card').wait_for(timeout=20000)
                assert page.locator('.knowledge-card').count()==1
                assert '支持论证' in page.locator('.knowledge-card').inner_text()
                assert '风险提示' in page.locator('.knowledge-card').inner_text()
                assert '合同价款与付款履行如何核对' == page.locator('#knowledgeReadingTitle').inner_text()
                assert not page.locator('#inputStage').is_visible()
                page.locator('[data-knowledge-filter="risk"]').click()
                assert page.locator('[data-knowledge-filter="risk"]').get_attribute('aria-pressed') == 'true'
                assert page.locator('.knowledge-card').count()==1
                page.locator('.knowledge-topic-evidence > summary').click()
                page.locator('.knowledge-topic-evidence [data-knowledge-source]').first.click()
                assert page.locator('#preview').is_visible()
                page.keyboard.press('Escape')
                page.locator('.knowledge-topic-evidence > summary').click()
                page.locator('[data-knowledge-details] > summary').click()
                page.locator('[data-article-context] details').wait_for()
                assert '一致' in page.locator('[data-article-state]').inner_text()
                page.locator('[data-article-context] summary').click()
                page.locator('[data-knowledge-open]').click()
                assert page.locator('[data-article-context] details').get_attribute('open') is not None
                page.locator('.knowledge-evidence [data-knowledge-source]').first.click()
                assert page.locator('#preview').is_visible()
                page.keyboard.press('Escape')
                def changed_article(route):
                    response = route.fetch()
                    data = response.json()
                    data['current'] = {'state': 'changed', 'label': '文章已修改，以下为分析时快照'}
                    route.fulfill(response=response, json=data)

                page.route('**/knowledge-articles/*', changed_article)
                page.locator('[data-knowledge-add]').click()
                page.get_by_text('文章已修改。分析结果保留旧引句，可核对后再选用现版。', exact=True).wait_for()
                assert '旧' in page.locator('#toast').inner_text()
                assert page.locator('[data-knowledge-add]').inner_text() == '将现版加入案件研究'
                assert page.request.get(base+'/api/case-research/cases/1/articles?recommend=false').json()['articles'] == []
                page.locator('[data-knowledge-add]').click()
                page.locator('[data-knowledge-add]').get_by_text('已加入案件研究',exact=True).wait_for()
                page.unroute('**/knowledge-articles/*')

                assert page.locator('[data-knowledge-add]').is_disabled()
                page.locator('.knowledge-index [data-knowledge-refine]').click()
                page.locator('#knowledgeQuestions').fill('付款凭证与合同约定的对应关系')
                page.locator('#knowledgeRefine > summary').click()
                page.wait_for_function('!document.getElementById("toast").classList.contains("visible")')
                for width,height in [(1440,900),(1024,768),(580,810)]:
                    page.set_viewport_size({'width':width,'height':height})
                    for dark in [False,True]:
                        page.evaluate('(d)=>{document.documentElement.classList.toggle("dark-mode",d);document.documentElement.dataset.theme=d?"dark":"light"}',dark)
                        page.evaluate('window.scrollTo(0,0)')
                        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                        page.screenshot(path=str(output/f'案件关联知识-{width}-{"dark" if dark else "light"}.png'),full_page=True,animations="disabled")
                        if width > 850:
                            bounds=page.locator('.knowledge-evidence-side').evaluate_all('(nodes) => nodes.map(node => node.getBoundingClientRect().x)')
                            assert bounds[0] < bounds[1]
                page.locator('.knowledge-method > summary').click()
                links=page.locator('.knowledge-method .downloads a').evaluate_all('(links)=>links.map(a=>({url:a.getAttribute("href"),name:a.textContent}))')
                assert len(links)==2
                for link in links:
                    response=page.request.get(base+link['url']);assert response.ok
                    (output/link['name']).write_bytes(response.body())
                page.locator('.knowledge-index [data-knowledge-refine]').click()
                assert page.locator('#knowledgeQuestions').input_value() == '付款凭证与合同约定的对应关系'
                page.locator('#rerunKnowledge').click()
                page.wait_for_function('document.querySelectorAll("#workspaceTasks [data-workspace-job]").length===4')
                page.locator('.knowledge-card').wait_for(timeout=20000)
                page.locator('[data-knowledge-add]').get_by_text('已加入案件研究',exact=True).wait_for()
                page.reload()
                page.locator('.knowledge-card').wait_for(timeout=10000)
                page.locator('[data-knowledge-add]').get_by_text('已加入案件研究',exact=True).wait_for()
                assert not page.locator('#inputStage').is_visible()
                assert not errors,errors
                # Isolated renderer: exercise >10 rows, escaping, draft retention,
                # no-result state and hidden-host fetch suppression without DB writes.
                isolated=browser.new_page()
                isolated.set_content('<div id="detail"></div>')
                isolated.add_script_tag(url=base+'/static/case-knowledge.js')
                result=isolated.evaluate("""async () => {
                  const row={article_id:1,title:'<img src=x onerror=alert(1)>',types:['risk'],topic_ids:['first'],reason:'具体用途',limits:'待核对',article_evidence:[],case_evidence:[]};
                  const job={case_id:1,id:'renderer-fixture',kind:'knowledge_match',status:'completed',
                    knowledge_topics:[{id:'first',question:'付款问题'},{id:'second',question:'程序问题'}],
                    knowledge_recommendations:[...Array.from({length:12},(_,i)=>({...row,article_id:i+1})),
                      {...row,article_id:13,title:'程序 article',types:['procedure'],topic_ids:['second']}]};
                  const mount=()=>document.getElementById('detail').innerHTML=StellaCaseKnowledge.render(job);
                  const ctx={job,busy:false,current:()=>true,api:async()=>{throw Error('inactive fetch')}};
                  mount();
                  if(document.querySelectorAll('.knowledge-card').length!==10||document.querySelector('.knowledge-card img'))throw Error('initial count or escaping');
                  const field=document.getElementById('knowledgeQuestions');field.value='保留修改后的问题';field.dispatchEvent(new Event('input',{bubbles:true}));
                  await StellaCaseKnowledge.handle({target:document.getElementById('moreKnowledge')},ctx);
                  if(document.querySelectorAll('.knowledge-card').length!==12||document.getElementById('knowledgeQuestions').value!=='保留修改后的问题')throw Error('expansion lost draft');
                  await StellaCaseKnowledge.handle({target:document.getElementById('moreKnowledge')},ctx);
                  if(document.querySelectorAll('.knowledge-card').length!==10)throw Error('collapse');
                  await StellaCaseKnowledge.handle({target:document.querySelector('[data-knowledge-topic="second"]')},ctx);
                  if(document.querySelectorAll('.knowledge-card').length!==1||document.getElementById('knowledgeReadingTitle').textContent!=='程序问题')throw Error('wrong article subset');
                  window.ApexLifecycle={active:false};await StellaCaseKnowledge.hydrate(ctx);
                  if(document.querySelector('[data-article-state]').textContent.includes('读取失败'))throw Error('inactive fetch attempted');
                  job.knowledge_recommendations=[];mount();
                  if(!document.querySelector('.knowledge-no-results'))throw Error('empty result missing');
                  return true;
                }""")
                assert result
                isolated.close()
                browser.close()
        finally:
            process.terminate()
            try:process.wait(timeout=5)
            except subprocess.TimeoutExpired:process.kill();process.wait()
    print('knowledge-match browser interactions passed')


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--engine',choices=['chromium','webkit'],default='chromium')
    args=parser.parse_args()
    run(args.output,args.engine)
