"""Isolated browser check: python -m tests.recommendations_browser [--webkit]."""
import datetime
import json
import mimetypes
import os
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright

from backend.database import connect_database
from backend.database_bootstrap import init_db
from backend.recommendations import create_router

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
ORIGIN = "http://stella.test"
TITLES = [
    ("建设工程", "工程价款结算与优先受偿权的举证要点", "核对结算文件、付款凭证与往来函件，按时间梳理送审、签收、核价和付款记录。分别列出无争议金额及尚待核实的变更签证。"),
    ("强制执行", "案外人执行异议之诉中买受人权利的审查顺序与证据组织", "从合同、占有、价款支付三个角度梳理事实，逐项核对关键时间与案卷页码。重点关注被查封财产的权属及当事人之间的合同履行情况。"),
    ("公司治理", "股权转让纠纷中的损失认定与审计资料核对", "对照交易文件与财务资料核对估值基准日、交割日及损益归属，分别列明公司损失和受让人主张的股权价值减损。"),
    ("商事仲裁", "仲裁协议效力争议的实务分析", "从主合同、补充协议和履行过程核对争议解决条款，梳理不同签约主体的意思表示、文件送达与实际履行。"),
]


def seed(conn):
    today = datetime.date.today()
    for i in range(28):
        domain, title, summary = TITLES[i % 4]
        date = (today - datetime.timedelta(days=i if i < 4 else 90 + i)).isoformat()
        if 4 <= i < 8:
            title, summary = [
                ("工程签证与设计变更的审查清单", "按施工阶段整理变更通知、现场签证和计量单，核对每笔增项的审批记录。"),
                ("执行程序中的不动产登记资料核查", "逐一比对登记时间、权利人和查封记录，区分各次查封对应的执行依据。"),
                ("股权转让协议中的价款调整条款", "复核交易各方约定的估值调整条件，整理交割审计报告和补充协议。"),
                ("仲裁文书送达记录的整理方法", "按送达对象和送达方式分类保存回执，核对签收日期及地址变更记录。")
            ][i - 4]
        elif i >= 8:
            title = f"专题 {i} · " + title
        if i == 3:
            title += "与多层次争议解决条款中先行协商义务的履行及相关证明材料的准备"
        conn.execute("""INSERT INTO articles(title,content,summary,domains,created_at,source_type,source_url,tags)
            VALUES(?,?,?,?,?,'url',?,'[]')""", (title, "正文" * (900 + 900 * i), "**要点**　" + summary,
            json.dumps([domain, ["合同法", "执行异议与复议", "证券法", "仲裁程序"][i % 4]]), date, "https://example.org/a"))
        if 4 <= i < 8:
            conn.execute("INSERT INTO notes(article_id,content,created_at) VALUES (?,?,?)", (i + 1, "笔记", date))
    date = today.isoformat()
    case = conn.execute("INSERT INTO case_manager_cases(title,created_at,updated_at) VALUES('匿名示例',?,?)", (date, date)).lastrowid
    conn.execute("INSERT INTO case_manager_todos(case_id,title,remind_at,created_at,updated_at) VALUES (?,'准备材料',?,?,?)",
                 (case, date, date, date))
    project = conn.execute("INSERT INTO research_projects(name,case_id,created_at,updated_at) VALUES('研究',?,?,?)",
                           (case, date, date)).lastrowid
    conn.execute("INSERT INTO research_project_articles(project_id,article_id,created_at) VALUES (?,2,?)", (project, date))


