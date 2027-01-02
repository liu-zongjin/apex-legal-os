"""Fetch and parse web articles, including image-only Weixin sources."""

from __future__ import annotations

import asyncio
from .windows_components import headless_options
import logging
import re
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup, ParserRejectedMarkup
from starlette.concurrency import run_in_threadpool

from .article_authors import byline_selectors, identify_author, page_byline, sanitize_author_name
from .article_text import (
    clean_article_text_noise,
    ensure_meaningful_weixin_content,
    extract_text_with_structure,
    extract_title_from_text,
    html_to_processing_text,
    is_meaningful_article_text,
    normalize_content,
    text_to_article_html,
)
from .web_article_html import extract_web_article_html, select_web_article


logger = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}



async def _rendered_byline(page, url: str) -> dict:
    # The platform name and byline are siblings of the extracted article body.
    values = await page.evaluate("""groups => Object.fromEntries(
        Object.entries(groups).map(([key, selectors]) => [key, selectors.map(selector => {
            const node = document.querySelector(selector);
            return (node?.getAttribute('content') || node?.textContent || '').trim().slice(0, 120);
        })]))""", byline_selectors(url))
    return {key: next(filter(None, map(sanitize_author_name, options)), "") for key, options in values.items()}


async def fetch_toutiao_article_async(url: str) -> dict:
    """使用Playwright抓取今日头条文章内容（异步版本）"""
    try:
        from playwright.async_api import Error as PlaywrightError, async_playwright

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True, **headless_options())
            context = await browser.new_context(
                user_agent='Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
                viewport={'width': 1280, 'height': 900}
            )
            page = await context.new_page()

            # 等待网络空闲，确保动态资源加载完成
            try:
                await page.goto(url, wait_until='networkidle', timeout=45000)
            except PlaywrightError:
                # networkidle 超时时回退到 domcontentloaded
                await page.goto(url, wait_until='domcontentloaded', timeout=30000)
                await asyncio.sleep(4)

            # 额外等待，触发懒加载图片（滚动页面）
            try:
                await page.evaluate("""
                    () => new Promise(resolve => {
                        let scrollY = 0;
                        const step = () => {
                            window.scrollBy(0, 400);
                            scrollY += 400;
                            if (scrollY < document.body.scrollHeight) {
                                setTimeout(step, 120);
                            } else {
                                window.scrollTo(0, 0);
                                resolve();
                            }
                        };
                        step();
                    })
                """)
                await asyncio.sleep(2)
            except PlaywrightError:
                await asyncio.sleep(3)

            # 提取标题
            try:
                title = await page.title()
                title = title.replace(' - 今日头条', '').replace('- 头条', '').strip()
            except PlaywrightError:
                title = "今日头条文章"

            # 今日头条正文容器选择器（按优先级）
            content_selectors = [
                '.article-content',
                '[class*="article-content"]',
                '.article-body',
                '[class*="article-body"]',
                '[class*="content-article"]',
                'article',
                '[class*="post-content"]',
            ]

            html_content = None
            for selector in content_selectors:
                try:
                    element = await page.query_selector(selector)
                    if element:
                        # 将懒加载图片的 data-src 转换为 src
                        await page.evaluate(f"""
                            (sel) => {{
                                const el = document.querySelector(sel);
                                if (!el) return;
                                el.querySelectorAll('img[data-src]').forEach(img => {{
                                    img.src = img.dataset.src || img.getAttribute('data-src');
                                }});
                                el.querySelectorAll('img[data-lazy-src]').forEach(img => {{
                                    img.src = img.dataset.lazySrc || img.getAttribute('data-lazy-src');
                                }});
                            }}
                        """, selector)
                        html = await element.evaluate('(node) => node.outerHTML')
                        if html and len(html) > 100:
                            html_content = html
                            logger.debug("Toutiao matched %s, HTML length=%d", selector, len(html))
                            break
                except PlaywrightError:
                    continue

            # 如果没有找到特定容器，尝试从 body 提取
            if not html_content:
                try:
                    # 先将所有懒加载图片填充 src
                    await page.evaluate("""
                        () => {
                            document.querySelectorAll('img[data-src]').forEach(img => {
                                img.src = img.dataset.src || img.getAttribute('data-src');
                            });
                            document.querySelectorAll('img[data-lazy-src]').forEach(img => {
                                img.src = img.dataset.lazySrc || img.getAttribute('data-lazy-src');
                            });
                        }
                    """)
                    html_content = await page.evaluate('() => document.body.innerHTML')
                    logger.debug("Toutiao body fallback, HTML length=%d", len(html_content or ""))
                except PlaywrightError:
                    html_content = ""

            if not html_content:
                await browser.close()
                raise Exception("无法获取正文HTML")

            metadata = await _rendered_byline(page, url)
            # 使用与微信文章相同的 HTML 保留图片函数提取内容
            soup = BeautifulSoup(html_content, 'lxml')

            # 将 data-src 属性还原为 src（处理 BeautifulSoup 解析后残留的懒加载属性）
            for img_tag in soup.find_all('img'):
                if not img_tag.get('src') and img_tag.get('data-src'):
                    img_tag['src'] = img_tag['data-src']
                elif not img_tag.get('src') and img_tag.get('data-lazy-src'):
                    img_tag['src'] = img_tag['data-lazy-src']

            # ── 利用 Playwright 浏览器 session 下载头条图片，转为 base64 内嵌 ──
            # 今日头条图片 URL 含签名 token，服务端直接请求会 403；
            # 但 Playwright 浏览器已持有正确的 cookie/session，可以直接下载。
            import base64
            img_tags_to_fetch = []
            for img_tag in soup.find_all('img'):
                src = img_tag.get('src', '')
                if src and ('toutiaoimg.com' in src or 'byteimg.com' in src or 'toutiao.com' in src):
                    img_tags_to_fetch.append(img_tag)

            if img_tags_to_fetch:
                logger.debug("Toutiao images to fetch=%d", len(img_tags_to_fetch))
                # 重新打开页面（browser 还未关闭），利用同一 context 下载图片
                for img_tag in img_tags_to_fetch:
                    src = img_tag['src']
                    try:
                        resp = await context.request.get(src, timeout=10000)
                        if resp.ok:
                            img_bytes = await resp.body()
                            content_type = resp.headers.get('content-type', 'image/jpeg').split(';')[0].strip()
                            b64 = base64.b64encode(img_bytes).decode('ascii')
                            img_tag['src'] = f"data:{content_type};base64,{b64}"
                            logger.debug("Toutiao image embedded, bytes=%d", len(img_bytes))
                        else:
                            logger.debug("Toutiao image request failed, HTTP status=%d", resp.status)
                    except (PlaywrightError, OSError, ValueError) as img_e:
                        # Both the signed image URL and the exception message can contain tokens.
                        logger.debug("Toutiao image request failed (%s)", type(img_e).__name__)

            await browser.close()

            # 提取 HTML 格式内容（保留 <img> 标签），与微信文章处理方式一致
            content = extract_web_article_html(soup.body or soup, url)

            if len(content.replace('<p>', '').replace('</p>', '').strip()) < 50:
                raise Exception("无法提取有效正文")

            author = identify_author(title, html_to_processing_text(content), url, **metadata)
            return {"title": title, "content": content, "author": author.name, "account": metadata["account"]}

    except ImportError:
        raise Exception("今日头条链接需要Playwright支持，请运行: pip install playwright && playwright install chromium")
    except Exception as e:
        raise Exception(f"今日头条文章抓取失败: {str(e)}")


