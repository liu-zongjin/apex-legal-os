"""Browser regression with anonymous local responses; no live filing data."""
import json
import os
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def run():
    task = {"id": 1, "status": "review_ready", "folder_path": "/anonymous/网上立案", "folder_name": "网上立案",
            "facts": {"case_name": "原案件名", "service_contact": {"email": "example@example.invalid"}, "party_details": {
                "defendants": [{"name": "示例被告", "identity_type": "legal_entity"}, {"name": "已有号码", "identity_type": "legal_entity", "legal_representative": {"mobile": "13800000002"}}],
                "third_parties": [{"name": "示例第三人", "identity_type": "legal_entity"}]}}, "materials": [{"name": "民事起诉状.docx", "path": "/anonymous/诉状.docx",
            "category": "complaint", "label": "民事起诉状", "destination": "立案信息", "readable": True, "selected": True}],
            "events": [], "warnings": [], "ai": {}}
    state = {"fail_scan": False, "scan_body": None}

    def route(request):
        path = urlparse(request.request.url).path
        if path.startswith("/api/"):
            if path.endswith("/reference-data"):
                data = {"clients": [], "opponents": [], "agents": [{"name": "示例律师", "document_type": "居民身份证", "document_number": "990000199001010050", "practice_number": "LAW001"}], "service_contacts": [], "legal_rep_phones": ["13800000001"], "default_legal_rep_phone": "13800000001"}
            elif path.endswith("/folder/select"):
                data = {"folder_path": "/anonymous/执行材料"}
            elif path.endswith("/execution-preview"):
                data = {"folder_name": "执行材料", "materials": [{"name":"执行申请书.docx", "relative_path":"执行申请书.docx", "label":"执行申请书", "readable": True}],
                        "facts": {"applicants":["示例申请人"],"respondents":[],"court_name":"示例法院", "request":"请求内容", "conflicts":{},"review_notes":[]}, "warnings": []}
            elif path.endswith("/execution-save"):
                body = request.request.post_data_json
                state['execution_save'] = body
                data = {"id": 2, "status": "review_ready", "folder_path": "/anonymous/执行", "folder_name": "执行",
                        "facts": body['facts'], "materials": body['materials'], "warnings": [], "events": [], "ai": {}, "revision": "rev2"}
            elif path.endswith("/execution-run"):
                if request.request.method == 'POST':
                    state['execution_start'] = request.request.post_data_json
                    data = {'ok': True, 'message': '已开始写入申请执行草稿'}
                else:
                    saved = state['execution_save']
                    data = {"id": 2, "status": "execution_complete", "folder_path": "/anonymous/执行", "folder_name": "执行",
                            "facts": {**saved['facts'], 'execution_run': {'phase': 'complete', 'draft_id': 'draft-test', 'message': '草稿已写入'}},
                            "materials": saved['materials'], "warnings": [], "events": [], "ai": {}, "revision": "rev3"}
            elif path.endswith("/scan"):
                state["scan_body"] = request.request.post_data_json
                if state["fail_scan"]:
                    request.fulfill(status=422, content_type="application/json", body=json.dumps({"detail": "示例扫描失败"}))
                    return
                task["facts"].update(state["scan_body"].get("facts") or {})
                task["materials"] = state["scan_body"].get("materials") or task["materials"]
                data = task
            elif path.endswith("/jobs/latest"):
                data = {"job": task}
            elif path.endswith("/jobs"):
                data = {"jobs": []}
            elif path.endswith("/execution-status"):
                data = {"job_id": 1, "phase": "not_ready", "steps": []}
            elif path.endswith("/official-check"):
                data = {"party_count": 1, "expected_party_count": 1, "agent_count": 0, "expected_agent_count": 0,
                        "material_count": 1, "expected_material_count": 1, "service_address_generated": True,
                        "field_warnings": ["官网原告1证件号码未回读一致"]}
            elif path.endswith("/jobs/1"):
                data = task
            else:
                data = {}
            request.fulfill(content_type="application/json", body=json.dumps(data, ensure_ascii=False))
            return
        asset = ROOT / "frontend" / ("automation-filing.html" if path == "/" else
                                     (path[len("/static/"):] if path.startswith("/static/") else path.lstrip("/")))
        if asset.is_file():
            request.fulfill(path=str(asset))
        else:
            request.fulfill(status=404, body="")

    with sync_playwright() as playwright:
        executable = os.environ.get("STELLA_TEST_CHROMIUM")
        browser = playwright.chromium.launch(headless=True, **({"executable_path": executable} if executable else {}))
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("http://filing.test/**", route)
        page.goto("http://filing.test/")
        # The default is execution; the title menu must remain clickable above the steps.
        page.get_by_text('绑定材料文件夹后，使用 Stella AI 增强识别。').wait_for()
        page.locator('#filingSwitchTrigger').hover()
        menu = page.locator('#filingMenu')
        assert menu.is_visible()
        choice = page.locator('#filingCivil')
        rect = choice.bounding_box()
        assert page.evaluate("([x,y]) => document.elementFromPoint(x,y).id", [rect['x'] + rect['width']/2, rect['y'] + rect['height']/2]) == 'filingCivil'
        choice.click()
        page.evaluate('selectJob(1)')
        page.locator("#caseName").wait_for()
        page.wait_for_function("Boolean(apiStatusCheckedAt) && !apiStatusFetching")
        page.locator('#caseName').fill('未保存的修改')
        page.locator('#filingSwitchTrigger').hover()
        page.locator('#filingExecution').click()
        page.locator('#filingSwitchTrigger').hover()
        page.locator('#filingCivil').click()
        assert page.locator('#caseName').input_value() == '未保存的修改'
        page.locator('#caseName').fill('原案件名')
        page.locator('#filingSwitchTrigger').hover()
        page.locator('#filingExecution').click()
        page.evaluate("""() => { job={id:2,status:'review_ready',folder_path:'/anonymous/执行',folder_name:'执行',revision:'rev1',facts:{filing_kind:'execution', applicants:[{name:'申请人甲',document_number:'A1',address:'甲地址',extra:'应保留'}],respondents:[{name:'被执行人乙',document_number:'B1'}],agents:[{name:'代理人丙',document_number:'C1',practice_number:'P1',extra:'应保留'}]},materials:[],warnings:[],events:[],ai:{}}; render() }""")
        assert page.locator('#execRepresentationMode').input_value() == 'lawyer_agent'
        restored = page.evaluate("executionAgentFromLibrary({name:'示例律师',document_type:'律师执业证',document_number:'LAW001',practice_number:'LAW001'})")
        assert restored['document_type'] == '居民身份证' and restored['document_number'] == '990000199001010050'
        page.locator('[data-party-role="plaintiffs"] [data-party-key="identity_type"]').select_option('legal_entity')
        assert page.locator('[data-party-role="plaintiffs"] [data-party-key="legal_representative.mobile"]').input_value() == '13800000001'
        assert page.locator('[data-party-role="plaintiffs"] [data-part-legal-rep-phone]').input_value() == '13800000001'
        assert page.locator('[data-party-role="plaintiffs"] [data-party-key="document_number"]').input_value() == 'A1'
        page.emulate_media(reduced_motion='reduce')
        page.evaluate('async () => { aiRunId=42; await animateExecutionFill(42) }')
        assert page.locator('#aiProgressField').inner_text().startswith('已展示')
        assert page.locator('[data-party-role="plaintiffs"] [data-party-key="document_number"]').input_value() == 'A1'
        page.emulate_media(reduced_motion='no-preference')
        page.evaluate('async () => { aiRunId=43; await animateExecutionFill(43) }')
        assert page.locator('#aiProgressField').inner_text().startswith('已展示')
        assert page.locator('[data-party-role="plaintiffs"] [data-party-key="document_number"]').input_value() == 'A1'
        assert page.locator('#execBasisType').input_value() == ''
        page.locator('[data-party-role="plaintiffs"] [data-party-key="address"]').fill('新地址')
        page.locator('[data-execution-agent] [data-agent-key="mobile"]').fill('12345')
        page.locator('#execReason').fill('示例执行理由')
        page.locator('#execAmount').fill('120.50')
        page.locator('#execRepresentationMode').select_option('lawyer_agent')
        page.locator('#serviceMobile').fill('13800000000')
        page.locator('#serviceAddress').fill('示例送达地址')
        fields = page.evaluate('executionFacts()')
        assert fields['applicants'][0]['document_number'] == 'A1'
        assert fields['applicants'][0]['address'] == '新地址'
        assert fields['applicants'][0]['extra'] == '应保留'
        assert fields['agents'][0]['practice_number'] == 'P1'
        assert fields['agents'][0]['extra'] == '应保留'
        page.locator('[data-party-role="plaintiffs"] [data-party-key="name"]').fill('')
        incomplete = page.evaluate('executionFacts()')
        assert incomplete['applicants'][0]['name'] == ''
        assert incomplete['applicants'][0]['document_number'] == 'A1'
        assert incomplete['applicants'][0]['extra'] == '应保留'
        page.locator('[data-party-role="plaintiffs"] [data-party-key="name"]').fill('申请人甲')
        page.evaluate("""() => {
          window.__originalFetch = window.fetch;
          window.fetch = (url, options) => String(url).endsWith('/execution-save')
            ? new Promise((resolve, reject) => window.__releaseSave = () => window.__originalFetch(url, options).then(resolve, reject))
            : window.__originalFetch(url, options);
        }""")
        page.locator('#confirmBtn').click()
        page.wait_for_function("typeof window.__releaseSave === 'function'")
        assert page.locator('#execCourt').is_disabled()
        page.locator('#filingSwitchTrigger').hover()
        page.locator('#filingCivil').click()
        assert page.locator('#filingKindLabel').inner_text() == '申请执行'
        page.evaluate('window.__releaseSave()')
        page.wait_for_function("document.querySelector('#toast').textContent.includes('已保存待核对信息')")
        page.evaluate('window.fetch = window.__originalFetch')
        assert state['execution_save']['expected_revision'] == 'rev1'
        assert state['execution_save']['facts']['applicants'][0]['address'] == '新地址'
        assert state['execution_save']['facts']['agents'][0]['extra'] == '应保留'
        assert state['execution_save']['facts']['execution_reason'] == '示例执行理由'
        assert state['execution_save']['facts']['monetary_amount'] == '120.50'
        assert state['execution_save']['facts']['representation_mode'] == 'lawyer_agent'
        assert state['execution_save']['facts']['service_contact']['address'] == '示例送达地址'
        state['fail_scan'] = True
        page.locator('#scanBtn').click()
        page.wait_for_function("document.querySelector('#toast').textContent.includes('示例扫描失败')")
        assert state['scan_body']['expected_revision'] == 'rev2'
        assert state['scan_body']['filing_kind'] == 'execution'
        state['fail_scan'] = False
        page.evaluate("""() => { job.materials=[{name:'示例证明.pdf',path:'/anonymous/证明.pdf',category:'other',readable:true,selected:true}];render(); }""")
        page.locator('[data-execution-slot="0"]').select_option('执行依据文书')
        page.locator('#executionStartBtn').click()
        page.wait_for_function("document.querySelector('#screen').textContent.includes('草稿已写入')")
        assert state['execution_start']['expected_revision'] == 'rev2'
        assert state['execution_save']['materials'][0]['official_slot'] == '执行依据文书'
        assert page.locator('#goSubmitBtn').is_visible()
        page.locator('#filingSwitchTrigger').hover()
        page.locator('#filingCivil').click()
        assert page.locator('#caseName').input_value() == '原案件名'
        for width in (1440, 1190, 1024, 900, 775):
            page.set_viewport_size({"width": width, "height": 768})
            for dark in (False, True):
                page.evaluate("dark => document.documentElement.classList.toggle('dark-mode', dark)", dark)
                assert page.locator("#apiExecutionPanel").is_visible(), width
                assert page.locator("#chooseFolderBtn").is_visible(), width
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
                assert page.locator("#review").evaluate("el => el.scrollHeight > el.clientHeight && el.clientHeight > 100"), width
        page.set_viewport_size({"width": 1440, "height": 900})
        page.locator('[data-material="0"]').uncheck()
        assert page.locator('#review').evaluate('el => el.scrollTop > 0')
        page.locator('[data-material="0"]').check()
        assert page.locator("#serviceMobile").input_value() == ""
        assert page.locator("#serviceAddress").input_value() == ""
        assert page.locator('[data-party-key="legal_representative.mobile"]').first.input_value() == ""
        defendants = page.locator('[data-party-role="defendants"]')
        third = page.locator('[data-party-role="third_parties"]')
        assert defendants.nth(0).locator('[data-party-key="legal_representative.mobile"]').input_value() == "13800000001"
        assert defendants.nth(1).locator('[data-party-key="legal_representative.mobile"]').input_value() == "13800000002"
        assert third.locator('[data-party-key="legal_representative.mobile"]').input_value() == "13800000001"
        assert third.locator('[data-part-legal-rep-phone] option').count() == 2
        facts = page.evaluate('editedFacts()')
        assert facts['party_details']['defendants'][0]['legal_representative']['mobile'] == '13800000001'
        assert facts['party_details']['third_parties'][0]['legal_representative']['mobile'] == '13800000001'
        page.locator("#caseName").fill("用户正在编辑的案名")
        page.evaluate("""() => {
            const original = window.fetch.bind(window);
            window.fetch = (url, options) => String(url).includes('/ai-extract')
                ? new Promise(resolve => { window.__releaseAi = data => resolve(new Response(JSON.stringify(data), {status: 200, headers: {'Content-Type': 'application/json'}})); })
                : original(url, options);
        }""")
        page.locator("#scanBtn").click()
        page.wait_for_function("typeof window.__releaseAi === 'function'")
        assert state["scan_body"]["facts"]["case_name"] == "用户正在编辑的案名"
        assert state["scan_body"]["facts"]["service_contact"]["email"] == "example@example.invalid"
        assert page.locator("#scanBtn").is_disabled()
        assert page.locator("#confirmBtn").is_disabled()
        assert page.locator("#caseName").is_disabled()
        task["facts"]["court_name"] = "示例人民法院"
        task["ai"] = {"updated_at": "2026-01-01T00:00:00", "status": "partial", "documents": ["民事起诉状.docx"],
                      "review_notes": ["请核对未填写字段"]}
        page.evaluate("result => window.__releaseAi(result)", task)
        page.wait_for_function("!aiRunning", timeout=15000)
        assert page.locator("#caseName").input_value() == "用户正在编辑的案名"
        assert page.locator("#courtName").input_value() == "示例人民法院"
        assert "部分识别" in page.locator("#review").inner_text()
        assert page.locator("#confirmBtn").is_enabled()
        page.locator("#caseName").fill("扫描失败前的编辑")
        state["fail_scan"] = True
        page.locator("#scanBtn").click()
        page.wait_for_function("!aiRunning", timeout=5000)
        assert page.locator("#caseName").input_value() == "扫描失败前的编辑"
        page.evaluate("refreshApiExecutionStatus(true)")
        assert page.locator("#caseName").input_value() == "扫描失败前的编辑"
        page.evaluate("""() => {
            const original = window.fetch.bind(window);
            window.fetch = (url, options) => String(url).includes('/jobs/1/execution-status')
                ? new Promise(resolve => { window.__releaseStatus = data => resolve(new Response(JSON.stringify(data))); })
                : original(url, options);
            window.__oldStatus = refreshApiExecutionStatus(true);
        }""")
        page.wait_for_function("typeof window.__releaseStatus === 'function'")
        page.locator("#newTaskBtn").click()
        page.evaluate("""async () => {
            window.__releaseStatus({job_id:1,phase:'not_ready',steps:[]});
            await window.__oldStatus;
        }""")
        assert page.locator("#caseName").count() == 0
        page.evaluate("task => { job=task; folderPath=task.folder_path; render(); }", task)
        page.evaluate("""() => {
            job.status='api_service_address_generated'; job.facts.api_draft_id='draft';
            apiExecutionSnapshot={job_id:1,phase:'complete',completed_count:7,total_count:7,steps:[],
              summary:'流程结束，字段待核对',field_warnings:['官网原告1证件号码未回读一致']}; render();
        }""")
        assert "官网原告1证件号码未回读一致" in page.locator("#screen").inner_text()
        page.evaluate("openOfficialCheck()")
        page.wait_for_selector("#checkModal:not([hidden])")
        assert "官网原告1证件号码未回读一致" in page.locator("#checkModalBody").inner_text()
        assert "请先处理标红项目" in page.locator("#checkModalBody").inner_text()
        assert not errors, errors
        browser.close()
    print("PASS: filing recognition preserves edits and task selection, with reachable review and execution panels in desktop layouts")


if __name__ == "__main__":
    run()
