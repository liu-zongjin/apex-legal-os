"""Standalone Playwright tests for the local workbench. All HTTP is intercepted."""
import json
import os
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright


FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
HOST = "filing.test"


def sample_job(execution):
    source = "/演示案件/" + ("申请执行材料" if execution else "网上立案")
    parties = [
        {"name": name, "identity_type": "legal_entity", "document_type": "统一社会信用代码",
         "document_number": "TEST-ORG-" + str(index), "nationality": "中国",
         "address": "示例市清河路示例园区", "legal_representative": {"name": "示例代表" + str(index)}}
        for index, name in enumerate(("云舟设计有限公司", "松屿实业有限公司") if execution
                                     else ("星桥科技有限公司", "澄海商贸有限公司"))]
    agent = {"name": "示例律师", "document_type": "居民身份证", "document_number": "EXAMPLE-001",
             "practice_number": "EXAMPLE-LAW", "law_firm": "示例律师事务所", "mobile": "13800000001"}
    facts = dict(filing_kind="execution" if execution else "civil", representation_mode="lawyer_agent",
                 court_name="示例市清河区人民法院", agents=[agent], agent=agent, applicant_role="代理人")
    documents = [("identity", "主体证明"), ("evidence", "证据目录及证据"),
                 ("authority", "授权委托书"), ("lawyer_certificate", "示例律师执业证")]
    if execution:
        facts.update(case_name="云舟设计有限公司与松屿实业有限公司首次执行一案",
                     applicants=parties[:1], respondents=parties[1:], basis_type="民商",
                     basis_number="（2026）示0101民初1024号", basis_issuer="示例市清河区人民法院",
                     basis_document_number="（2026）示0101民初1024号", target_types="金钱给付",
                     monetary_amount="268000", request="一、请求强制被执行人向申请执行人支付设计服务费 268,000 元。\n二、请求被执行人承担本案执行费用。",
                     execution_reason="申请执行人与被执行人之间的设计合同纠纷，示例市清河区人民法院已作出生效判决。"
                                      "履行期限届满，被执行人仍未履行判决确定的付款义务，现申请执行。",
                     execution_run={"draft_id": "DEMO-2026-001024", "phase": "complete"})
        documents += [("execution_application", "执行申请书"), ("enforcement_basis", "民事判决书"),
                      ("effectiveness_proof", "生效证明"), ("service_address", "送达地址确认书")]
    else:
        facts.update(case_name="星桥科技有限公司与澄海商贸有限公司买卖合同纠纷一案",
                     plaintiffs=[parties[0]["name"]], defendants=[parties[1]["name"]],
                     party_details={"plaintiffs": parties[:1], "defendants": parties[1:]},
                     cause="买卖合同纠纷", claim_amount="128000",
                     lawsuit_request="一、请求判令被告向原告支付货款 128,000 元。\n二、本案诉讼费用由被告承担。",
                     facts_reason="双方签署采购合同，原告依约完成交付。被告签收货物后未按期结清货款。")
        documents += [("complaint", "民事起诉状")]
    return dict(id=2 if execution else 1, folder_name=source.rsplit("/", 1)[1], folder_path=source,
                revision="v1", facts=facts, status="execution_complete" if execution else "review_ready",
                ai=dict(updated_at="2026-12-12T09:30:00", documents=[label for _, label in documents]),
                materials=[dict(name=label + ".pdf", label=label, path=source + "/" + label + ".pdf",
                                category=category, selected=True, readable=True, destination=label)
                           for category, label in documents],
                updated_at="2026-12-12T09:30:00", warnings=[],
                events=[dict(message=msg, created_at="2026-12-12T09:30:%02d" % (40 - index * 5))
                        for index, msg in enumerate((["官网草稿已写入", "已核对代理信息和送达地址", "已写入执行依据"]
                                                     if execution else []) + ["材料识别完成", "已扫描文件夹"])])