def _ocr_weixin_images(content: str, page_url: str = "", max_images: int = 40) -> str:
    """对图片型微信文章做 OCR 兜底，返回可追加到正文的 HTML 段落。"""
    if not content or '<img' not in content:
        return ""
    try:
        from io import BytesIO
        from PIL import Image, ImageOps, ImageEnhance
    except (ImportError, OSError) as e:
        logger.debug("Weixin OCR unavailable (%s)", type(e).__name__)
        return ""
    from backend.court_directory import _vision_ocr_image
    try:
        import pytesseract
    except ImportError:
        pytesseract = None

    def _crop_white_margin(img):
        gray = ImageOps.grayscale(img)
        mask = gray.point(lambda p: 0 if p > 246 else 255)
        bbox = mask.getbbox()
        if not bbox:
            return img
        left, top, right, bottom = bbox
        margin = 24
        left = max(0, left - margin)
        top = max(0, top - margin)
        right = min(img.width, right + margin)
        bottom = min(img.height, bottom + margin)
        return img.crop((left, top, right, bottom))

    def _ocr_long_image(img) -> str:
        """
        微信长图正文常是 640px 宽、数万像素高。整图 OCR 容易被压缩噪声拖垮，
        所以先裁白边，再按纵向切片识别。
        """
        img = _crop_white_margin(img.convert('RGB'))
        width, height = img.size
        if width < 260 or height < 160:
            return ""
        # 普通长图整张识别，避免切片边缘重复或截断文字；超长图再切片。
        if height <= 6000:
            buffer = BytesIO()
            img.save(buffer, format='PNG')
            native_text = clean_article_text_noise(_vision_ocr_image(buffer.getvalue()))
            if is_meaningful_article_text(native_text, min_len=80):
                return native_text

        target_width = 1800 if width < 1200 else width
        scale = min(4.0, max(1.0, target_width / max(width, 1)))
        tile_target_height = 2600
        tile_height = max(900, int(tile_target_height / scale))
        overlap = max(40, int(90 / scale))

        texts = []
        y = 0
        while y < height:
            bottom = min(height, y + tile_height)
            tile = img.crop((0, y, width, bottom))
            if scale != 1.0:
                tile = tile.resize((int(tile.width * scale), int(tile.height * scale)))
            gray = ImageOps.grayscale(tile)
            gray = ImageEnhance.Contrast(gray).enhance(1.7)
            # 优先复用现有本机中文识别，Tesseract 作为跨平台兜底。
            buffer = BytesIO()
            tile.save(buffer, format='PNG')
            native_text = clean_article_text_noise(_vision_ocr_image(buffer.getvalue()))
            if is_meaningful_article_text(native_text, min_len=20):
                texts.append(native_text)
            elif pytesseract is not None:
                for config in ('--psm 6 -c preserve_interword_spaces=1', '--psm 4 -c preserve_interword_spaces=1'):
                    try:
                        text = pytesseract.image_to_string(gray, lang='chi_sim+eng', config=config, timeout=20)
                    except (OSError, RuntimeError, ValueError):
                        text = ""
                    text = clean_article_text_noise(text)
                    if is_meaningful_article_text(text, min_len=20):
                        texts.append(text)
                        break
            if bottom >= height:
                break
            y = max(bottom - overlap, y + 1)

        if not texts:
            return ""

        lines = []
        prev = ""
        for text in texts:
            for line in text.splitlines():
                line = re.sub(r'\s+', ' ', line).strip()
                if not line or line == prev:
                    continue
                lines.append(line)
                prev = line
        return '\n'.join(lines)

    try:
        soup = BeautifulSoup(content, 'html.parser')
        srcs = []
        for img in soup.find_all('img'):
            src = img.get('src') or img.get('data-src')
            if not src or src.startswith('data:'):
                continue
            if src.startswith('//'):
                src = 'https:' + src
            if src not in srcs:
                srcs.append(src)
    except (ParserRejectedMarkup, ValueError, RecursionError):
        return ""

    if len(srcs) > max_images:
        raise ValueError(f"图片文章含 {len(srcs)} 张图片，超过单次识别上限 {max_images} 张，请分批导入，避免正文被截断")
    ocr_blocks = []
    for src in srcs:
        try:
            resp = requests.get(
                src,
                headers={**HEADERS, "Referer": page_url or "https://mp.weixin.qq.com/"},
                timeout=15,
            )
            resp.raise_for_status()
            if len(resp.content) > 8 * 1024 * 1024:
                continue
            img = Image.open(BytesIO(resp.content))
            width, height = img.size
            # 跳过分隔线、logo、END 图等装饰图片；正文长图通常更高。
            if width < 260 or height < 180:
                continue
            text = _ocr_long_image(img)
            text = clean_article_text_noise(text)
            text = re.sub(r'\n{3,}', '\n\n', text).strip()
            if is_meaningful_article_text(text, min_len=80):
                ocr_blocks.append(text)
        except Exception as e:
            # A broken image or OCR provider must not discard the other pages.
            logger.debug("Weixin image OCR failed (%s)", type(e).__name__)

    if not ocr_blocks:
        return ""

    import html as html_module
    paragraphs = []
    seen = set()
    for block in ocr_blocks:
        for part in re.split(r'\n{2,}', block):
            part = re.sub(r'\s+', ' ', part).strip()
            if not part or part in seen:
                continue
            seen.add(part)
            paragraphs.append(f"<p>{html_module.escape(part)}</p>")
    if not paragraphs:
        return ""
    return '<p class="body-heading">图片文字识别</p>\n' + '\n'.join(paragraphs)


