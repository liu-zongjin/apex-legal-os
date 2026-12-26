"""One picker-selected PDF. Only page numbers and document titles come from the agent."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from fastapi import HTTPException

from . import platform_files
from .case_automation import safe_filename
from .case_visualization import _stat_version
from .workbuddy_tasks import _check, _PDF_LOCK

WHOLE = (
    '仅限 workspace_file 提供的 PDF 临时副本，不修改文件，不联网或外传。'
)
ISOLATED = '整份 PDF 由 Stella 自动提供。如需复核可按 page 重看。'
GUIDE = (
    '请按合集中的独立文件交回分件范围和简短文件名，遵循用户的分界和命名要求。'
    '页码用从 1 开始的物理页号。续页、签字页、空白背页随所属文件，同类不同份分开。'
    '标题体现文件类型及可辨的主体、文号或日期，存疑标“待核对”，无法识别用 error 说明。'
    '通过 stella_submit_task 交回 result，内容为 JSON 数组字符串，例如 '
    '[{"start":1,"end":2,"title":"甲方与乙方买卖合同"},{"start":3,"end":3,"title":"收款凭证"}]。'
    '每项首尾页均包含，按原序连续覆盖所有页，不含路径、扩展名或说明。由 Stella 生成文件。'
)
CHANGED = "PDF 或所在目录已变化，请重新选择原件。"


@dataclass(frozen=True)
class Source:
    path: Path
    version: tuple
    count: int

    def verify(self):
        try:
            _check(self.path.resolve(strict=True) == self.path and _stat_version(self.path.lstat()) == self.version,
                   CHANGED, 409)
        except (OSError, RuntimeError):
            raise HTTPException(409, CHANGED) from None

    def copy_to(self, work, *, absolute=False):
        from .codex_modes import stage as stage_input
        self.verify()
        try:
            with self.path.open("rb") as stream:
                _check(_stat_version(os.fstat(stream.fileno())) == self.version, CHANGED, 409)
                name = stage_input(work, self.path.name, stream)
            self.verify()
            return dict(filename=self.path.name, file_id=1, pdf_pages=self.count,
                        workspace_file=str(Path(work.name) / name) if absolute else name)
        except OSError:
            raise HTTPException(409, "无法准备整份 PDF 副本，请检查文件权限与临时目录空间。") from None

    def pages(self):
        self.verify()
        return [dict(filename=self.path.name, file_id=1, source_page=i, _pdf=self)
                for i in range(1, self.count + 1)]


def preview_sheet(source, start):
    """Four labelled physical pages per image. Full resolution stays available by page."""
    import base64
    from io import BytesIO
    import fitz
    from PIL import Image, ImageDraw, ImageFont

    end = min(start + 3, source.count)
    width, height = 700, 920
    sheet = Image.new("RGB", (width * min(2,end-start+1), height * (2 if end-start >= 2 else 1)), "#263445")
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.load_default(size=22)
    except TypeError:
        font = ImageFont.load_default()
    headers = []
    try:
        source.verify()
        with _PDF_LOCK, fitz.open(str(source.path)) as pdf:
            for number in range(start, end+1):
                page = pdf[number-1]
                scale = min((width-10)/page.rect.width, (height-40)/page.rect.height)
                pix = page.get_pixmap(matrix=fitz.Matrix(scale,scale), colorspace=fitz.csRGB, alpha=False)
                x = (number-start)%2 * width
                y = (number-start)//2 * height
                draw.text((x+10,y+5), f"PDF {number}", fill="white", font=font)
                sheet.paste(Image.frombytes("RGB",(pix.width,pix.height),pix.samples),
                            (x+(width-pix.width)//2,y+34))
                text = page.get_text().strip()
                if text:
                    headers.append(f"{number}  {text[:400]}")
        source.verify()
        out = BytesIO()
        sheet.save(out, "JPEG", quality=78, optimize=True)
        return dict(file_id=1, filename=source.path.name, source_page=start, sheet_end=end,
                    text="\n".join(headers), image_jpeg=base64.b64encode(out.getvalue()).decode("ascii"))
    except (OSError, RuntimeError, ValueError, IndexError, ZeroDivisionError):
        raise HTTPException(422, "无法生成合集预览，请检查 PDF 是否完整。") from None


def choose():
    import fitz
    try:
        result = platform_files.run(
            ['osascript', '-e', 'POSIX path of (choose file with prompt "选择要按内容拆分的 PDF 合集" of type {"com.adobe.pdf"})'],
            capture_output=True, text=True, timeout=120)
        if result.returncode and '-128' in result.stderr:
            return None
        _check(not result.returncode, "无法打开本机文件选择器，请重试。", 500)
        path = Path(result.stdout.rstrip("\r\n")).resolve(strict=True)
        _check(path.is_file() and path.suffix.lower() == '.pdf', "请选择一份 PDF 合集。")
        version = _stat_version(path.stat())
        with _PDF_LOCK, fitz.open(str(path)) as doc:
            _check(doc.is_pdf and not doc.needs_pass and doc.page_count, "请先解密或选择有内容的 PDF。")
            _check(doc.page_count <= 10000, "合集超过 10000 页，请分批处理。", 413)
            return Source(path, version, doc.page_count)
    except subprocess.TimeoutExpired:
        raise HTTPException(408, "选择超时，请重新选择 PDF。") from None
    except (OSError, RuntimeError, ValueError):
        raise HTTPException(422, "无法读取所选 PDF，请检查文件和访问权限。") from None


def plan(raw, count):
    message = '请仅交回 [{"start":1,"end":2,"title":"文件名"}] 格式的 JSON 数组字符串。'
    _check(isinstance(raw, str) and len(raw) <= 2_000_000, message)
    try:
        items = json.loads(re.sub(r'^\s*```(?:json)?\s*|\s*```\s*$', '', raw, flags=re.I))
    except (ValueError, RecursionError):
        raise HTTPException(422, message) from None
    _check(isinstance(items, list) and 1 <= len(items) <= count, message)
    result, page = [], 1
    digits = max(2, len(str(len(items))))
    for i, item in enumerate(items, 1):
        _check(isinstance(item, dict) and set(item) == {"start", "end", "title"}, message)
        start, end, title = item["start"], item["end"], item["title"]
        _check(type(start) is int and type(end) is int and start == page and start <= end <= count,
               f"第 {i} 份应从第 {page} 页开始，页码须连续且不超过 {count}。")
        _check(isinstance(title, str), message)
        title = safe_filename(re.sub(r'(?i)\.pdf$', '', title.strip()), '')
        title = re.sub(r'[\ud800-\udfff\u202a-\u202e\u2066-\u2069]', '', title).strip(" ._")
        _check(title, f"请按内容填写第 {i} 份的标题。")
        result.append((start, end, f"{i:0{digits}d} {title[:54]}.pdf"))
        page = end + 1
    _check(page == count + 1, f"尚未覆盖第 {page} 至 {count} 页。")
    return result


@contextmanager
def stage(source, parts):
    """Do slow I/O outside the connector lock. Publish only after a fresh grant check."""
    import fitz
    source.verify()
    parent = source.path.parent
    try:
        with tempfile.TemporaryDirectory(prefix=".stella-pdf-", dir=str(parent)) as tmp:
            with _PDF_LOCK, fitz.open(str(source.path)) as doc:
                for start, end, name in parts:
                    target = Path(tmp) / name
                    with fitz.open() as out:
                        out.insert_pdf(doc, from_page=start-1, to_page=end-1)
                        out.save(str(target))
                    with fitz.open(str(target)) as check:
                        _check(check.page_count == end-start+1, "拆分后页数校验失败，未保存。", 500)
            yield Path(tmp)
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(409, "拆分未完成，请检查 PDF、原件目录写入权限和磁盘空间。") from exc


def publish(source, staged, parts):
    source.verify()
    stem = source.path.stem[:48] + "（拆分）"
    folder = source.path.parent / stem
    index = 1
    while os.path.lexists(folder):
        index += 1
        folder = source.path.parent / f"{stem} {index}"
    identity = _stat_version(staged.stat())[:2]
    staged.rename(folder)
    report = [f"共 {source.count} 页，已保存 {len(parts)} 份 PDF 至「{folder.name}」。"]
    for start, end, name in parts:
        pages = str(start) if start == end else f"{start}–{end}"
        report.append(f"- 第 {pages} 页 · {name}")
    return (str(folder), *identity), "\n\n".join(report)


def open_directory(binding, parent):
    _check(binding, "未找到本次拆分目录。", 404)
    path, dev, ino = binding
    folder = Path(path)
    try:
        _check(folder.is_dir() and folder.resolve(strict=True) == folder
               and _stat_version(folder.lstat())[:2] == (dev, ino), "拆分目录已移动、删除或替换。", 404)
        result = platform_files.run(["open", "--", str(folder.parent if parent else folder)],
                                    capture_output=True, timeout=10)
        _check(not result.returncode, "打开目录失败，请检查本机权限。", 500)
    except (OSError, RuntimeError, subprocess.TimeoutExpired):
        raise HTTPException(409, "无法打开目录，请检查文件位置和本机权限。") from None
    return {"ok": True}
