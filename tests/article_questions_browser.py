"""Exercise selection Q&A in the shipped reader with isolated, in-memory HTTP fixtures.

STELLA_RUN_BROWSER_TESTS=1 python3 -m tests.article_questions_browser [--browser webkit]
Set STELLA_AQ_SCREENSHOTS to an output directory for optional visual review.
"""
import argparse
import mimetypes
import os
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
ORIGIN = "http://127.0.0.1:17882"
DESKTOP = {"width": 1470, "height": 923}
MODEL = {"value": "deepseek-flash", "label": "DeepSeek V4.1 Flash 1214"}
SECOND_MODEL = {"value": "qianwen:qwen-flash", "label": "千问 Flash", "confirmation_version": "qwen-flash"}
CATALOG = [
    dict(provider="deepseek", label="DeepSeek", models=[MODEL]),
    dict(provider="qianwen", label="千问", models=[SECOND_MODEL]),
]
SOURCE = {"title": "中华人民共和国民法典", "url": "https://www.court.gov.cn/zixun/xiangqing/233181.html"}
PASSAGE = ("申请执行人在债权人撤销权诉讼中，取得撤销被执行人的行为但无给付内容的胜诉判决的，"
           "人民法院可以按照执行到期债权的法定程序，依法冻结被执行人依照《中华人民共和国民法典》"
           "第157条等规定对相对人所享有的权利，并通知该相对人向申请执行人履行。")
DOCUMENTS = ("债权受让人以自己的名义向人民法院申请强制执行时，应当提交生效法律文书，"
             "债权转让协议等债权受让证明文件，以及生效法律文书确定的权利人书面认可的相关材料。")
OTHER = "收入是指自然人基于劳务等非经营性原因所得和应得的工资、奖金、劳务报酬、稿费、咨询费等财物。"
ARTICLES = {
    1: dict(title="执行实务研读 · 撤销权判决与债权受让", domains=["强制执行", "合同法", "债权人撤销权"],
            summary="本文梳理债权人撤销权判决的执行路径，以及债权受让人直接申请执行时应当提交的材料。",
            content=f"""
            <h2>一、执行申请、受理与启动</h2>
            <h3>（一）债权人撤销权判决的执行</h3>
            <p>执行过程中，申请执行人依照《中华人民共和国民法典》第538条、第539条以及《最高人民法院关于适用〈中华人民共和国民法典〉合同编通则若干问题的解释》第46条等规定，
            在债权人撤销权诉讼中，取得具有被执行人的相对人向被执行人返还财产、折价补偿或者履行到期债务等给付内容的生效判决，并申请在执行案件中增加被执行人的相对人为被执行人，将该撤销权诉讼判决与本案合并执行的，人民法院应予支持。</p>
            <p>{PASSAGE.replace('无给付内容', '<strong>无给付内容</strong>')}</p>
            <p>债权人依据其与债务人的诉讼所产生的生效法律文书以及具有债务人的相对人向债务人返还财产、折价补偿或者履行到期债务等给付内容的债权人撤销权生效判决，或者依据既明确了债权人与债务人之间的债权债务关系，又包含债务人的相对人向债务人返还财产、折价补偿或者履行到期债务等给付内容的撤销权诉讼生效判决，以债务人、债务人的相对人为被执行人申请执行的，人民法院应当依法受理。</p>
            <h3>（二）债权受让人直接申请执行</h3>
            <p>{DOCUMENTS.replace('书面认可', '<strong>书面认可</strong>')}</p>
            <p>人民法院应当对上述材料进行必要的审查。债权转让协议约定的内容明确具体，转让协议及书面认可经权利人签名或者盖章，且不存在权利人作为其他未结案件被执行人、转让债权违反法律、行政法规，损害国家利益、社会公共利益或者他人合法权益的情形的，人民法院应予受理。</p>
            <h3>（三）债权转让异议的审查</h3>
            <p>被执行人或者其他权利主体提出异议的，应当参照《最高人民法院关于民事执行中变更、追加当事人若干问题的规定》第9条规定，对债权是否依法转让进行审查。不符合依法转让条件的，裁定驳回执行申请。</p>""".strip()),
    2: dict(title="执行实务研读 · 收入的认定", domains=["债权执行"], summary="", content=f"<p>{OTHER}</p>"),
}
QUESTION = "判决没有给付内容，还能怎样执行？"
FOLLOWUP = "这里冻结的是谁的权利？"
MATERIALS = "受让人申请执行要提交哪些材料？"
INCOME = "文中提到哪些收入？"
ANSWERS = {
    QUESTION: ("**可以按到期债权程序处理。**\n\n先看判决主文。若只撤销了行为，未判令相对人给付，"
               "文中给出了两步处理方式。\n\n1. 冻结被执行人对相对人享有的返还等请求权。\n2. 通知相对人向申请执行人履行。"),
    FOLLOWUP: "冻结的是被执行人对相对人享有的权利，例如请求返还财产的权利。",
    MATERIALS: "本段列出三类材料。生效法律文书、债权受让证明文件和原权利人书面认可的相关材料。",
    INCOME: "本段列举了工资、奖金、劳务报酬、稿费和咨询费。\n\n" + "\n\n".join(
        f"**{i}. {item}**\n\n阅读时可分别标出{item}的支付主体、约定金额、应付日期和实际到账日期，再与已支付的凭证核对。"
        for i, item in enumerate(("工资", "奖金", "劳务报酬", "稿费", "咨询费"), 1)
    ),
}