def _complete_weixin_content(content: str, url: str, validate: bool = True) -> str:
    """静态与动态抓取统一在质量检查前识别图片正文，保留原图供核对。"""
    if '<img' in content and not is_meaningful_article_text(
            html_to_processing_text(content), min_len=180):
        ocr_html = _ocr_weixin_images(content, page_url=url)
        if ocr_html:
            content = f"{content}\n{ocr_html}"
    if validate:
        ensure_meaningful_weixin_content(content, url)
    return content


async def _launch_weixin_browser(chromium):
    try:
        return await chromium.launch(headless=True, **headless_options())
    except Exception as exc:
        # Playwright 升级后缓存中的浏览器可能缺失；复用本机 Chrome。
        # 其他启动错误照常抛出，避免掩盖真正的故障。
        if "Executable doesn't exist" not in str(exc):
            raise
        return await chromium.launch(headless=True, channel='chrome')


async def fetch_weixin_article_async(url: str) -> dict:
    """使用浏览器动态加载微信公众号文章，静态解析不足时自动 OCR 图片文字。"""
    try:
        from playwright.async_api import Error as PlaywrightError, async_playwright

        async with async_playwright() as p:
            browser = await _launch_weixin_browser(p.chromium)
            context = await browser.new_context(
                user_agent=HEADERS["User-Agent"],
                viewport={'width': 1280, 'height': 1200},
                locale='zh-CN',
            )
            page = await context.new_page()
            try:
                await page.goto(url, wait_until='networkidle', timeout=45000)
            except PlaywrightError:
                await page.goto(url, wait_until='domcontentloaded', timeout=30000)
                await asyncio.sleep(3)

            try:
                await page.evaluate("""
                    () => new Promise(resolve => {
                        let y = 0;
                        const step = () => {
                            window.scrollBy(0, 700);
                            y += 700;
                            if (y < Math.max(document.body.scrollHeight, 1800)) {
                                setTimeout(step, 120);
                            } else {
                                window.scrollTo(0, 0);
                                resolve();
                            }
                        };
                        step();
                    })
                """)
                await asyncio.sleep(1.5)
                await page.evaluate("""
                    () => {
                        document.querySelectorAll('img').forEach(img => {
                            const src = img.getAttribute('data-src') || img.getAttribute('data-backsrc') || img.getAttribute('data-original');
                            if (src && !img.getAttribute('src')) img.setAttribute('src', src);
                        });
                    }
                """)
            except PlaywrightError as exc:
                logger.debug("Weixin image lazy loading failed (%s)", type(exc).__name__)

            title = ""
            try:
                title = (await page.locator('#activity-name').inner_text(timeout=3000)).strip()
            except PlaywrightError:
                try:
                    title = (await page.title()).replace('微信公众平台', '').strip()
                except PlaywrightError:
                    title = "微信公众号文章"

            publish_time = ""
            for selector in ('#publish_time', 'meta[property="article:published_time"]', 'meta[property="og:article:published_time"]', 'meta[name="publish_date"]'):
                try:
                    if selector.startswith('meta'):
                        value = await page.locator(selector).first.get_attribute('content', timeout=2000)
                    else:
                        value = await page.locator(selector).first.inner_text(timeout=2000)
                    if value and str(value).strip():
                        publish_time = str(value).strip()
                        break
                except PlaywrightError:
                    continue

            metadata = await _rendered_byline(page, url)
            directory_rows = []
            try:
                # 通讯录文章常用 HTML table 排版。innerText 会把所有单元格压成连续
                # 文本，令后续解析把一个人的姓名配到下一行电话；在浏览器上下文中
                # 直接保留 tr/td 的行列关系，供法院通讯录导入使用。
                directory_rows = await page.evaluate("""
                    () => Array.from(document.querySelectorAll('#js_content table')).flatMap(table =>
                        Array.from(table.querySelectorAll('tr')).map(tr =>
                            Array.from(tr.querySelectorAll(':scope > th, :scope > td'))
                                .map(cell => (cell.innerText || '').replace(/\\s+/g, ' ').trim())
                        ).filter(row => row.length >= 2)
                    )
                """)
            except PlaywrightError:
                directory_rows = []

            html_content = ""
            rendered_text = ""
            for selector in ['#js_content', '.rich_media_content', '[class*="rich_media_content"]', 'article', 'body']:
                try:
                    element = await page.query_selector(selector)
                    if element:
                        try:
                            text = await element.inner_text()
                        except PlaywrightError:
                            text = ""
                        html = await element.evaluate('(node) => node.outerHTML')
                        if not html:
                            continue
                        if selector != 'body' and (len((text or '').strip()) > 50 or '<img' in html):
                            html_content = html
                            rendered_text = text or ""
                            break
                        if len(html) > len(html_content):
                            # 最后兜底才使用 body，避免封面、头像、推荐区混入正文。
                            html_content = html
                            rendered_text = text or ""
                except PlaywrightError:
                    continue
            await browser.close()

        if not html_content:
            raise Exception("无法获取微信正文HTML")

        soup = BeautifulSoup(html_content, 'lxml')
        for img_tag in soup.find_all('img'):
            if not img_tag.get('src'):
                for attr in ('data-src', 'data-backsrc', 'data-original'):
                    if img_tag.get(attr):
                        img_tag['src'] = img_tag[attr]
                        break

        rendered_text = clean_article_text_noise(rendered_text)
        container = soup.select_one('#js_content, .rich_media_content, article') or soup.body or soup
        html_content = extract_web_article_html(container, url)
        html_text = html_to_processing_text(html_content)
        rendered_content = ""
        if is_meaningful_article_text(rendered_text, min_len=120):
            rendered_content = text_to_article_html(rendered_text)

        # 微信长图文章经常同时有少量可读文字和大量 data-src 图片。
        # 纯 innerText 分支会丢掉图片，因此只在 HTML 正文不可用时才回退到纯文字。
        if html_content and (
                '<img' in html_content
                or is_meaningful_article_text(html_text, min_len=80)
        ):
            content = html_content
        elif rendered_content:
            content = rendered_content
        else:
            content = html_content

        content = await run_in_threadpool(_complete_weixin_content, content, url, False)

        text = html_to_processing_text(content)
        if not title:
            title = extract_title_from_text(text, "微信公众号文章")
        author = identify_author(title, text, url, **metadata)

        return {
            "title": title, "content": content, "author": author.name, "account": metadata["account"],
            "publish_time": publish_time,
            "directory_rows": directory_rows if isinstance(directory_rows, list) else [],
        }

    except ImportError:
        raise Exception("微信公众号动态抓取需要Playwright支持，请运行: pip install playwright && playwright install chromium")
    except Exception as e:
        raise Exception(f"微信公众号文章抓取失败: {str(e)}") from e


