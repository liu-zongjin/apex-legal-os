"""Opt-in on the WorkBuddy integration fixture, using no client, real account or real case data."""
import os
import json
import subprocess
import sys
import tempfile
from docx import Document
from pathlib import Path
from unittest.mock import patch
from playwright.sync_api import sync_playwright
from tests import workbuddy_tasks_ui as ui
from tests.test_pleadings import sample


def exercise(engine, fixture, origin, launcher):
    assert engine in ("chromium","webkit")
    fixture.headers["Origin"]=origin
    with fixture.app.get_db() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS case_manager_parties (case_id INTEGER,party_group TEXT,name TEXT,role TEXT)")
        conn.execute("INSERT INTO case_manager_parties(case_id,party_group,name,role) VALUES(1,'client','甲公司','原告')")
        conn.execute("UPDATE case_manager_cases SET current_stage='一审' WHERE id=1")
    folder=fixture.app.runtime/"来往材料"
    folder.mkdir()
    for name in ["民事起诉状","一审判决书","庭审笔录"]+["来函%03d"%i for i in range(144)]:
        (folder/(name+".txt")).write_text("匿名测试材料",encoding="utf-8")
    def mcp(tool, **args):
        body=dict(jsonrpc="2.0",id=1,method="tools/call",params=dict(name=tool,arguments=args))
        completed=subprocess.run([sys.executable,"-B",str(fixture.app.pairing.with_name("stdio.py"))],
            input=json.dumps(body)+"\n",text=True,capture_output=True,timeout=12,check=True)
        message=json.loads(completed.stdout)["result"]
        assert not message.get("isError"),message
        return json.loads(message["content"][0]["text"])
    with (sync_playwright() as p, tempfile.TemporaryDirectory() as outside,
          patch('backend.pleading_tasks.catalog') as catalog):
        exe = os.environ.get("STELLA_TEST_BROWSER_PATH") if engine=="webkit" else None
        if exe:
            assert Path(exe).resolve().name=="pw_run.sh"
        browser = getattr(p,engine).launch(headless=True,executable_path=exe)
        page = browser.new_page(viewport={"width":1440,"height":900}, reduced_motion="reduce")
        failures=[]
        page.on("pageerror",lambda error: failures.append(str(error)))
        page.set_default_timeout(6500)
        page.route("**/*",lambda r:r.continue_() if r.request.url.startswith(origin+"/") else r.abort())
        page.route("https://example.invalid/v1/messages",lambda r:r.fulfill(json={"messages":[]}))
        page.route("**/api/case-manager/case-lookup?*",lambda r:r.fulfill(
            json={"items":[{"id":1,"title":"甲公司与乙公司商品房销售合同纠纷","current_stage":"一审"}]}))
        skills=[
            dict(id="builtin",source="WorkBuddy",name="skill-creator",detail=".system/skill-creator"),
            dict(id="native",source="WorkBuddy",name="draft-response",detail="draft-response"),
            dict(id="stella-personal-response",source="Stella",name="draft-response",detail="答辩状起草"),
            dict(id="stella-personal-search",source="Stella",name="law-search",detail="法规检索"),
            dict(id="stella-plugin-docs",source="Stella",name="documents",detail="文档编辑"),
            dict(id="local",source="WorkBuddy",name="notes",detail="notes"),
            dict(id="local2",source="WorkBuddy",name="notes",detail="example/skills/notes"),
        ]
        # Keep the real temporary library so a restored plan can validate its saved sample stamps.
        catalog.return_value={entry["id"]:entry for entry in skills}
        page.add_init_script("Object.defineProperty(navigator,'clipboard',{value:{writeText: async t=>window.copied=t}})")
        page.goto(origin+"/")
        app=page.frame_locator("iframe.workbuddy-frame")
        el=app.locator
        def capture(name):
            if os.getenv("STELLA_UI_CAPTURE"):
                page.screenshot(path=str(Path(os.environ["STELLA_UI_CAPTURE"])/("draft-"+engine+"-"+name+".png")))
        def check_editor():
            prompt=el("#wb-request").bounding_box()
            panel=el(".pl-heading").bounding_box()
            for control in ("#wb-attach","#wb-relate","#wb-models","#wb-send"):
                box=el(".wb-request-line "+control).bounding_box()
                assert box and prompt["y"]+prompt["height"]<=box["y"]<panel["y"]-box["height"], (control,box)
                assert box["y"]-prompt["y"]-prompt["height"]<130
            assert el("#wb-compose").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
        def add_folders():
            # Keep the picker selection outside the bound case. Only this selection
            # should be visible, never the rest of the temporary directory.
            root=Path(outside)/"外部项目"
            (root/"合同").mkdir(parents=True)
            (root/"合同/附件.txt").write_text("独立选取",encoding="utf-8")
            (root.parent/"未选择.txt").write_text("范围外",encoding="utf-8")
            sent=[]
            def submitted(request):
                if request.method=="POST" and request.url==origin+"/api/workbuddy/tasks":
                    sent.append(request.url)
            page.on("request",submitted)
            folders=el("#wb-materials .wb-chip-folder")
            with patch("backend.platform_files.run",return_value=subprocess.CompletedProcess([],0,str(root),"")) as picker:
                el("#wb-attach").click()
                el(".cx-options .cx-option").filter(has_text="选择文件夹").click()
                folders.filter(has_text=root.name).wait_for()
                picker.assert_called_once()
            el("#wb-files").set_input_files(dict(name="临时附件.txt",mimeType="text/plain",buffer=b"omit"))
            # A drop only grants access to its items during the synchronous event.
            # Each directory reader returns several batches, then an empty batch.
            el("#wb-compose").evaluate("""host=>{
                const file=(name,text)=>{
                    const f=new File([text],name,{type:'text/plain',lastModified:1});
                    return {name,isFile:true,file:ok=>setTimeout(()=>ok(f)),f};
                };
                const dir=(name,...children)=>({name,isDirectory:true,createReader(){
                    const batches=children.map(child=>[child]);
                    return {readEntries:ok=>setTimeout(()=>ok(batches.shift()||[]))};
                }});
                const entries=[dir('拖入目录',dir('甲',file('往来.txt','甲方')),
                                   dir('乙',file('往来.txt','乙方'))),
                               dir('同名',file('证据.txt','甲')),dir('同名',file('证据.txt','乙')),
                               file('随附.txt','单件'),dir('移除目录',file('剔除.txt','无关'))];
                let active=true;
                const items=entries.map(entry=>({kind:'file',webkitGetAsEntry:()=>active?entry:null,
                    getAsFile:()=>active?(entry.f||new File([],entry.name)):null}));
                const drop=new Event('drop',{bubbles:true,cancelable:true});
                Object.defineProperty(drop,'dataTransfer',{value:{types:['Files'],items,
                    files:items.map(item=>item.getAsFile())}});
                host.dispatchEvent(drop);
                // The scan is still in progress. Removing an older attachment must
                // neither cancel the new scan nor restore that removed attachment.
                document.querySelector('#wb-materials [aria-label="移除临时附件.txt"]').click();
                active=false;
                if(!drop.defaultPrevented) throw Error('Drop navigates away');
            }""")
            folders.filter(has_text="移除目录").locator(".wb-remove").click()
            assert folders.count()==4 and "2" in folders.filter(has_text="拖入目录").inner_text()
            assert el("#wb-materials .wb-chip-file").filter(has_text="随附.txt").count()==1
            assert not sent and not launcher.called
            page.remove_listener("request",submitted)
            el("#wb-materials").scroll_into_view_if_needed()
            capture("folders")
        def check_folders(data,task_id):
            listing=data["case_materials"]
            files={}
            while True:
                files.update((item["filename"],item["file_id"]) for item in listing["items"])
                if listing["next_offset"] is None:
                    break
                listing=mcp("stella_read_case_material",task_id=task_id,action="list",offset=listing["next_offset"])
            assert not any(name.endswith(("未选择.txt","剔除.txt")) for name in files)
            for name,text in (("外部项目/合同/附件.txt","独立选取"),("拖入目录/甲/往来.txt","甲方"),("拖入目录/乙/往来.txt","乙方"),
                              ("同名/证据.txt","甲"),("同名 (2)/证据.txt","乙")):
                copy=mcp("stella_read_case_material",task_id=task_id,action="workspace",file_id=files[name])
                assert Path(copy["workspace_file"]).read_text(encoding="utf-8")==text
            single,=data["workspace_files"]
            assert single["name"]=="随附.txt" and Path(single["workspace_file"]).read_text(encoding="utf-8")=="单件"
        def check_skills(doc):
            trigger=doc.locator(".pl-skill-trigger")
            search=doc.locator(".pl-search input")
            results=doc.locator(".pl-skill-results")
            trigger.click()
            assert search.evaluate("e=>e===document.activeElement")
            assert results.locator(".pl-skill-row").count()==1
            assert results.locator("button").all_inner_texts()==["WorkBuddy","Stella"]
            assert "答辩状起草" in results.inner_text()
            capture("skills")
            doc.locator(".pl-skill-tab").filter(has_text="插件").click()
            assert "文档编辑" in results.inner_text()
            search.fill("skill-CREATOR")
            assert "系统工具" in results.inner_text()
            search.fill("notes")
            assert results.locator(".pl-skill-actions button").count()==2
            search.fill("法规")
            results.locator(".pl-skill-actions button").click()
            assert "Stella" in trigger.inner_text() and trigger.evaluate("e=>e===document.activeElement")
            assert el('[data-document="appeal"] .pl-skill-trigger').inner_text()=="选择技能"
            trigger.click()
            assert "法律实务" in doc.locator(".pl-skill-tab[aria-pressed=true]").inner_text()
            assert results.locator("button[aria-pressed=true]").count()==1
            doc.get_by_text("不指定技能",exact=True).click()
            trigger.click()
            page.set_viewport_size({"width":390,"height":844})
            assert doc.evaluate("e=>e.scrollWidth<=e.clientWidth+1")
            search.fill("my-custom-guide")
            assert "没有匹配" in results.inner_text()
            search.press("Escape")
            assert trigger.get_attribute("aria-expanded")=="false"
            page.set_viewport_size({"width":1440,"height":900})
            trigger.click()
            search.fill("my-custom-guide")
            results.get_by_text("按名称调用",exact=False).click()
        def check_folds():
            assert el(".pl-materials summary strong").inner_text()=="用于起草的材料"
            for kind in ("materials","writing"):
                box=el(".pl-"+kind)
                summary=box.locator("summary")
                # Prime the lazy file list. Reduced motion skips all intermediate frames.
                summary.press("Enter")
                assert box.evaluate("b=>b.open && !b.getAnimations({subtree:true}).length")
                summary.press("Space")
                assert box.evaluate("b=>!b.open && b.querySelector('summary')===document.activeElement")
            page.emulate_media(reduced_motion="no-preference")
            for kind in ("materials","writing"):
                el(".pl-"+kind).evaluate("""async b=>{
                    const summary=b.querySelector('summary'), pane=b.querySelector('.pl-reveal');
                    const height=()=>pane.getBoundingClientRect().height;
                    const left=summary.getBoundingClientRect().left;
                    function reverse(){
                        const before=height();
                        summary.click();
                        if(Math.abs(height()-before)>1 || Math.abs(left-summary.getBoundingClientRect().left)>1)
                            throw Error('The panel jumped on toggle');
                    }
                    function sample(){
                        // Sample partway through a transition without depending on the host frame rate.
                        for(const animation of pane.getAnimations())
                            animation.currentTime=animation.effect.getTiming().duration*.35;
                        return height();
                    }
                    const settle=()=>Promise.all(pane.getAnimations().map(a=>a.finished));
                    reverse();
                    const opening=sample();
                    reverse();
                    const closing=sample();
                    reverse();
                    await settle();
                    if(!(0<closing && closing<opening && opening<height())) throw Error('No intermediate heights');
                    reverse();
                    await settle();
                    if(b.open || height() || pane.getAnimations().length) throw Error('Panel did not settle');
                }""")
            page.emulate_media(reduced_motion="reduce")
        try:
            el("#wb-request").wait_for()
            el("#wb-categories [data-group=案件]").click()
            el('[data-wb-start="pleadings"]').click()
            el(".pl-heading").wait_for()
            assert el("#wb-pleadings[aria-current=page]").is_visible()
            assert el("#wb-request").evaluate("e=>e===document.activeElement")
            assert el(".pl-hint").is_hidden()
            for width in (1440,820,320,390):
                page.set_viewport_size({"width":width,"height":900})
                check_editor()
                assert el("body").evaluate("()=>document.documentElement.scrollWidth<=innerWidth+1")
                capture("start-"+str(width))
            el("#wb-relate").click()
            el("#wb-case-options [data-case-index]").first.wait_for()
            assert el("#wb-case-search").evaluate("e=>e===document.activeElement")
            capture("picker")
            page.keyboard.press("Escape")
            el("#wb-case-select").wait_for(state="hidden")
            el("#wb-attach").click()
            capture("folder-menu")
            with page.expect_file_chooser() as chooser:
                el(".cx-options .cx-option").filter(has_text="选择文件").filter(has_not_text="文件夹").click()
            chooser.value.set_files({"name":"材料.txt","mimeType":"text/plain","buffer":b"example"})
            el("#wb-materials .wb-remove").click()
            page.set_viewport_size({"width":1440,"height":900})
            el("#wb-request").fill("帮我写一份答辩状，重点回应工程款")
            assert el("[data-goal=defence] input").is_checked()
            el("#wb-request").evaluate("""e=>{
                e.value='上诉状';
                e.dispatchEvent(new InputEvent('input',{bubbles:true,isComposing:true}));
            }""")
            assert el("[data-goal=defence] input").is_checked()
            el("#wb-request").dispatch_event("compositionend")
            assert el("[data-goal=appeal] input").is_checked()
            assert el(".pl-pick input:checked").count()==1
            assert el("#wb-send").is_enabled()
            assert el("#wb-request").evaluate("e=>e===document.activeElement")
            el("#wb-request").fill("请起草财产保全申请书")
            assert el(".pl-custom input").input_value()=="财产保全申请书"
            el("#wb-request").fill("")
            el('[data-goal="complaint"]').click()
            assert el(".pl-pick input:checked").count()==1
            assert el("#wb-send").is_disabled()
            assert "关联案件" in el(".pl-hint").inner_text()
            el("#wb-relate").click()
            el("#wb-case-options [data-case-index]").first.click()
            el(".pl-role").filter(has_text="甲公司").wait_for()
            el(".pl-materials summary").filter(has_text="整个案件文件夹").wait_for()
            assert "更换案件" in el("#wb-toolbar #wb-relate").inner_text()
            assert el(".pl-pick input:checked").count()==1
            el("#wb-request").fill("参照答辩状，写一份质证意见")
            assert el("[data-goal=complaint] input").is_checked()
            el(".pl-heading").get_by_text("恢复推荐").click()
            assert el("[data-goal=challenge] input").is_checked()
            el('.wb-nav a[href="#wb-quick-title"]').click()
            assert el("#wb-request").input_value()=="" and not el(".wb-chip-case").count()
            el("#wb-pleadings").filter(has_text="继续起草").click()
            el(".pl-materials summary").filter(has_text="整个案件文件夹").wait_for()
            assert el("#wb-request").input_value()=="参照答辩状，写一份质证意见"
            assert el("[data-goal=challenge] input").is_checked()
            el("#wb-relate").click()
            el("#wb-case-options [data-case-index]").first.click()
            assert el("#wb-draft-choice").is_hidden()
            assert el("#wb-request").input_value()=="参照答辩状，写一份质证意见"
            el('.wb-nav a[href="#wb-quick-title"]').click()
            page.evaluate("""()=>StellaOpenWorkBuddyDraft({kind:'case_workflow',workflow:'pleadings',caseId:2,
                        caseTitle:'另一案',paths:[]})""")
            el("#wb-draft-choice").get_by_text("保留当前草稿").click()
            el("[data-goal=challenge] input:checked").wait_for()
            assert el("#wb-request").input_value()=="参照答辩状，写一份质证意见"
            el(".wb-chip-case .wb-remove").click()
            el("#wb-draft-choice").get_by_text("移除并清空").click()
            assert el("#wb-request").input_value()==""
            el(".pl-heading").wait_for()
            el("#wb-filing-back").click()
            assert el("#wb-toolbar #wb-attach, #wb-toolbar #wb-relate").count()==2
            page.evaluate("""()=>StellaOpenWorkBuddyDraft({kind:'case_workflow',workflow:'pleadings',caseId:1,
                        caseTitle:'甲公司与乙公司商品房销售合同纠纷（匿名示例）',paths:[]})""")
            el(".pl-materials summary").filter(has_text="整个案件文件夹").wait_for()
            el("#wb-send:not(:disabled)").wait_for()
            assert el(".pl-pick input:checked").count()==3
            assert not el('[data-goal="defence"],[data-goal="jurisdiction"]').count()
            assert el('[data-goal="complaint"]').count()==1
            assert "去 WorkBuddy" in el("#wb-send").inner_text()
            check_folds()
            capture("plaintiff")
            el("body").evaluate("el=>[el,el.parentElement].forEach(x=>x.classList.add('dark-mode'))")
            capture("dark")
            el("body").evaluate("el=>[el,el.parentElement].forEach(x=>x.classList.remove('dark-mode'))")
            for width in (390,820,1360):
                page.set_viewport_size({"width":width,"height":820})
                check_editor()
                if width==390:
                    el("#wb-send").scroll_into_view_if_needed()
                    capture("actions")
            page.set_viewport_size({"width":1440,"height":900})
            el(".pl-area").get_by_text("只要文书").click()
            assert el(".pl-pick input:checked").count()==1 and el("[data-goal=complaint] input").is_checked()
            el(".pl-heading").get_by_text("恢复推荐").click()
            el('[data-goal="complaint"]').click()
            assert el(".pl-pick input:checked").count()==2
            el(".pl-heading").get_by_text("清空选择").click()
            assert el("#wb-send").is_disabled()
            assert "选择文书或证据" in el(".pl-hint:visible").inner_text()
            el('[data-goal="challenge"] input').focus()
            page.keyboard.press("Space")
            assert el('[data-goal="challenge"] input').is_checked()
            assert el("#wb-send").is_enabled()
            el(".pl-more").click()
            el('[data-goal="jurisdiction"]').click()
            el(".pl-more").click()
            assert el('[data-goal="jurisdiction"] input').is_checked()
            el(".pl-heading").get_by_text("恢复推荐").click()
            el(".pl-materials summary").click()
            el('.pl-materials [placeholder*="查找"]').fill('附件.docx')
            el('.pl-file').filter(has_text="申请材料/附件.docx").get_by_text("优先阅读").click()
            el(".pl-materials summary").filter(has_text="1 份优先").click()
            el(".pl-context").get_by_text("调整",exact=True).click()
            assert el(".pl-party input").evaluate("e=>e===document.activeElement")
            assert el(".pl-party [aria-pressed=true]").all_inner_texts()==["一审","原告"]
            el(".pl-context").get_by_text("二审",exact=True).click()
            el(".pl-context").get_by_text("双方上诉",exact=True).click()
            el(".pl-context").get_by_text("完成",exact=True).click()
            assert el(".pl-adjust").evaluate("e=>e===document.activeElement")
            el(".pl-area summary").filter(has_text="份优先").wait_for()
            assert el(".pl-goal input:checked").count()==2
            assert "1 份优先" in el(".pl-area").inner_text()
            capture("desktop")
            el(".pl-writing summary").click()
            check_editor()
            capture("settings")
            response=el('[data-document="response"]')
            check_skills(response)
            picker=response.locator("input[type=file]")
            examples=[{"name":name+".docx","mimeType":"application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                       "buffer":sample(name+"。原告：测试旧案主体。")} for name in
                      ("房屋租赁纠纷答辩状（定稿）","民间借贷纠纷答辩状（定稿）","工程合同纠纷答辩状（定稿）")]
            picker.set_input_files(examples[:2])
            picker.set_input_files(examples[2:])
            assert response.locator(".pl-example").count()==3
            assert "参考全部写法，自动排版" in response.inner_text()
            response.locator(".pl-example").nth(1).get_by_text("按这份排版").click()
            assert "参考全部写法，按第 2 份排版" in response.inner_text()
            assert response.locator(".pl-chosen button:focus").count()==1
            response.locator(".pl-chosen button").first.click()
            assert "自动排版" in response.inner_text()
            response.locator(".pl-example").nth(1).get_by_text("按这份排版").click()
            response.get_by_text("仅仿行文",exact=True).click()
            assert not response.locator(".pl-example [aria-pressed]").count()
            response.get_by_text("行文与版式",exact=True).click()
            response.locator(".pl-example").first.get_by_text("移除").click()
            assert response.locator(".pl-example").first.locator('[aria-pressed=true]').count()==1
            assert "按第 1 份排版" in response.inner_text()
            legacy = Path("/usr/bin/textutil").is_file()
            if legacy:
                # Exercise a binary Word document, not a renamed OOXML package.
                raw = subprocess.run(["/usr/bin/textutil","-convert","doc","-stdin","-stdout","-format","txt",
                                      "-inputencoding","UTF-8"], input="民事答辩状\n旧版答辩样本\n本例仅供测试。".encode(),
                                     capture_output=True, check=True, timeout=15).stdout
                assert raw.startswith(bytes.fromhex("d0cf11e0a1b11ae1"))
                assert ".doc" in {s.strip().lower() for s in picker.get_attribute("accept").split(",")}
                picker.set_input_files({"name":"旧版.doc","mimeType":"application/msword","buffer":raw})
                response.locator(".pl-example").filter(has_text="旧版.doc").wait_for()
                assert "本批尚未添加" not in el("#wb-prepare-status").inner_text()
                capture("legacy-sample")
            else:
                picker.set_input_files(examples[:1])
            response.get_by_text("仅套版式",exact=True).click()
            assert el(".pl-warning").count()==0
            response.get_by_text("行文与版式",exact=True).click()
            response.get_by_text("保存为此文书",exact=False).click()
            el(".pl-warning").filter(has_text="未脱敏").wait_for()
            assert el(".pl-writing summary").filter(has_text="3 份范本").count()==1
            el(".pl-warning").scroll_into_view_if_needed()
            capture("multi")
            page.set_viewport_size({"width":390,"height":844})
            assert el(".pl-area").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
            el(".pl-warning").scroll_into_view_if_needed()
            capture("mobile")
            page.set_viewport_size({"width":1440,"height":900})
            add_folders()
            private=el(".pl-materials .pl-option").filter(has_text="外部项目")
            el(".pl-materials summary").click()
            private.click()
            assert private.locator("input").is_checked()
            el(".pl-materials summary").click()
            el(".pl-area").get_by_text("先审阅方案",exact=True).click()
            assert "生成方案" in el("#wb-send").inner_text()
            el("#wb-keep").filter(has_text="对话保存").click()
            el("#wb-draft-panel").filter(has_text="不含文书文件").get_by_text("长期保留",exact=True).click()
            assert el("#wb-period").inner_text()=="长期保留"
            el("#wb-copy-task").click()
            el("#wb-prepare-status").filter(has_text="已复制").wait_for(timeout=30000)
            task_id=el(".wb-task-row").first.get_attribute("data-id")
            assert fixture.post("details",id=task_id)["keep"]=="always"
            el(".wb-task-row").first.filter(has_text="进度已存本机").wait_for()
            data=mcp("stella_read_task",task_id=task_id)["pleadings"]
            assert data["mode"]=="plan" and data["priority"]
            assert [r["kind"] for r in data["items"]]==["appeal","response","list","folder"]
            selected=data["items"][1]
            assert selected["skill"]==dict(source="WorkBuddy",name="my-custom-guide")
            assert selected["layout_policy"]=="specified" and selected["layout_basis"]=="S1"
            paths=[Path(ref["sample_copy"]) for ref in selected["samples"]]
            assert len(paths)==3 and [p.read_bytes() for p in paths[:2]]==[x["buffer"] for x in examples[1:]]
            if legacy:
                assert paths[2].suffix==".docx" and "旧版答辩样本" in [p.text for p in Document(paths[2]).paragraphs]
            else:
                assert paths[2].read_bytes()==examples[0]["buffer"]
            assert not data["items"][0].get("samples")
            mcp("stella_submit_task",task_id=task_id,result='{"plan":"建议先核实付款"}')
            plan_id=fixture.post("details",id=task_id)["saved_id"]
            assert fixture.post("saved",id=plan_id)["draft_result"]["plan"]=="建议先核实付款"
            assert all(not p.exists() for p in paths)
            el("#workbuddy-refresh").click()
            el(".wb-task-row").first.click()
            el(".pl-plan").fill("保留交货事实")
            el(".pl-result").get_by_text("带入方案",exact=False).click()
            assert "保留交货事实" in el("#wb-request").input_value()
            el("#wb-send").filter(has_text="生成初稿").wait_for()
            el(".pl-goal input:checked").first.wait_for()
            assert el(".pl-goal input:checked").count()==2
            el(".pl-warning").filter(has_text="未脱敏").wait_for()
            # Discard changes and reuse the same plan. Its private material
            # choices and document selection must survive every restore.
            el(".pl-materials summary").click()
            assert private.locator("input").is_checked()
            private.click()
            el(".pl-heading").get_by_text("清空选择").click()
            assert not el(".pl-goal input:checked").count()
            el(".pl-result").get_by_text("带入方案",exact=False).click()
            el("#wb-draft-choice").get_by_text("替换草稿").click()
            el(".pl-goal input:checked").first.wait_for()
            assert el(".pl-goal input:checked").count()==2
            el(".pl-materials summary").click()
            assert private.locator("input").is_checked()
            el("#wb-copy-task").click()
            el("#wb-prepare-status").filter(has_text="已复制").wait_for(timeout=30000)
            app.locator('.wb-task-row:not([data-id="'+task_id+'"])').first.wait_for()
            new_id=el(".wb-task-row").first.get_attribute("data-id")
            data=mcp("stella_read_task",task_id=new_id)
            check_folders(data,new_id)
            assert data["pleadings"]["mode"]=="draft"
            assert "保留交货事实" in data["user_request"]
            section=data["pleadings"]
            slot=section["items"][1]
            assert len(slot["samples"])==3 and slot["layout_basis"]=="S1"
            if legacy:
                restored = Document(slot["samples"][2]["sample_copy"])
                assert "旧版答辩样本" in [p.text for p in restored.paragraphs]
            assert "法律关系" in data["instruction"] and "共同特征" in data["instruction"]
            doc=Document(slot["samples"][0]["sample_copy"])
            doc.paragraphs[0].text="二审答辩状"
            doc.paragraphs[1].text="对方证据1与[[E1]]不符。对方主张2,319.69元，并称“该笔货款已全部支付完毕”。"
            doc.sections[0].header.paragraphs[0].text="模拟律所页眉"
            doc.save(Path(section["output_dir"])/"二审稿.docx")
            source=section["priority"][0]
            mcp("stella_read_case_material",task_id=new_id,action="workspace",file_id=int(source[1:]))
            output=dict(documents=[dict(kind="response",file="二审稿.docx",sources=[source+" 第1页 交货记录"],style_samples=["S1","S2","S3"]),
                                   dict(kind="appeal",text="提请核对[[E1]]。",sources=[source+" 第1页 交货记录"])],
                        review=["优先核对交付日期。"+source+"第1页记载的时间需与原件核对。",
                                "请对照E2复核签收人。","按S1版式排版，参考S2行文。",
                                "C990第3至4页未能定位，请确认页码。","C991物理第35页还需核实。",
                                "A4纸上的S1 型设备和附件 C9.pdf 均为原始标注。"],
                        evidence=[dict(name="原件",purpose="对照内容",source=source),
                                  dict(name="签收单",purpose="核对交付日期",source=source)])
            mcp("stella_submit_task",task_id=new_id,result=json.dumps(output))
            details=fixture.post("details",id=new_id)
            saved=details["draft_result"]
            assert saved["saved"]
            saved_id=details["saved_id"]
            version=dict(case_id=saved["case_id"],version_id=saved["id"])
            assert fixture.post("saved",id=saved_id)["draft_version"]==version
            path=fixture.app.runtime/saved["destination"]
            assert (path/"证据合集/01 原件.docx").is_file()
            assert Document(path/"二审答辩状.docx").sections[0].header.paragraphs[0].text=="模拟律所页眉"
            el("#workbuddy-refresh").click()
            el('.wb-task-row[data-id="'+new_id+'"]').click()
            el(".pl-result").get_by_text("下载全部",exact=True).wait_for()
            el("#wb-detail").evaluate("e=>e.scrollIntoView({block:'center'})")
            capture("recent-delivery")
            el("#wb-detail .wb-fullscreen").click()
            delivery=el("#wb-detail .pl-delivery")
            audit=el(".pl-result .pl-audit")
            inspect=delivery.locator(".pl-menu-button").filter(has_text="待核事项")
            assert inspect.is_visible() and audit.is_hidden() and inspect.get_attribute("aria-expanded")=="false"
            assert inspect.get_attribute("aria-controls")==audit.get_attribute("id")
            assert el(".pl-result .pl-file-heading").get_by_text("在 Stella 编辑",exact=True).first.is_visible()
            assert not el(".pl-result").get_by_text("用手改稿另存新版",exact=True).first.is_visible()
            assert saved["destination"] not in el(".pl-result").inner_text()
            assert delivery.locator(".btn-primary:visible").count()==1
            docrow=delivery.locator(".pl-file-heading").filter(has_text="二审答辩状.docx")
            downloads=[]
            page.on("download",lambda item:downloads.append(item))
            with page.expect_response("**/pleading-download") as receipt:
                docrow.get_by_text("下载文稿",exact=True).click()
            assert receipt.value.ok and receipt.value.json()["existing"]
            assert receipt.value.json()["destination"]==saved["destination"]
            docrow.locator(".pl-download-status").get_by_text("打开文件夹",exact=True).wait_for()
            assert not downloads
            capture("delivery")
            inspect.press("Enter")
            assert inspect.get_attribute("aria-expanded")=="true" and audit.is_visible()
            assert "金额" in audit.inner_text() and "引文" in audit.inner_text()
            assert audit.inner_text().count("2,319.69元")==1
            assert "附件.docx" in audit.inner_text()
            assert not audit.locator("input").count()
            other=audit.locator(".pl-fold").filter(has_text="其他提醒").first
            other.locator("summary").first.click()
            assert other.locator(".pl-reminders li").count()>=6
            reminders=other.inner_text()
            for expected in ("《附件.docx》第1页","证据《签收单》","范本《","材料 990第3至4页",
                             "材料 991物理第35页","未记录","A4纸上的S1 型设备","C9.pdf"):
                assert expected in reminders,reminders
            assert "C990" not in reminders and "按S1" not in reminders
            capture("reminders")
            audit.scroll_into_view_if_needed()
            capture("review")
            page.set_viewport_size({"width":390,"height":844})
            assert audit.evaluate("e=>e.scrollWidth<=e.clientWidth+1")
            assert delivery.evaluate("e=>e.scrollWidth<=e.clientWidth+1")
            page.set_viewport_size({"width":1024,"height":768})
            page.emulate_media(color_scheme="dark")
            assert audit.evaluate("e=>e.scrollWidth<=e.clientWidth+1")
            capture("review-dark")
            page.emulate_media(color_scheme="light")
            page.set_viewport_size({"width":1440,"height":900})
            inspect.press("Escape")
            assert audit.is_hidden() and inspect.evaluate("e=>e===document.activeElement")
            el("#wb-detail .wb-fullscreen").click()
            delivery.locator(".pl-menu-button").filter(has_text="更多文稿操作").click()
            assert saved["destination"] in el(".pl-result").inner_text()
            with page.expect_download() as download:
                delivery.locator(".pl-row").filter(has_text="二审答辩状.docx").get_by_text("另行下载副本",exact=True).click()
            assert download.value.path().read_bytes()==(path/"二审答辩状.docx").read_bytes()
            el(".pl-result summary").filter(has_text="查看依据").first.click()
            assert "交货记录" in el(".pl-result").inner_text() and "申请材料/附件.docx" in el(".pl-result").inner_text()
            capture("results")
            delivery.locator(".pl-menu-button").filter(has_text="我方证据").click()
            assert delivery.locator(".pl-manage").is_hidden()
            evidence=el(".pl-result .pl-evidence")
            evidence.scroll_into_view_if_needed()
            grips=evidence.locator(".apex-reorder-grip")
            grips.last.drag_to(grips.first)
            assert evidence.locator("strong").all_text_contents()==["1　签收单","2　原件"]
            assert "核对交付日期" in evidence.locator(".pl-evidence-item").first.inner_text()
            el(".pl-result").get_by_text("恢复原顺序",exact=True).click()
            assert evidence.locator("strong").all_text_contents()==["1　原件","2　签收单"]
            grips.first.press("End")
            with page.expect_response("**/pleading-revise") as revision:
                el(".pl-result").get_by_text("联动清单、合集和引用，另存新版",exact=True).click()
            assert revision.value.ok
            revised=fixture.app.runtime/revision.value.json()["destination"]
            assert revised!=path and (revised/"证据合集/01 签收单.docx").is_file()
            assert "我方证据2" in Document(revised/"二审答辩状.docx").paragraphs[1].text
            assert "我方证据1" in Document(path/"二审答辩状.docx").paragraphs[1].text
            # Re-entering edit from the journal must honor the visible selection in the live chat.
            live_row=el(f'#wb-journal .wb-saved-row:has(.wb-record-toggle[data-id="{new_id}"])')
            delivery.locator(".pl-version-trigger").filter(has_text="版本 2").click()
            delivery.locator(".pl-version-choice .cx-option").filter(has_text="版本 1").click()
            delivery.locator(".pl-version-trigger").filter(has_text="版本 1").wait_for()
            live_row.locator(".wb-edit-draft").click()
            delivery.locator(".pl-edit-document:focus").wait_for()
            assert not live_row.locator(".wb-documents").count()
            page.evaluate("""()=>StellaOpenWorkBuddyDraft({kind:'case_workflow',workflow:'pleadings',caseId:1,
                        caseTitle:'甲公司与乙公司商品房销售合同纠纷（匿名示例）',paths:[]})""")
            el(".pl-history").click()
            el(".pl-area .pl-scroll button").filter(has_text="初稿").first.click()
            history=el(".pl-area .pl-version .pl-result")
            history.get_by_text("更多文稿操作",exact=True).click()
            history.get_by_text("补充证据",exact=True).wait_for()
            el("#wb-request").fill("请写一份质证意见")
            assert history.get_by_text("下载全部",exact=True).is_visible()
            capture("history")
            third=fixture.post("pleading-revise",case_id=1,version_id=revision.value.json()["id"],
                               order=[item["id"] for item in saved["evidence"]])
            assert third["version"]==3
            follow_id=fixture.post("continue",source_id=new_id,text="说明修改依据")["id"]
            fixture.read(follow_id)
            fixture.submit(follow_id,result="根据证据调整了顺序。")
            el("#workbuddy-refresh").click()
            followed=el(f'#wb-journal .wb-saved-row:has(.wb-record-toggle[data-id="{follow_id}"])')
            followed.locator(".wb-record-toggle").click()
            delivery.locator(".pl-version-trigger").filter(has_text="版本 1").click()
            assert "说明修改依据" in el("#wb-detail .cx-turn-output + .cx-user").inner_text()
            delivery.locator(".pl-version-choice .cx-option").filter(has_text="版本 2").click()
            delivery.locator(".pl-version-trigger").filter(has_text="版本 2").wait_for()
            followed.locator(".wb-edit-draft").click()
            delivery.locator(".pl-edit-document:focus").wait_for()
            assert not followed.locator(".wb-documents").count()
            el('.wb-nav a[href="#workbuddy-activity-title"]').click()
            el("#wb-history-filter").click()
            el("#wb-saved-only").click()
            el("#wb-history-filter").click()
            plan_row=el(f'#wb-journal .wb-saved-row:has(.wb-record-toggle[data-id="{plan_id}"])')
            plan_row.wait_for()
            assert not plan_row.locator(".wb-edit-draft").count()
            # The task has multiple Word files. Resolve its latest version first
            # and leave the choice to the user, without opening the conversation.
            saved_row=el(f'#wb-journal .wb-saved-row:has(.wb-record-toggle[data-id="{saved_id}"])')
            with page.expect_request("**/api/workbuddy/tasks/pleading-load") as direct:
                saved_row.locator(".wb-edit-draft").click()
            assert direct.value.post_data_json==dict(version,latest=True)
            saved_row.locator(".pl-version-trigger").filter(has_text="版本 3").wait_for()
            edits=saved_row.locator(".pl-edit-document")
            assert edits.count()>1 and edits.first.evaluate("e=>e===document.activeElement")
            assert not page.locator("iframe[data-stella-editor]").count()
            assert el(f"#wb-saved-{saved_id}").is_hidden()
            saved_row.locator(".pl-version-trigger").click()
            saved_row.locator(".pl-version-choice .cx-option").filter(has_text="版本 2").click()
            saved_row.locator(".pl-version-trigger").filter(has_text="版本 2").wait_for()
            saved_row.locator(".wb-edit-draft").click()
            saved_row.locator(".pl-edit-document:focus").wait_for()
            assert saved_row.locator(".pl-version-trigger").inner_text()=="版本 2"
            saved_row.get_by_text("收起文稿",exact=True).click()
            el(f'#wb-journal .wb-record-toggle[data-id="{plan_id}"]').click()
            assert el(f"#wb-saved-{plan_id} .pl-plan").input_value()=="建议先核实付款"
            with page.expect_request("**/api/workbuddy/tasks/pleading-load") as opened:
                el(f'#wb-journal .wb-record-toggle[data-id="{saved_id}"]').click()
            assert opened.value.post_data_json==version
            archived=el(f"#wb-saved-{saved_id}")
            version_button=archived.locator(".pl-version-trigger")
            version_button.filter(has_text="版本 1").click()
            archived.locator(".pl-version-choice .cx-option").filter(has_text="版本 3").click()
            version_button.filter(has_text="版本 3").wait_for()
            archived.get_by_text("下载全部",exact=True).wait_for()
            quote=archived.locator(".pl-quote .wb-link")
            quote.filter(has_text="选择要引用的文稿").click()
            archived.locator(".pl-quote .cx-option").filter(has_text="二审答辩状").click()
            quote.filter(has_text="版本 3").wait_for()
            choices=archived.locator(".pl-version-choice .cx-option")
            with page.expect_request("**/pleading-history") as versions:
                version_button.click()
            assert versions.value.post_data_json==dict(case_id=1,series=saved["series"],offset=0)
            choices.first.wait_for()
            assert choices.evaluate_all("rows=>rows.map(r=>r.firstChild.textContent.split(' · ')[0])")==["版本 3","版本 2","版本 1"]
            assert "最新版" in choices.first.inner_text() and "交回版" in choices.last.inner_text()
            assert choices.first.get_attribute("aria-pressed")=="true"
            capture("version-list")
            # A stale or temporarily unavailable version leaves the current card usable.
            page.route("**/api/workbuddy/tasks/pleading-load",lambda r:r.fulfill(
                status=409,json={"detail":"文稿目录暂不可用"}),times=1)
            choices.last.click()
            archived.locator(".pl-warning").filter(has_text="文稿目录暂不可用").wait_for()
            assert version_button.inner_text()=="版本 3"
            version_button.click()
            choices.last.click()
            version_button.filter(has_text="版本 1").wait_for()
            version_button.press("Enter")
            choices.last.wait_for()
            assert choices.last.get_attribute("aria-pressed")=="true"
            page.keyboard.press("ArrowUp")
            with page.expect_request("**/pleading-load") as selected:
                page.keyboard.press("Enter")
            assert selected.value.post_data_json==dict(case_id=1,version_id=revision.value.json()["id"])
            version_button.filter(has_text="版本 2").wait_for()
            quote.filter(has_text="二审答辩状》· 版本 2").wait_for()
            response_row=archived.locator(".pl-file-heading").filter(has_text="二审答辩状.docx")
            # A visible version selection takes precedence over the latest version.
            saved_row.locator(".wb-edit-draft").click()
            assert archived.locator(".pl-edit-document").first.evaluate("e=>e===document.activeElement")
            assert version_button.inner_text()=="版本 2" and not saved_row.locator(".pl-edit-document").count()
            # Switching to another row during the lazy editor import cancels the
            # first click. The original row must remain usable when clicked again.
            pending=[]
            page.route("**/static/document-editor-host.js",lambda r:pending.append(r),times=1)
            with page.expect_request("**/static/document-editor-host.js"):
                response_row.locator(".pl-edit-document").click()
            plan_row.locator(".wb-record-toggle").click()
            pending.pop().continue_()
            archived.locator(".pl-delivery:not([inert])").wait_for()
            assert not page.locator("iframe[data-stella-editor]").count()
            plan_row.locator(".wb-record-toggle").click()
            with page.expect_response("**/pleading-editor") as opened_older:
                response_row.locator(".pl-edit-document").click()
            assert opened_older.value.ok and opened_older.value.body()==(revised/"二审答辩状.docx").read_bytes()
            editor=page.frame_locator("iframe[data-stella-editor]").locator
            editor("#mount .docx-page").first.wait_for(timeout=20000)
            assert editor("#version").text_content()=="版本 2"
            editor("#close").click()
            page.locator("iframe[data-stella-editor]").wait_for(state="detached")
            with page.expect_response("**/pleading-download") as selected_download:
                response_row.get_by_text("下载文稿",exact=True).click()
            assert selected_download.value.json()["destination"]==revision.value.json()["destination"]
            for width in (390,960,1600):
                page.set_viewport_size({"width":width,"height":900})
                page.emulate_media(color_scheme="dark" if width==960 else "light")
                for label in ("下载文稿","让 WorkBuddy 续改","在 Stella 编辑"):
                    assert response_row.get_by_text(label,exact=True).is_visible(), (width,label)
                assert response_row.evaluate("e=>e.scrollWidth<=e.clientWidth+1 && document.documentElement.scrollWidth<=innerWidth+1")
                version_button.click()
                choices.first.wait_for()
                assert choices.first.evaluate("e=>e.closest('.cx-options').scrollWidth<=e.closest('.cx-options').clientWidth+1 && document.documentElement.scrollWidth<=innerWidth+1")
                capture("versions-"+str(width))
                page.keyboard.press("Escape")
                assert version_button.evaluate("e=>e===document.activeElement")
                assert archived.evaluate("""e=>Math.abs(e.querySelector('.pl-delivery').clientWidth -
                    e.querySelector('.wb-history-turns').clientWidth)<5""")
                menu=archived.locator(".pl-file-menu")
                assert menu.evaluate("""e=>{
                    const buttons=[...e.children], wide=e.clientWidth>650;
                    const rows=new Set(buttons.map(b=>b.getBoundingClientRect().top));
                    return buttons.length===3 && rows.size===(wide?1:3) &&
                           buttons.every(b=>b.scrollWidth<=b.clientWidth+1);
                }"""),width
                response_row.evaluate("e=>e.scrollIntoView({block:'center'})")
                capture("saved-"+str(width))
            saved_input=archived.locator(".wb-history-reply textarea")
            saved_input.fill("先不发送的追问")
            el("#workbuddy-refresh").click()
            version_button.wait_for()
            if version_button.inner_text()!="版本 2":
                version_button.click()
                choices.nth(1).click()
            version_button.filter(has_text="版本 2").wait_for()
            assert el(f"#wb-saved-{plan_id} .pl-plan").input_value()=="建议先核实付款"
            assert saved_input.input_value()=="先不发送的追问"
            saved_input.fill("")
            response_row.get_by_text("让 WorkBuddy 续改",exact=True).click()
            # A handoff must not silently discard the previous in-progress form.
            el("#wb-draft-choice").get_by_text("替换草稿",exact=True).click()
            el(".pl-rewrite-file").filter(has_text="版本 2").wait_for()
            assert el("#wb-send").is_disabled()
            assert not el("#wb-attach").is_visible() and not el("#wb-relate").is_visible()
            assert not el("#wb-request").input_value()
            el("#wb-request").fill("只修改关于货款的表述")
            capture("rewrite")
            with page.expect_response(origin+"/api/workbuddy/tasks") as sent:
                el("#wb-copy-task").click()
            assert sent.value.ok, sent.value.text()
            job=sent.value.json()["id"]
            assignment=mcp("stella_read_task",task_id=job)
            assert assignment["pleadings"]["mode"]=="rewrite" and "sample_copy" not in str(assignment)
            passage=next(p for p in assignment["pleadings"]["paragraphs"] if "货款" in p["text"])
            assert "我方证据2" in passage["text"]
            mcp("stella_submit_task",task_id=job,result=json.dumps({"edits":[
                {"paragraph":passage["id"],"old":"该笔货款","new":"本笔货款"}]}))
            latest=fixture.post("pleading-load",latest=True,**version)
            assert latest["version"]==4
            output=fixture.app.runtime/latest["destination"]/"二审答辩状.docx"
            assert "本笔货款" in Document(output).paragraphs[1].text
            assert "该笔货款" in Document(revised/"二审答辩状.docx").paragraphs[1].text
            assert Document(output).sections[0].header.paragraphs[0].text=="模拟律所页眉"
            # A standalone document remains accessible even after leaving the
            # original conversation. No case needs to be selected or reopened.
            page.evaluate("""()=>StellaOpenWorkBuddyDraft({kind:'case_workflow',workflow:'pleadings',paths:[]})""")
            el(".pl-heading").wait_for()
            el("#wb-request").fill("请起草一份民事答辩状")
            local=el(".pl-preferences label").filter(has_text="保存到本机文稿")
            assert local.locator("input").is_checked()
            with page.expect_response(origin+"/api/workbuddy/tasks") as standalone:
                el("#wb-copy-task").click()
            assert standalone.value.ok,standalone.value.text()
            standalone_id=standalone.value.json()["id"]
            mcp("stella_read_task",task_id=standalone_id)
            mcp("stella_submit_task",task_id=standalone_id,result=json.dumps(
                {"documents":[{"kind":"defence","text":"独立文稿，请核对交货日期。"}]}))
            detached=fixture.post("details",id=standalone_id)["draft_result"]
            assert detached["saved"] and detached["local"] and detached["case_id"]==0
            page.reload()
            el("#wb-request").wait_for()
            # A single local draft opens in the editor with no extra selection.
            single=el(f'#wb-journal .wb-saved-row:has(.wb-record-toggle[data-id="{standalone_id}"])')
            with page.expect_response("**/pleading-editor") as opened_local:
                single.locator(".wb-edit-draft").click()
            assert opened_local.value.ok and opened_local.value.request.post_data_json==dict(
                case_id=0,version_id=detached["id"],kind="defence")
            editor("#mount .docx-page").filter(has_text="独立文稿").first.wait_for(timeout=20000)
            editor("#close").click()
            page.locator("iframe[data-stella-editor]").wait_for(state="detached")
            page.evaluate("""()=>StellaOpenWorkBuddyDraft({kind:'case_workflow',workflow:'pleadings',paths:[]})""")
            el(".pl-history").filter(has_text="本机文稿").click()
            el(".pl-area .pl-scroll button").filter(has_text="民事答辩状").first.click()
            local_card=el(".pl-area .pl-version .pl-result")
            local_card.locator(".pl-version-trigger").filter(has_text="版本 1").click()
            local_card.locator(".cx-option").filter(has_text="最新版").wait_for()
            capture("local-versions")
            page.keyboard.press("Escape")
            assert "已存到本机" in local_card.inner_text()
            assert not local_card.get_by_text("补充证据",exact=True).count()
            local_card.get_by_text("让 WorkBuddy 续改",exact=True).click()
            el(".pl-rewrite-file").filter(has_text="已存到本机").wait_for()
            page.set_viewport_size({"width":390,"height":844})
            assert el("#wb-compose").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
            capture("local-rewrite")
            # Saving one file from a temporary batch must not hide the others,
            # or reopen the original temporary file instead of the edited copy.
            with patch.dict(fixture.headers,{"X-Stella-Materials":"originals-v1","X-Stella-Retention":"temporary"}):
                batch_id=fixture.prepare("custom",text="起草两份测试文稿",options=json.dumps(
                    dict(pleadings=dict(items=[dict(kind="defence"),dict(kind="response")]))))
            mcp("stella_read_task",task_id=batch_id)
            mcp("stella_submit_task",task_id=batch_id,result=json.dumps({"documents":[
                dict(kind="defence",text="请核验交付地点。"),dict(kind="response",text="核验数量。")]}))
            batch=fixture.post("details",id=batch_id)
            assert not batch.get("saved_id") and not batch["draft_result"]["saved"]
            page.set_viewport_size({"width":1440,"height":900})
            page.reload()
            temporary=el(f'#wb-journal .wb-saved-row:has(.wb-record-toggle[data-id="{batch_id}"])')
            temporary.locator(".wb-edit-draft").click()
            primary=temporary.locator(".pl-file-heading").filter(has_text="民事答辩状.docx")
            primary.locator(".pl-edit-document").click()
            first_page=editor("#mount .docx-page").first
            first_page.get_by_text("请核验交付地点。").first.click(timeout=20000)
            page.keyboard.insert_text("手改标记")
            editor("#dirty").filter(has_text="未保存").wait_for()
            with page.expect_response("**/pleading-revise") as local_save:
                editor("#save").click()
            assert local_save.value.ok and local_save.value.json()["local"]
            editor("#dirty").filter(has_text="已保存").wait_for()
            editor("#close").click()
            page.locator("iframe[data-stella-editor]").wait_for(state="detached")
            assert temporary.locator(".pl-edit-document").count()==2
            local_id=local_save.value.json()["id"]
            assert fixture.post("details",id=batch_id)["local_drafts"]=={"defence":local_id}
            page.reload()
            temporary.locator(".wb-edit-draft").click()
            temporary.locator(".pl-edit-document").nth(1).wait_for()
            assert temporary.locator(".pl-edit-document").count()==2
            assert temporary.locator(".pl-file-heading").filter(has_text="二审答辩状.docx").locator(".pl-edit-document").count()==1
            with page.expect_response("**/pleading-editor") as reopened:
                primary.locator(".pl-edit-document").click()
            assert reopened.value.request.post_data_json==dict(case_id=0,version_id=local_id,kind="defence")
            first_page.filter(has_text="手改标记").wait_for(timeout=20000)
            editor("#close").click()
            page.locator("iframe[data-stella-editor]").wait_for(state="detached")
            # WorkBuddy follow-ups keep the unsaved sibling available only
            # through the original, still-live task.
            again=fixture.post("continue",source_id=batch_id,text="这两份文书有何区别？")["id"]
            fixture.read(again)
            fixture.submit(again,result="两份文书的审级不同。")
            page.reload()
            el(f'#wb-journal .wb-record-toggle[data-id="{again}"]').click()
            assert "这两份文书有何区别" in el("#wb-detail .cx-turn-output + .cx-user").inner_text()
            delivery_group=el("#wb-detail .cx-turn-output")
            delivery_group.locator(".pl-edit-document").nth(1).wait_for()
            assert delivery_group.locator(".pl-version-trigger").count()==1
            with page.expect_response("**/pleading-editor") as sibling:
                delivery_group.locator(".pl-file-heading").filter(has_text="二审答辩状.docx").locator(".pl-edit-document").click()
            assert sibling.value.request.post_data_json["id"]==batch_id
            first_page.filter(has_text="核验数量").wait_for(timeout=20000)
            editor("#close").click()
            page.locator("iframe[data-stella-editor]").wait_for(state="detached")
            assert not launcher.called
            assert not failures,failures
            print(engine,"pleadings passed")
        except Exception:
            capture("failure")
            print(failures,el("#wb-prepare-status").text_content(timeout=1000))
            raise
        finally:
            browser.close()


if __name__=="__main__":
    with patch.object(ui,"test_ui",exercise):
        ui.run()
