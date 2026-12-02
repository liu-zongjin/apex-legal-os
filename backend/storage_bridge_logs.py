"""Categorize runtime bridge log blocks for inventory and cleanup."""

from __future__ import annotations

import datetime
import re
from pathlib import Path
from typing import Optional

from .storage_inventory import _storage_format_size


def _bridge_log_category_meta():
    return {
        "startup": {
            "title": "启动/监听记录",
            "purpose": "记录桥接服务何时启动、监听哪个本地地址。",
            "cleanup_note": "可清理旧记录。清理后只少了历史启动痕迹，不影响当前连接。",
        },
        "node_missing": {
            "title": "Node 启动失败记录",
            "purpose": "记录桥接服务尝试启动 MCP 工具时找不到 node 命令、路径异常等问题。",
            "cleanup_note": "可选择清理。若近期仍在排查 WorkBuddy 连接问题，建议先保留最新一次错误。",
        },
        "errors": {
            "title": "其它错误/堆栈记录",
            "purpose": "记录桥接进程抛出的异常、错误堆栈和中断信息。",
            "cleanup_note": "可清理旧错误。清理后不影响知识库数据，但会减少排障线索。",
        },
        "calls": {
            "title": "连接/调用记录",
            "purpose": "记录桌面端、本地工具或 MCP 服务之间的连接、请求和调用过程。",
            "cleanup_note": "可清理历史调用流水。不会影响文章、数据库或上传文件。",
        },
        "general": {
            "title": "普通运行记录",
            "purpose": "记录无法归入上述类别的桥接运行信息。",
            "cleanup_note": "可清理旧记录。仅删除历史日志文本。",
        },
    }


def _is_new_bridge_log_block(text, has_current):
    if not has_current:
        return True
    stripped = text.strip()
    if not stripped:
        return False
    if stripped.startswith("[MCP Bridge]") or stripped.startswith("node:"):
        return True
    if re.match(r"^\[?\d{4}-\d{2}-\d{2}[ T]", stripped):
        return True
    if re.match(r"^(INFO|WARN|WARNING|ERROR|DEBUG)[:\s]", stripped):
        return True
    return False


def _classify_bridge_log_block(text):
    lowered = text.lower()
    if "spawn node enoent" in lowered or ("code: 'enoent'" in lowered and "mcp-server/server.js" in lowered):
        return "node_missing"
    if "unhandled 'error' event" in lowered or "traceback" in lowered or "exception" in lowered or "error:" in lowered:
        return "errors"
    if "[mcp bridge]" in lowered and ("已启动" in text or "监听" in text or "started" in lowered or "listening" in lowered):
        return "startup"
    if any(token in lowered for token in ["request", "response", "connect", "post ", "get ", "tool", "mcp"]) or any(token in text for token in ["连接", "调用", "请求", "响应"]):
        return "calls"
    return "general"


def _iter_bridge_log_blocks(path):
    current = []
    with path.open("rb") as fh:
        for raw in fh:
            text = raw.decode("utf-8", errors="replace")
            if _is_new_bridge_log_block(text, bool(current)):
                if current:
                    block_text = b"".join(current).decode("utf-8", errors="replace")
                    yield _classify_bridge_log_block(block_text), current, block_text
                current = [raw]
            else:
                current.append(raw)
    if current:
        block_text = b"".join(current).decode("utf-8", errors="replace")
        yield _classify_bridge_log_block(block_text), current, block_text


def get_bridge_log_sections(base_dir: Path, path: Optional[str] = None):
    bridge_log = base_dir / "bridge.log"
    if path:
        requested = Path(path).resolve()
        try:
            requested.relative_to(base_dir.resolve())
            if requested.name == "bridge.log" and requested.is_file():
                bridge_log = requested
        except ValueError:
            pass
    meta = _bridge_log_category_meta()
    sections = {
        key: {
            "id": key,
            "title": value["title"],
            "purpose": value["purpose"],
            "cleanup_note": value["cleanup_note"],
            "count": 0,
            "size": 0,
            "size_fmt": "0 B",
            "sample": "",
            "cleanable": True,
        }
        for key, value in meta.items()
    }

    if bridge_log.exists():
        for category, raw_lines, block_text in _iter_bridge_log_blocks(bridge_log):
            item = sections.get(category) or sections["general"]
            item["count"] += 1
            item["size"] += sum(len(line) for line in raw_lines)
            if not item["sample"]:
                item["sample"] = " ".join(line.strip() for line in block_text.splitlines()[:3])[:220]

    for item in sections.values():
        item["size_fmt"] = _storage_format_size(item["size"])

    ordered = sorted(sections.values(), key=lambda x: x["size"], reverse=True)
    return {
        "file": "bridge.log",
        "path": str(bridge_log),
        "exists": bridge_log.exists(),
        "sections": ordered,
        "total_size": sum(item["size"] for item in ordered),
        "total_size_fmt": _storage_format_size(sum(item["size"] for item in ordered)),
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