def fetch_webpage(url: str, *, read_pdf) -> dict:
    """抓取网页并提取法律相关正文（非今日头条链接）"""
    resp = requests.get(url, headers=HEADERS, timeout=15)
    resp.raise_for_status()

    # 权威机关经常直接发布 PDF。网页搜索兜底的一键入库也复用本函数，
    # 因此先识别文档响应，再交给现有 PDF 解析/OCR 流程，而不是把二进制
    # 内容误当成 HTML。
    content_type = str(resp.headers.get("content-type") or "").lower()
    path_suffix = Path(urlparse(url).path).suffix.lower()
    if "application/pdf" in content_type or path_suffix == ".pdf" or resp.content.startswith(b"%PDF"):
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as temp_file:
                temp_file.write(resp.content)
                temp_path = temp_file.name
            return read_pdf(temp_path)
        finally:
            if temp_path:
                try:
                    Path(temp_path).unlink()
                except OSError:
                    pass

    # 特殊处理微信公众号的编码问题
    final_url = resp.url if isinstance(getattr(resp, 'url', None), str) else url
    is_weixin = urlparse(final_url).hostname == 'mp.weixin.qq.com'
    if is_weixin:
        # 微信公众号通常使用UTF-8编码
        resp.encoding = 'utf-8'
    else:
        resp.encoding = resp.apparent_encoding

    return parse_webpage_html(resp.text, final_url, original_url=url)


