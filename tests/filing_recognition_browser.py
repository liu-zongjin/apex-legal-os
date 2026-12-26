"""Browser regression with anonymous local responses; no live filing data."""
import json
import os
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def assert_filing_layout(page):
    for width, height in ((1470, 900), (1280, 800), (1024, 768), (700, 800)):
        page.set_viewport_size({"width": width, "height": height})
        problems = page.evaluate("""() => {
          const problems = [];
          if (document.documentElement.scrollWidth > innerWidth) problems.push('document overflow');
          for (const selector of ['.side .actions', '.main-head .main-actions', '#executionJump']) {
            const group = document.querySelector(selector);
            const bounds = group.getBoundingClientRect();
            if (!bounds.width) problems.push(`${selector}: missing group`);
            if (group.scrollWidth > group.clientWidth + 1) problems.push(`${selector}: group overflow`);
            for (const button of group.querySelectorAll('button')) {
              if (!button.getClientRects().length) continue;
              const box = button.getBoundingClientRect();
              const label = button.textContent.trim();
              if (box.left < bounds.left - 1 || box.right > bounds.right + 1) problems.push(`${label}: outside group`);
              const lines = [];
              const iterator = document.createTreeWalker(button, NodeFilter.SHOW_TEXT);
              while (iterator.nextNode()) {
                if (!iterator.currentNode.textContent.trim()) continue;
                const range = document.createRange();
                range.selectNodeContents(iterator.currentNode);
                lines.push(...range.getClientRects());
              }
              if (!lines.length) continue;
              if (lines.some(line => Math.abs(line.top - lines[0].top) > 1)) problems.push(`${label}: label wrapped`);
              if (lines.some(line => line.left < box.left || line.right > box.right)) problems.push(`${label}: label clipped`);
            }
          }
          return problems;
        }""")
        assert not problems, (width, height, problems)
    page.set_viewport_size({"width": 1440, "height": 900})


def filing_section_button_style(page):
    page.mouse.move(0, 0)
    return page.locator('#executionJump button:visible').first.evaluate("""button => {
      const style = getComputedStyle(button);
      return [style.backgroundColor, style.borderTopWidth, style.borderRadius, style.fontSize,
              style.minHeight, style.paddingInlineStart, style.color];
    }""")


