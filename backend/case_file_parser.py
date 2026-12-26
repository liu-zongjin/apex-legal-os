"""Read local case materials with explicit consent before cloud OCR."""

from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from io import BytesIO
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any, Dict

from fastapi import HTTPException

from .article_document_import import parse_txt, parse_xlsx


def parse_file(path: Path, allow_cloud_ocr: bool = False, *, ocr_page) -> Dict[str, Any]:
    suffix = path.suffix.lower()
    if suffix in {".png", ".jpg", ".jpeg"}:
        if not allow_cloud_ocr:
            return {"needs_ocr": True, "content": ""}
        from PIL import Image
        image = Image.open(path)
        buffer = BytesIO()
        image.convert("RGB").save(buffer, format="PNG")
        content = ocr_page(buffer.getvalue(), filename=path.with_suffix(".png").name)
        return {"title": path.stem, "content": content, "ocr_used": True}
    if suffix == ".pdf":
        import PyPDF2
        with path.open("rb") as handle:
            reader = PyPDF2.PdfReader(handle)
            page_text = [(page.extract_text() or "") for page in reader.pages]
        # Mixed PDFs can have readable pages and scanned pages. A document-wide
        # average used to suppress OCR and silently drop the scanned pages.
        import fitz
        document = fitz.open(path)
        try:
            needs_ocr = []
            for index, page in enumerate(document):
                alternate = page.get_text() or ''
                if len(alternate.strip()) > len(page_text[index].strip()):
                    page_text[index] = alternate
                if len(page_text[index].strip()) < 50 and page.get_images():
                    needs_ocr.append(index)
            if needs_ocr and not allow_cloud_ocr:
                return {"needs_ocr": True, "content": "", "page_count": len(page_text),
                        "ocr_pages": [index + 1 for index in needs_ocr]}
            if needs_ocr:
                workers = max(1, min(int(os.environ.get("CASE_FILE_OCR_WORKERS", "4") or 4), 6))
                failed = []
                with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="case-file-ocr") as executor:
                    pending = {}
                    def collect(done):
                        for future in done:
                            number = pending.pop(future)
                            try:
                                text = future.result()
                            except Exception:
                                text = ''
                            if not text or not text.strip():
                                failed.append(number + 1)
                            else:
                                page_text[number] = text
                    for index in needs_ocr:
                        pixmap = document[index].get_pixmap(matrix=fitz.Matrix(2, 2), colorspace=fitz.csGRAY)
                        pending[executor.submit(ocr_page, pixmap.tobytes("png"),
                            filename=f"{path.stem}_{index + 1}.png")] = index
                        if len(pending) >= workers * 2:
                            done, _ = wait(set(pending), return_when=FIRST_COMPLETED)
                            collect(done)
                    while pending:
                        done, _ = wait(set(pending), return_when=FIRST_COMPLETED)
                        collect(done)
                if failed:
                    raise HTTPException(502, '以下页面文字识别未完成，未将文件视为完整材料：' + '、'.join(map(str, sorted(failed))))
        finally:
            document.close()
        content = "\n\n".join(f"【第 {index + 1} 页】\n{text}" for index, text in enumerate(page_text))
        return {"title": path.stem, "content": content, "ocr_used": bool(needs_ocr),
                "page_count": len(page_text), "extraction_complete": True}
    if suffix == ".doc":
        if shutil.which("textutil") is None:
            raise HTTPException(status_code=400, detail="当前系统无法解析旧版 .doc 文件，请先另存为 .docx")
        converted = subprocess.run(
            ["textutil", "-convert", "txt", "-stdout", str(path)], capture_output=True, timeout=60
        )
        if converted.returncode != 0:
            raise HTTPException(status_code=400, detail=f"无法解析旧版 Word 文件：{path.name}")
        return {"title": path.stem, "content": converted.stdout.decode("utf-8", errors="replace")}
    if suffix == ".docx":
        # The article formatter reads doc.paragraphs only and omits table cells.
        # File analysis requires the complete original body, in document order,
        # including nested tables, hyperlinks, content controls and note text.
        from .file_text import read_docx
        return {"title": path.stem, "content": read_docx(path)}
    if suffix == ".xls":
        try:
            import xlrd
        except ImportError as exc:
            raise HTTPException(status_code=500, detail="缺少旧版 Excel 解析组件 xlrd") from exc
        workbook = xlrd.open_workbook(str(path), on_demand=True)
        blocks = []
        try:
            for sheet_name in workbook.sheet_names():
                sheet = workbook.sheet_by_name(sheet_name)
                rows = []
                for row_index in range(sheet.nrows):
                    values = [str(sheet.cell_value(row_index, column)).strip() for column in range(sheet.ncols)]
                    values = [value for value in values if value]
                    if values:
                        rows.append("\t".join(values))
                if rows:
                    blocks.append(f"【工作表：{sheet_name}】\n" + "\n".join(rows))
        finally:
            workbook.release_resources()
        return {"title": path.stem, "content": "\n\n".join(blocks)}
    if suffix == ".xlsx":
        parsed = parse_xlsx(str(path))
        parsed['content'] = re.sub(r'(?m)^【([^】\n]+)】[ \t]*$', r'【工作表：\1】', parsed.get('content') or '')
        return parsed
    return parse_txt(str(path))
