"""夸克网盘本机 MCP 适配器。

通过已安装并授权的夸克网盘官方 Skill 完成文件范围检索与文件问答。
适配器只把问题和命中的网盘文件标识交给夸克官方能力，不下载或复制
网盘文件到法律操作系统。
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional


class QuarkDriveMCPError(RuntimeError):
    pass


DEFAULT_SKILL_DIR = Path.home() / ".codex" / "skills" / "quarkclouddrive"
PRIVATE_SKILL_DIR = Path.home() / ".stella" / "quark" / "skills" / "quarkclouddrive"
# Only an administrator's startup environment can override the two known paths.
# Never resolve an executable from a value posted to the settings form.
_DEPLOYED_SKILL_DIR = os.environ.get("QUARK_DRIVE_SKILL_DIR", "").strip()
MAX_ASSISTANT_FILES = 10_000
MAX_ASSISTANT_ITEMS = 100
FOLDER_SCOPES_ENV = "QUARK_DRIVE_FOLDER_SCOPES"
_USAGE_PATH = Path(
    os.environ.get("LEGAL_KB_DATA_DIR", str(PRIVATE_SKILL_DIR.parent.parent))
) / "quark_drive_usage.json"
_USAGE_LOCK = threading.Lock()
_TRACKED_ACTIONS = {"search", "summary", "qa"}


_QUARK_CATEGORY_LABELS = {
    0: "文件夹",
    1: "视频",
    2: "音频",
    3: "图片",
    4: "文档",
    5: "种子",
    6: "其他",
    7: "压缩包",
    8: "应用",
}
MAX_BROWSE_ITEMS = 100


def folder_fid_key(fid: str) -> str:
    """同一文件或目录的 FID 前缀可变。尾串只用于本地比较，调用夸克仍用完整 FID。"""
    return fid.rsplit("|", 1)[-1] or fid


def valid_folder_fid(fid: str) -> bool:
    # 新版 FID 可含竖线分段，不能让单个目录带入 --fid-list 的逗号分隔符。
    return len(fid) <= 200 and not fid.startswith("--") and re.fullmatch(r"[\w~-]+(?:\|[\w~-]+)*", fid) is not None


def parse_ask_items(raw: str) -> List[Dict[str, Any]]:
    """空数组是显式的按问题搜索。损坏或过大的范围不能当成空数组。"""
    try:
        items = json.loads(raw)
    except (ValueError, TypeError, RecursionError) as exc:
        raise QuarkDriveMCPError("夸克网盘材料范围无效，请重新选择") from exc
    return _validated_items(items)


def _validated_items(items: Any) -> List[Dict[str, Any]]:
    if not isinstance(items, list):
        raise QuarkDriveMCPError("夸克网盘材料范围无效，请重新选择")
    if len(items) > MAX_ASSISTANT_ITEMS:
        raise QuarkDriveMCPError(f"夸克网盘一次最多选择 {MAX_ASSISTANT_ITEMS} 个文件或文件夹")
    selected: Dict[str, Dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            raise QuarkDriveMCPError("夸克网盘材料信息无效，请重新选择")
        fid, name, folder = item.get("fid"), item.get("name"), item.get("is_folder")
        if (not isinstance(fid, str) or not valid_folder_fid(fid) or fid == "0"
                or not isinstance(name, str) or not name.strip() or len(name) > 512 or "\0" in name
                or not isinstance(folder, bool)):
            raise QuarkDriveMCPError("夸克网盘材料信息无效，请重新选择")
        selected.setdefault(folder_fid_key(fid), {"fid": fid, "name": name.strip(), "is_folder": folder})
    return list(selected.values())


def _item_path_fids(item: Dict[str, Any]) -> List[str]:
    value = item.get("path")
    if isinstance(value, str):
        parts = value.split(",")
    elif isinstance(value, list):
        parts = [str(part) for part in value]
    else:
        return []
    return [part.strip() for part in parts if part.strip() and part.strip() != "0"]


def _format_item(item: Dict[str, Any], names: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    fid = str(item.get("fid") or "").strip()
    name = str(item.get("filename") or item.get("file_name") or "").strip()
    file = item.get("file") is True or str(item.get("file_type")) == "1"
    category = int(item.get("category") or (6 if file else 0))
    is_folder = category == 0 and not file
    path_fids = _item_path_fids(item)
    # Only resolve explicit name fields or path IDs found within this result.
    # Avoid retaining directory names in a process-wide cache across users.
    parent = str(item.get("parent_fid") or "").strip()
    if not path_fids and parent and parent != "0":
        path_fids = [parent]
    location_parts = [(names or {}).get(folder_fid_key(part), "…") for part in path_fids]
    full_path = item.get("full_path")
    if isinstance(full_path, list):
        labels = [part.get("filename") or part.get("file_name") or part.get("name")
                  for part in full_path if isinstance(part, dict)]
        if labels and all(isinstance(label, str) and label for label in labels):
            location_parts = labels[:-1] if labels[-1] == name else labels
    compact: List[str] = []
    for part in location_parts:
        if part == "…" and compact and compact[-1] == "…":
            continue
        compact.append(part)
    return {
        "fid": fid,
        "parent_fid": parent,
        "name": name,
        "is_folder": is_folder,
        "category": category,
        "category_label": _QUARK_CATEGORY_LABELS.get(category) or str(item.get("obj_category") or "文件"),
        "item_count": int(item.get("includeItems") or 0),
        "size": int(item.get("size") or 0),
        "updated_at": int(item.get("updated_at") or item.get("created_at") or 0),
        "location": " / ".join(compact),
        "path_fids": path_fids,
        "check_link": str(item.get("check_link") or ""),
    }


def _empty_usage(day: Optional[str] = None) -> Dict[str, Any]:
    return {
        "day": day or time.strftime("%Y-%m-%d", time.localtime()),
        "search_count": 0,
        "assistant_count": 0,
        "assistant_success_count": 0,
        "last_action": "",
        "last_status": "idle",
        "last_message": "尚无调用记录",
        "last_at": "",
    }


def _read_usage_unlocked() -> Dict[str, Any]:
    today = time.strftime("%Y-%m-%d", time.localtime())
    try:
        value = json.loads(_USAGE_PATH.read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError):
        value = {}
    if not isinstance(value, dict) or value.get("day") != today:
        return _empty_usage(today)
    clean = _empty_usage(today)
    clean.update({key: value.get(key, default) for key, default in clean.items()})
    for key in ("search_count", "assistant_count", "assistant_success_count"):
        try:
            clean[key] = max(0, int(clean[key]))
        except (TypeError, ValueError):
            clean[key] = 0
    return clean


def _write_usage_unlocked(value: Dict[str, Any]) -> None:
    try:
        _USAGE_PATH.parent.mkdir(parents=True, exist_ok=True)
        temporary = _USAGE_PATH.with_suffix(".tmp")
        temporary.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        temporary.replace(_USAGE_PATH)
    except OSError:
        # 用量展示不应影响网盘检索和问答本身。
        pass


def _record_usage(command: str, ok: bool, message: str = "") -> None:
    if command not in _TRACKED_ACTIONS:
        return
    with _USAGE_LOCK:
        usage = _read_usage_unlocked()
        if command == "search":
            usage["search_count"] += 1
        else:
            usage["assistant_count"] += 1
            if ok:
                usage["assistant_success_count"] += 1
        usage.update({
            "last_action": command,
            "last_status": "success" if ok else "error",
            "last_message": str(message or ("调用成功" if ok else "调用失败"))[:300],
            "last_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
        })
        _write_usage_unlocked(usage)


def usage_status() -> Dict[str, Any]:
    """返回 APEX 可核验的本机调用统计，不虚构服务商剩余额度。"""
    with _USAGE_LOCK:
        usage = _read_usage_unlocked()
    return {
        **usage,
        "searches_per_question": 1,
        "max_files_per_question": MAX_ASSISTANT_FILES,
        "official_remaining_available": False,
        "official_remaining_text": "夸克暂未开放剩余次数查询",
    }


def skill_dir() -> Path:
    if _DEPLOYED_SKILL_DIR:
        return Path(_DEPLOYED_SKILL_DIR).expanduser().resolve()
    if installed(PRIVATE_SKILL_DIR):
        return PRIVATE_SKILL_DIR
    if installed(DEFAULT_SKILL_DIR):
        return DEFAULT_SKILL_DIR
    return PRIVATE_SKILL_DIR


def installed(root: Path) -> bool:
    return all((root / "scripts" / filename).is_file() for filename in ("install.sh", "quark-drive.cjs"))


def _bundled_node_dir() -> Optional[Path]:
    """Use Playwright's Node only from Stella's own Python runtime."""
    spec = importlib.util.find_spec("playwright")
    if not spec or not spec.origin:
        return None
    binary = Path(spec.origin).parent / "driver" / "node"
    try:
        binary.resolve().relative_to(Path(getattr(sys, "_MEIPASS", sys.prefix)).resolve())
    except (OSError, ValueError):
        return None
    if binary.is_file() and os.access(binary, os.X_OK):
        return binary.parent
    return None


def _runtime_env() -> Dict[str, str]:
    keep = {
        "HOME", "USER", "TMPDIR", "TEMP", "TMP", "PATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ",
        "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS",
        "DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS",
    }
    env = {key: value for key, value in os.environ.items() if key.upper() in keep}
    preferred = [
        "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin",
        "/usr/sbin", "/sbin",
    ]
    bundled = _bundled_node_dir()
    if bundled:
        preferred.insert(0, str(bundled))
    current = [item for item in env.get("PATH", "").split(os.pathsep) if item]
    env["PATH"] = os.pathsep.join(dict.fromkeys(preferred + current))
    # LaunchAgent 不继承 Codex 的会话变量；官方 Skill 用该变量识别当前
    # Agent 类型并复用已授权的 Codex 账号配置。仅对子进程补充，不写入系统环境。
    env.setdefault("CODEX_THREAD_ID", "apex-legal-os")
    return env


def _node_binary() -> str:
    node = shutil.which("node", path=_runtime_env()["PATH"])
    if not node:
        raise QuarkDriveMCPError("未找到 Node.js，夸克网盘 MCP 暂不可用")
    return node


async def node_version() -> str:
    try:
        code, output, _ = await _run_process(_node_binary(), "--version", timeout=5.0)
    except (OSError, QuarkDriveMCPError):
        return ""
    version = output.strip()
    return version if code == 0 and re.fullmatch(r"v\d+\.\d+\.\d+", version) else ""


def node_ready(version: str) -> bool:
    return bool(version) and int(version[1:].split(".")[0]) >= 16


def _paths() -> tuple[Path, Path]:
    root = skill_dir()
    installer = root / "scripts" / "install.sh"
    cli = root / "scripts" / "quark-drive.cjs"
    if not installer.is_file() or not cli.is_file():
        raise QuarkDriveMCPError("请先在设置的 MCP 服务中准备夸克网盘")
    return installer, cli


async def _run_process(*parts: str, timeout: float, cwd: Optional[Path] = None) -> tuple[int, str, str]:
    process = await asyncio.create_subprocess_exec(
        *parts,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=_runtime_env(),
        cwd=str(cwd) if cwd else tempfile.gettempdir(),
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
    except (asyncio.TimeoutError, asyncio.CancelledError) as exc:
        if process.returncode is None:
            process.kill()
        await process.wait()
        if isinstance(exc, asyncio.CancelledError):
            raise
        raise QuarkDriveMCPError("夸克网盘响应超时，请稍后重试") from exc
    return (
        int(process.returncode or 0),
        stdout.decode("utf-8", errors="replace"),
        stderr.decode("utf-8", errors="replace"),
    )


def _parse_ndjson(stdout: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for line in (stdout or "").splitlines():
        try:
            value = json.loads(line.strip())
        except (TypeError, ValueError):
            continue
        if isinstance(value, dict):
            rows.append(value)
    return rows


def _result_row(rows: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    result: Optional[Dict[str, Any]] = None
    for row in rows:
        if row.get("type") == "result":
            result = row
    if result is None:
        raise QuarkDriveMCPError("夸克网盘未返回可识别的结果")
    if int(result.get("code") or 0) != 0:
        raise QuarkDriveMCPError(str(result.get("msg") or "夸克网盘调用失败"))
    return result


def _notice(result: Dict[str, Any]) -> str:
    notice = result.get("notice")
    return str(notice.get("text") or "").strip() if isinstance(notice, dict) else ""


_CLI_LOCK = None


def cli_lock() -> asyncio.Lock:
    # The official updater can replace the scripts directory. It must not run
    # concurrently with an active CLI task, including browser authorization.
    global _CLI_LOCK
    if _CLI_LOCK is None:
        _CLI_LOCK = asyncio.Lock()
    return _CLI_LOCK


async def _run_cli(command: str, *arguments: str, **options: Any) -> List[Dict[str, Any]]:
    async with cli_lock():
        return await _execute_cli(command, *arguments, **options)


async def _execute_cli(
    command: str,
    *arguments: str,
    session_id: str,
    session_input: Optional[str] = None,
    timeout: float = 150.0,
    check_update: bool = True,
) -> List[Dict[str, Any]]:
    installer, cli = _paths()
    parts = [_node_binary(), str(cli), command, *arguments]
    if check_update:
        if not node_ready(await node_version()):
            raise QuarkDriveMCPError("请先安装 Node.js 16 或更高版本，再到设置的 MCP 服务中检测夸克网盘")
        install_code, install_out, _ = await _run_process(
            "bash", str(installer), timeout=120.0, cwd=installer.parent.parent,
        )
        if install_code != 0:
            raise QuarkDriveMCPError("夸克网盘组件检查失败，请检查网络后重试")
        if any(row.get("type") == "install_result" and row.get("updated") for row in _parse_ndjson(install_out)):
            parts.append("--skill-updated")
    if session_input is not None:
        parts.extend(["--session-input", session_input])
    parts.extend(["--session-id", session_id])
    try:
        code, stdout, _ = await _run_process(*parts, timeout=timeout, cwd=cli.parent.parent)
    except QuarkDriveMCPError as exc:
        _record_usage(command, False, str(exc))
        raise
    rows = _parse_ndjson(stdout)
    if rows:
        try:
            result = _result_row(rows)
        except QuarkDriveMCPError as exc:
            _record_usage(command, False, str(exc))
            raise
        _record_usage(command, True, str(result.get("msg") or "调用成功"))
        return rows
    if code != 0:
        message = "夸克网盘调用失败，请在设置的 MCP 服务中检测授权"
        _record_usage(command, False, message)
        raise QuarkDriveMCPError(message)
    message = "夸克网盘未返回可识别的结果"
    _record_usage(command, False, message)
    raise QuarkDriveMCPError(message)


def _session_id() -> str:
    return f"{int(time.time())}-{secrets.token_hex(3)}"


def _search_keyword(question: str) -> str:
    text = re.sub(r"\s+", " ", str(question or "")).strip()
    prefixes = (
        "请根据夸克网盘中的内容", "请根据夸克网盘里的内容",
        "请基于夸克网盘中的内容", "请基于夸克网盘里的内容",
        "根据夸克网盘中的内容", "根据夸克网盘里的内容",
        "请阅读我的夸克网盘", "请阅读夸克网盘",
    )
    for prefix in prefixes:
        if text.startswith(prefix):
            text = text[len(prefix):].lstrip("，,：:。 ")
            break
    return (text or "网盘文件")[:50]


def _artifact_path(rows: Iterable[Dict[str, Any]]) -> Optional[Path]:
    for row in rows:
        if row.get("type") != "artifact":
            continue
        value = (row.get("data") or {}).get("file_path")
        if value:
            return Path(str(value)).expanduser()
    return None


def _collect_fids(value: Any, output: List[str]) -> None:
    if isinstance(value, dict):
        fid = value.get("fid")
        if isinstance(fid, (str, int)) and str(fid).strip():
            output.append(str(fid).strip())
        for key in ("data", "file_list", "items", "files"):
            if key in value:
                _collect_fids(value[key], output)
    elif isinstance(value, list):
        for item in value:
            _collect_fids(item, output)


def _read_artifact_fids(path: Optional[Path]) -> List[str]:
    fids: List[str] = []
    for item in _read_artifact_items(path):
        _collect_fids(item, fids)
    selected: Dict[str, str] = {}
    for fid in fids:
        if fid == "0" or not valid_folder_fid(fid):
            raise QuarkDriveMCPError("夸克返回的文件标识无效，请重新指定材料")
        selected.setdefault(folder_fid_key(fid), fid)
    if len(selected) > MAX_ASSISTANT_ITEMS:
        raise QuarkDriveMCPError(f"找到 {len(selected)} 项材料，超过夸克单次 {MAX_ASSISTANT_ITEMS} 项的限制，请缩小范围")
    return list(selected.values())


def _read_artifact_items(path: Optional[Path]) -> List[Dict[str, Any]]:
    if path is None or not path.is_file():
        raise QuarkDriveMCPError("夸克网盘检索结果缺少可用于问答的文件范围")
    items: List[Dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8") as file:
            for line in file:
                if not line.strip():
                    continue
                value = json.loads(line)
                if not isinstance(value, dict):
                    raise QuarkDriveMCPError("夸克网盘检索结果格式无效")
                items.append(value)
    except (OSError, ValueError) as exc:
        raise QuarkDriveMCPError("无法读取完整的夸克网盘检索结果，请重新查找") from exc
    return items


def _assistant_command(question: str) -> str:
    summary_markers = ("总结", "概括", "梳理", "提炼", "主要内容", "核心内容", "讲了什么")
    return "summary" if any(marker in question for marker in summary_markers) else "qa"


def configured_scopes(*, strict: bool = False) -> List[Dict[str, str]]:
    raw_value = os.environ.get(FOLDER_SCOPES_ENV) if FOLDER_SCOPES_ENV in os.environ else None
    raw = str(raw_value or "").strip()
    if raw_value is None:
        # APEX 以 LaunchAgent 启动时不会继承页面运行期环境变量；范围配置
        # 同时保存在本机私有配置中，重启后也应能直接恢复。
        try:
            from . import ai_config
            local = getattr(ai_config, "_local_ai_secrets", None)
            raw = str(getattr(local, FOLDER_SCOPES_ENV, "") or "").strip()
        except Exception:
            raw = ""
    if not raw:
        return []
    try:
        values = json.loads(raw)
    except (TypeError, ValueError, RecursionError):
        if strict:
            raise QuarkDriveMCPError("原有夸克网盘范围无效，请重新指定材料")
        return []
    if strict and (not isinstance(values, list) or len(values) > MAX_ASSISTANT_ITEMS):
        raise QuarkDriveMCPError("原有夸克网盘范围无效，请重新指定材料")
    scopes: List[Dict[str, str]] = []
    seen = set()
    for item in values if isinstance(values, list) else []:
        item = item if isinstance(item, dict) else {}
        fid = str(item.get("fid") or "").strip()
        name = str(item.get("name") or "").strip()
        if not valid_folder_fid(fid) or fid == "0" or not name:
            if strict:
                raise QuarkDriveMCPError("原有夸克网盘范围无效，请重新指定材料")
            continue
        key = folder_fid_key(fid)
        if key not in seen:
            seen.add(key)
            scopes.append({"fid": fid, "name": name[:200]})
    return scopes[:MAX_ASSISTANT_ITEMS]


def _picker_results(
    items: List[Dict[str, Any]], category: Optional[int] = None, *, parent_fid: str = "", parent_name: str = "",
) -> List[Dict[str, Any]]:
    names = {
        folder_fid_key(str(item["fid"])): str(item.get("filename") or item.get("file_name") or "")
        for item in items if item.get("fid")
    }
    if parent_fid and parent_name:
        names[folder_fid_key(parent_fid)] = parent_name
    selected: Dict[str, Dict[str, Any]] = {}
    for item in items:
        try:
            entry = _format_item(item, names)
        except (ValueError, TypeError, OverflowError) as exc:
            raise QuarkDriveMCPError("夸克网盘返回的材料信息无效，请重新查找") from exc
        if not entry["name"] or entry["fid"] == "0" or not valid_folder_fid(entry["fid"]):
            raise QuarkDriveMCPError("夸克网盘返回的材料信息无效，请重新查找")
        if category is not None and (entry["category"] != category or (category == 0 and not entry["is_folder"])):
            continue
        selected.setdefault(folder_fid_key(entry["fid"]), entry)
    return list(selected.values())


async def search_items(keyword: str, category: Optional[int] = None, parent_fid: Optional[str] = None) -> Dict[str, Any]:
    original = str(keyword or "").strip()
    if not original:
        raise QuarkDriveMCPError("请输入要查找的名称或关键词")
    arguments = ["--keyword", original[:50], "--size", "100", "--stdout-only"]
    if category == 0:
        arguments.extend(["--search-type", "dir"])
    if parent_fid is not None:
        if not valid_folder_fid(parent_fid):
            raise QuarkDriveMCPError("夸克网盘检索目录无效，请重新选择")
        arguments.extend(["--parent-fid", parent_fid])
    rows = await _run_cli(
        "search", *arguments, session_id=_session_id(), session_input=original, timeout=90.0,
    )
    # The file_list preview may omit a second directory with the same name.
    result = _result_row(rows)
    data = result.get("data") or {}
    path = _artifact_path(rows)
    empty = path is None and data.get("total") == 0 and not data.get("file_list")
    matches = [] if empty else _picker_results(_read_artifact_items(path), category)
    return {
        "folders": matches[:MAX_BROWSE_ITEMS],
        "total_matched": len(matches),
        "truncated": len(matches) > MAX_BROWSE_ITEMS,
        "notice": _notice(result),
    }


async def browse_folder(fid: str, name: str = "") -> Dict[str, Any]:
    """通过官方 browse 获取当前目录的直接子项；仅读取本次命令生成的清单。"""
    if not valid_folder_fid(fid):
        raise QuarkDriveMCPError("夸克网盘目录无效，请重新选择")
    with tempfile.TemporaryDirectory(prefix="stella-quark-browse-") as temp:
        rows = await _run_cli(
            "browse", "--parent-fid", fid, "--all", "--task-dir", temp,
            session_id=_session_id(), session_input=name or "我的网盘", timeout=90.0,
        )
        result = _result_row(rows)
        data = result.get("data") or {}
        if data.get("hasMore"):
            raise QuarkDriveMCPError("夸克网盘目录未读取完整，请重试")
        path = Path(data["file_path"]) if data.get("file_path") else _artifact_path(rows)
        children = _picker_results(_read_artifact_items(path), parent_fid=fid, parent_name=name)
    children.sort(key=lambda entry: (not entry["is_folder"], entry["name"]))
    return {
        "folder": {"fid": fid, "name": name},
        "items": children[:MAX_BROWSE_ITEMS],
        "total_matched": len(children),
        "truncated": len(children) > MAX_BROWSE_ITEMS,
        "folder_seen": True,
        "notice": _notice(result),
    }


async def answer_from_drive(question: str, *, items: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    original = str(question or "").strip()
    if not original:
        raise QuarkDriveMCPError("问题不能为空")
    session_id = _session_id()
    # Only older clients omit items. An explicit [] must never inherit another scope.
    scopes = configured_scopes(strict=True) if items is None else _validated_items(items)
    notices = []
    if scopes:
        fids = [scope["fid"] for scope in scopes]
    else:
        search_rows = await _run_cli(
            "search",
            "--keyword", _search_keyword(original),
            "--stdout-only",
            session_id=session_id,
            session_input=original,
            timeout=90.0,
        )
        search_result = _result_row(search_rows)
        if _notice(search_result):
            notices.append(_notice(search_result))
        artifact = _artifact_path(search_rows)
        if artifact is None and (search_result.get("data") or {}).get("total") == 0:
            raise QuarkDriveMCPError("未在夸克网盘中找到与该问题相关的文件，请调整问题中的文件名或主题词后重试")
        fids = _read_artifact_fids(artifact)
        if not fids:
            raise QuarkDriveMCPError("未在夸克网盘中找到与该问题相关的文件，请调整问题中的文件名或主题词后重试")

    command = _assistant_command(original)
    answer_rows = await _run_cli(
        command,
        "--query", original,
        "--fid-list", ",".join(fids),
        session_id=session_id,
        session_input=original,
        timeout=330.0,
        # The search immediately above already checked the installer for this turn.
        check_update=bool(scopes),
    )
    result = _result_row(answer_rows)
    if _notice(result):
        notices.append(_notice(result))
    text_block = (result.get("data") or {}).get("text_block") or {}
    answer = str(text_block.get("text") or "").strip()
    if not answer:
        raise QuarkDriveMCPError(str(result.get("msg") or "夸克网盘未返回可用回答"))
    files = sum(not scope.get("is_folder", True) for scope in scopes)
    return {
        "answer": answer,
        "matched_files": files if scopes else len(fids),
        "scope_folders": len(scopes) - files,
        "scope_files": files,
        "scope_names": [scope["name"] for scope in scopes],
        "notices": notices,
        "title": str(text_block.get("title") or "夸克网盘文件问答"),
    }


async def check_connection() -> Dict[str, Any]:
    rows = await _run_cli(
        "get-user-info",
        session_id=_session_id(),
        session_input=None,
        timeout=60.0,
    )
    result = _result_row(rows)
    user = (result.get("data") or {}).get("userInfo") or {}
    return {"ok": True, "nickname": str(user.get("nickname") or "已授权账号")}
