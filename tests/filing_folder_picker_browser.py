import json
import os
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from playwright.sync_api import sync_playwright
root=Path(__file__).resolve().parents[1]/'frontend'
state={'scan':None}
def route(r):
    url=urlparse(r.request.url); p=url.path
    if p.startswith('/api/'):
        if p.endswith('/folder-binding'): data={'bound':True,'available':True,'real_path':'/example/case'}
        elif p.endswith('/local-files/list'):
            path=parse_qs(url.query).get('path',[''])[0]
            entries={'':[('起诉材料',True),('主体材料',True),('无关.pdf',False)],'起诉材料':[('补充材料',True)]}.get(path,[])
            data={'path':path,'items':[{'name':n,'path':(path+'/' if path else '')+n,'is_directory':isdir,'ai_supported':not isdir} for n,isdir in entries]}
        elif p.endswith('/reference-data'): data={}
        elif p.endswith('/jobs'): data={'jobs':[]}
        elif p.endswith('/scan'):
            state['scan']=r.request.post_data_json
            r.fulfill(status=422,content_type='application/json',body=json.dumps({'detail':'示例'})); return
        else: data={}
        r.fulfill(content_type='application/json',body=json.dumps(data,ensure_ascii=False));return
    name='automation-filing.html' if p=='/automation-filing' else 'case-files.html' if p=='/case-files' else p[len('/static/'):] if p.startswith('/static/') else p.lstrip('/')
    asset=root/name
    if asset.is_file(): r.fulfill(path=str(asset))
    else: r.fulfill(status=404,body='')
with sync_playwright() as pw:
    executable=os.environ.get('STELLA_TEST_CHROMIUM')
    browser=pw.chromium.launch(headless=True, **({'executable_path': executable} if executable else {}))
    page=browser.new_page(viewport={'width':1440,'height':900})
    errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    page.route('http://filing.test/**',route)
    page.goto('http://filing.test/automation-filing?case_id=1')
    page.locator('#folderPickerBtn').click()
    frame=page.frame_locator('#folderPickerFrame')
    frame.get_by_label('选中 起诉材料').check()
    frame.get_by_role('button',name='起诉材料',exact=True).click()
    frame.get_by_label('选中 补充材料').check()
    frame.get_by_role('button',name='确认选择').click()
    page.get_by_text('已选择 2 个文件夹',exact=True).wait_for(timeout=5000)
    page.locator('#folderPickerBtn').click()
    frame=page.frame_locator('#folderPickerFrame')
    assert frame.get_by_label('选中 起诉材料').is_checked()
    frame.get_by_role('button',name='起诉材料',exact=True).click()
    assert frame.get_by_label('选中 补充材料').is_checked()
    frame.get_by_role('button',name='确认选择').click()
    page.set_viewport_size({'width':900,'height':768})
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.locator('#scanBtn').click()
    page.wait_for_timeout(300)
    assert set(state['scan']['selected_folders'])=={'/example/case/起诉材料','/example/case/起诉材料/补充材料'},state
    assert not errors,errors
    browser.close()
print('case folder picker: multi-select, restore, scan scope passed')