def check(browser, client):
    ctx = browser.new_context(viewport={"width": 1470, "height": 923}, service_workers="block", reduced_motion="reduce")
    page = ctx.new_page()
    page.set_default_timeout(6000)
    errors, requests = [], []
    fail_round = False
    page.on("pageerror", lambda error: errors.append((page.url, str(error))))
    page.add_init_script("if(window===top) localStorage.setItem('stella.welcome.dismissed.v1','1')")
    fixtures = {"/api/articles": {"articles": [], "total": 0}, "/api/domains": [], "/api/authors": [],
                "/api/national-laws/directory": {"items": []}, "/api/tag-categories": []}

    def handle(route):
        req = route.request
        url = urlsplit(req.url)
        if url.hostname != "stella.test":
            return route.abort()
        if url.path.startswith("/api/recommendations/"):
            requests.append(req.url)
            if fail_round and url.path.endswith("/today"):
                return route.fulfill(status=503, json={})
            res = client.request(req.method, url.path + "?" + url.query, content=req.post_data, headers={"Content-Type": "application/json"})
            return route.fulfill(json=res.json(), status=res.status_code)
        if url.path.startswith("/api/articles/") and url.path.split("/")[-1].isdigit():
            return route.fulfill(json={"id":int(url.path.split("/")[-1]),"title":"示例","content":"文章正文","domains":[],"tags":[]})
        if url.path.startswith("/api/notes/"):
            return route.fulfill(json=[])
        if url.path.startswith("/api/"):
            return route.fulfill(json=fixtures.get(url.path, {}))
        name = {"/": "index.html", "/recommendations": "recommendations.html"}.get(url.path, url.path.removeprefix("/static/"))
        file = (FRONTEND / name).resolve()
        if not file.is_relative_to(FRONTEND) or not file.is_file():
            return route.fulfill(status=404, body="")
        route.fulfill(body=file.read_bytes(), content_type=mimetypes.guess_type(file)[0] or "application/octet-stream")

    page.route("**/*", handle)
    page.goto(ORIGIN)
    page.wait_for_function("() => typeof appStartupComplete !== 'undefined' && appStartupComplete")
    toggle = page.locator("#home-recommend-toggle")
    panel = page.locator("#home-recommend-panel")
    assert not requests and not panel.is_visible() and toggle.get_attribute("aria-expanded") == "false"
    toggle.click()
    panel.locator(".home-recommend-card").first.wait_for()
    assert panel.locator(".home-recommend-card").count() == 3
    page.wait_for_load_state("networkidle")
    page.reload()
    panel.locator(".home-recommend-card").first.wait_for()
    toggle.click()
    assert not panel.is_visible()
    page.get_by_role("button", name="打开推荐页").first.click()
    frame = page.frame_locator('iframe[src="/recommendations"]')
    cards = frame.locator(".card")
    cards.first.wait_for()
    ids = lambda: cards.evaluate_all("cards => cards.map(c => Number(c.dataset.id))")
    def full():
        for key in ("must_read", "related_old"):
            assert frame.locator(f'[data-group="{key}"] .card').count() == 4
        assert len(set(ids())) == len(ids())

    full()
    first = ids()
    assert "**" not in cards.first.inner_text()
    assert first[0] == 2 and "日程" in cards.first.inner_text()
    page.mouse.move(0, 0)
    for width, height in [(1470, 923), (1440, 1380), (1024, 768), (920, 760), (440, 850), (375, 800), (320, 675)]:
        page.set_viewport_size({"width": width, "height": height})
        if width == 1024:
            page.evaluate("document.querySelector('iframe[src=\"/recommendations\"]').contentWindow.postMessage({type:'theme',dark:true},location.origin)")
            frame.locator('html.dark-mode').wait_for(state="attached")
        overflow = frame.locator('body').evaluate("""body => [body,...body.querySelectorAll('.card,.card-actions,.meta,.info')]
            .filter(el => el.scrollWidth > el.clientWidth + 1).map(el => [el.className,el.clientWidth, el.scrollWidth])""")
        assert not overflow, (width, overflow)
        if os.getenv("STELLA_RECOMMEND_PREVIEW") and width in (1440, 1024, 375):
            page.screenshot(path=f"{os.environ['STELLA_RECOMMEND_PREVIEW']}/daily-{width}.png", animations="disabled")
    page.set_viewport_size({"width": 1470, "height": 923})
    cards.last.scroll_into_view_if_needed()
    frame.locator(".hero.floating").wait_for()
    cards.first.evaluate("el => el.ownerDocument.defaultView.scrollTo(0,0)")
    frame.locator(".reading").first.click()
    frame.locator('.reading[aria-pressed=true]').wait_for()
    assert page.evaluate("id => JSON.parse(localStorage.legal_kb_article_status)[id]", first[0]) == "reading"
    frame.locator(".done").first.click()
    frame.locator('.done[aria-pressed=true]').wait_for()
    assert page.evaluate("id => JSON.parse(localStorage.legal_kb_article_status)[id]", first[0]) == "done"
    frame.locator(".swap").first.press("Enter")
    frame.locator(f'.card[data-id="{first[0]}"]').wait_for(state="detached")
    assert ids()[1:] == first[1:]
    full()
    swapped = ids()[0]
    frame.locator(".dismiss").first.click()
    frame.locator(f'.card[data-id="{swapped}"]').wait_for(state="detached")
    full()
    shown = ids()
    fail_round = True
    frame.locator("#refresh").click()
    frame.get_by_text("换批失败", exact=False).wait_for()
    assert ids() == shown
    fail_round = False
    frame.locator("#refresh").click()
    frame.get_by_text("第 2 轮", exact=False).wait_for()
    full()
    assert not set(ids()).intersection(first + shown + [swapped])
    for number in (3, 4):
        frame.locator("#refresh").click()
        frame.get_by_text(f"第 {number} 轮", exact=False).wait_for()
        full()
        assert swapped not in ids()
    chosen = ids()[0]
    frame.locator("#start").click()
    page.wait_for_function("id => tabState.tabs.some(t => t.type === TAB_TYPES.ARTICLE && t.data.articleId === id)", arg=chosen)
    page.evaluate("switchTab(tabState.tabs.find(t=>t.type===TAB_TYPES.RECOMMENDATIONS).id)")
    frame.locator(".ask").first.click()
    page.wait_for_function("id => askContext?.type === 'article' && askContext.id === id", arg=chosen)
    page.wait_for_load_state("networkidle")
    page.goto(ORIGIN + "/recommendations")
    page.locator(".card").first.wait_for()
    chosen = int(page.locator(".card").first.get_attribute("data-id"))
    page.locator(".title").first.click()
    page.wait_for_url(ORIGIN + "/")
    page.wait_for_function("id => appStartupComplete && tabState.tabs.some(t => t.type === TAB_TYPES.ARTICLE && t.data.articleId === id)", arg=chosen)
    page.wait_for_load_state("networkidle")
    page.goto(ORIGIN + "/recommendations")
    chosen = int(page.locator(".card").first.get_attribute("data-id"))
    page.locator(".ask").first.click()
    page.wait_for_url(ORIGIN + "/")
    page.wait_for_function("id => appStartupComplete && askContext?.type === 'article' && askContext.id === id", arg=chosen)

    # Leave fewer than eight eligible titles. A swap must not silently remove a card.
    for article in range(7, 29):
        client.post("/api/recommendations/feedback", json={"article_id": article, "action": "not_interested"})
    page.wait_for_load_state("networkidle")
    page.goto(ORIGIN + "/recommendations")
    page.locator(".card").first.wait_for()
    remaining = page.locator(".card").count()
    assert 5 <= remaining <= 6
    page.locator(".swap").first.click()
    page.get_by_text("没有其他可替换的文章").wait_for()
    page.locator("#refresh").click()
    page.get_by_text("本轮已包含全部可推荐文章").wait_for()
    assert page.locator(".card").count() == remaining
    page.locator(".dismiss").first.click()
    page.get_by_text("45 天内不再推荐这篇文章").wait_for()
    assert page.locator(".card").count() == remaining - 1
    assert not errors, errors
    print("Fold, saved preference, 4 rounds, status, swap, dismiss, retry, article, Q&A and viewport checks passed")
    ctx.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        path = Path(tmp) / "recommend.db"
        def get_db():
            return connect_database(path, close_on_exit=True)
        init_db(path, get_db)
        with get_db() as db:
            seed(db)
        app = FastAPI()
        app.include_router(create_router(get_db))
        if "--webkit" in sys.argv:
            browser = p.webkit.launch(headless=True, executable_path=os.getenv("STELLA_TEST_WEBKIT_PATH"))
        else:
            browser = p.chromium.launch(headless=True)
        with TestClient(app) as client:
            check(browser, client)
        browser.close()
