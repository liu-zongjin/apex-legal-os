"""Read only the requested physical pages of a verified case-file snapshot."""
from __future__ import annotations

import re
import tempfile
import time
import unicodedata
from pathlib import Path

import httpx
from fastapi import HTTPException

from . import ai_capabilities, ai_input, file_vision
from .case_files import _chunks, _parse_ai_file, _run_in_thread
from .case_folder_focus import document_date_hit

_UNREADABLE = re.compile(r'[\[［【]\s*(?:无法辨认|无法识别|字迹不清)\s*[\]］】]')


def _search_key(text):
    return ''.join(unicodedata.normalize('NFKC', text).casefold().split())


def search_pdf(path: Path, terms: list[str], limit: int, *, date_labels='') -> tuple[list[int], int]:
    """Search a bounded prefix of the native text, never rendering or transcribing."""
    import fitz
    keys = {_search_key(term) for term in terms if term.strip()}
    if not keys or limit <= 0:
        return [], 0
    hits = []
    with fitz.open(path) as doc:
        checked = min(len(doc), limit)
        for index in range(checked):
            native = doc[index].get_text(sort=True)
            text = _search_key(native)
            score = sum(key in text for key in keys)
            if date_labels:
                rank, _ = document_date_hit(native, date_labels)
                score += rank * (len(keys) + 1)
            if score:
                hits.append((-score, index + 1))
    return [page for _, page in sorted(hits)], checked


def document_date_pages(path, hits):
    """Allow for a notice and cover letter preceding the actual title page.

    Red ink is only a local page-selection hint. Never infer a signature,
    a seal or a date from the thumbnail. Preserve monochrome fallbacks.
    """
    import fitz
    with fitz.open(path) as doc:
        total = len(doc)
        marked, blank = [], set()
        deadline = time.monotonic() + .35
        candidates = dict.fromkeys([*range(1, min(6, total) + 1), *range(total, max(0, total - 3), -1)])
        for number in candidates:
            if time.monotonic() > deadline:
                break
            page = doc[number - 1]
            images = page.get_images()
            if not images or sum(img[2] * img[3] for img in images) > 16_000_000:
                continue
            scale = 180 / max(page.rect.width, page.rect.height, 1)
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB)
            rgb = pix.samples
            if (sum(v < 245 for v in rgb) < len(rgb) // 200 and min(rgb, default=0) > 200
                    and not page.get_text().strip()):
                blank.add(number)
            elif sum(r - max(g, b) > 40 for r, g, b in zip(rgb[::3], rgb[1::3], rgb[2::3])) > 30:
                marked.append(number)
        order = [*hits[:2], 1, *marked, total, 2, 3, 4, *hits[2:]]
        return [n for n in dict.fromkeys(order) if 1 <= n <= total and n not in blank]