def parse_webpage_html(markup, final_url, *, original_url=None, public_share=False):
    """Use the same DOM, formatting and byline rules with either fetch transport.

    The scoped connector may only parse the supplied page. It must not start
    another request for image OCR or substitute the surrounding page shell.
    """
    is_weixin = urlparse(final_url).hostname == 'mp.weixin.qq.com'
    soup = BeautifulSoup(markup, 'lxml')
    if is_weixin:
        # 纯图片正文没有足够文字参与通用容器评分，必须直接选正文容器。
        weixin_body = soup.select_one('#js_content, .rich_media_content')
        if weixin_body is None:
            raise ValueError("未获取到微信公众号正文，页面可能要求验证，请稍后重试")
        title_element = soup.select_one('#activity-name, h1') or soup.title
        title = title_element.get_text(strip=True) if title_element else "微信公众号文章"
        metadata = page_byline(soup, final_url)
        content = extract_web_article_html(weixin_body, final_url)
        if not public_share:
            content = _complete_weixin_content(content, original_url or final_url)
        elif not title_element or ('<img' in content and not is_meaningful_article_text(
                html_to_processing_text(content), min_len=180)):
            raise ValueError("未取得完整的公众号图文")
        author = identify_author(title, html_to_processing_text(content), final_url, **metadata)
        return {"title": title, "content": content, "author": author.name, "account": metadata["account"]}
    # 部分中国政府网旧模板把正文放在 </body></html> 之后，lxml 会把这段
    # 内容丢掉，只留下无障碍/站点壳文本。检测到正文候选缺失时改用
    # html.parser 重新解析，保留这些位于根节点的有效正文。
    gov_body_text = soup.body.get_text(' ', strip=True) if soup.body else ''
    if (
        'gov.cn' in (urlparse(original_url or final_url).hostname or '').lower()
        and (
            len(gov_body_text) < 200
            or not soup.select_one('#UCAP-CONTENT, .pages_content, .trs_editor_view')
        )
    ):
        soup = BeautifulSoup(markup, 'html.parser')

    metadata = page_byline(soup, final_url)
    body, title, byline = select_web_article(soup)
    if public_share and (body is None or not title):
        raise ValueError("未取得完整的文章")
    if body is not None:
        content = extract_web_article_html(body, final_url, split_br_paragraphs=bool(byline))
        if not content and not public_share:
            content = normalize_content(extract_text_with_structure(body))
    else:
        body = soup.find('body') or soup
        # Keep the established text fallback when page chrome and the article
        # cannot be separated reliably.
        for tag in body(["header", "figure", "figcaption", "picture"]):
            tag.decompose()
        raw_text = extract_text_with_structure(body)
        content = normalize_content(raw_text)

    text = html_to_processing_text(content)
    if not title:
        title = extract_title_from_text(text, "网页文章")
    author = identify_author(title, byline + "\n" + text, final_url, **metadata)
    return {"title": title, "content": content, "author": author.name, "account": metadata["account"]}