class ReaderFixture:
    def __init__(self):
        self.threads = {1: {}, 2: {}}
        self.posts = []
        self.fail_next = False
        self.global_writes = []

    def route(self, route):
        request = route.request
        if not request.url.startswith(ORIGIN + "/"):
            return route.abort()
        path = urlsplit(request.url).path
        if path == "/" or path.startswith("/static/"):
            file = FRONTEND / ("index.html" if path == "/" else path[len("/static/"):])
            if file.is_file() and FRONTEND in file.resolve().parents:
                return route.fulfill(path=file, content_type=mimetypes.guess_type(file)[0])
            return route.fulfill(status=404, body="")
        # Includes /api/ask-article, /api/ai-ask/history/save and POST /api/notes.
        if request.method not in ("GET", "HEAD") and path.startswith(("/api/ask", "/api/ai-ask", "/api/notes")):
            self.global_writes.append((request.method, path))
        data = {}
        if path == "/api/ai-ask-models":
            data = dict(groups=CATALOG, default_model=MODEL["value"])
        elif path == "/api/articles":
            data = dict(articles=[], total=0, page=1, page_size=20)
        elif path in {"/api/notes/1", "/api/notes/2", "/api/domains", "/api/tag-categories"}:
            data = []
        elif match := re.fullmatch(r"/api/articles/([12])", path):
            key = int(match[1])
            data = dict(ARTICLES[key], id=key, source_type="manual", tags=[], created_at="2026-12-18")
        elif match := re.fullmatch(r"/api/articles/([12])/questions(?:/([\w-]+))?", path):
            if self.fail_next and request.method == "POST":
                self.fail_next = False
                self.posts.append((int(match[1]), request.post_data_json))
                return route.fulfill(status=502, json={"detail": "模型未完成请求，请重试。"})
            data = self.questions(request, int(match[1]), match[2])
        return route.fulfill(json=data)

    def questions(self, request, article, thread):
        threads = self.threads[article]
        if request.method == "DELETE":
            del threads[thread]
            return {"ok": True}
        if request.method == "GET":
            if thread:
                return threads[thread]
            rows = []
            for record in reversed(threads.values()):
                first, last = record["items"][0], record["items"][-1]
                rows.append(dict(id=last["id"], thread_id=last["thread_id"], selected_text=record["selected_text"][:120],
                                 question=first["question"], created_at=last["created_at"], turn_count=len(record["items"])))
            return dict(items=rows, has_more=False)
        assert request.method == "POST" and thread is None
        payload = request.post_data_json
        self.posts.append((article, payload))
        index = len(self.posts)
        thread = payload.get("thread_id")
        if not thread:
            thread = f"{index:032x}"
            threads[thread] = dict(thread_id=thread, selected_text=payload["selected_text"],
                                   selection_anchor=payload["selection_anchor"], items=[], has_more=False)
        model = next(m for m in (MODEL, SECOND_MODEL) if m["value"] == payload["model"])
        turn = dict(id=index, thread_id=thread, question=payload["question"], answer=ANSWERS[payload["question"]],
                    model_used=model["value"], model_label=model["label"], web_status="native" if payload["web"] else "off",
                    web_search_warning="", external_sources=[SOURCE] if payload["web"] else [],
                    created_at=datetime.now().astimezone().isoformat())
        threads[thread]["items"].append(turn)
        return turn


