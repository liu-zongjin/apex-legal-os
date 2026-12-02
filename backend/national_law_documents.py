"""Fetch official Word documents and fixed court meeting minutes."""
from __future__ import annotations

import asyncio
import datetime
import html
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable, Optional

import httpx
from bs4 import BeautifulSoup

from .article_document_import import parse_docx
from .library_law_review import meeting_minutes_source
from .national_law_mcp import NationalLawError, download_national_law_docx, get_national_law_detail


async def load_official_law_document(
    bbbs: str, official_detail: Optional[dict] = None, *, compute_hash: Callable[[str], str],
) -> tuple[dict, str, str]:
    if official_detail is None:
        detail, raw = await asyncio.gather(
            get_national_law_detail(bbbs),
            download_national_law_docx(bbbs),
        )
    else:
        detail = official_detail
        raw = await download_national_law_docx(bbbs)
    is_legacy_doc = raw.startswith(bytes.fromhex("d0cf11e0a1b11ae1"))
    with tempfile.TemporaryDirectory(prefix="national-law-word-") as temp_dir:
        temp_root = Path(temp_dir)
        source_path = temp_root / ("official.doc" if is_legacy_doc else "official.docx")
        source_path.write_bytes(raw)
        parse_path = source_path

        if is_legacy_doc:
            # 部分较早法规的官方文件仍是 Word 97-2003 .doc。python-docx 只能
            # 读取 .docx，因此先用系统自带转换器转为 OOXML；macOS 优先使用
            # textutil，其他环境可使用已安装的 LibreOffice/soffice。
            converted_path = temp_root / "official.docx"
            commands = (
                ["textutil", "-convert", "docx", "-output", str(converted_path), str(source_path)],
                ["soffice", "--headless", "--convert-to", "docx", "--outdir", str(temp_root), str(source_path)],
            )
            if sys.platform == 'win32':
                # The bootstrap supplies an isolated converter; do not require a
                # second global Office installation or use its shared profile.
                converter = os.environ.get('LEGAL_KB_SOFFICE') or 'soffice'
                commands = ([converter,
                    f"-env:UserInstallation={(temp_root / 'office-profile').resolve().as_uri()}",
                    "--headless", "--convert-to", "docx", "--outdir", str(temp_root), str(source_path)],)
            conversion_errors = []
            for command in commands:
                try:
                    if converted_path.exists():
                        converted_path.unlink()
                    completed = await asyncio.get_running_loop().run_in_executor(
                        None, lambda: subprocess.run(command, capture_output=True, text=True, timeout=45, check=False)
                    )
                    if completed.returncode == 0 and converted_path.exists() and converted_path.stat().st_size > 100:
                        parse_path = converted_path
                        break
                    conversion_errors.append((completed.stderr or completed.stdout or command[0]).strip())
                except (FileNotFoundError, subprocess.SubprocessError, OSError) as exc:
                    conversion_errors.append(str(exc))
            else:
                detail_text = next((item for item in conversion_errors if item), "没有可用的 Word 转换器")
                raise NationalLawError(f"国家库旧版 Word 文件转换失败：{detail_text[:160]}")

        # 国家法律法规库提供的官方 Word 已有可用段落与排版：
        # 保留源格式为安全 HTML，不再复用通用文章的自动排版规则。
        parsed = await asyncio.get_running_loop().run_in_executor(
            None, lambda: parse_docx(str(parse_path), preserve_source_format=True)
        )
    content = str(parsed.get("content") or "").strip()
    if len(content) < 20:
        raise NationalLawError("官方 Word 文件未解析出有效正文")
    return detail, content, compute_hash(content)


async def load_court_minutes_document(source: dict, *, compute_hash: Callable[[str], str]) -> tuple[str, str]:
    """Fetch only the fixed court pages and reject incomplete or changed layouts."""
    known = meeting_minutes_source(source.get('title', ''))
    if not known or known != source:
        raise ValueError('法院来源不匹配，请重新检测')
    async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
        response = await client.get(known['url'])
        response.raise_for_status()
    if len(response.content) > 3_000_000:
        raise ValueError('法院原文过大，无法安全对照')
    soup = BeautifulSoup(response.content, 'html.parser')
    body = soup.select_one('#zoom' if known['key'] == 'nine' else '#zjnr1')
    if not body:
        raise ValueError('法院页面结构已变化，无法提取正文')
    text = body.get_text('\n', strip=True)
    if known['key'] == 'nine':
        valid = '法〔2019〕254号' in text and '全国法院民商事审判工作会议纪要' in text and len(text) > 15000
    else:
        start = text.find('2015年12月23日至24日')
        text = text[start:] if start >= 0 else ''
        valid = '民事审判工作总体要求' in text and '关于民事审判程序' in text and len(text) > 5000
    if not valid:
        raise ValueError('法院原文不完整或身份不符，请打开来源人工核对')
    content = ''.join('<p>' + html.escape(line.strip()) + '</p>' for line in text.splitlines() if line.strip())
    return content, compute_hash(content)


async def court_minutes_status(source: dict) -> dict:
    """Report a named provider's status, never infer validity from a web page."""
    status = {'label': '未查到可核验的效力状态', 'checked_at': datetime.datetime.now().isoformat()}
    if source.get('key') != 'nine':
        return status
    url = 'https://fg.amac.org.cn/governmentrules_3854/flfg/sfjs/202402/t20240222_25178.html'
    try:
        async with httpx.AsyncClient(timeout=8, follow_redirects=False) as client:
            response = await client.get(url)
            response.raise_for_status()
        if len(response.content) > 3_000_000:
            return status
        text = BeautifulSoup(response.content, 'html.parser').get_text(' ', strip=True)
        match = re.search(r'效力状态\s*(现行有效|已废止|失效|尚未生效)', text)
        if '法〔2019〕254号' in re.sub(r'\s+', '', text) and match:
            status.update(label=match.group(1), source='中国证券投资基金业协会法规库', url=url)
    except (httpx.HTTPError, ValueError):
        pass
    return status
