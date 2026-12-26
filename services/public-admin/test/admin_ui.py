"""Run explicitly with STELLA_RUN_BROWSER_TESTS=1. All requests stay in Playwright."""
import argparse
from datetime import date, datetime, timedelta
import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import sync_playwright

PUBLIC = Path(__file__).resolve().parents[1] / "public"
ORIGIN = "https://admin.example.test"
DAY = date(2026, 12, 26)
START = int(datetime.fromisoformat("2026-12-26T00:00:00+08:00").timestamp())
NOW = START + 50880
COUNTS = [62, 73, 52, 75, 82, 91, 74, 64, 88, 94, 119, 112, 96, 120, 100,
          94, 130, 123, 106, 144, 153, 127, 136, 105, 118, 148, 175, 165, 143, 158]
CSP = "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; base-uri 'none'; form-action 'self'"


def rows(labels):
    return [{"label": s, "count": 146 // (i + 1), "visitors": 93 // (i + 1)} for i, s in enumerate(labels)]


def website(days, device):
    values = [c // (1 if device == "all" else 4) for c in (COUNTS * 3)[-days:]]
    trend = [{"day": str(DAY - timedelta(days=days-i-1)), "pageviews": c, "visitors": c // 2, "clicks": 0}
             for i, c in enumerate(values)]
    total = sum(values)
    last = 14 if days == 1 else 24
    return dict(as_of=NOW, start=START-86400*(days-1), started_at=START-86400*100, days=days,
                device=device, visitors=total//3, pageviews=total, sessions=total//2, recent_visitors=6,
                clicks=0, download_visitors=0, copies=219, copy_successes=142, video_plays=306,
                chapter_seeks=219, assistant_clicks=219, tabs=267, trend=trend,
                hours=[{"label": str(i), "count": total//last + int(i < total % last)} for i in range(last)],
                sources=rows(["直接访问 / 未知", "docs.example.org", "long-name-" * 8 + ".test"]),
                countries=rows(["CN", "US"]), systems=rows(["macOS", "Windows", "iOS"]),
                browsers=rows(["Safari", "Chrome"]), devices=rows(["desktop", "mobile", "tablet"]),
                landings=rows(["home", "download-guide"]), sections=rows(["cases", "knowledge"]),
                copy_targets=rows(["mac", "windows"]), tab_targets=rows(["arm", "windows", "intel"]),
                assistant_targets=rows(["codex", "workbuddy"]), chapter_targets=rows(["intro", "case-create"]))


def summary():
    return dict(as_of=NOW, installations=2186, today_active=158, online=99, active_month=814,
                activity_history_since=START-86400*50, application_clean_since=START-86400*27,
                days=[{"day": str(DAY - timedelta(days=29-i)), "count": c} for i, c in enumerate(COUNTS)],
                systems=[{"system": "mac", "count": 537}, {"system": "windows", "count": 277}],
                versions=[{"channel": "source", "version": "2026110501", "count": 428}],
                downloads={"total": 11, "checked_at": NOW,
                           "assets": [{"name": "Stella-"+"example-"*14+".zip", "release": "v1", "count": 11}]})


def traffic():
    def series(count, uniques):
        return [dict(timestamp=str(DAY-timedelta(days=i))+"T00:00:00Z", count=count, uniques=uniques) for i in range(14)]
    return dict(days=[dict(day=str(DAY-timedelta(days=i)), views=35, clones=10,
                           view_uniques=18, clone_uniques=5) for i in range(40)],
                updated_at=NOW, views=dict(count=490, uniques=86, views=series(35, 18)),
                clones=dict(count=140, uniques=39, clones=series(10, 5)), referrers=[], paths=[])


def announcements():
    return [
        dict(id="1", title="周五晚间维护提醒", body="本周五 22:00 至 22:30 将进行例行维护。期间系统消息可能延迟更新，本地工作不受影响。", published_at=NOW),
        dict(id="2", title="安装指引已更新", body="选择操作系统后，即可复制对应的安装指令。", published_at=NOW-86400*2),
        dict(id="3", title="近期功能更新", body="长文本演示。"*1000, published_at=NOW-86400*6, withdrawn_at=NOW),
    ]


def serve(route):
    url = urlsplit(route.request.url)
    assert url.hostname == "admin.example.test"
    path = url.path
    if path.startswith("/api/"):
        if path == "/api/website":
            query = parse_qs(url.query)
            payload = website(int(query["days"][0]), query["device"][0])
        elif path == "/api/summary":
            payload = summary()
        elif path == "/api/source-traffic":
            payload = traffic()
        elif path == "/api/messages":
            assert route.request.method == "GET"
            payload = dict(messages=announcements(), has_more=False)
        elif path == "/api/login":
            if route.request.post_data_json["password"] != "fixture":
                return route.fulfill(status=401, json={"ok": False})
            payload = {"ok": True}
        elif path == "/api/logout":
            payload = {"ok": True}
        else:
            raise AssertionError(path)
        return route.fulfill(json=payload)
    name = {"/": "index.html", "/login": "login.html"}.get(path, path[1:])
    file = PUBLIC / name
    if file.parent != PUBLIC or not file.is_file():
        return route.fulfill(status=404)
    route.fulfill(path=file, headers={"Content-Security-Policy": CSP, "Cache-Control": "no-store"})


def preview(page, output, width):
    def capture(name):
        check_layout(page)
        if output:
            page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
            page.evaluate("() => Promise.all(document.getAnimations().map(a => a.finished.catch(() => {})))")
            page.screenshot(caret="initial", path=output / f"{name}-{width}.png")
    page.goto(ORIGIN + "/login")
    page.locator("#password").wait_for()
    capture("login")
    page.goto(ORIGIN)
    page.locator("#website-data").wait_for()
    page.locator("#section-index [aria-current]").wait_for(state="attached")
    capture("website")
    page.locator("#website-trend").evaluate('el => el.scrollIntoView()')
    capture("trend")
    page.locator("#website-installation").evaluate('el => el.scrollIntoView()')
    capture("details")
    page.locator('.admin-nav [data-view="application"]').click()
    page.locator("#application-data").wait_for()
    capture("application")
    page.locator("#application-source summary").click()
    page.locator("#source-detail").wait_for()
    page.locator("#application-source").evaluate('el => el.scrollIntoView()')
    capture("traffic")
    page.locator('.admin-nav [data-view="messages"]').click()
    page.locator(".announcement").first.wait_for()
    capture("messages")
    page.locator("#compose-message").click()
    page.locator("#message-title").fill("周五晚间维护提醒")
    page.locator("#message-body").fill("本周五 22:00 至 22:30 将进行例行维护。\n\n期间系统消息可能延迟更新，本地工作不受影响。")
    capture("editor")
    page.locator("#publish-message").click()
    capture("preview")
    page.locator("#close-editor").click()


def check_layout(page):
    issues = page.evaluate("""() => {
      const bounds = document.documentElement;
      const failures = [];
      if (bounds.scrollWidth > innerWidth + 1) failures.push('page overflow: ' + bounds.scrollWidth);
      for (const item of document.querySelectorAll('button, .admin-nav a, summary, .cards h2, .metric-value strong, .web-plot-axis, .message-body, .panel')) {
        const rect = item.getBoundingClientRect();
        if (!rect.height || !rect.width) continue;
        if (item.clientWidth + 2 < item.scrollWidth) failures.push('overflow: ' + item.outerHTML.slice(0, 80));
        if (matchMedia('(pointer: coarse)').matches && item.matches('button, .admin-nav a, summary') &&
            (rect.height < 44 || rect.width < 44)) failures.push('touch: ' + item.outerHTML.slice(0, 80));
      }
      return failures;
    }""")
    assert not issues, (page.url, issues)


def exercise(page, width):
    find = page.locator

    def jump(section):
        if find("#section-toggle").is_visible():
            find("#section-toggle").click()
        find(f'#section-index a[href="#{section}"]').click()
        assert find("#section-toggle").get_attribute("aria-expanded") == "false"
        rect = find("#" + section).bounding_box()
        assert rect and 0 <= rect["y"] < page.viewport_size["height"] - 60, (section, rect)
        if find("#section-toggle").is_visible():
            assert rect["y"] >= find(".sidebar").bounding_box()["height"] - 1, (section, rect)
        check_layout(page)

    page.goto(ORIGIN + "/login?view=website")
    find('#login [type="submit"]').click()
    assert find("#password").get_attribute("aria-invalid") == "true"
    find("#password").fill("invalid")
    find("#reveal").click()
    assert find("#password").get_attribute("type") == "text"
    find('#login [type="submit"]').click()
    find('#message[data-state="error"]').wait_for()
    assert not find("#password").input_value()
    assert find("#password").get_attribute("type") == "password"
    find("#password").fill("fixture")
    find("#password").press("Enter")
    find("#website-data").wait_for()
    check_layout(page)
    if find("#section-toggle").is_visible():
        find("#section-toggle").focus()
        page.keyboard.press("Enter")
        find("#section-index").wait_for()
        page.keyboard.press("Escape")
        assert not find("#section-index").is_visible()
    jump("website-trend")
    plot = find("#web-trend-chart .web-plot-area")
    assert plot.locator(".web-plot-line").count() == 1
    plot.focus()
    plot.press("Home")
    tooltip = plot.locator(".web-plot-tooltip")
    assert "2026-11-27" in tooltip.inner_text()
    plot.press("End")
    assert "浏览量 158 次" in tooltip.inner_text()
    plot.press("Escape")
    assert not tooltip.is_visible()
    if width < 900:
        plot.tap(position={"x": 6, "y": 34})
    else:
        plot.hover(position={"x": 6, "y": 34})
    tooltip.wait_for()
    assert tooltip.bounding_box()["x"] + tooltip.bounding_box()["width"] <= plot.bounding_box()["x"] + plot.bounding_box()["width"] + 1
    find('#website-trend [data-chart="bar"]').click()
    assert find("#web-trend-chart .web-plot-bar").count() == 30
    find("#website-trend summary").click()
    assert find("#web-trend tr").count() == 30
    check_layout(page)
    jump("website-installation")
    jump("website-audience")
    jump("website-breakdown")
    find("#web-hours summary").click()
    assert find("#web-hour-values tr").count() == 24
    check_layout(page)
    find('.admin-nav [data-view="website"]').click()
    find('[data-days="1"]').click()
    find('[data-device="mobile"]').click()
    find('#website-data').wait_for()
    assert find("#web-trend tr").count() == 1
    assert not find("#website-trend .chart-switch").is_visible()
    assert find("#web-hour-values tr").last.locator('td').inner_text() == "未采集"
    assert find("#web-hours .web-plot-uncollected").get_attribute("x") == "450"
    with page.expect_download() as pending:
        find("#website-export").click()
    csv = pending.value.path().read_text(encoding="utf-8-sig")
    assert '"访问设备","手机"' in csv and '"15:00","未采集"' in csv
    find('.admin-nav [data-view="application"]').click()
    find("#application-data").wait_for()
    jump("application-trend")
    jump("application-downloads")
    jump("application-source")
    find("#source-detail").wait_for()
    find("#source-table").evaluate("el => el.scrollTop = el.scrollHeight")
    find("#source-next").click()
    assert find("#source-table").evaluate("el => el.scrollTop") == 0
    assert find("#source-days tr").count() == 10
    check_layout(page)
    find('.admin-nav [data-view="messages"]').click()
    find(".withdraw-message").first.wait_for()
    find(".withdraw-message").first.click()
    find("#withdraw-dialog").wait_for()
    check_layout(page)
    find("#cancel-withdraw").click()
    find("#compose-message").click()
    find("#message-title").fill("维护公告" * 20)
    find("#message-body").fill("测试长文本。" * 1000)
    assert find("#body-count").inner_text() == "6000 / 6000"
    find("#publish-message").click()
    find("#message-preview").wait_for()
    assert len(find("#preview-body").inner_text()) == 6000
    check_layout(page)
    find("#back-editor").click()
    assert len(find("#message-body").input_value()) == 6000
    find("#close-editor").click()
    find("#logout").click()
    page.wait_for_url(ORIGIN + "/login")


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", choices=["chromium", "webkit"], default="chromium")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--widths", type=int, nargs="+", default=[1440, 390])
    parser.add_argument("--dark", action="store_true")
    args = parser.parse_args()
    if os.getenv("STELLA_RUN_BROWSER_TESTS") != "1":
        raise SystemExit("Set STELLA_RUN_BROWSER_TESTS=1 only for this browser test")
    if args.output:
        args.output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        engine = getattr(pw, args.browser)
        options = {}
        if args.browser == "webkit" and not Path(engine.executable_path).exists():
            installed = sorted(Path(engine.executable_path).parents[1].glob("webkit-*/pw_run.sh"))
            options["executable_path"] = str(installed[-1])
        browser = engine.launch(headless=True, **options)
        for width in args.widths:
            height = {1440: 900, 1024: 768, 390: 844, 320: 568, 844: 390}.get(width, 820)
            context = browser.new_context(viewport={"width": width, "height": height}, has_touch=width < 900,
                                          is_mobile=width < 900, locale="zh-CN", service_workers="block",
                                          color_scheme="dark" if args.dark else "light")
            context.route("**/*", serve)
            page = context.new_page()
            page.set_default_timeout(4500)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda msg: errors.append(msg.text) if 'Content Security Policy' in msg.text else None)
            exercise(page, width)
            assert not errors, errors
            if args.output:
                # WebKit may reject the screenshot helper's injected style. Keep
                # screenshots separate from the CSP-checked interactive pass.
                preview(context.new_page(), args.output, width)
            context.close()
            print(args.browser, width, "OK", flush=True)
        browser.close()


if __name__ == "__main__":
    run()