def scan_page_leads(path: Path, phrase: str, limit: int) -> tuple[list[int], int]:
    """Compare printed shapes locally, returning only physical page numbers.

    The grayscale contact strips are never transcribed, persisted, cited or uploaded.
    An uncertain match leaves the ordinary page selection in place.
    """
    if limit < 6 or not re.fullmatch(r'[\u4e00-\u9fff]{3,8}', phrase):
        return [], 0
    import fitz
    try:
        with fitz.open(path) as doc:
            if len(doc) < 6 or doc.needs_pass:
                return [], 0
            # Spread the sample across long documents. Avoid importing image
            # processing libraries at all for ordinary text PDFs.
            count = min(limit, 16, len(doc) - 2)
            indices = [1 + i * (len(doc) - 3) // (count - 1) for i in range(count)]
            if not any(doc[i].get_images() for i in indices):
                return [], 0
            return _match_scan_pages(doc, phrase, indices)
    except (OSError, ValueError, RuntimeError, OverflowError):
        return [], 0


def _match_scan_pages(doc, phrase, indices):
    try:
        import cv2
        import fitz
        import numpy as np
    except (ImportError, OSError):
        return [], 0

    def strips(pixels):
        # Coarse deskew by comparing horizontal ink projections at small angles.
        ink = 255 - np.frombuffer(pixels.samples, dtype=np.uint8).reshape(pixels.height, pixels.width)
        h, w = ink.shape
        if h > 160 and w >= 400:
            small = cv2.resize(ink, (16, h), interpolation=cv2.INTER_AREA).astype('float32')
            angles = np.arange(-6, 7) * .2
            shifts = np.rint(np.outer(np.deg2rad(angles), np.linspace(-.47, .47, 16) * w)).astype(int)
            yy = np.clip(np.arange(h)[None, :, None] + shifts[:, None, :], 0, h - 1)
            contrast = np.var(small[yy, np.arange(16)].sum(axis=2), axis=1)
            best = int(np.argmax(contrast))
            if contrast[best] > 1.02 * contrast[6]:
                transform = cv2.getRotationMatrix2D((w / 2, h / 2), angles[best], 1)
                ink = cv2.warpAffine(ink, transform, (w, h))
        # Normalize line height while preserving aspect ratio and separating lines.
        occupied = (ink > 70).sum(axis=1) > max(1, w // 150)
        spans = np.flatnonzero(np.diff(np.r_[False, occupied, False])).reshape(-1, 2)
        bands = []
        for y, end in spans[:64]:
            if not 7 <= end - y <= 80:
                continue
            row = ink[y:end]
            x, _, width, _ = cv2.boundingRect((row > 60).astype('uint8'))
            size = round(width * 16 / (end - y))
            if size >= 22:
                reduced = cv2.resize(row[:, x:x + width], (size, 16), interpolation=cv2.INTER_AREA)
                bands.append(cv2.copyMakeBorder(reduced, 0, 0, 4, 4, cv2.BORDER_CONSTANT))
        return np.hstack(bands) if bands else None

    checked = 0
    source_pixels = 0
    scores = []
    try:
        with fitz.open() as font_page:
            page = font_page.new_page(width=20 * len(phrase) + 25, height=54)
            page.insert_text((10, 34), phrase, fontname='china-s', fontsize=20)
            sample = strips(page.get_pixmap(colorspace=fitz.csGRAY))
            if sample is None:
                return [], 0
            word = sample[:, 4:-4]
            templates = [cv2.resize(word, (round(word.shape[1] * scale), 16))
                         for scale in (.88, .94, 1, 1.06, 1.12)]

        deadline = time.monotonic() + .45
        remaining_pixels = 12_000_000
        for index in indices:
            if time.monotonic() > deadline:
                break
            page = doc[index]
            images = page.get_images()
            pixels = sum(i[2] * i[3] for i in images)
            if not images or pixels > 16_000_000 or len(page.get_text().strip()) >= 50:
                continue
            scale = min(2, 740 / max(page.rect.width, 1), 1000 / max(page.rect.height, 1))
            remaining_pixels -= (int(page.rect.width * scale) + 1) * (int(page.rect.height * scale) + 1)
            if remaining_pixels < 0:
                break
            # MuPDF keeps decoded originals in its shared in-memory store even
            # after a snapshot closes. Age unused entries in batches rather than
            # letting one-off scans fill the store or clearing it altogether.
            if source_pixels and source_pixels + pixels > 4_000_000:
                fitz.TOOLS.store_shrink(50)
                source_pixels = 0
            source_pixels += pixels
            checked += 1
            line = strips(page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY))
            if line is not None:
                score = max((cv2.minMaxLoc(cv2.matchTemplate(line, template, cv2.TM_CCOEFF_NORMED))[1]
                             for template in templates if template.shape[1] <= line.shape[1]), default=0)
                scores.append((score, int(index) + 1))
    except (OSError, ValueError, RuntimeError, OverflowError, cv2.error):
        return [], checked
    finally:
        if source_pixels:
            fitz.TOOLS.store_shrink(50)
    if not scores:
        return [], checked
    scores.sort(reverse=True)
    # Spacing differences accumulate over a longer word. Keep the complete
    # phrase (including negations), but tolerate a weaker second page.
    floor, gap = (.50, .10) if len(phrase) >= 7 else (.54, .08)
    cutoff = max(floor, scores[0][0] - gap, scores[len(scores) // 2][0] + .06 if len(scores) >= 3 else 0)
    return [page for score, page in scores[:2] if score >= cutoff], checked


def _inspect(path, question, pages, limit):
    def selected(total):
        if pages is None:
            return range(1, min(total, limit) + 1)
        return list(dict.fromkeys(p for p in pages if type(p) is int and 1 <= p <= total))[:max(0, limit)]

    if path.suffix.lower() != '.pdf':
        from PIL import Image
        try:
            total = file_vision.page_count(path)
        except Image.DecompressionBombError as error:
            raise ValueError('图像分辨率超出安全读取范围') from error
        return total, [(number, '', True) for number in selected(total)]
    import fitz
    with fitz.open(path) as doc:
        if doc.needs_pass:
            raise HTTPException(422, '加密 PDF 需要先解锁才能读取')
        inspected = []
        for number in selected(len(doc)):
            page = doc[number - 1]
            text, needs_image = file_vision.profile_page(page, question)
            # Broken character maps can turn a Chinese scan into hundreds of
            # unrelated scripts. Its text length is not evidence of readability.
            if len(text) >= 50 and page.get_images():
                letters = [unicodedata.name(c, '').split(' ', 1)[0] for c in text[:1500] if c.isalpha()]
                if (len(set(letters)) >= 10 and letters.count('CJK') + letters.count('LATIN') < len(letters) // 2
                        and any(fitz.Rect(i['bbox']).get_area() >= page.rect.get_area() * .75
                                for i in page.get_image_info())):
                    text, needs_image = None, True
            # PDF inline images have no resource entry in get_images(). Include
            # them when the page is a scan or a short caption over a large image.
            if not needs_image and len(text.strip()) < 300:
                images = page.get_image_info()
                if images:
                    area = sum(fitz.Rect(image['bbox']).get_area() for image in images)
                    needs_image = len(text.strip()) < 50 or area > page.rect.get_area() * .25
            inspected.append((number, text, needs_image))
        return len(doc), inspected


def _render_ocr_page(path, number, destination):
    # Render a single approved page. No other pages, attachments, or source
    # metadata accompany the image passed to the configured OCR parser.
    if path.suffix.lower() == '.pdf':
        import fitz
        with fitz.open(path) as doc:
            page = doc[number - 1]
            scale = min(2.0, 3000 / max(page.rect.width, page.rect.height, 1))
            page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY).save(destination)
    else:
        from PIL import Image, ImageOps
        with Image.open(path) as image:
            image.seek(number - 1)
            with ImageOps.exif_transpose(image).convert('RGB') as pixels:
                pixels.info.clear()
                pixels.save(destination)


async def _ocr_page(path, number, parse_file):
    with tempfile.TemporaryDirectory() as temporary:
        image = Path(temporary) / f'page-{number}.png'
        await _run_in_thread(_render_ocr_page, path, number, image)
        parsed = await _parse_ai_file(parse_file, image, True)
    text = str(parsed.get('content') or '').strip()
    if parsed.get('needs_ocr') or parsed.get('truncated') or not text:
        raise HTTPException(422, '本页未取得云端 OCR 文字')
    return text


async def read_pages(path: Path, relative: str, question: str, model: str, parse_file, call_ai, *,
                     pages=None, limit=8, visual_limit=3, ocr_pages=(), progress=None,
                     allow_visual=None) -> dict:
    """Page numbers, including consent and reporting, are one-based throughout."""
    total, inspected = await _run_in_thread(_inspect, path, question, pages, limit)
    result = {'rows': [], 'page_count': total, 'pages': [p for p, _, _ in inspected],
              'vision_pages': [], 'ocr_used': [], 'needs_ocr': [], 'skipped': [],
              'attempts': 0, 'warnings': [], 'deferred': []}
    name = Path(relative).name
    approved = {p for p in ocr_pages if type(p) is int}
    vision = None
    usage = (ai_input.SCOPE.get() or {}).get('usage')
    for number, native, needs_image in inspected:
        # Preserve physical locators even when source content contains fake
        # page markers. Leave room for all chunks of each page across batches.
        chunk_index = (number - 1) << 20
        locator = f'第 {number} 页'

        def append_text(text, *, visual=False, ocr=False):
            nonlocal chunk_index
            method = '（模型视觉识读，待核对）' if visual else '（云端 OCR，待核对）' if ocr else ''
            for chunk in _chunks(text):
                result['rows'].append({
                    'relative_path': relative, 'display_name': name, 'chunk_index': chunk_index,
                    'chunk_text': chunk, 'locator': locator + method, 'vision': visual, 'ocr': ocr,
                })
                chunk_index += 1

        if native is None:
            result['warnings'].append(f'第 {number} 页文字层疑似乱码，仅按原页图像识读。')
        else:
            append_text(native)
        if not needs_image:
            if not native.strip():
                result['skipped'].append(number)
                result['warnings'].append(f'第 {number} 页未取得文字或图像。')
            continue
        if allow_visual and not allow_visual(result['attempts'] + len(result['needs_ocr'])):
            # Local inspection can still supply native text. No image request
            # has been made, so a subsequent targeted read remains possible.
            result['deferred'].append(number)
            continue
        if result['attempts'] + len(result['needs_ocr']) >= visual_limit:
            result['skipped'].append(number)
            continue
        if vision is None:
            vision = await ai_capabilities.resolve_image_input(model)
            if vision and usage:
                # Only image requests consume model calls. Keep headroom for
                # synthesis, including after a provider retries an earlier page.
                visual_limit = min(visual_limit, usage['limit'] - usage['model_requests'] - 3)
        if vision and usage and (result['attempts'] >= visual_limit or usage['model_requests'] + 3 >= usage['limit']):
            result['skipped'].append(number)
            continue
        if not vision and number not in approved:
            result['needs_ocr'].append(number)
            continue
        if progress:
            progress(f'《{name}》第 {number} 页正在' + ('由模型识读' if vision else '进行已授权的云端 OCR'))
        result['attempts'] += 1
        try:
            if vision:
                item = {'name': name, 'path': path, 'relative_path': relative, 'visual_pages': [number - 1]}
                rows = await file_vision.read_visual_pages([item], ai_capabilities.document_model(model), call_ai)
                text = rows[0]['chunk_text']
            else:
                text = await _ocr_page(path, number, parse_file)
            if _UNREADABLE.search(text):
                result['skipped'].append(number)
                result['warnings'].append(f'第 {number} 页含无法辨认的文字，请核对原件。')
                if not _UNREADABLE.sub('', text).strip():
                    continue
            append_text(text, visual=vision, ocr=not vision)
            result['vision_pages' if vision else 'ocr_used'].append(number)
        except (HTTPException, OSError, ValueError, RuntimeError, httpx.HTTPError) as error:
            if isinstance(error, HTTPException) and error.status_code in (409, 429, 499):
                raise
            result['skipped'].append(number)
            reason = '视觉识读失败，未转用 OCR' if vision else '云端 OCR 失败'
            result['warnings'].append(f'第 {number} 页{reason}，请核对原件。')
    return result


def local_scan_head(path: Path, page: int = 1) -> str:
    """Return only a local OCR ranking clue for one snapshot page, never evidence.

    No usable OCR result (including native pages and unavailable engines) is ''.
    """
    import io
    import fitz
    from PIL import Image, ImageOps
    from .case_source_preview import _OCR_CHINESE, _recognize_ocr_lines

    suffix = path.suffix.lower()
    if suffix not in file_vision.VISUAL_SUFFIXES or type(page) is not int or page < 1:
        return ''

    def head_height(width, height):
        # The title and parties are usually near the top. Whole dense portrait
        # pages can exhaust the routing deadline even when the title is clear.
        return max(1, round(height * .4)) if height > width else height

    try:
        if suffix == '.pdf':
            with fitz.open(path) as doc:
                if doc.needs_pass or page > len(doc):
                    return ''
                source = doc[page - 1]
                if len(source.get_text().strip()) >= 50:
                    return ''
                images = source.get_image_info()
                if not images and not source.get_drawings():
                    return ''
                if sum(i['width'] * i['height'] for i in images) > 25_000_000:
                    return ''
                clip = source.rect
                scale = min(3, 1600 / max(clip.width, clip.height, 1))
                clip.y1 = clip.y0 + head_height(clip.width, clip.height)
                pixels = source.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY, clip=clip)
                data, width, height = pixels.tobytes('png'), pixels.width, pixels.height
        else:
            with Image.open(path) as image:
                if image.width * image.height > 25_000_000:
                    return ''
                image.seek(page - 1)
                image.thumbnail((1600, 1600))
                oriented = ImageOps.exif_transpose(image)
                box = (0, 0, oriented.width, head_height(oriented.width, oriented.height))
                with oriented.crop(box).convert('L') as pixels:
                    pixels.info.clear()
                    buffer = io.BytesIO()
                    pixels.save(buffer, 'PNG', compress_level=1)
                    data, width, height = buffer.getvalue(), pixels.width, pixels.height
        # Bypass citation caches. Chinese-only recognition also avoids compiling
        # the Swift helper when the bundled executable isn't available.
        lines = _recognize_ocr_lines(data, width, height, language=_OCR_CHINESE, timeout=1.5)
        return '\n'.join(line['text'] for line in lines or ()).strip()[:1200]
    except (OSError, EOFError, ValueError, RuntimeError, Image.DecompressionBombError):
        return ''