def open_article(page, key):
    page.evaluate("([id, title]) => openArticleInTab(id, title)", [key, ARTICLES[key]["title"]])
    tab = page.locator(f'.tab-page.active[data-article-id="{key}"]')
    tab.locator(".tab-article-body-text p").first.wait_for()
    return tab


def select_passage(page, tab, text, context_menu=False):
    paragraph = tab.locator(".tab-article-body-text p").filter(has_text=text)
    point = paragraph.evaluate("""p => {
        p.scrollIntoView({block:'center',behavior:'instant'});
        const range = document.createRange();
        range.selectNodeContents(p);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        const rect = range.getClientRects()[0];
        return [rect.left + 8, rect.top + rect.height / 2];
    }""")
    assert page.evaluate("window.getSelection().toString().trim()") == text
    if context_menu:
        if page.context.browser.browser_type.name == "webkit":
            assert page.evaluate("([x,y]) => apexOpenSelectionMenuAtPoint(x / innerWidth, y / innerHeight)", point)
        else:
            page.mouse.click(*point, button="right")
        return page.locator(".stella-page-context-menu").get_by_role("menuitem", name=re.compile(r"问\s*AI"))
    paragraph.dispatch_event("mouseup", {"button": 0})
    return page.locator(".reader-selection-menu .aq-ask")


def check_layout(side):
    expect(side.locator(".aq-panel")).to_be_visible()
    assert side.evaluate("""side => {
        const bounds = side.getBoundingClientRect();
        const nodes = [side, ...side.querySelectorAll('.aq-panel,.aq-turn,.aq-record,.aq-switch,.aq-send,.aq-input')];
        return bounds.left >= -1 && bounds.right <= innerWidth + 1 && nodes.every(node => {
            const box = node.getBoundingClientRect();
            return !box.width || (box.left >= bounds.left - 1 && box.right <= bounds.right + 1 &&
                node.scrollWidth <= node.clientWidth + 1);
        });
    }"""), "article Q&A content overflows the reader rail"


def check_highlight(tab, text):
    assert tab.evaluate("""(tab, text) => {
        if (!CSS.highlights || !window.Highlight) return true;
        const marks = CSS.highlights.get('stella-article-question');
        return !!marks && [...marks].some(range =>
            tab.contains(range.startContainer) && range.toString().trim() === text);
    }""", text), "the original text should stay highlighted while the composer has focus"


def check_retry(page, panel, fixture):
    panel.locator(".aq-model").click()
    panel.locator(".aq-model-menu button").filter(has_text=SECOND_MODEL["label"]).click()
    expect(panel.locator(".aq-model")).to_contain_text(SECOND_MODEL["label"])
    panel.locator(".aq-web").click()
    expect(panel.locator(".aq-web")).to_have_attribute("aria-pressed", "false")
    field, send = panel.locator(".aq-input"), panel.locator(".aq-send")
    field.fill(INCOME)
    sent = len(fixture.posts)
    send.click()
    dialog = page.get_by_role("alertdialog")
    expect(dialog).to_contain_text(SECOND_MODEL["confirmation_version"])
    dialog.locator('[data-confirm="cancel"]').click()
    expect(field).to_have_value(INCOME)
    expect(send).to_be_enabled()
    assert len(fixture.posts) == sent

    fixture.fail_next = True
    send.click()
    dialog.locator('[data-confirm="accept"]').click()
    expect(panel.locator(".aq-error")).to_contain_text("请重试")
    expect(field).to_have_value(INCOME)
    expect(field).to_be_editable()
    expect(panel.locator(".aq-turn")).to_have_count(0)
    assert len(fixture.posts) == sent + 1 and not fixture.threads[2]
    send.click()
    turn = panel.locator(".aq-turn")
    expect(turn).to_contain_text("稿费和咨询费")
    expect(turn).to_contain_text(SECOND_MODEL["label"])
    expect(turn).to_contain_text("未联网")
    expect(turn.locator(".aq-sources")).to_have_count(0)
    expect(panel.locator(".aq-error")).to_be_hidden()
    assert len(fixture.posts) == sent + 2 and fixture.posts[-2] == fixture.posts[-1]
    payload = fixture.posts[-1][1]
    assert payload["model"] == SECOND_MODEL["value"] and payload["web"] is False
    assert turn.evaluate("""turn => {
        const box = turn.closest('.aq-scroll').getBoundingClientRect();
        const question = turn.querySelector('.aq-question').getBoundingClientRect();
        const answer = turn.querySelector('.aq-answer').getBoundingClientRect();
        return question.top >= box.top - 1 && answer.top >= box.top - 1 &&
            answer.top + 30 < box.bottom && answer.bottom > box.bottom;
    }"""), "long answer should open at the question and first line of the answer"
    scroller = panel.locator(".aq-scroll")
    scroller.evaluate("node => node.scrollTop = node.scrollHeight")
    expect(turn.locator(".aq-evidence")).to_be_in_viewport()
    expect(turn.locator(".aq-question")).not_to_be_in_viewport()
    expect(field).to_be_in_viewport()