def run():
    task = {"id": 1, "status": "review_ready", "folder_path": "/anonymous/网上立案", "folder_name": "网上立案",
            "facts": {"case_name": "原案件名", "service_contact": {"email": "example@example.invalid"}, "party_details": {
                "defendants": [{"name": "示例被告", "identity_type": "legal_entity"}, {"name": "已有号码", "identity_type": "legal_entity", "legal_representative": {"mobile": "13800000002"}}],
                "third_parties": [{"name": "示例第三人", "identity_type": "legal_entity"}]}}, "materials": [{"name": "民事起诉状.docx", "path": "/anonymous/诉状.docx",
            "category": "complaint", "label": "民事起诉状", "destination": "立案信息", "readable": True, "selected": True}],
            "events": [], "warnings": [], "ai": {}}
    state = {"fail_scan": False, "scan_body": None, "execution_steps": [], "fail_execution_ai": False}

    def route(request):
        path = urlparse(request.request.url).path
        if path.startswith("/api/"):
            if path.endswith("/reference-data"):
                data = {"clients": [], "opponents": [], "agents": [{"name": "示例律师", "document_type": "居民身份证", "document_number": "990000199001010050", "practice_number": "LAW001"}], "service_contacts": [], "legal_rep_phones": ["13800000001"], "default_legal_rep_phone": "13800000001"}
                data["execution_default_service_contact"] = {"mobile": "13800000009", "address": "示例默认送达地址"}
            elif path.endswith("/folder/select"):
                data = {"folder_path": "/anonymous/执行材料"}
            elif path.endswith("/execution-preview"):
                data = {"folder_name": "执行材料", "materials": [{"name":"执行申请书.docx", "relative_path":"执行申请书.docx", "label":"执行申请书", "readable": True}],
                        "facts": {"applicants":["示例申请人"],"respondents":[],"court_name":"示例法院", "request":"请求内容", "conflicts":{},"review_notes":[]}, "warnings": []}
            elif path.endswith("/execution-save"):
                body = request.request.post_data_json
                state['execution_save'] = body
                state['execution_steps'].append('save')
                data = {"id": 2, "status": "review_ready", "folder_path": "/anonymous/执行", "folder_name": "执行",
                        "suggested_payment_contact_phone": "13800000008",
                        "facts": body['facts'], "materials": body['materials'], "warnings": [], "events": [],
                        "ai": state.get('execution_ai', {}), "revision": "rev2"}
                if state.get('check_execution_basis') and not body['facts']['basis_type']:
                    data['execution_preflight'] = [{'field': 'basis_type', 'message': '请补充执行依据类别'}]
            elif path.endswith("/execution-run"):
                if request.request.method == 'POST':
                    state['execution_start'] = request.request.post_data_json
                    state['execution_steps'].append('run')
                    if state.get('recheck_execution_basis'):
                        request.fulfill(status=422, content_type="application/json", body=json.dumps({'detail': {
                            'message': '官网写入前需要补齐信息',
                            'issues': [{'field': 'basis_number', 'message': '请补充原审案号'}],
                        }}))
                        return
                    data = {'ok': True, 'message': '已开始写入申请执行草稿'}
                else:
                    saved = state['execution_save']
                    if state.get('identity_match_failed'):
                        issue = {'field': 'legal_representative', 'role': 'applicants', 'index': 0,
                                 'message': '申请执行人 1 法定代表人的证件未匹配官网选项'}
                        data = {'id': 2, 'status': 'execution_failed', 'folder_path': '/anonymous/执行',
                                'folder_name': '执行', 'revision': 'rev3', 'events': [], 'warnings': [],
                                'materials': saved['materials'], 'facts': {**saved['facts'], 'execution_run': {
                                    'phase': 'failed', 'message': issue['message'], 'issues': [issue]}}}
                        request.fulfill(content_type="application/json", body=json.dumps(data, ensure_ascii=False))
                        return
                    data = {"id": 2, "status": "execution_complete", "folder_path": "/anonymous/执行", "folder_name": "执行",
                            "suggested_payment_contact_phone": "13800000008",
                            "execution_document_matches": {"applicants": {"0": {
                                "label": "港澳居民来往内地通行证", "verified": True, "source": "alternate"}}},
                            "facts": {**saved['facts'], 'execution_run': {'phase': 'complete', 'draft_id': 'draft-test',
                                       'message': '草稿已写入。以下材料待核对：示例无栏位.pdf'},
                                      'payment_account': {**saved['facts']['payment_account'],
                                                          'bank_name': '示例银行股份有限公司测试支行'}},
                            "materials": saved['materials'], "warnings": [], "events": [],
                            "ai": state.get('execution_ai', {}), "revision": "rev3"}
                    state['execution_result'] = data
            elif path.endswith("/execution-official-check"):
                assert request.request.method == "GET"
                state['execution_steps'].append('check')
                data = {"checked_at": "2026-12-10T22:18:00", "court_name": "示例执行法院", "basis_type": "民商",
                        "basis_document_number": "（2026）示民终2号", "basis_issuer": "示例中院",
                        "case_name": "示例申请人与示例被执行人首次执行一案",
                        "payment_account_available": True, "payment_account_generated": False,
                        "party_count": 2, "expected_party_count": 2, "agent_count": 1, "expected_agent_count": 1,
                        "material_count": 1, "expected_material_count": 4, "service_address_generated": False,
                        "pending_material_count": 2, "manual_material_count": 1, "skipped_material_count": 1, "revision": "rev3",
                        "execution_request": "示例执行请求各项\n" * 80, "execution_reason": "示例执行理由及其明细\n" * 100,
                        "field_warnings": ["申请执行人 1 缺少联系电话"],
                        "review_issues": [
                            {"kind": "applicant_phone", "index": 0, "message": "申请执行人 1 缺少联系电话"},
                            {"kind": "service_contact", "message": "请补充送达资料"},
                            {"kind": "property_clue", "index": 0, "message": "请选择被执行人"},
                            {"kind": "payment_account", "message": state.get("payment_source_warning", "请核对收款账户资料"),
                             **({"field": state["payment_field"]} if state.get("payment_field") else {}),
                             **({"action": "recognize"} if state.get("payment_source_warning") else {}),
                             **({"action": "official"} if state.get("payment_official") else {})},
                        ]}
                if state.get('payment_confirmation'):
                    account = state['execution_save']['facts']['payment_account']
                    if account.get('confirmed'):
                        data.update(payment_account_generated=True, payment_account_verified=True)
                        data['review_issues'] = [issue for issue in data['review_issues'] if issue['kind'] != 'payment_account']
                    else:
                        next(issue for issue in data['review_issues'] if issue['kind'] == 'payment_account')['action'] = 'confirm'
                if state.get('clean_readback'):
                    data.update(review_issues=[], field_warnings=[], expected_material_count=1,
                                pending_material_count=0, manual_material_count=0, service_address_generated=True)
            elif path.endswith("/browser/open-filing"):
                assert request.request.method == "POST"
                state["opened_execution_portal"] = True
                data = {}
            elif path.endswith("/scan"):
                state["scan_body"] = request.request.post_data_json
                if state["fail_scan"] == 500:
                    request.fulfill(status=500, content_type="text/plain", body="Internal Server Error")
                    return
                if state["fail_scan"]:
                    request.fulfill(status=422, content_type="application/json", body=json.dumps({"detail": "示例扫描失败"}))
                    return
                if state["scan_body"]["filing_kind"] == "execution":
                    state['execution_steps'].append('scan')
                    data = {**state['execution_result'], 'facts': state["scan_body"]["facts"],
                            'materials': state["scan_body"]["materials"], 'revision': 'rev4'}
                    state['execution_scan'] = data
                else:
                    task["facts"].update(state["scan_body"].get("facts") or {})
                    task["materials"] = state["scan_body"].get("materials") or task["materials"]
                    data = task
            elif path.endswith("/jobs/2/ai-extract"):
                body = request.request.post_data_json if request.request.post_data else {}
                if body.get('execution_payment_only'):
                    state['execution_steps'].append('payment-recognize')
                    assert body == {'execution_payment_only': True, 'expected_revision': 'rev2'}
                    saved = state['execution_save']
                    facts = {**saved['facts'], 'payment_account': {'holder': '申请人甲', 'account_number': '000000123456',
                             'bank_name': '示例银行城区支行', 'source_name': '示例扫描收款资料.pdf', 'confirmed': False}}
                    facts.pop('payment_account_source_issue', None)
                    data = {**state['execution_result'], 'revision': 'rev3', 'facts': facts, 'materials': saved['materials']}
                    request.fulfill(content_type="application/json", body=json.dumps(data, ensure_ascii=False))
                    return
                state['execution_steps'].append('recognize')
                if state['fail_execution_ai']:
                    request.fulfill(status=503, content_type="application/json",
                                    body=json.dumps({"detail": "示例识别失败"}))
                    return
                data = {**state['execution_scan'], 'revision': 'rev5',
                        'ai': {'updated_at': '2026-12-10T22:20:00', 'status': 'partial',
                               'review_notes': ['basis_type 材料未明确执行依据类别，留空待核对。',
                                                '尚需核对或补充：执行依据类别、执行请求'],
                               'field_sources': {'basis_type': {'document': '示例民事判决书.pdf', 'excerpt': '民事判决书'},
                                                 'execution_reason': {'document': '强制执行申请书.pdf'}}},
                        'facts': {**state['execution_scan']['facts'], 'payment_account': {
                             'holder': '申请人甲', 'account_number': '000000123456', 'bank_name': '示例银行股份有限公司测试支行',
                             'source_name': '示例已核验账户资料.pdf', 'source_verified': True, 'confirmed': False}},
                        }
                state['execution_ai'] = data['ai']
            elif path.endswith("/jobs/2"):
                data = state['execution_scan']
                if state.get('execution_progress'):
                    data = {**data, 'ai': {}, 'execution_recognition': state['execution_progress']}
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
        page.set_default_timeout(8500)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("http://filing.test/**", route)
        page.goto("http://filing.test/")
        # Both modes are visible and reachable with the keyboard.
        page.locator('#emptyActions #chooseFolderBtn').wait_for()
        mode = page.locator('#filingExecution')
        choice = page.locator('#filingCivil')
        assert mode.get_attribute('aria-pressed') == 'true' and choice.is_visible()
        mode.focus()
        mode.press('End')
        assert choice.evaluate('button => button === document.activeElement')
        choice.press('Home')
        assert mode.evaluate('button => button === document.activeElement')
        mode.press('ArrowRight')
        choice.press('Enter')
        assert choice.get_attribute('aria-pressed') == 'true'
        page.evaluate('selectJob(1)')
        page.locator("#caseName").wait_for()
        page.wait_for_function("Boolean(apiStatusCheckedAt) && !apiStatusFetching")
        civil_nav_style = filing_section_button_style(page)
        page.locator('#caseName').fill('未保存的修改')
        page.locator('#filingExecution').click()
        page.locator('#filingCivil').click()
        assert page.locator('#caseName').input_value() == '未保存的修改'
        page.locator('#caseName').fill('原案件名')
        page.locator('#filingExecution').click()
        page.evaluate("""() => { job={id:2,status:'review_ready',folder_path:'/anonymous/执行',folder_name:'执行',revision:'rev1',suggested_payment_contact_phone:'13800000007',suggested_agent_address:'已设置的律所地址',facts:{filing_kind:'execution', applicants:[{name:'申请人甲',document_number:'A1',address:'甲地址',extra:'应保留'}],respondents:[{name:'被执行人乙',document_number:'B1'}],agents:[{name:'代理人丙',document_number:'C1',practice_number:'P1',mobile:'13800000007',extra:'应保留'}]},materials:[],warnings:[],events:[],ai:{}}; render() }""")
        assert civil_nav_style == filing_section_button_style(page)
        assert civil_nav_style[:2] == ['rgba(0, 0, 0, 0)', '0px']
        assert page.locator('#execRepresentationMode').input_value() == 'lawyer_agent'
        page.evaluate("""() => {
            Object.assign(job.facts, {basis_type:'国内仲裁',basis_issuer:'广州仲裁委员会',
                basis_document_number:'（2025）穗仲案字第0017号',execution_reason:'示例裁决。\\n尚未履行。\\n现申请执行。',
                execution_reason_source:{document:'01 强制执行申请书.pdf',read_method:'local_ocr'}});
            render();
        }""")
        assert page.locator('#execBasisType').input_value() == '国内仲裁'
        assert page.locator('#execBasisNumber').input_value() == ''
        assert page.locator('#execReason').input_value() == '示例裁决。\n尚未履行。\n现申请执行。'
        assert '本机 OCR' in page.locator('#execReasonSource').inner_text()
        assert page.evaluate('executionFacts().basis_document_number') == '（2025）穗仲案字第0017号'
        page.evaluate("""() => {
            for(const key of ['basis_type','basis_issuer','basis_document_number','execution_reason','execution_reason_source']){
                delete job.facts[key];
            }
        }""")
        page.evaluate("() => { job.facts.execution_reason_legacy_draft='升级前保存的示例理由。'; render(); }")
        assert page.locator('#execReason').input_value() == ''
        assert page.locator('#legacyExecutionReason textarea').is_hidden()
        page.locator('#legacyExecutionReason summary').click()
        assert page.locator('#legacyExecutionReason textarea').input_value() == '升级前保存的示例理由。'
        assert not page.evaluate('executionFacts().execution_reason_reviewed')
        page.locator('#execReason').fill('律师核对后的示例理由。')
        assert page.evaluate('executionFacts().execution_reason_reviewed')
        page.locator('#execReason').fill('')
        page.locator('#legacyExecutionReason summary').click()
        agent = page.locator('[data-execution-agent]')
        agent_address = agent.locator('[data-agent-key="address"]')
        assert agent_address.get_attribute('placeholder') == '已设置的律所地址'
        assert agent.locator('[data-agent-key="legal_aid"] option:checked').inner_text() == '否（默认）'
        assert page.evaluate('executionFacts().agents[0].address') == ''
        agent_address.fill('律师手动填写的地址')
        agent.locator('[data-agent-key="legal_aid"]').select_option('是')
        agent.locator('[data-agent-key="electronic_delivery"]').select_option('否')
        entered_agent = page.evaluate('executionFacts().agents[0]')
        assert entered_agent['address'] == '律师手动填写的地址'
        assert entered_agent['legal_aid'] == '是' and entered_agent['electronic_delivery'] == '否'
        page.evaluate("""() => {
          job.facts=executionFacts();
          job.facts.agents.push(
            {name:'示例协办律师甲', document_number:'C2', practice_number:'P2'},
            {name:'示例协办律师乙', document_number:'C3', practice_number:'P3'}
          );
          render();
        }""")
        delivery = agent.locator('[data-agent-key="electronic_delivery"]')
        assert delivery.evaluate_all('fields => fields.map(field => field.value)') == ['否', '是', '是']
        delivery.nth(2).select_option('否')
        assert page.evaluate('executionFacts().agents.map(agent => agent.electronic_delivery)') == ['否', '是', '否']
        page.evaluate('''() => {
          job.facts=executionFacts();
          job.facts.agents=job.facts.agents.slice(0,1);
          render();
        }''')
        assert delivery.input_value() == '否'
        assert page.locator('#execCaseName').input_value() == ''
        assert page.locator('#execCaseName').get_attribute('placeholder') == '留空时按当事人生成'
        assert page.locator('#serviceMobile').input_value() == '13800000009'
        assert page.locator('#serviceAddress').input_value() == '示例默认送达地址'
        applicant = page.locator('[data-party-role="plaintiffs"]')
        applicant_type = applicant.locator('[data-party-key="identity_type"]')
        applicant_phone = applicant.locator('[data-party-key="mobile"]')
        assert applicant_phone.input_value() == ''
        restored = page.evaluate("executionAgentFromLibrary({name:'示例律师',document_type:'律师执业证',document_number:'LAW001',practice_number:'LAW001'})")
        assert restored['document_type'] == '居民身份证' and restored['document_number'] == '990000199001010050'
        applicant_type.select_option('legal_entity')
        assert applicant_phone.input_value() == '13800000001'
        assert applicant.locator('[data-execution-phone-note]').is_visible()
        assert page.evaluate('executionFacts().applicants[0].mobile') == ''
        assert page.evaluate("readPartyCards('plaintiffs')[0].mobile") == ''
        applicant_type.select_option('natural_person')
        assert applicant_phone.input_value() == ''
        assert applicant.locator('[data-execution-phone-note]').is_hidden()
        applicant_type.select_option('legal_entity')
        applicant_phone.fill('13800000003')
        assert page.evaluate('executionFacts().applicants[0].mobile') == '13800000003'
        assert applicant.locator('[data-execution-phone-note]').is_hidden()
        applicant_phone.fill('')
        applicant_type.select_option('natural_person')
        applicant_type.select_option('legal_entity')
        assert applicant_phone.input_value() == '13800000001'
        assert page.locator('[data-party-role="plaintiffs"] [data-party-country-label]').inner_text() == '注册登记地国别或地区'
        rep_phone = applicant.locator('[data-party-key="legal_representative.mobile"]')
        assert rep_phone.input_value() == '13800000007'
        assert applicant.locator('[data-rep-source]').is_visible()
        assert applicant.locator('[data-part-legal-rep-phone]').input_value() == ''
        assert page.evaluate('executionFacts().applicants[0].legal_representative.mobile') == ''
        assert page.evaluate("readPartyCards('plaintiffs')[0].legal_representative.mobile") == ''
        assert page.locator('[data-party-role="plaintiffs"] [data-party-key="document_number"]').input_value() == 'A1'
        page.emulate_media(reduced_motion='reduce')
        assert page.evaluate("""async () => {
          aiRunId=42;
          const expected=filingFillFields().map(({value})=>value);
          const result=animateFilingFill(42);
          const immediate=filingFillFields().map(({value})=>value);
          await result;
          return immediate.every((value,index)=>value===expected[index]);
        }""")
        assert page.locator('#aiProgressField').inner_text().startswith('已填入')
        assert page.locator('[data-party-role="plaintiffs"] [data-party-key="document_number"]').input_value() == 'A1'
        page.emulate_media(reduced_motion='no-preference')
        pane_positions = """() => [window.scrollX, window.scrollY, ...['.workspace', '.card.side', '#apiExecutionPanel']
            .map(selector => document.querySelector(selector).scrollTop)]"""
        page.locator('#jobSearch').evaluate('input => input.focus({preventScroll:true})')
        page.locator('#review').evaluate("el => el.scrollTo({top:0,behavior:'instant'})")
        other_panes = page.evaluate(pane_positions)
        trace = page.evaluate('''async () => {
          aiRunId=43;
          const review=document.querySelector('#review');
          const total=filingFillFields().filter(({value})=>value.trim()).length;
          const followed=new Set();
          const outside=[];
          const observer=new MutationObserver(()=>{
            const input=review.querySelector('[data-followed-field]');
            if(!input)return;
            followed.add(input);
            const box=review.getBoundingClientRect(),rect=input.getBoundingClientRect();
            const top=input.closest('label').getBoundingClientRect().top;
            if(top<box.top-1||rect.bottom>box.bottom+1)outside.push(input.id||input.dataset.partyKey);
          });
          observer.observe(review,{subtree:true,attributes:true,attributeFilter:['data-followed-field']});
          const started=performance.now();
          try{
            const filling=animateFilingFill(43);
            const initiallyFilled=filingFillFields().filter(({value})=>value.trim()).length;
            await filling;
            const elapsed=performance.now()-started;
            await new Promise(requestAnimationFrame);
            return {total,initiallyFilled,outside,followed:followed.size,scrollTop:review.scrollTop,elapsed};
          }finally{observer.disconnect()}
        }''')
        assert 0 < trace['initiallyFilled'] < trace['total']
        assert trace['followed'] == trace['total'] and not trace['outside'], trace
        assert trace['scrollTop'] > 0 and trace['elapsed'] < 5500, trace
        assert page.evaluate(pane_positions) == other_panes
        assert page.locator('#jobSearch').evaluate('input => input === document.activeElement')
        assert page.locator('#aiProgressField').inner_text().startswith('已填入')
        assert page.locator('[data-party-role="plaintiffs"] [data-party-key="document_number"]').input_value() == 'A1'
        assert page.locator('#execBasisType').input_value() == ''
        page.locator('[data-party-role="plaintiffs"] [data-party-key="address"]').fill('新地址')
        payment_phone = page.locator('#execPaymentPhone')
        assert payment_phone.input_value() == '13800000007'
        page.locator('[data-execution-agent] [data-agent-key="mobile"]').fill('13800000008')
        assert payment_phone.input_value() == '13800000008'
        assert rep_phone.input_value() == '13800000008'
        rep_phone.fill('13800000005')
        assert applicant.locator('[data-rep-source]').is_hidden()
        assert page.evaluate('executionFacts().applicants[0].legal_representative.mobile') == '13800000005'
        rep_phone.fill('')
        rep_phone.blur()
        assert rep_phone.input_value() == '13800000008'
        assert page.evaluate('executionFacts().payment_account.contact_phone') == ''
        payment_phone.fill('13800000006')
        assert page.evaluate('executionFacts().payment_account.contact_phone') == '13800000006'
        payment_phone.fill('')
        payment_phone.press('Tab')
        assert payment_phone.input_value() == '13800000008'
        assert page.evaluate('executionFacts().payment_account.contact_phone') == ''
        page.locator('#execReason').fill('示例执行理由')
        page.locator('#execAmount').fill('120.50')
        page.locator('#execRepresentationMode').select_option('lawyer_agent')
        page.locator('#serviceMobile').fill('13800000000')
        page.locator('#serviceAddress').fill('示例送达地址')
        page.locator('#execPaymentHolder').fill('申请人甲')
        page.locator('#execPaymentNumber').fill('000000123456')
        page.locator('#execPaymentBank').fill('示例银行示例支行')
        payment_confirm = page.locator('#execPaymentConfirmed')
        assert payment_confirm.count() == 0
        page.locator('#execPaymentBank').fill('示例银行测试支行')
        fields = page.evaluate('executionFacts()')
        assert fields['payment_account']['account_number'] == '000000123456'
        assert fields['payment_account']['confirmed'] is False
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
        page.locator('#filingCivil').click()
        assert page.locator('#filingExecution').get_attribute('aria-pressed') == 'true'
        page.evaluate('window.__releaseSave()')
        page.wait_for_function("document.querySelector('#toast').textContent.includes('已保存待核对信息')")
        page.evaluate('window.fetch = window.__originalFetch')
        assert state['execution_save']['expected_revision'] == 'rev1'
        assert state['execution_save']['facts']['applicants'][0]['address'] == '新地址'
        assert state['execution_save']['facts']['applicants'][0]['mobile'] == ''
        assert applicant_phone.input_value() == '13800000001'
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
        state['fail_scan'] = 500
        page.locator('#scanBtn').click()
        page.wait_for_function("document.querySelector('#toast').textContent.includes('扫描材料失败：本机服务异常（HTTP 500）')")
        state['fail_scan'] = False
        page.evaluate("""() => { job.facts.respondents.push({name:'被执行人丙',document_number:'B2'});job.materials=[{name:'示例证明.pdf',path:'/anonymous/证明.pdf',category:'other',readable:true,selected:true}];render(); }""")
        assert page.locator('[data-execution-slot="0"] option[value="其他材料"]').count() == 0
        assert page.locator('[data-material="0"]').locator('xpath=..').get_by_text('未归类').is_visible()
        assert page.locator('[data-execution-slot="0"] option[value="被申请人财产线索"]').count() == 1
        account_source = page.locator('[data-payment-account-source="0"]')
        account_source.check()
        assert page.locator('[data-execution-slot="0"]').is_hidden()
        assert page.evaluate('currentMaterials()[0].payment_account_source') is True
        account_source.uncheck()
        page.locator('[data-execution-slot="0"]').select_option('被申请人财产线索')
        owner = page.locator('[data-property-owner="0"]')
        assert owner.is_visible()
        owner.locator('input[value="B1"]').check()
        owner.locator('input[value="B2"]').check()
        assert page.evaluate('currentMaterials()[0].property_respondents') == ['B1', 'B2']
        fields = owner.locator('textarea')
        assert fields.count() == 2
        fields.first.fill('示例甲行，账号000001，已冻结10元。')
        fields.last.fill('示例乙行，账号000002，已冻结20元。')
        owner.locator('input[value="B1"]').uncheck()
        assert page.evaluate('currentMaterials()[0].property_clues') == [
            dict(document_number='B2',content='示例乙行，账号000002，已冻结20元。',pages='')]
        owner.locator('input[value="B1"]').check()
        assert fields.first.input_value() == '示例甲行，账号000001，已冻结10元。'
        page.evaluate("""() => {
          job.materials = currentMaterials();
          job.materials[0].property_clues.reverse();
          job.materials[0].property_clues[0].pages = '2、4';
          render();
        }""")
        assert fields.first.input_value() == '示例甲行，账号000001，已冻结10元。'
        assert owner.get_by_text('原件页码 2、4').is_visible()
        fields.last.fill('')
        page.evaluate('focusExecutionPreflightIssue({field:"property_clues",index:0})')
        assert fields.last.evaluate('field=>document.activeElement===field')
        page.evaluate("""() => {
          job.materials[0].category='property_clues';
          delete job.materials[0].property_respondents;
          job.execution_property_matches={'0':{respondents:[{name:'被执行人乙',document_number:'B1'},{name:'被执行人丙',document_number:'B2'}],verified:false}};
          render();
        }""")
        assert owner.get_by_text('已从材料识别').is_visible()
        assert owner.get_by_text('被执行人丙', exact=False).first.is_visible()
        assert owner.locator('input[value="B2"]').is_hidden()
        assert page.evaluate('currentMaterials()[0].property_respondents === undefined')
        owner.get_by_text('调整关联').click()
        assert owner.locator('input[value="B1"]').is_checked()
        assert owner.locator('input[value="B2"]').is_checked()
        owner.locator('input[value="B1"]').uncheck()
        assert page.evaluate('currentMaterials()[0].property_respondents') == ['B2']
        page.locator('[data-execution-slot="0"]').select_option('执行依据文书')
        assert not owner.is_visible()
        state['execution_steps'].clear()
        page.locator('#executionStartBtn').click()
        phone_dialog = page.locator('#opponentPhoneDialog')
        phone_dialog.wait_for()
        assert '被执行人乙' in phone_dialog.inner_text() and '被执行人丙' in phone_dialog.inner_text()
        assert page.locator('#opponentPhoneApprove').is_disabled()
        phone_dialog.get_by_text('返回填写').click()
        page.wait_for_function("document.activeElement?.dataset.partyKey==='mobile'")
        assert not state['execution_steps']
        phones = page.locator('[data-party-role="defendants"] [data-party-key="mobile"]')
        phones.nth(0).fill('13800000006')
        phones.nth(1).fill('13800000005')
        state['check_execution_basis'] = True
        for attempt in range(2):
            with page.expect_response(lambda response: response.url.endswith('/execution-save')):
                page.locator('#executionStartBtn').click()
            page.wait_for_function("!executionStarting && document.activeElement?.id === 'execBasisType'")
            assert state['execution_steps'] == ['save'] * (attempt + 1)
        assert page.locator('#executionPreflight').get_by_role('button', name='请补充执行依据类别').is_visible()
        assert page.locator('#execBasisType').get_attribute('aria-invalid') == 'true'
        assert page.locator('#screen').get_by_text('请补充执行依据类别').is_visible()
        page.evaluate('setAiButtonBusy(true); render({preserveReview:true})')
        assert page.locator('#executionPreflight').is_hidden()
        assert page.locator('#screen').get_by_text('识别完成后显示核对结果。').is_visible()
        page.evaluate('setAiButtonBusy(false); render()')
        assert page.locator('#executionPreflight').is_visible()
        page.get_by_role('navigation', name='核对分区').get_by_role('button', name='请求与标的').click()
        assert page.locator('#executionClaims h3').evaluate('el => document.activeElement === el')
        page.locator('#execBasisType').fill('民商')
        assert page.locator('#execBasisType').get_attribute('aria-invalid') is None
        state['recheck_execution_basis'] = True
        state['execution_steps'].clear()
        page.locator('#executionStartBtn').click()
        page.wait_for_function("!executionStarting && document.activeElement?.id === 'execBasisNumber'")
        assert state['execution_steps'] == ['save', 'run']
        assert page.locator('#executionPreflight').get_by_role('button', name='请补充原审案号').is_visible()
        assert page.locator('[data-execution-slot="0"]').input_value() == '执行依据文书'
        page.locator('#execBasisNumber').fill('（2025）示01民初1号')
        state['recheck_execution_basis'] = False
        page.evaluate("""() => {
            job.facts={...job.facts,...executionFacts()};
            job.materials=currentMaterials();
            job.facts.applicants[0].legal_representative={
                name:'示例负责人', document_type:'香港永久性居民身份证', document_number:'Z000000(0)',
                document_candidates:[{document_type:'港澳居民来往内地通行证',document_number:'H00000000'}]};
            render();
        }""")
        alternative = applicant.get_by_text('法定代表人的其他已识别证件（1 张）')
        alternative.click()
        assert applicant.get_by_text('港澳居民来往内地通行证 · H00000000').is_visible()
        representative_name = applicant.locator('[data-party-key="legal_representative.name"]')
        representative_name.fill('另一名示例负责人')
        assert page.evaluate('executionFacts().applicants[0].legal_representative.document_candidates') == []
        representative_name.fill('示例负责人')
        applicant.locator('[data-backup-type]').fill('护照')
        page.locator('#confirmBtn').click()
        assert applicant.locator('[data-backup-number]').evaluate('el => document.activeElement === el')
        applicant.locator('[data-backup-number]').fill('EXAMPLE000')
        assert {'document_type': '护照', 'document_number': 'EXAMPLE000'} in page.evaluate(
            'executionFacts().applicants[0].legal_representative.document_candidates')
        applicant.locator('[data-backup-type]').fill('')
        applicant.locator('[data-backup-number]').fill('')
        state['identity_match_failed'] = True
        page.locator('#executionStartBtn').click()
        page.wait_for_function("!executionStarting && document.activeElement?.dataset.partyKey === 'legal_representative.document_type'")
        assert page.locator('#screen').get_by_text('申请执行人 1 法定代表人的证件未匹配官网选项').is_visible()
        assert state['execution_save']['facts']['applicants'][0]['legal_representative']['document_candidates'] == [
            {'document_type': '港澳居民来往内地通行证', 'document_number': 'H00000000'}]
        state['identity_match_failed'] = False
        page.evaluate("""() => {
          window.__originalFetch = window.fetch;
          window.fetch = (url, options) => String(url).endsWith('/execution-run') && options?.method !== 'POST'
            ? new Promise((resolve, reject) => window.__releaseRun = () => window.__originalFetch(url, options).then(resolve, reject))
            : window.__originalFetch(url, options);
        }""")
        page.locator('#executionStartBtn').click()
        page.wait_for_function("typeof window.__releaseRun === 'function'")
        assert page.locator('#apiExecutionPanel.api-running').count() == 1
        beam = page.locator('#apiExecutionPanel .draft-beam rect').first
        assert beam.evaluate("el => getComputedStyle(el).animationName") == "filing-beam"
        page.emulate_media(reduced_motion='reduce')
        assert beam.evaluate("el => getComputedStyle(el).animationName") == 'none'
        page.emulate_media(reduced_motion='no-preference')
        page.evaluate('ApexLifecycle.setLocalActive(false)')
        assert beam.evaluate("el => getComputedStyle(el).animationPlayState") == 'paused'
        page.evaluate('ApexLifecycle.setLocalActive(true)')
        assert beam.evaluate("el => getComputedStyle(el).animationPlayState") == 'running'
        display = page.context.new_cdp_session(page)
        display.send('Emulation.setEmulatedMedia', {'features': [
            {'name': 'prefers-reduced-transparency', 'value': 'reduce'},
        ]})
        assert page.evaluate("matchMedia('(prefers-reduced-transparency: reduce)').matches")
        assert page.locator('.head, .steps').evaluate_all(
            "nodes => nodes.every(node => ['none', 'blur(0px)'].includes(getComputedStyle(node).backdropFilter))"
        )
        display.send('Emulation.setEmulatedMedia', {'features': []})
        display.detach()
        state['payment_confirmation'] = True
        page.evaluate('window.fetch = window.__originalFetch; window.__releaseRun()')
        page.wait_for_function("document.querySelector('#screen').textContent.includes('草稿已写入')")
        assert page.locator('#apiExecutionPanel.api-running').count() == 0
        assert page.locator('#screen').get_by_text('示例无栏位.pdf', exact=False).count() == 0
        assert page.locator('#execPaymentBank').input_value() == '示例银行股份有限公司测试支行'
        assert applicant.get_by_text('官网已回读 · 港澳居民来往内地通行证（备用证件）').is_visible()
        assert state['execution_start']['expected_revision'] == 'rev2'
        assert state['execution_save']['materials'][0]['official_slot'] == '执行依据文书'
        assert page.locator('#goSubmitBtn').is_visible()
        page.locator('#checkModal').get_by_text('申请执行人 1 缺少联系电话').wait_for()
        assert state['execution_steps'][-3:] == ['save', 'run', 'check']
        assert state['execution_save']['facts']['payment_account']['confirmed'] is False
        payment_card = page.locator('#checkModal .payment-confirmation-card')
        payment_approve = page.locator('#execPaymentApprove')
        assert payment_card.get_by_text('000000123456', exact=True).is_visible()
        assert payment_card.get_by_text('示例银行股份有限公司测试支行', exact=True).is_visible()
        assert payment_confirm.is_visible() and not payment_confirm.is_checked()
        assert payment_approve.is_disabled()
        check_box = payment_confirm.bounding_box()
        check_text = payment_confirm.locator('xpath=following-sibling::span').bounding_box()
        assert 12 <= check_box['width'] <= 20 and 12 <= check_box['height'] <= 20
        assert abs(check_box['y'] - check_text['y']) < 5 and check_text['x'] > check_box['x']
        state['execution_steps'].clear()
        page.locator('#execPaymentDefer').click()
        assert page.locator('#checkModal').is_hidden() and state['execution_steps'] == []
        page.locator('#executionCheckBtn').click()
        page.locator('#execPaymentEdit').click()
        assert page.locator('#execPaymentHolder').evaluate('el => el === document.activeElement')
        assert state['execution_steps'] == ['check']
        page.locator('#executionCheckBtn').click()
        payment_confirm.check()
        state['execution_steps'].clear()
        page.evaluate("document.querySelector('#execPaymentBank').value = '另一家示例银行'")
        payment_approve.click()
        assert page.locator('#checkModal').is_hidden() and state['execution_steps'] == []
        assert page.locator('#toast').get_by_text('收款账户或任务已变更，请更新草稿后重新核对').is_visible()
        page.locator('#execPaymentBank').fill('示例银行股份有限公司测试支行')
        assert page.locator('#executionCheckBtn').is_hidden()
        assert page.locator('#executionStartBtn').inner_text() == '更新草稿并复核'
        page.locator('#executionStartBtn').click()
        payment_confirm.wait_for()
        assert state['execution_steps'] == ['save', 'run', 'check']
        assert not payment_confirm.is_checked()
        payment_confirm.check()
        state['execution_steps'].clear()
        payment_approve.click()
        page.locator('#checkModal').get_by_text('申请执行人 1 缺少联系电话').wait_for()
        assert state['execution_steps'] == ['save', 'run', 'check']
        assert state['execution_save']['expected_revision'] == 'rev3'
        assert state['execution_save']['facts']['execution_run']['draft_id'] == 'draft-test'
        assert state['execution_save']['facts']['payment_account']['confirmed'] is True
        assert payment_card.count() == 0
        state.pop('payment_confirmation')
        assert page.locator('#checkModal').get_by_text('（2026）示民终2号').is_hidden()
        page.get_by_text('官网回读详情', exact=True).click()
        assert page.locator('#checkModal').get_by_text('（2026）示民终2号').is_visible()
        assert page.locator('#checkModal').get_by_text('示例申请人与示例被执行人首次执行一案').is_visible()
        assert page.locator('#checkModal').get_by_text('官网尚未关联申请执行人').count() == 0
        assert page.locator('#checkModal').get_by_text('官网尚未登记').count() == 0
        assert page.locator('#checkModal').get_by_text('2 份待补写 · 1 份待人工处理', exact=False).is_visible()
        assert page.locator('#checkModal').get_by_text('1 份，官网没有对应栏位', exact=True).is_visible()
        assert page.locator('#checkModal [aria-label="待处理事项"]').get_by_text('已跳过的材料').count() == 0
        long_cards = page.locator('#checkModal .check-long')
        assert long_cards.count() == 2
        assert long_cards.evaluate_all("(cards)=>cards.every(c=>c.offsetHeight===148 && c.querySelector('strong').scrollHeight>c.querySelector('strong').clientHeight)")
        text_region=page.get_by_role('region', name='执行理由')
        text_region.focus()
        text_region.press('End')
        page.wait_for_function("document.querySelector('[aria-label=执行理由]').scrollTop>0")
        page.get_by_role('button', name='填写联系电话').click()
        assert page.locator('#checkModal').is_hidden()
        assert page.locator('[data-party-role="plaintiffs"] [data-party-key="mobile"]').evaluate("el=>el===document.activeElement")
        page.locator('#executionCheckBtn').click()
        page.get_by_role('button', name='补齐送达信息').click()
        assert page.locator('#serviceAddress').evaluate("el=>el===document.activeElement")
        page.locator('[data-execution-slot="0"]').select_option('被申请人财产线索')
        assert page.locator('#executionCheckBtn').is_hidden()
        page.locator('#executionStartBtn').click()
        page.get_by_role('button', name='核对财产线索').click()
        assert owner.locator('input').first.evaluate("el=>el===document.activeElement")
        page.locator('#executionCheckBtn').click()
        page.get_by_role('button', name='核对收款账户').click()
        assert page.locator('#execPaymentHolder').evaluate("el=>el===document.activeElement")
        assert_filing_layout(page)
        state["payment_field"] = "bank_name"
        page.locator('#executionCheckBtn').click()
        page.get_by_role('button', name='核对收款账户').click()
        assert page.locator('#execPaymentBank').evaluate("el=>el===document.activeElement")
        state.pop("payment_field")
        page.locator('#executionCheckBtn').click()
        page.locator('#checkModal').get_by_role('button', name='关闭').click()
        auto = page.get_by_role('button', name='重新识别并更新官网草稿')
        state['execution_steps'].clear()
        state['fail_execution_ai'] = True
        auto.click()
        page.wait_for_function("!aiRunning && document.querySelector('#toast').textContent.includes('示例识别失败')")
        assert state['execution_steps'] == ['scan', 'recognize']
        assert page.locator('#checkModal').is_hidden()
        page.locator('#execCourt').fill('')
        prior_basis_number = page.locator('#execBasisNumber').input_value()
        state['execution_progress'] = {
            'stage': 'materials', 'completed': 2, 'total': 5,
            'preview_revision': 'outdated-preview',
            'preview': {'court_name': '从原文先读出的示例法院', 'basis_number': '不覆盖已经核对的案号'},
        }
        page.evaluate('''async () => {
          aiPollJobId=job.id; aiPollBefore=job.ai?.updated_at||''; aiFinishPromise=null;
          setAiButtonBusy(true);
          await pollAiCompletion();
        }''')
        assert page.locator('#aiProgressStage').inner_text() == '正在读取材料'
        assert page.locator('#aiProgressPercent').inner_text() == '2 / 5 份'
        assert page.locator('#execCourt').input_value() == ''
        assert page.locator('#execCourt[data-followed-field]').count() == 0
        review = page.locator('#review')
        review.evaluate("el => el.scrollTo({top:el.scrollHeight,behavior:'instant'})")
        before_preview_scroll = review.evaluate('el => el.scrollTop')
        field_in_review = """() => {
          const target=document.querySelector('#execCourt');
          const field=target.getBoundingClientRect();
          const viewport=document.querySelector('#review').getBoundingClientRect();
          return field.top >= viewport.top && field.bottom <= viewport.bottom;
        }"""
        assert before_preview_scroll > 0 and not page.evaluate(field_in_review)
        page.locator('#jobSearch').evaluate('input => input.focus({preventScroll:true})')
        other_panes = page.evaluate(pane_positions)
        state['execution_progress']['preview_revision'] = page.evaluate('job.revision')
        page.evaluate('pollAiCompletion()')
        page.wait_for_function(field_in_review)
        assert page.locator('#execCourt[data-followed-field]').count() == 1
        assert review.evaluate('el => el.scrollTop') < before_preview_scroll
        assert page.evaluate(pane_positions) == other_panes
        assert page.locator('#jobSearch').evaluate('input => input === document.activeElement')
        assert page.locator('#execCourt').input_value() == '从原文先读出的示例法院'
        assert page.locator('#execBasisNumber').input_value() == prior_basis_number
        assert page.evaluate('aiRunning && !aiFinishPromise')
        state['execution_progress']['preview'] = {}
        page.evaluate('pollAiCompletion()')
        assert page.locator('#execCourt').input_value() == ''
        page.evaluate('stopAiPolling(); setAiButtonBusy(false); render()')
        state.pop('execution_progress')
        state['fail_execution_ai'] = False
        state['execution_steps'].clear()
        auto.click()
        page.locator('#checkModal').get_by_text('申请执行人 1 缺少联系电话').wait_for()
        assert state['execution_steps'] == ['scan', 'recognize', 'save', 'run', 'check']
        assert state['execution_save']['expected_revision'] == 'rev5'
        assert state['execution_save']['facts']['execution_run']['draft_id'] == 'draft-test'
        account = state['execution_save']['facts']['payment_account']
        assert account['source_verified'] is True and account['confirmed'] is False
        page.locator('#checkModal').get_by_role('button', name='关闭').click()
        state['clean_readback'] = True
        page.evaluate('openExecutionOfficialCheck({automatic:true})')
        assert page.locator('#checkModal').is_hidden()
        assert page.locator('#jobStatus').inner_text() == '待最终提交'
        state.pop('clean_readback')
        assert page.locator('#execPaymentVerification').is_visible()
        assert page.locator('#execPaymentConfirmed').is_hidden()
        assert page.locator('#execBasisType').locator('xpath=..').get_by_text('类别依据来自《示例民事判决书.pdf》').is_visible()
        assert page.locator('#execReasonSource').inner_text() == '事实与理由来自《强制执行申请书.pdf》'
        page.locator('.execution-recognition-notes summary').click()
        assert page.locator('.execution-recognition-notes').get_by_text('尚需核对或补充：执行请求').is_visible()
        assert page.locator('.execution-recognition-notes').get_by_text('留空待核对', exact=False).count() == 0
        page.locator('#execPaymentBank').fill('示例银行另一支行')
        assert page.locator('#execPaymentVerification').is_hidden()
        assert page.locator('#execPaymentConfirmed').is_hidden()
        assert not page.evaluate("executionFacts().payment_account.source_verified")
        assert page.locator('#jobStatus').inner_text() == '本地有修改'
        assert page.locator('#executionCheckBtn').is_hidden()
        assert page.locator('#screen .api-state').inner_text() != '已核验'
        page.evaluate('saved => applyView({job: saved, folderPath: saved.folder_path})', state['execution_result'])
        state['payment_source_warning'] = '「示例扫描收款资料.pdf」未能读出完整账号'
        page.evaluate('''message=>{
          job.facts.payment_account = {};
          job.facts.payment_account_source_issue = {reason:'unreadable_source',message};
          job.materials.push({name:'示例扫描收款资料.pdf',path:'/anonymous/账户.pdf',category:'payment_account_source',selected:true,readable:true});
          render();
        }''', state['payment_source_warning'])
        assert page.locator('#execPaymentSourceIssue').inner_text() == state['payment_source_warning']
        assert page.locator('#executionCheckBtn').is_visible(), page.evaluate('[filingKind,job.id,job.localEdits,job.facts.execution_run,document.querySelector("#jobStatus").innerText]')
        page.locator('#executionCheckBtn').click()
        page.locator('#checkModal').get_by_text(state['payment_source_warning']).wait_for()
        state['execution_steps'].clear()
        page.locator('#checkModal').get_by_role('button', name='重新识别收款资料').click()
        page.wait_for_function("!aiRunning && document.querySelector('#execPaymentNumber').value==='000000123456'")
        assert state['execution_steps'] == ['save', 'payment-recognize']
        assert page.locator('#checkModal').is_hidden()
        assert page.locator('#execPaymentSourceIssue').count() == 0
        assert page.locator('#execPaymentAccount').get_by_text('账户资料来源 示例扫描收款资料.pdf').is_visible()
        state.pop('payment_source_warning')
        state["payment_official"] = True
        page.locator('#executionCheckBtn').click()
        page.locator('#checkModal').get_by_role('button', name='打开官网立案入口').click()
        page.locator('#courtCanvas.show').wait_for()
        assert state["opened_execution_portal"] is True
        assert page.locator('#checkModal').is_hidden()
        page.get_by_role('button', name='收起画面').click()
        page.locator('#filingCivil').click()
        assert page.locator('#caseName').input_value() == '原案件名'
        assert page.locator('#filingCivil').get_attribute('aria-current') == 'true'
        assert page.locator('.main.filing-workspace').is_visible()
        navigation = page.get_by_role('navigation', name='核对分区')
        assert navigation.get_by_role('button', name='执行依据').is_hidden()
        assert navigation.get_by_role('button', name='案件信息').is_visible()
        assert page.locator('#civilJumpCheck').inner_text().startswith('待核对 ')
        page.locator('#civilJumpCheck').click()
        assert page.locator('#civilConfirm').evaluate('section => section.contains(document.activeElement)')
        assert_filing_layout(page)
        for width in (1440, 1190, 1024, 900, 775):
            page.set_viewport_size({"width": width, "height": 768})
            for dark in (False, True):
                page.evaluate("""dark => [document.documentElement, document.body].forEach(
                    element => element.classList.toggle('dark-mode', dark))""", dark)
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
        assert defendants.nth(0).locator('[data-party-key="legal_representative.mobile"]').input_value() == ""
        assert defendants.nth(1).locator('[data-party-key="legal_representative.mobile"]').input_value() == "13800000002"
        assert third.locator('[data-party-key="legal_representative.mobile"]').input_value() == ""
        assert third.locator('[data-part-legal-rep-phone] option').count() == 2
        facts = page.evaluate('editedFacts()')
        assert facts['party_details']['defendants'][0]['legal_representative']['mobile'] == ''
        assert facts['party_details']['third_parties'][0]['legal_representative']['mobile'] == ''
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
