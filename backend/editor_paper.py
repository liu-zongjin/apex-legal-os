"""Print a checked DOCX with Stella's own editor in a disposable, offline browser."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys


_ORIGIN = "https://stella.invalid"
_FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
_INDEX = _ORIGIN + "/static/document-editor/index.html"
_FONTS = _ORIGIN + "/api/document-editor/fonts"
_MIME = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".wasm": "application/wasm"}
_ASSETS = {
    _ORIGIN + "/static/" + name: _FRONTEND / name
    for name in (
        "apex-design-tokens.css", "color-theme.js", "document-editor/index.html",
        "document-editor/main.js", "document-editor/harfbuzz.wasm", "document-editor/main.css",
        "document-editor/design.css", "document-editor/quick-format.css",
        "document-editor/article.css", "document-editor/ribbon.css",
    )
}

# The document is fetched from the in-memory route, never embedded in a script or URL.
_HOST = """
if (window === window.top) {
  window.stellaPaperHost = {
    title: '排版', paper: true, ...PAPER_OPTIONS,
    async read() {
      const response = await fetch('/snapshot.docx', {cache:'no-store'});
      if (!response.ok) throw Error('读取排版快照失败。');
      return {bytes:new Uint8Array(await response.arrayBuffer()), label:'快照', v:'v0001'};
    }
  };
}
"""

_PRINT_READY = """
async () => {
  const root = document.getElementById('stella-paper');
  if (!root) return false;
  root.getBoundingClientRect(); // Resolve the print stylesheet before checking font readiness.
  const images = [...root.querySelectorAll('img, svg image')].map(node => {
    if (node instanceof HTMLImageElement) return node;
    const img = new Image();
    img.src = node.href.baseVal;
    return img;
  });
  await Promise.all([document.fonts.ready, ...images.map(img => img.decode())]);
  return true;
}
"""


def _routes(blob):
    from .document_editor import _font_data, _font_rows, _font_sources

    sources = _font_sources()
    faces = {_FONTS + "/" + str(i): face for i, face in sources.items() if not face.local_only}

    async def serve(route):
        url = route.request.url
        if route.request.method != "GET":
            return await route.abort()
        if url in _ASSETS:
            path = _ASSETS[url]
            return await route.fulfill(path=path, content_type=_MIME[path.suffix])
        if url == _ORIGIN + "/snapshot.docx":
            return await route.fulfill(body=blob, content_type="application/octet-stream")
        if url == _FONTS:
            return await route.fulfill(json={"fonts": _font_rows(sources), "office_apps": []})
        if url in faces:
            data = _font_data(faces[url].path)
            if data:
                return await route.fulfill(body=data, content_type="application/octet-stream")
        if url == _ORIGIN + "/api/ai-task-center/recognition":
            return await route.fulfill(json={})
        await route.abort()

    return serve


async def _render(blob, settings):
    from playwright.async_api import Error, async_playwright
    from .document_editor import MAX_PDF
    from .windows_components import headless_options

    async with async_playwright() as driver:
        options = dict(**headless_options(), headless=True, timeout=10000, args=["--host-resolver-rules=MAP * ~NOTFOUND"])
        try:
            browser = await driver.chromium.launch(**options)
        except Error as exc:
            if "Executable doesn't exist" not in str(exc):
                raise
            if sys.platform != "win32":
                raise ValueError("缺少 Stella 排版所需的 Playwright Chromium。") from None
            options.pop("executable_path", None)
            options["channel"] = "msedge"
            browser = await driver.chromium.launch(**options)
        async with browser:
            context = await browser.new_context(
                offline=True, service_workers="block", accept_downloads=False,
                locale="zh-CN", color_scheme="light", viewport={"width": 1440, "height": 1000},
            )
            await context.route("**/*", _routes(blob))
            await context.route_web_socket("**/*", lambda socket: socket.close())
            page = await context.new_page()
            await page.add_init_script(_HOST.replace("PAPER_OPTIONS", json.dumps(settings, allow_nan=False)))
            await page.goto(_INDEX, wait_until="domcontentloaded")
            handle = await page.wait_for_function("() => window.stellaPaperHost.paperResult")
            result = await handle.json_value()
            if isinstance(result, dict) and result.get("error") == "deletion-overflow":
                raise ValueError("无法将所有删除内容完整放入页边批注框。请在“审阅 → 显示标记”中选择“以嵌入方式显示删除内容”后重试。")
            if not isinstance(result, dict) or result.get("ready") is not True:
                raise ValueError("编辑器无法完成文书排版，请检查文档格式。")
            if type(result.get("pages")) is not int or not 1 <= result["pages"] <= 2000:
                raise ValueError("文书页数不在可预览范围内。")
            await page.emulate_media(media="print")
            try:
                ready = await page.evaluate(_PRINT_READY)
            except Error:
                raise ValueError("无法完整加载文书图片或字体，请检查后重试。") from None
            if not ready:
                raise ValueError("未能生成打印页面。")
            data = await page.pdf(print_background=True, prefer_css_page_size=True)
            if len(data) > MAX_PDF:
                raise ValueError("排版后的 PDF 超过 24 MiB，请分段导出。")
            return data, result


def render_paper(blob: bytes, *, article: bool, display: str, markup: dict) -> tuple[bytes, dict]:
    """Run in the preview worker, under the caller's snapshot checks and render lock."""
    try:
        from playwright.async_api import Error, TimeoutError as BrowserTimeout
    except ImportError:
        raise ValueError("本机缺少 Stella 排版所需的 Playwright 组件。") from None
    settings = {"articlePaper": article, "display": display, "markup": markup}
    try:
        # page.pdf and image decoding have no Playwright timeout of their own.
        return asyncio.run(asyncio.wait_for(_render(blob, settings), timeout=45))
    except (asyncio.TimeoutError, BrowserTimeout):
        raise ValueError("文书排版超时，请稍后重试。") from None
    except (Error, OSError):
        # Browser exceptions can contain local paths or sensitive document content.
        raise ValueError("本机排版组件未能生成 PDF，请检查编辑器和浏览器组件。") from None
