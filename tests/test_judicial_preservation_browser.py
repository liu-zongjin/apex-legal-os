"""Exercise the assembled SMS drawer and actual preservation API in isolation."""
import os
from pathlib import Path
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit


FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
API = "/api/case-manager/"


@unittest.skipUnless(os.environ.get("STELLA_RUN_BROWSER_TESTS") == "1", "isolated browser test")
class JudicialPreservationBrowser(unittest.TestCase):
    def test_confirm_two_assets_and_reopen(self):
        from playwright.sync_api import expect, sync_playwright
        from tests.test_judicial_messages import JudicialAutomationWorkflowTests

        fixture = JudicialAutomationWorkflowTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        local, path, _ = fixture.prepare_preservation()
        with fixture.db() as conn:
            conn.execute("""UPDATE case_manager_judicial_messages
                            SET suggested_case_id=1, workflow_status='suggested'""")
        confirmations = []
        errors = []
        asset = ("冻　结 示\u00a0例 公 司 名 下 测 试 银 行 账 户00001234 的 存 款 1234.56 元 ， "
                 "实 际 冻 结 0元，冻结期限为一年，至 2027 年 1 月 17 日（线上）。")
        formatted = "冻结示例公司名下测试银行账户00001234的存款1234.56元，实际冻结0元，冻结期限为一年，至2027年1月17日（线上）。"

        def serve(route):
            request = route.request
            url = urlsplit(request.url)
            if url.hostname != "sms.test":
                return route.abort()
            if url.path.startswith("/api/"):
                if request.method == "POST" and url.path == path + "/confirm":
                    confirmations.append(request.post_data_json)
                    result = local.post(url.path + "?" + url.query, json=confirmations[-1])
                elif request.method == "POST" and url.path == API + "preservations/recognize":
                    with patch("backend.case_manager.enhance_preservation_notice_with_ai", side_effect=RuntimeError("offline")):
                        result = local.post(url.path, content=request.post_data_buffer,
                                            headers={"content-type": request.headers["content-type"]})
                elif request.method == "GET" and url.path in {
                    fixture.sms_path, path, API + "case-lookup", API + "dashboard", API + "preservations",
                }:
                    result = local.get(url.path + "?" + url.query)
                else:
                    # Do not call native status, contacts, calendar, or court services.
                    return route.fulfill(json={"items": [], "total": 0, "authenticated": True, "server_reachable": True})
                return route.fulfill(status=result.status_code, content_type=result.headers["content-type"], body=result.content)
            name = "case-manager.html" if url.path == "/case-manager" else url.path.removeprefix("/static/")
            file = (FRONTEND / name).resolve()
            if file.is_relative_to(FRONTEND) and file.is_file():
                return route.fulfill(path=file)
            return route.fulfill(status=404, body="")

        with patch("backend.case_automation._set_court_document_default_tag"), patch(
            "backend.case_calendar.CaseCalendar.sync_calendar_item"
        ), patch("backend.judicial_messages.httpx.AsyncClient", side_effect=AssertionError("unexpected network call")), \
                sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1470, "height": 923}, locale="zh-CN",
                                    service_workers="block", reduced_motion="reduce")
            page.set_default_timeout(6000)
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route("**/*", serve)
            page.goto("http://sms.test/case-manager?tab=judicialMessages")
            page.locator(".jm-card .jm-actions .primary").click()
            target = page.locator('[name="jmDestination"][value="preservation"]')
            expect(target).to_be_checked()
            expect(page.locator("#jmCaseSearch")).to_have_value("示例案件")
            fields = page.locator("#jmProperties fieldset")
            expect(fields).to_have_count(2)
            jump = page.locator("#jmJumpProperties")
            expect(jump).to_contain_text("2 项财产 · 最早 2027-01-17 到期")
            target.uncheck()
            expect(jump).not_to_be_visible()
            expect(fields.first).not_to_be_visible()
            target.check()
            jump.click()
            expect(fields.first).to_be_in_viewport()
            for i, deadline in enumerate(["2028-12-31", "2027-01-17"]):
                group = fields.nth(i)
                expect(group.locator('[name="deadline_at"]')).to_have_value(deadline)
                expect(group.locator('[name="jmReference"]:checked')).to_have_count(2)
            fields.nth(1).locator('[name="asset_content"]').fill(asset)
            page.locator("#jmConfirmAction").click()
            written = page.locator(".jm-written")
            expect(written).to_have_count(2)
            self.assertEqual(len(confirmations), 1)
            self.assertEqual(confirmations[0]["preservation_records"][1]["asset_content"], asset)
            page.locator("#drawerCloseButton").click()
            page.locator(".jm-card .jm-actions").get_by_text("查看").click()
            expect(written).to_have_count(2)
            expect(written.nth(1)).to_contain_text(formatted)
            expect(target).to_have_count(0)
            self.assertEqual(written.locator("small").all_text_contents(), ["续封参考材料 2 份"] * 2)
            self.assertEqual(local.post(path + "/confirm", json=confirmations[0]).status_code, 200)
            page.goto("http://sms.test/case-manager?tab=preservations")
            cell = page.locator(".multi-text").filter(has_text="00001234")
            expect(cell).to_have_text(formatted)
            if not cell.is_visible():
                page.locator(".archive-toggle-row button").click()
            cell.click()
            field = page.locator(".matter-info dd").filter(has_text="00001234")
            self.assertEqual(field.inner_text(), formatted)
            page.evaluate("window.copyPlainText = async text => { window.copied = text; return true; }")
            field.click()
            self.assertEqual(page.evaluate("window.copied"), formatted)
            mixed = "冻 结 示 例 账 户 0001 0012 100.00 元，East Bank Co.，甲公司 乙公司\n地址　示例路 3 号"
            self.assertEqual(page.evaluate("value => formatPreservationText(value)", mixed),
                             "冻结示例账户0001 0012 100.00元，East Bank Co.，甲公司 乙公司\n地址　示例路 3 号")
            page.locator("#drawerFoot").get_by_text("编辑", exact=True).click()
            editor = page.locator('#preservationGroups [name="asset_content"]')
            expect(editor).to_have_value(asset)

            # A newly recognized draft should already be readable before saving.
            page.locator("#preservationNoticeText").fill(asset)
            page.locator("#recognizePreservationBtn").click()
            expect(editor).to_have_value(formatted)
            expect(page.locator(".preservation-recognition-item")).to_contain_text(formatted)
            expect(page.locator("#preservationNoticeText")).to_have_value(asset)
            page.set_viewport_size({"width": 390, "height": 844})
            page.goto("http://sms.test/case-manager?tab=preservations")
            card = page.locator(".mobile-card-subline").filter(has_text="00001234")
            expect(card).to_have_text(formatted)
            card.click()
            self.assertEqual(field.inner_text(), formatted)
            self.assertTrue(field.evaluate("el => el.scrollWidth <= el.clientWidth + 1"))
            for unit in ("1234.56元", "0元", "2027年1月17日"):
                self.assertTrue(field.get_by_text(unit, exact=True).evaluate("el => el.getClientRects().length === 1"))
            browser.close()

        self.assertFalse(errors)
        docs = local.get(path).json()["documents"]
        self.assertEqual([doc["status"] for doc in docs], ["archived", "archived", "discovered"])
        records = local.get(API + "preservations").json()["items"]
        self.assertEqual({row["deadline_at"]: row["asset_content"] for row in records},
                         {"2028-12-31": "查封测试公司名下示例路1号房屋", "2027-01-17": asset})
        self.assertEqual(len(records), 2)
