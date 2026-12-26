"""Whole-document delivery for user-selected task inputs, independent of page previews."""
from __future__ import annotations

from pathlib import Path
import re

from fastapi import HTTPException

from . import codex_modes
from .workbuddy_tasks import _check


def uploads(files, *, pleadings=False):
    """One address per original, not per image or paragraph."""
    pages = []
    for i, (name, data) in enumerate(files, 1):
        _check(name and data and len(name.encode()) <= 240 and not re.search(r'[/\\\x00-\x1f]', name),
               "文件为空或文件名无效，请重新选择。")
        extra = (".msg", ".eml", ".xlsx") if pleadings else ()
        suffix = Path(name).suffix.lower()
        _check(suffix in (".pdf", ".doc", ".docx", ".png", ".jpeg", ".jpg", ".txt", ".md", ".csv", *extra),
               "请选择 PDF、DOC、DOCX、PNG、JPG 或文本材料。")
        if suffix == ".doc":
            from .task_legacy_doc import is_doc
            _check(is_doc(data), "旧版 Word 文件无效，请核对原件。")
        pages.append(dict(file_id=i, filename=name, size_bytes=len(data)))
    return pages


def copies(work, files, filing=None, *, absolute=False):
    """Keep original IDs (including gaps for filing-only attachments) and duplicate names."""
    from .workbuddy_filing import _unchanged
    result = []
    try:
        if filing:
            for i, item in enumerate(filing["files"], 1):
                if i in filing["basis_attachments"]:
                    continue
                with _unchanged(item).open("rb") as stream:
                    name = codex_modes.stage(work, item["name"], stream)
                _unchanged(item)
                result.append(dict(file_id=i, name=item["name"], workspace_file=name))
        else:
            for i, (name, data) in enumerate(files, 1):
                result.append(dict(file_id=i, name=name, workspace_file=codex_modes.stage(work, name, data)))
    except OSError:
        raise HTTPException(409, "无法准备材料副本，请检查原件和临时目录空间。") from None
    if absolute:
        for entry in result:
            entry["workspace_file"] = str(Path(work.name) / entry["workspace_file"])
    return result
