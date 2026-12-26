"""Exercise the Explore document and its production assets with local fixtures."""
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
RESPONSES = {
    "workspace": {"unread": 1, "recent_history": []},
    "sources": {"sources": [{"id": "example", "name": "匿名来源", "is_default": True}]},
    "domains": {"domains": []},
    "keywords": {"keywords": {}},
    "search": {"results": [{"title": "示例裁判", "url": "https://example.test/article", "body_text": "示例正文"}]},
    "history": {"history": []},
    "enterprise-options": {"companies": [{"name": "匿名示例企业"}]},
    "radar-inbox": {"unread": 0, "results": []},
}


def check(browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900}, service_workers="block")
    page.set_default_timeout(5000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def handle(route):
        url = urlsplit(route.request.url)
        if url.hostname != "stella.test":
            return route.abort()
        if url.path == "/knowledge-expand":
            return route.fulfill(path=FRONTEND / "knowledge-expand.html")
        if url.path.startswith("/static/"):
            asset = (FRONTEND / url.path[len("/static/"):]).resolve()
            if FRONTEND in asset.parents and asset.is_file():
                return route.fulfill(path=asset)
        if url.path.startswith("/api/knowledge-expand/"):
            data = RESPONSES.get(url.path.rsplit("/", 1)[-1])
            if data is not None:
                return route.fulfill(json=data)
        errors.append(url.path)
        return route.fulfill(status=404)

    page.route("**/*", handle)
    page.goto("http://stella.test/knowledge-expand")
    expect(page.locator("#searchBtn")).to_be_enabled()
    expect(page.locator("#resultsWrap")).to_be_hidden()
    page.get_by_title("调整检索范围").press("Enter")
    expect(page.locator("#filterDrawer")).to_be_in_viewport()
    expect(page.locator("#sourceGrid")).to_contain_text("匿名来源")
    page.keyboard.press("Escape")
    expect(page.get_by_title("调整检索范围")).to_be_focused()
    page.locator('[data-days="3"]').click()
    page.locator("#exploreTopic").fill("匿名争点")
    with page.expect_request("**/api/knowledge-expand/search") as submitted:
        page.locator("#searchBtn").click()
    assert submitted.value.post_data_json == {"query": "匿名争点", "sources": ["匿名来源"], "domains": [], "days": 3}
    page.get_by_role("button", name="示例裁判").click()
    expect(page.locator("#previewBody")).to_have_text("示例正文")
    expect(page.locator("#previewDrawer")).to_be_in_viewport()
    page.keyboard.press("Escape")
    page.reload()
    expect(page.locator("#searchBtn")).to_be_enabled()
    page.set_viewport_size({"width": 1024, "height": 768})
    page.evaluate("window.postMessage({type: 'theme', dark: true}, location.origin)")
    page.locator("body.dark-mode").wait_for()
    page.get_by_title("全部历史").click()
    page.locator("#historyModalBody").get_by_role("button").click()
    expect(page.locator("#resultsHeading")).to_have_text("匿名争点")
    expect(page.locator('[data-days="3"]')).to_have_attribute("aria-pressed", "true")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator('[data-explore-tab="enterprise"]').click()
    page.locator("#enterpriseArchiveBtn").click()
    page.get_by_role("option", name="匿名示例企业").click()
    expect(page.locator("#enterpriseSelectedChips")).to_contain_text("匿名示例企业")
    page.locator('[data-explore-tab="monitor"]').click()
    page.locator("#radarModalBody .radar-empty").wait_for()
    expect(page.locator("#radarUnreadBadge")).to_be_hidden()
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            check(browser)
        finally:
            browser.close()