def check_viewport(page, width, height, dark=False, preview=""):
    page.set_viewport_size(dict(width=width, height=height))
    page.evaluate("""dark => {
      for (const el of [document.documentElement,document.body]) el.classList.toggle('dark-mode',dark);
      return document.fonts.ready.then(() => new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r(true)))));
    }""", dark)
    screenshots = os.environ.get("STELLA_FILING_PREVIEWS")
    if screenshots and preview:
        path = Path(screenshots) / (preview + ".png")
        path.parent.mkdir(parents=True, exist_ok=True)
        page.mouse.move(1, 1)
        page.screenshot(path=str(path), animations="disabled")
    overflow = page.evaluate("""() => {
      const elements = [document.documentElement,...document.querySelectorAll(
        '.head,.workspace,.side,.main,.main-head,.main-actions,#review,#apiExecutionPanel,#draftContents,.form-section,.steps,.party-card')];
      return elements.filter(el=>el.clientWidth && el.scrollWidth > el.clientWidth + 2)
          .map(el=>[el.id||el.className,el.scrollWidth,el.clientWidth]);
    }""")
    assert not overflow, (width, height, preview, overflow)
    assert page.locator(".steps").evaluate("""steps=>{
      const box=steps.getBoundingClientRect();
      return [...steps.querySelectorAll('.step')].every(el=>{
        const text=document.createRange(); text.selectNodeContents(el.lastChild);
        const b=text.getBoundingClientRect();
        return b.left>=box.left-1 && b.right<=box.right+1 && b.bottom<=box.bottom+1;
      });
    }"""), (width, "step clipped")


def check_draft_panel(page, execution):
    page.emulate_media(reduced_motion="no-preference")
    page.evaluate("""execution => {
      window.__savedFiling = {job: structuredClone(job), snapshot: apiExecutionSnapshot};
      const title=execution?'正在核对官网收款账户及签名确认书':'正在核对并补全代理关系';
      if(execution) Object.assign(job.facts.execution_run,{phase:'running',message:title});
      else apiExecutionSnapshot={job_id:job.id, phase:'running',is_running:true,completed_count:5,total_count:7,
          steps:[{id:'api_agent',title:'写入代理人',state:'running', message:title}]};
      job.events=Array.from({length:70},(_,i)=>({created_at:new Date(1797024670000-i*1000).toISOString(),
        message:[title,execution?'官网草稿已附送达地址确认书':'已核对官网当事人信息',
          '已上传所选立案材料','已通过 Token API 写入官网基本信息','已创建官网可编辑草稿'][i%5]}));
      render(); stopApiStatusPolling();
      $('filingHistory').open=true;
    }""", execution)
    panel = page.locator("#apiExecutionPanel.api-running")
    action = page.locator("#executionStartBtn" if execution else "#confirmBtn")
    assert action.is_disabled() and action.inner_text() == "正在写入…"
    assert page.locator('.job-row [aria-current="true"] [data-job-status]').inner_text() == "正在写入官网"
    metrics = page.locator('.job-row [aria-current="true"] small').evaluate("""el=>{
      const time=el.querySelector("time");
      return [el.clientWidth,el.scrollWidth,getComputedStyle(el).display,getComputedStyle(el).containerType,
              getComputedStyle(el).fontSize, time?.offsetWidth,el.querySelector("span").offsetWidth,el.textContent];
    }""")
    assert metrics[1] <= metrics[0]+1, metrics
    assert panel.locator("#screen .api-exec-head strong").inner_text() == "草稿状态"
    assert panel.locator("#screen .api-state.active").inner_text() == "执行中"
    assert panel.locator("#screen .api-exec-summary").inner_text().startswith("正在核对")
    assert panel.locator(".api-progress-track,.api-stage-list,[data-failed-stage]").count() == 0
    assert "Token API" not in panel.inner_text()
    assert panel.locator("#timeline li").count() == 70
    check_viewport(page, 1410, 850, preview=("execution" if execution else "civil") + "-running")
    beam = panel.locator(".draft-beam")
    initial = beam.bounding_box()
    rect = beam.locator("rect").first
    assert rect.evaluate("el=>getComputedStyle(el).animationName") == "filing-beam"
    assert rect.evaluate("""async el=>{
      const frame=()=>new Promise(requestAnimationFrame);
      const offset=()=>getComputedStyle(el).strokeDashoffset;
      const start=offset();
      for(let i=0;i<12;i++){ await frame(); if(offset()!==start)return true; }
      return false;
    }""")
    assert panel.locator("#draftContents").evaluate("el=>{el.scrollTop=400; return el.scrollTop>0}")
    assert beam.bounding_box() == initial
    assert panel.evaluate("el=>!el.scrollTop && el.scrollHeight<=el.clientHeight+1")
    page.emulate_media(reduced_motion="reduce")
    assert rect.evaluate("el=>getComputedStyle(el).animationName") == "none"
    page.evaluate("""() => {
      job=window.__savedFiling.job; apiExecutionSnapshot=window.__savedFiling.snapshot;
      delete window.__savedFiling; $('draftContents').scrollTop=0; render();
    }""")
    assert not beam.is_visible()
    assert page.locator(".draft-beam").is_hidden()