def run(browser, screenshots):
    fixture, errors = ReaderFixture(), []
    context = browser.new_context(viewport=DESKTOP, service_workers="block", reduced_motion="reduce", locale="zh-CN")
    context.route("**/*", fixture.route)
    context.add_init_script("if (window === top) localStorage.setItem('stella.welcome.dismissed.v1', '1')")
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(8000)

    def capture(name):
        if screenshots:
            page.mouse.move(1, 1)
            page.screenshot(path=Path(screenshots) / f"{name}.png", animations="disabled", caret="hide")

    page.goto(ORIGIN)
    page.wait_for_function("appStartupComplete")
    tab = open_article(page, 1)
    side = tab.locator(".tab-article-notes")
    draft = side.locator(".note-textarea")
    width = side.bounding_box()["width"]
    draft.fill("复核债权转让的证明材料")
    select_passage(page, tab, DOCUMENTS, context_menu=True).click()
    expect(side.locator(".aq-quote-text")).to_contain_text(DOCUMENTS[:12])
    side.locator(".aq-input").fill(MATERIALS)
    side.locator(".aq-send").click()
    expect(side.locator(".aq-turn")).to_contain_text("三类材料")
    side.locator('.aq-switch [data-pane="notes"]').click()
    expect(draft).to_be_visible()
    expect(draft).to_have_value("复核债权转让的证明材料")
    draft.fill("")

    ask = select_passage(page, tab, PASSAGE)
    expect(ask).to_be_visible()
    capture("selection")
    ask.click()
    panel = side.locator(".aq-panel")
    expect(panel.locator(".aq-web")).to_have_attribute("aria-pressed", "true")
    expect(panel.locator(".aq-fast")).to_contain_text("快速")
    expect(panel.locator(".aq-model")).to_contain_text(MODEL["label"])
    expect(panel.locator(".aq-quote-text")).to_contain_text(PASSAGE[:12])
    expect(panel.locator(".aq-input")).to_be_focused()
    assert abs(width - side.bounding_box()["width"]) <= 1
    check_layout(side)
    panel.locator(".aq-input").fill(QUESTION)
    check_highlight(tab, PASSAGE)
    capture("ready")
    panel.locator(".aq-input").press("Enter")
    expect(panel.locator(".aq-turn")).to_contain_text("到期债权程序")
    assert fixture.posts[-1][0] == 1
    first = fixture.posts[-1][1]
    assert first["web"] is True and first["model"] == MODEL["value"] and first["selected_text"] == PASSAGE
    assert first["selection_anchor"]["quote"] == PASSAGE and first["selection_anchor"]["prefix"]
    expect(panel.locator(".aq-sources a")).to_have_attribute("href", SOURCE["url"])
    check_layout(side)
    check_highlight(tab, PASSAGE)
    capture("answer")
    page.evaluate("setThemeMode('dark')")
    check_layout(side)
    capture("answer-dark")
    page.set_viewport_size({"width": 970, "height": 760})
    check_layout(side)
    page.set_viewport_size({"width": 430, "height": 820})
    if not side.is_visible():
        tab.locator(".reader-notes-toggle").click()
    check_layout(side)
    capture("narrow-dark")
    assert side.evaluate("""rail => {
        const pixel = document.createElement('canvas').getContext('2d');
        pixel.fillStyle = getComputedStyle(rail).backgroundColor;
        pixel.fillRect(0, 0, 1, 1);
        return pixel.getImageData(0, 0, 1, 1).data[3] === 255;
    }"""), "article text must not show through the narrow, dark sidebar"
    page.set_viewport_size(DESKTOP)
    page.evaluate("setThemeMode('light')")
    panel.locator(".aq-input").fill(FOLLOWUP)
    panel.locator(".aq-send").click()
    expect(panel.locator(".aq-turn").last).to_contain_text("请求返还财产的权利")
    expect(panel.locator(".aq-turn")).to_have_count(2)
    assert len(fixture.posts) == 3 and fixture.posts[-1][0] == 1
    assert "selection_anchor" not in fixture.posts[-1][1] and "selected_text" not in fixture.posts[-1][1]
    thread = fixture.posts[-1][1]["thread_id"]
    assert fixture.threads[1][thread]["selected_text"] == PASSAGE
    panel.locator(".aq-history").click()
    expect(panel.locator(".aq-record")).to_have_count(2)
    check_layout(side)
    capture("history")
    page.evaluate("setThemeMode('dark')")
    capture("history-dark")
    page.evaluate("setThemeMode('light')")

    other = open_article(page, 2)
    select_passage(page, other, OTHER).click()
    second = other.locator(".aq-panel")
    expect(second).not_to_contain_text(QUESTION)
    check_retry(page, second, fixture)
    second.locator(".aq-history").click()
    expect(second.locator(".aq-record")).to_have_count(1)
    expect(second.locator(".aq-record")).to_contain_text(INCOME)
    assert fixture.posts[-1][0] == 2 and fixture.posts[-1][1]["selected_text"] == OTHER

    # After a full reload, the only source of saved turns should be this article's endpoint.
    page.reload()
    page.wait_for_function("appStartupComplete")
    open_article(page, 1)
    side.locator('.aq-switch [data-pane="questions"]').click()
    expect(panel.locator(".aq-record")).to_have_count(2)
    expect(panel).not_to_contain_text(INCOME)
    panel.locator(".aq-record").filter(has_text=QUESTION).click()
    expect(panel.locator(".aq-turn")).to_have_count(2)
    expect(panel).to_contain_text(FOLLOWUP)
    check_highlight(tab, PASSAGE)
    tab.locator(".tab-article-body").evaluate("el => el.scrollTop = el.scrollHeight")
    panel.locator(".aq-locate").click()
    expect(tab.locator(".tab-article-body-text p").filter(has_text=PASSAGE)).to_be_in_viewport()
    assert page.evaluate("window.getSelection().toString().trim()") == PASSAGE
    panel.locator(".aq-delete").click()
    page.locator('[role="alertdialog"] [data-confirm="cancel"]').click()
    expect(panel.locator(".aq-turn")).to_have_count(2)
    panel.locator(".aq-delete").click()
    page.locator('[role="alertdialog"] [data-confirm="accept"]').click()
    expect(panel.locator(".aq-record")).to_have_count(1)
    expect(panel.locator(".aq-record")).to_contain_text(MATERIALS)
    assert thread not in fixture.threads[1] and len(fixture.threads[2]) == 1
    assert not fixture.global_writes, fixture.global_writes
    assert not page.evaluate("""query => [localStorage, sessionStorage].some(
        store => Object.values(store).some(value => value.includes(query)))""", QUESTION)
    assert not errors, errors
    context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", choices=("chromium", "webkit"), default="chromium")
    parser.add_argument("--webkit-path", type=Path, help="Bundled ms-playwright/webkit-*/pw_run.sh")
    args = parser.parse_args()
    if os.getenv("STELLA_RUN_BROWSER_TESTS") != "1":
        parser.error("Set STELLA_RUN_BROWSER_TESTS=1 for this isolated browser check")
    if args.webkit_path and (args.browser != "webkit" or
                             not args.webkit_path.resolve().match("ms-playwright/webkit-*/pw_run.sh")):
        parser.error("--webkit-path requires --browser webkit and the bundled Playwright launcher")
    with sync_playwright() as playwright:
        if args.browser == "webkit":
            browser = playwright.webkit.launch(headless=True, executable_path=args.webkit_path)
        else:
            browser = playwright.chromium.launch(headless=True)
        try:
            run(browser, os.getenv("STELLA_AQ_SCREENSHOTS"))
        finally:
            browser.close()
    print(f"{args.browser}: article selection, sidebar, follow-up and history isolation passed")
