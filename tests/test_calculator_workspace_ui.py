"""Isolated calculator interactions using the bundled Playwright Chromium."""
import os
from pathlib import Path
from urllib.parse import urlsplit

import pytest


FRONTEND = Path(__file__).resolve().parents[1] / "frontend"


def serve_calculator(route):
    url = urlsplit(route.request.url)
    if url.hostname == "calculator.test":
        if url.path == "/interest-calculator":
            return route.fulfill(path=FRONTEND / "interest-calculator.html")
        if url.path.startswith("/static/"):
            asset = (FRONTEND / url.path.removeprefix("/static/")).resolve()
            if asset.is_relative_to(FRONTEND) and asset.is_file():
                return route.fulfill(path=asset)
        if url.path.startswith("/api/calculator-history"):
            return route.fulfill(json={"history": [] if route.request.method == "GET" else None})
    return route.abort()


@pytest.mark.skipif(os.getenv("STELLA_RUN_BROWSER_TESTS") != "1", reason="Opt-in browser test")
def test_calculator_edits_and_results():
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright, playwright.chromium.launch(headless=True) as browser:
        page = browser.new_page(viewport={"width": 1024, "height": 768}, reduced_motion="reduce",
                                locale="zh-CN", service_workers="block")
        page.route("**/*", serve_calculator)
        page.add_init_script("""Object.defineProperty(navigator, 'clipboard', {
            value: {writeText: async text => { window.copied = text; }}
        })""")
        page.goto("https://calculator.test/interest-calculator")
        el = page.locator
        expect(el("#params-card .btn-primary")).to_be_in_viewport()
        expect(el("#delayed-interest-range")).to_be_hidden()
        el("#smart-parse-text").fill("以本金100万元为基数，自2021年1月1日起至2022年1月1日止，按一年期LPR四倍计算。")
        el("#smart-parse-btn").click()
        expect(el(".seg-multiplier")).to_have_value("4")
        el(".seg-principal").fill("360000")
        el(".seg-mode-select").click()
        page.get_by_role("listbox").get_by_role("option", name="按固定利率").click()
        el(".seg-fixed-rate").fill("")
        page.get_by_role("button", name="添加利率区间").click()
        expect(el(".seg-fixed-rate").first).to_have_value("")
        el(".seg-fixed-rate").first.fill("12")
        page.get_by_role("button", name="添加利率区间").click()
        page.get_by_role("button", name="利率区间 2", exact=True).click()
        page.evaluate("window.scrollBy(0, 70)")
        page.wait_for_function("() => document.querySelector('.rate-seg-card:nth-child(2)').getBoundingClientRect().top < 60")
        expect(el(".page-index-btn.active")).to_have_text("利率区间 2")
        el(".rate-seg-del").last.click()
        el(".rate-seg-del").last.click()
        expect(el(".seg-start")).to_have_value("2021-01-01")
        expect(el(".seg-mode-select")).to_have_value("fixed")
        expect(el(".seg-principal")).to_have_value("360000")
        expect(el(".seg-fixed-rate")).to_have_value("12")
        el("#params-card .btn-primary").click()
        expect(el("#total-amount")).to_be_in_viewport()
        el("#total-amount").click()
        assert page.evaluate("window.copied") == el("#total-amount").get_attribute("data-value")

        # Escape cancels the nested confirmation without discarding rate edits.
        el("#lpr-settings").click()
        el(".add-lpr-btn").click()
        last_rate = el('#lpr-edit-tbody input[type="number"]').last
        last_rate.fill("1.25")
        page.get_by_role("button", name="恢复默认").click()
        page.keyboard.press("Escape")
        expect(el("#lpr-modal")).to_be_visible()
        expect(last_rate).to_have_value("1.25")
        page.keyboard.press("Escape")
        expect(el("#lpr-settings")).to_be_focused()

        el("#interest-tool-tab").press("ArrowRight")
        el("#fee-amount").fill("100000")
        el("#guarantee-rate").press("Enter")
        el("#court-fee-grid button").first.click()
        assert page.evaluate("window.copied") == "2300.00"
        el("#risk-fee-tool-tab").click()
        el("#risk-fee-amount").fill("100000")
        el("#risk-fee-amount").press("Enter")
        expect(el("#risk-fee-result-grid")).to_contain_text("18,000.00")
        page.set_viewport_size({"width": 390, "height": 844})
        for tab in ("interest", "fee", "risk-fee"):
            el(f"#{tab}-tool-tab").click()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        el("#interest-tool-tab").click()
        assert el("#result-section .table-wrap").evaluate("el => el.scrollWidth <= el.clientWidth")