def run():
    jobs = {1: sample_job(False), 2: sample_job(True)}
    calls, errors, confirms = [], [], []
    contact = dict(mobile="13800000001", address="示例市清河路 25 号")
    source = dict(folder_path=jobs[1]["folder_path"], name_matches=True)

    omit_workbench_styles = False
    only_execution = False

    def respond(route):
        req = route.request
        url = urlparse(req.url)
        if url.hostname != HOST:
            errors.append("External URL " + str(url.hostname))
            return route.abort()
        path = url.path
        if path == "/static/styles/automation-filing.css" and omit_workbench_styles:
            return route.fulfill(status=404, body="")
        if not path.startswith("/api/"):
            asset = FRONTEND / ("automation-filing.html" if path == "/" else
                                path[8:] if path.startswith("/static/") else path.lstrip("/"))
            if asset.is_file() and FRONTEND in asset.resolve().parents:
                return route.fulfill(path=str(asset))
            return route.fulfill(status=404, body="")
        name = path.rsplit("/", 1)[-1]
        if req.method != "GET" or name == "official-check":
            calls.append(name)
        civil = jobs[1]
        if name == "jobs":
            if url.query not in ("filing_kind=civil", "filing_kind=execution"):
                errors.append("missing task filter " + url.query)
            # Also exercise clients talking to an older server returning a mixed list.
            result = {"jobs": [jobs[2]] if only_execution else list(jobs.values())}
        elif name == "latest":
            result = {"job": civil if civil["status"] == "api_failed" else None}
        elif name == "status":
            result = {"session_active": True}
        elif name == "postal-addresses":
            assert req.method == "GET"
            result = {"addresses": ["示例省示例市清河路26号A座16层", "示例路1号", "示例路1号"]}
        elif name == "reference-data":
            result = dict(agents=[civil["facts"]["agent"]], default_service_contact=contact,
                          execution_default_service_contact=contact, service_contacts=[contact])
        elif name == "select":
            result = source
        elif name == "scan":
            assert req.post_data_json["filing_kind"] == "civil"
            result = {**civil, "ai": {}, "facts": {"filing_kind": "civil"}}
        elif name == "confirm":
            body = req.post_data_json
            confirms.append(body)
            civil.update(status="confirmed", revision="v2")
            civil["facts"].update(body["facts"])
            result = civil
        elif name == "api-execute":
            missing = not civil["facts"]["party_details"]["defendants"][0].get("mobile")
            assert url.query == "expected_revision=" + civil["revision"] + ("&opponent_phones_confirmed=true" if missing else "")
            civil.update(status="api_service_address_generated", revision="v3",
                         events=[{"stage": "api_agent", "status": "done", "message": "已回读代理关系"}])
            civil["facts"]["api_draft_id"] = "DEMO-2026-00436"
            result = {"ok": True}
        elif name == "execution-status" and civil["status"] == "api_failed":
            result = {"job_id": 1, "phase": "failed", "completed_count": 5, "total_count": 7,
                      "steps": [{"id": e["stage"], "state": e["status"], "detail": e.get("detail", {})}
                                for e in reversed(civil["events"])]}
        elif name == "execution-status":
            done = bool(civil["facts"].get("api_draft_id"))
            result = dict(job_id=1, phase="complete" if done else "not_ready", completed_count=7 if done else 0,
                          total_count=7, steps=[dict(title=title, state="done", description="官网已回读")
                                                for title in ("草稿", "基本信息", "当事人", "代理人", "证据", "附件", "送达地址")] if done else [])
        elif name == "official-check":
            result = dict(revision="v3", checked_at="2026-12-12T09:34:00", service_address_generated=True,
                          agent_count=1, expected_agent_count=1, party_count=2, expected_party_count=2,
                          material_count=5, expected_material_count=5, **civil["facts"])
        elif name == "ai-extract" or name == "1":
            result = civil
        elif name == "2":
            result = jobs[2]
        else:
            if req.method != "GET":
                errors.append("unexpected write " + path)
            result = {}
        route.fulfill(content_type="application/json", body=json.dumps(result, ensure_ascii=False))

    with sync_playwright() as playwright:
        executable = os.environ.get("STELLA_TEST_CHROMIUM")
        browser = playwright.chromium.launch(headless=True, **({"executable_path": executable} if executable else {}))
        page = browser.new_page(reduced_motion="reduce", service_workers="block")
        page.set_default_timeout(7000)
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.route("**/*", respond)
        # Even a missing or stale page stylesheet must never grow SVGs to viewport size.
        omit_workbench_styles = True
        page.goto("http://" + HOST + "/")
        page.locator("#jobList .job-row").first.wait_for()
        assert page.locator(".filing-mark").bounding_box()["width"] == 24
        assert page.locator(".folder-art").bounding_box()["width"] <= 110
        assert page.locator(".job-delete svg").first.bounding_box()["height"] == 15
        assert page.locator(".filing-chrome").bounding_box()["height"] < 140
        omit_workbench_styles = False
        page.reload()
        page.locator("#jobList .job-row").first.wait_for()

        def check_list(job_id):
            page.locator(f'#jobList [data-job-status="{job_id}"]').wait_for()
            assert page.locator("#jobList .job-row").count() == 1

        check_list(2)
        # Hold a refresh while switching tabs. Its older response must not replace the civil list.
        page.evaluate("""()=>{
          const original=window.fetch;
          window.fetch=(url,options)=>{
            if(!String(url).endsWith('/jobs?filing_kind=execution'))return original(url,options);
            window.fetch=original;
            return new Promise(resolve=>{window.finishOldList=()=>resolve(new Response('{"jobs":[]}'))});
          };
          window.oldList=refreshJobs();
        }""")
        page.locator("#jobSearch").fill("星桥")
        assert page.locator("#jobList .job-row").count() == 0
        assert "未匹配到" in page.locator("#jobList").inner_text()
        page.locator("#filingCivil").click()
        check_list(1)
        page.evaluate("async()=>{finishOldList();await oldList}")
        check_list(1)
        assert page.locator("#jobSearch").input_value() == ""
        page.locator("#jobSearch").fill("商贸")
        page.locator("#filingExecution").click()
        assert page.locator("#jobSearch").input_value() == "星桥"
        page.locator("#jobSearch").fill("")
        check_list(2)
        page.locator("#filingCivil").click()
        assert page.locator("#jobSearch").input_value() == "商贸"
        page.locator("#jobSearch").fill("")
        check_list(1)
        only_execution = True
        page.evaluate("refreshJobs()")
        assert page.locator("#jobList").inner_text() == "暂无一审民商事诉讼任务"
        only_execution = False
        page.evaluate("refreshJobs()")
        check_list(1)
        assert page.locator(".filing-mark").evaluate("el=>getComputedStyle(el).fill==='none'")
        assert page.locator(".filing-chrome").bounding_box()["height"] < 85
        check_viewport(page, 1410, 850, preview="start")
        page.locator("#filingExecution").click()
        check_list(2)
        page.locator("#jobList .job-row").locator("button").first.click()
        page.locator("#execAmount").wait_for()
        page.evaluate("""() => {
          job.facts.execution_reason_source={document:'示例执行申请书.pdf',read_method:'kimi'};
          render();
        }""")
        assert "Kimi 转录" in page.locator("#execReasonSource").inner_text()
        page.evaluate("delete job.facts.execution_reason_source; render()")
        if not page.locator("#filingHistory").evaluate("el=>el.open"):
            page.locator("#filingHistory summary").click()
        check_viewport(page, 1410, 850, preview="execution")
        check_draft_panel(page, True)
        check_viewport(page, 1280, 800, True, "execution-dark")
        assert page.locator(".filing-heading h1").evaluate(
            "el=>getComputedStyle(el).color===getComputedStyle(document.querySelector('#filingApiTitle')).color")
        check_viewport(page, 1024, 768, preview="compact")
        check_viewport(page, 390, 844, preview="small")
        assert page.locator("#filingRail").is_hidden()
        page.locator("#toggleRail").click()
        assert page.locator("#chooseFolderBtn").is_visible()
        page.locator("#toggleRail").click()
        check_viewport(page, 320, 640)
        check_viewport(page, 1410, 850)
        page.locator("#execAmount").fill("243001")
        assert page.locator("#executionCheckBtn").is_hidden()
        source["folder_path"] = "/演示案件/另案材料"
        page.locator("#chooseFolderBtn").click()
        page.locator("#emptyActions").wait_for()
        assert page.locator("#execAmount").count() == 0
        assert page.locator("#executionStartBtn").is_hidden() and page.locator("#goSubmitBtn").is_hidden()
        page.locator("#jobList .job-row").locator("button").first.click()
        assert page.locator("#execAmount").input_value() == "243001"
        page.locator("#filingCivil").click()
        check_list(1)
        page.locator("#jobList .job-row").first.locator("button").first.click()
        page.locator("#caseName").wait_for()
        page.evaluate("""()=>{
          window.restoreFiling={facts:structuredClone(job.facts), ai:job.ai, refs:referenceData};
          job.ai={...job.ai,model:'Codex',review_notes:['file_id 2 核对 claim_amount']};
          job.warnings=job.ai.review_notes;
          const a=job.facts.agents[0], p=job.facts.party_details.defendants[0];
          referenceData={...referenceData,agents:[{...a,document_number:'990000199001010050'}],
            opponents:[{...p,mobile:a.mobile,nationality:'中国'}]};
          delete a.document_number;delete a.document_type;
          p.nationality='汉族';p.address='本案最新地址';
          render();
        }""")
        assert page.locator("#agentDocumentNumber").input_value()=="990000199001010050"
        assert page.locator("#agentDocumentType").input_value()=="居民身份证"
        assert "律师档案" in page.locator("#localFilingSources").inner_text()
        page.evaluate("job.ai.model='Kimi'; render()")
        assert "Kimi 回填" in page.locator("#reviewSubtitle").inner_text()
        assert page.locator("#scanBtn").is_hidden()
        assert "律师档案" in page.locator("#localFilingSources").inner_text()
        page.evaluate("job.ai.model='Codex'; render()")
        page.evaluate("job.ai.defaulted_case_name=true; render()")
        assert "当事人全称和案由生成" in page.locator("#localFilingSources").inner_text()
        rep_number = page.locator('[data-party-role="plaintiffs"] [data-party-key="legal_representative.document_number"]')
        assert not rep_number.input_value() and "可留空" in rep_number.get_attribute("placeholder")
        original_title = page.locator("#caseName").input_value()
        page.locator("#caseName").fill("1")
        rep_number.fill("13800000001")
        page.locator("#confirmBtn").click()
        assert "仅填数字" in page.locator("#civilIssues").inner_text()
        assert "身份证号码疑似手机号" in page.locator("#civilIssues").inner_text()
        assert not confirms and rep_number.get_attribute("aria-invalid")=="true"
        page.locator("#caseName").fill(original_title)
        rep_number.fill("")
        assert not rep_number.get_attribute("aria-invalid")
        page.evaluate("delete job.ai.defaulted_case_name; delete job.localEdits; render()")
        assert "材料 2 核对 诉请标的额" in page.locator("#civilMaterials").inner_text()
        party = page.evaluate("editedFacts().party_details.defendants[0]")
        assert party["address"]=="本案最新地址" and party["nationality"]=="中国" and not party["mobile"]
        assert not page.evaluate("job.facts.agents[0].document_number")
        phone_dialog = page.locator("#opponentPhoneDialog")
        consent = page.locator("#opponentPhoneConsent")
        approve = page.locator("#opponentPhoneApprove")
        opponent = page.locator('[data-party-role="defendants"] [data-party-key="mobile"]')
        opponent.fill("13800000001")
        page.locator("#confirmBtn").click()
        phone_dialog.wait_for()
        assert "与代理人或预置号码相同" in phone_dialog.inner_text()
        consent.check()
        page.keyboard.press("Escape")
        phone_dialog.wait_for(state="hidden")
        assert not confirms
        opponent.fill("")
        page.evaluate("""()=>{
          referenceData.agents.push({...referenceData.agents[0]});
          referenceData.opponents[0].document_number='OTHER';
          render();
        }""")
        assert not page.locator("#agentDocumentNumber").input_value()
        assert '民族' in page.locator("#civilIssues").inner_text()
        page.evaluate("""()=>{
          referenceData.agents.pop();
          job.facts.agents[0].document_number='人工核对值'; render();
        }""")
        assert page.locator("#agentDocumentNumber").input_value()=="人工核对值"
        page.evaluate("""()=>{
          job.facts=restoreFiling.facts;job.ai=restoreFiling.ai;job.warnings=[];
          referenceData=restoreFiling.refs;render();
        }""")
        assert page.locator("#serviceMobile").input_value() == contact["mobile"]
        assert page.locator("#serviceAddress").input_value() == contact["address"]
        page.evaluate("""()=>{
          job.facts.service_contact={mobile:'13800000001',email:'fixture@example.org'};
          referenceData.default_service_contact=null;
          referenceData.service_contacts.push({mobile:'13800000002',address:'另一处送达地址'});
          render();
        }""")
        assert page.locator("#serviceAddress").input_value() == contact["address"]
        assert page.evaluate("matchedServiceContact({address:'未知地址'})") is None
        assert page.evaluate("editedFacts().service_contact.email") == "fixture@example.org"
        page.evaluate("""()=>{
          referenceData.service_contacts.push({mobile:'13800000001',address:'另一处送达地址'});
          render();
        }""")
        assert page.locator("#serviceAddress").input_value() == ""
        page.evaluate("""()=>{
          referenceData.service_contacts.splice(1);
          referenceData.default_service_contact=referenceData.service_contacts[0];
          delete job.facts.service_contact;render();
        }""")
        check_viewport(page, 1410, 850, preview="civil")
        check_viewport(page, 390, 844, True, "civil-small")
        check_viewport(page, 1410, 850)
        assert page.evaluate("civilIssues().map(i=>i.message)") == []
        rep = page.locator('[data-party-role="plaintiffs"] [data-party-key="legal_representative.mobile"]')
        assert rep.input_value() == '13800000001'
        assert page.evaluate("editedFacts().party_details.plaintiffs[0].legal_representative.mobile") == ""
        rep.fill("13800000009")
        page.locator("#agentMobile").fill("13800000008")
        assert rep.input_value() == "13800000009"
        assert page.locator('[data-party-role="defendants"] [data-party-key="legal_representative.mobile"]').input_value() == ""
        page.evaluate("render()")
        # Informational recognition notes must not interrupt automatic drafting.
        jobs[1]["ai"].update(source_issues=["非关键附件未纳入识别"], blocking_issues=[])
        jobs[1]["facts"]["cause_decision"] = {"needs_review": True, "source": "document_party_capacity",
                                             "basis": "从文书中的当事人身份识别"}
        page.locator("#newTaskBtn").click()
        check_list(1)
        source["folder_path"] = jobs[1]["folder_path"]
        page.locator("#emptyActions #chooseFolderBtn").click()
        page.locator("#emptyActions #executionAutoBtn").wait_for()
        calls.clear()
        page.emulate_media(reduced_motion="no-preference")
        page.evaluate("""()=>{
          const review=$('review');
          window.fillTrace=[];
          window.fillObserver=new MutationObserver(()=>{
            const input=review.querySelector('[data-followed-field]');
            if(!input||!aiRunning)return;
            const rect=input.getBoundingClientRect(),box=review.getBoundingClientRect();
            const top=input.closest('label').getBoundingClientRect().top;
            fillTrace.push({field:input.id||input.dataset.partyKey,
              party:input.closest('[data-party-role]')?.dataset.partyRole,
              visible:top>=box.top-1&&rect.bottom<=box.bottom+1,
              label:$('aiProgressField').textContent.includes(filingFieldLabel(input))});
          });
          fillObserver.observe(review,{attributes:true,subtree:true,attributeFilter:['data-followed-field']});
        }""")
        page.locator("#executionAutoBtn").click()
        try:
            page.wait_for_function("() => fillTrace.some(step=>step.party==='plaintiffs')")
            if os.environ.get("STELLA_FILING_PREVIEWS"):
                page.screenshot(path=str(Path(os.environ["STELLA_FILING_PREVIEWS"]) / "civil-fill.png"))
            phone_dialog.wait_for()
            assert calls == ["scan", "ai-extract"]
            assert "澄海商贸有限公司" in phone_dialog.inner_text()
            assert not consent.is_checked() and approve.is_disabled()
            consent.check()
            approve.click()
            page.locator("#checkModal:not([hidden])").wait_for()
        except Exception:
            print(calls, errors, page.locator("#toast").text_content(), page.locator("#screen").inner_text())
            raise
        trace = page.evaluate("() => {fillObserver.disconnect();return fillTrace}")
        assert all(step["visible"] and step["label"] for step in trace), trace
        assert {"courtName", "factsReason", "agentMobile"}.issubset(step["field"] for step in trace), trace
        assert any(step.get("party") == "defendants" for step in trace), trace
        page.emulate_media(reduced_motion="reduce")
        assert calls == ["scan", "ai-extract", "confirm", "api-execute", "official-check"], calls
        assert "由材料推断" in page.locator("#checkModalBody").inner_text()
        assert "请先处理标红项目" not in page.locator("#checkModalBody").inner_text()
        assert confirms[0]["expected_revision"] == "v1" and confirms[0]["automatic"] is True
        assert confirms[0]["facts"]["service_contact"]["address"] == contact["address"]
        page.locator("#checkModal").get_by_role("button", name="关闭").click()
        check_viewport(page, 1410, 850, preview="civil-draft")
        assert page.locator("#confirmBtn").inner_text() == "提交前复核"
        page.locator("#request").fill("更新后的示例请求")
        assert page.locator("#confirmBtn").inner_text() == "更新草稿并复核"
        page.locator("#confirmBtn").click()
        phone_dialog.wait_for()
        assert not consent.is_checked() and approve.is_disabled()
        phone_dialog.get_by_text("返回填写").click()
        page.wait_for_function("document.activeElement?.dataset.partyKey==='mobile'")
        assert len(confirms) == 1
        opponent.fill("13800000006")
        page.locator("#confirmBtn").click()
        page.locator("#checkModal:not([hidden])").wait_for()
        assert confirms[1]["expected_revision"] == "v3" and confirms[1]["automatic"] is False
        assert confirms[1]["facts"]["lawsuit_request"] == "更新后的示例请求"
        page.locator("#checkModal").get_by_role("button", name="关闭").click()
        check_draft_panel(page, False)
        # A genuine conflict belongs in the shared status card, without a generic form jump.
        page.evaluate("""() => {
          apiExecutionSnapshot={job_id:job.id, phase:'failed',completed_count:5,total_count:7,steps:
            API_STEPS.map(([id,title],i)=>({id,title,state:i<5?'done':i===5?'failed':'pending',
            detail:i===5?{error:'官网委托人记录需核对'}:{}}))};
          render();
        }""")
        assert "官网委托人记录需核对" in page.locator("#screen .api-exec-summary").inner_text()
        assert page.locator("#screen .api-state.failed").inner_text() == "已暂停"
        assert page.locator("#screen button,.api-stage-list,.api-progress-track").count() == 0
        page.evaluate("""() => {
          apiExecutionSnapshot.steps[5].state='done';
          apiExecutionSnapshot.steps[6]={id:'api_service_address',state:'failed',detail:{error:'确认页送达地址与官网保存的地址不一致，请先核对官网地址'}};
          render();
        }""")
        before=list(calls)
        page.locator("#screen").get_by_role("button", name="核对官网地址").click()
        dialog=page.locator("#postalDialog")
        pick=dialog.get_by_role("button", name="使用此地址")
        pick.wait_for()
        assert contact["address"] in dialog.inner_text() and "示例省示例市清河路26号A座16层" in dialog.inner_text()
        assert pick.count()==1 and "同址记录" in dialog.inner_text()
        check_viewport(page, 1410, 850, preview="address-choice")
        pick.click()
        assert page.locator("#serviceAddress").input_value()=="示例省示例市清河路26号A座16层"
        assert page.locator("#serviceMobile").input_value()==contact["mobile"]
        assert page.evaluate("job.localEdits") and calls==before
        page.locator("#claimAmount").fill("1.234")
        assert page.evaluate("civilIssues().some(i=>i.field.id==='claimAmount')")
        for value in ("1.234567万元", "12,345.60元","0.01"):
            page.locator("#claimAmount").fill(value)
            assert not page.evaluate("civilIssues().some(i=>i.field.id==='claimAmount')")
            assert page.evaluate("editedFacts().claim_amount")==value
        # Existing 5/7 drafts resume directly. Do not recollect implicit UI
        # defaults or restart the upload step. Opening a task cannot write.
        calls.clear()
        jobs[1]["status"] = "api_failed"
        jobs[1]["events"] = [
            {"stage": "api_agent", "status": "failed", "created_at": "2026-12-12T09:35:50",
             "message": "Token API 分项执行未完成", "detail": {"error": "官网“示例律师”的国别或地区与居民身份证不一致，请核对"}},
            *[{"stage": "api_" + step, "status": "done", "message": text, "created_at": "2026-12-12T09:35:0" + str(5-i)}
              for i, (step, text) in enumerate([("parties", "已核对当事人"), ("ocr", "已识别起诉状"),
                                                ("materials", "已登记所选材料"), ("basic_info", "已保存基本信息"),
                                                ("create_draft", "已创建官网草稿")])]]
        page.reload()
        page.locator("#filingCivil[aria-pressed=true]").wait_for()
        page.locator("#screen").get_by_text("可继续", exact=True).wait_for()
        check_viewport(page, 1410, 850, preview="civil-resume")
        assert not calls
        assert page.locator("#syncAgentBtn").is_hidden()
        assert "无需重填" in page.locator("#screen").inner_text()
        assert page.locator("#confirmBtn").inner_text() == "继续写入草稿"
        page.locator("#confirmBtn").click()
        page.locator("#checkModal:not([hidden])").wait_for()
        assert calls == ["api-execute", "official-check"], calls
        assert len(confirms) == 2
        page.locator("#checkModal").get_by_role("button", name="关闭").click()
        # A multi-plaintiff task must preserve both attorney-to-client and licence ownership.
        multi = sample_job(False)
        first = multi["facts"]["party_details"]["plaintiffs"][0]
        multi["facts"]["party_details"]["plaintiffs"].append({**first, "name": "另一示例公司", "document_number": "TEST-ORG-2"})
        multi["facts"]["agents"][0]["represented_numbers"] = ["TEST-ORG-2"]
        multi["facts"]["agents"].append({**multi["facts"]["agent"], "name": "周甲", "practice_number": "LAW-2",
                                         "document_number": "EXAMPLE-002", "represented_numbers": ["TEST-ORG-0"]})
        multi["materials"].append(dict(name="律师执业证.pdf", path="/example/cert.pdf", category="lawyer_certificate",
                                        label="律师执业证", readable=True, selected=True))
        multi["materials"].append(dict(name="送达地址确认书.pdf", path="/example/address.pdf", category="service_address",
                                        label="送达地址确认书", readable=True, selected=True))
        multi["ai"].update(blocking_issues=["请核对标的额"], differences={"claim_amount": {"label": "标的额", "suggested": "138000"}})
        page.evaluate("""multi=>{
          apiExecutionSnapshot=null; job=multi;
          referenceData.service_contacts=Array.from({length:14},(_,i)=>({mobile:'13800000000',address:'示例路'+i+'号'}));
          render();
        }""", multi)
        assert page.locator("[data-principals]").count() == 2
        assert page.evaluate("readAgents().map(a=>a.represented_numbers)") == [["TEST-ORG-2"], ["TEST-ORG-0"]]
        assert page.evaluate("civilIssues().some(i=>i.message.includes('执业证归属'))")
        page.locator("[data-cert-owner]").get_by_text("周甲").click()
        assert page.evaluate("currentMaterials()[5].assigned_agent") == "周甲"
        page.locator("#serviceMobile").fill("")
        page.locator("#serviceAddress").fill("")
        assert page.evaluate("civilIssues().map(i=>i.message)") == []
        page.locator("#civilDifferences [data-accept]").click()
        assert page.locator("#claimAmount").input_value() == "138000"
        page.locator("#representationMode").press("ArrowDown")
        page.locator("#filingOptions").wait_for()
        page.keyboard.press("Escape")
        assert page.locator("#filingOptions").count() == 0
        page.locator("[data-service-profile]").click()
        page.locator(".filing-choices input").fill("示例路12")
        assert page.locator("#filingOptions [role=option]").count() == 1
        page.keyboard.press("Enter")
        assert page.locator("#serviceAddress").input_value() == "示例路12号"
        assert page.locator("#filingOptions").count() == 0
        check_viewport(page, 1024, 768, True)
        check_viewport(page, 390, 844)
        assert not errors, errors
        browser.close()
    print("PASS: source isolation, draft edits, civil automatic write/readback, defaults and responsive workbench")


if __name__ == "__main__":
    run()
