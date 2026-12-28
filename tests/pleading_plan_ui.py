"""Offline UI test of the real planning card, using Playwright's bundled Chromium."""
from pathlib import Path
import os

from playwright.sync_api import sync_playwright


STATIC = Path(__file__).resolve().parents[1] / "frontend"

SETUP = """() => {
const node=(tag,text,cls)=>{const el=document.createElement(tag);el.textContent=text||'';el.className=cls||'';return el;};
const button=(text,fn,cls='wb-tool')=>{const b=node('button',text,cls);b.onclick=fn;return b;};
window.calls=[];
window.tasks=[];
window.agent='harness';
const composer=window.StellaPleadings({
    node,button,getCurrent:()=>({agent:'DeepSeek Harness',agentKey:window.agent}),
    api:(op,body)=>{
      calls.push({op,body});
      if(op==='pleading-resplit') return new Promise((resolve,reject)=>{
        window.finish=()=>resolve({points:body.plan.split(/(?=另据)/).map(text=>({
          text,issue:'争点',opinion:'试拟意见',source:'待核',doubt:'无'
        }))});
        window.fail=()=>reject(new Error('模拟网络中断'));
      });
      return Promise.resolve({id:body.id,running:true});
    },
    prefill:d=>window.prefill=d,onDraftStarted:t=>tasks.push(t)
});
const plan=['签收','付款','管辖'].map((issue,i)=>
  '争点　'+issue+'\\n意见　'+['签收单真实','核对60万元','管辖异议'][i]+'\\n出处　A'+(i+1)+'\\n疑点　无'
).join('\\n\\n');
window.show=(id='a',archived=false)=>{
  const host=document.querySelector('main');host.replaceChildren();
  composer.delivery(host,{state:'done',id,archived,case_id:3,remaining:archived?0:60,
     draft_result:{review_key:id,plan}});
};
show();
}"""


def run():
    if os.environ.get("STELLA_RUN_BROWSER_TESTS") != "1":
        raise SystemExit("请仅在单项测试时启用 STELLA_RUN_BROWSER_TESTS=1")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport=dict(width=900, height=760), reduced_motion="reduce")
        page.set_default_timeout(3500)
        page.route("**/*", lambda route: route.abort())
        failures = []
        page.on("pageerror", lambda error: failures.append(str(error)))
        page.set_content('<body class="workbuddy-standalone"><main class="workbuddy-page wb-enhanced"></main></body>')
        for file in ("apex-design-tokens.css", "style.min.css", "color-theme.css", "settings-return.css", "workbuddy-settings.css", "pleading-composer.css"):
            page.add_style_tag(path=str(STATIC / file))
        for file in ("pleading-goals.js", "pleading-plan.js", "pleading-composer.js"):
            page.add_script_tag(path=str(STATIC / file))
        page.evaluate(SETUP)
        btn = lambda name: page.get_by_role("button", name=name, exact=True)
        click = lambda name: btn(name).click()
        full = page.get_by_label("起草方案全文")
        values = page.evaluate
        assert page.locator(".pl-point").count() == 3
        if os.getenv("STELLA_UI_CAPTURE"):
            page.locator(".pl-review").screenshot(path=str(Path(os.environ["STELLA_UI_CAPTURE"])/"harness-plan.png"))
        click("排除第 3 项")
        click("修改第 1 项")
        page.get_by_label("第 1 项方案").fill("签收单与判决一致")
        click("完成修改第 1 项")
        click("全文编辑")
        initial = full.input_value()
        assert "管辖" not in initial and "签收单与判决一致" in initial
        full.fill(initial.replace("60万元", "55万元"))
        click("逐项审阅")
        assert btn("采纳第 3 项").is_visible()
        assert "55万元" in page.locator(".pl-point").nth(1).inner_text()
        click("全文编辑")
        assert not values("calls")
        first = "合并签收与付款意见，暂计60万元。另据签收单与付款回单核对。"
        full.fill(first)
        click("原分项对照")
        assert not btn("采纳第 3 项").count()
        click("全文编辑")
        click("一键重新拆分")
        latest = first.replace("60万元", "55万元")
        full.fill(latest)
        values("finish()")
        assert not btn("采纳拆分").count() and "过期" in page.locator('[role="status"]').inner_text()
        for action in ("取消拆分", "失败", "不采纳", "采纳拆分"):
            click("一键重新拆分")
            if action == "取消拆分":
                click(action)
                values("finish()")
            elif action == "失败":
                values("show();fail()")
            else:
                values("finish()")
                assert btn("确认方案并起草").is_disabled()
                click(action)
            if action == "采纳拆分":
                assert page.locator(".pl-point").count() == 2
                click("全文编辑")
            assert full.input_value() == latest and not values("tasks")
        values("show()")
        assert full.input_value() == latest
        page.set_viewport_size({"width": 360, "height": 700})
        assert page.locator(".pl-review").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
        click("确认方案并起草")
        assert values("calls.at(-1)") == dict(op="pleading-confirm", body=dict(id="a",plan=latest,review_key="a"))
        assert values("tasks.length") == 1
        values("show('b')")
        click("全文编辑")
        full.fill("")
        assert btn("确认方案并起草").is_disabled()
        full.fill(latest)
        click("确认方案并起草")
        assert values("calls.at(-1).body.plan") == latest and values("tasks.length") == 2
        values("show('c',true)")
        click("全文编辑")
        full.fill(latest)
        click("带入最新全文并重新选材")
        assert values("prefill.text") == latest and values("prefill.scope") is None
        assert not values("prefill.files || prefill.paths.length")
        values("window.StellaWorkBuddy={harness:{readOnly:()=>true}};show('readonly',true)")
        assert not page.locator(".pl-review button").count()
        assert "只读" in page.locator(".pl-result").inner_text()
        assert not failures, failures
        browser.close()


if __name__ == "__main__":
    run()
    print("Harness 方案逐项、全文、异步拆分、起草与重新选材检查通过")
