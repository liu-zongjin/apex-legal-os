"""Read-only storage inventory and the file classifications shared with cleanup."""

from __future__ import annotations

import datetime
import os
import re
import sqlite3
import stat
import sys
from contextlib import closing
from functools import cached_property
from pathlib import Path

from .backup_management import backup_retention_note, backup_root, backup_timestamp, scheduled_backup_files
from .database import quote_identifier
from .storage_inspect import listed_fields


def _storage_is_runtime_log_file(path: Path) -> bool:
    """Recognize active/rotated logs exposed by storage management."""
    return bool(re.fullmatch(r".+\.log(?:\.\d+)?", path.name)) or path.suffix == ".pid"


def _storage_runtime_log_candidates(kb_dir: Path) -> list[Path]:
    """Return only application-owned root/logs files, not browser profile logs."""
    candidates = []
    for directory in (kb_dir, kb_dir / "logs"):
        if not directory.is_dir() or directory.is_symlink():
            continue
        candidates.extend(
            path for path in directory.iterdir()
            if not path.is_symlink() and path.is_file() and _storage_is_runtime_log_file(path)
        )
    return sorted(set(candidates), key=lambda path: path.as_posix().lower())


_STORAGE_HISTORY_BACKUP_DIRS = {"schema_backups", "history_backups"}
COURT_PROFILE_ACCOUNT = re.compile(r"legacy|acct_[0-9a-f]{16}")
_STORAGE_BROWSER_CACHE_DIR_NAMES = {
    "Cache", "Code Cache", "GPUCache", "DawnGraphiteCache", "DawnWebGPUCache",
    "GraphiteDawnCache", "ShaderCache", "GrShaderCache", "component_crx_cache",
    "extensions_crx_cache", "Safe Browsing", "optimization_guide_model_store",
    "screen_ai", "WasmTtsEngine",
}


def _storage_court_root(kb_dir: Path) -> Path:
    configured = os.environ.get("LEGAL_KB_DATA_DIR")
    parent = Path(configured).expanduser().resolve() if configured else kb_dir / "backend"
    return parent / "court_online_service"


def _storage_court_roots(kb_dir: Path) -> tuple[Path, ...]:
    root = _storage_court_root(kb_dir)
    if sys.platform == "darwin":
        library = Path.home() / "Library"
        support = library / "Application Support"
        if (kb_dir in {support / "Stella/PersonalRuntime", support / "StellaSource"}
                and root == kb_dir / "data/court_online_service"):
            # Chromium also stores its page cache under the matching macOS cache tree.
            return root, library / "Caches" / root.relative_to(support)
    return (root,)


def _browser_cache_root(path: Path, root: Path) -> Path | None:
    """Allow only the Chromium profile's own cache, never e.g. Downloads/Cache."""
    parts = path.relative_to(root).parts
    if parts[:1] == ("browser-profile",):
        index = 1
    elif (len(parts) >= 2 and parts[0] == "browser-profiles"
          and COURT_PROFILE_ACCOUNT.fullmatch(parts[1])):
        index = 2
    else:
        return None
    if parts[index:index + 1] == ("Default",):
        index += 1
    if len(parts) <= index + 1 or parts[index] not in _STORAGE_BROWSER_CACHE_DIR_NAMES:
        return None
    # Keep unexpected documents, SQLite files, logins and profile records out of cleanup.
    if path.name in {"Cookies", "Login Data", "History", "Preferences", "Local State", "Bookmarks", "Web Data"}:
        return None
    suffix = path.suffix.lower()
    if suffix not in {"", ".baf", ".baj", ".pb", ".model", ".tflite", ".crx"}:
        if not (parts[index] == "Safe Browsing" and re.fullmatch(r"\.[0-9_]+", suffix)
                or parts[index] in {"component_crx_cache", "extensions_crx_cache"} and path.name == "metadata.json"):
            return None
    return root.joinpath(*parts[:index + 1])


def _storage_browser_runtime_cache_root(path: Path, kb_dir: Path) -> Path | None:
    for root in _storage_court_roots(kb_dir):
        if path.is_relative_to(root):
            return _browser_cache_root(path, root)
    return None


def _storage_is_browser_runtime_cache(path: Path, kb_dir: Path) -> bool:
    return _storage_browser_runtime_cache_root(path, kb_dir) is not None


_STORAGE_NODE_AUX_DIRS = {"test", "tests", "__tests__", "example", "examples", "doc", "docs"}
_STORAGE_PROJECT_SCRIPT_NAMES = {
    "launch_private.py", "app_entry.py", "audit_kb_data.py", "build_mac.sh", "build_windows.bat",
    "install_dependencies.sh", "quick_config.sh", "restart.py",
    "setup_feishu.py", "start.py", "start_all.sh", "重启法律操作系统.command",
}
_STORAGE_PROJECT_CONFIG_NAMES = {
    ".env.private", ".gitignore", "com.liuzongjin.legalkb.plist", "feishu_config.py",
    "feishu_config_template.py", "local_ai_secrets.py", "法律操作系统.spec",
    "local_ai_prefs.json", "local_feishu_article_config.json", "local_feishu_expense_config.json", "local_feishu_family_finance_config.json",
}
_STORAGE_PACKAGE_FILE_NAMES = {"package.json", "package-lock.json", "requirements-private.txt"}
_STORAGE_LEGACY_DB_NAMES = {"legal_knowledge.db"}
_STORAGE_IGNORED_PROJECT_DIRS = {".git"}
_STORAGE_IGNORED_UPLOAD_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}


def _storage_is_within(path: Path, root: Path) -> bool:
    """Return whether path is inside root, without allowing root itself."""
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _storage_is_upload_file(path: Path) -> bool:
    """Only expose real user uploads, never Finder/Windows metadata files."""
    return (
        path.is_file()
        and not path.is_symlink()
        and path.name not in _STORAGE_IGNORED_UPLOAD_NAMES
        and path.suffix.lower() not in {".pyc", ".pyo"}
    )


def _storage_normalize_reference(value, kb_dir: Path, uploads_dir: Path) -> set[Path]:
    """Resolve both old relative and new absolute upload references."""
    raw = str(value or "").strip()
    if not raw:
        return set()
    raw = raw.replace("\\", "/")
    source = Path(raw).expanduser()
    candidates = [source] if source.is_absolute() else [kb_dir / source, uploads_dir / source]
    resolved = set()
    for candidate in candidates:
        try:
            resolved.add(candidate.resolve())
        except OSError:
            continue
    return resolved


def _storage_upload_associations(files: list[Path], uploads_dir: Path, kb_dir: Path, conn, *, originals=None):
    """Map upload paths to article IDs without unsafe basename-wide matching."""
    by_path = {f.resolve(): f for f in files}
    by_rel = {}
    by_basename = {}
    for file_path in files:
        resolved = file_path.resolve()
        rel = file_path.relative_to(uploads_dir).as_posix()
        by_rel[rel] = resolved
        by_basename.setdefault(file_path.name, []).append(resolved)

    associations = {path: {"ids": set(), "titles": [], "ambiguous": False} for path in by_path}
    unselected_names = None
    rows = conn.execute(
        "SELECT id, title, source_localpath, source_filename FROM articles "
        "WHERE source_localpath IS NOT NULL OR source_filename IS NOT NULL"
    ).fetchall()
    for row in rows:
        localpath = str(row["source_localpath"] or "").strip()
        filename = str(row["source_filename"] or "").strip().replace("\\", "/").lstrip("./")
        matches = {path for path in _storage_normalize_reference(localpath, kb_dir, uploads_dir) if path in by_path}
        if not localpath and filename:
            if "/" in filename:
                relative = filename.removeprefix("uploads/")
                if relative in by_rel:
                    matches.add(by_rel[relative])
            elif basename_matches := by_basename.get(filename):
                # The selection may contain only one of several namesakes. A
                # legacy filename alone is insufficient to unlink that record.
                if unselected_names is None:
                    unselected_names = {p.name for p in uploads_dir.rglob("*")
                                        if p.name in by_basename and p not in by_path and _storage_is_upload_file(p)}
                if len(basename_matches) == 1 and filename not in unselected_names:
                    matches.add(basename_matches[0])
                else:
                    for path in basename_matches:
                        associations[path]["ambiguous"] = True
        for matched in matches:
            item = associations[matched]
            item["ids"].add(int(row["id"]))
            if originals is not None:
                originals[int(row["id"])] = (row["source_localpath"], row["source_filename"])
            if row["title"] and len(item["titles"]) < 3:
                item["titles"].append(str(row["title"]))
    return associations


# Only generated visual-review images are eligible here; business exports stay protected.
_STORAGE_REVIEW_IMAGE_NAMES = {
    "readings-light.png", "readings-dark.png",
    *{f"{state}-{width}-{theme}.png" for state in ("progress", "completed")
      for width in ("390", "1024", "1440") for theme in ("light", "dark")},
}
MANUAL_CATEGORIES = frozenset({
    "private_backups", "maintenance_backups", "download_records", "invoice_collections",
    "judicial_downloads", "contract_previews", "maintenance_records",
})
_STORAGE_DETAIL_CATEGORIES = {
    "download_records": ("下载中心文件与记录", "可选择删除已下载的本地文件，保留下载索引和隐藏记录", "system"),
    "invoice_collections": ("发票归集压缩包", "按邮箱和月份归集的发票包，删除前请核对原件是否已另存", "system"),
    "mail_invoice_data": ("邮件与发票业务记录", "邮件摘要、联系人、发票元数据、归集设置和导出历史；保留业务记录与自动化配置", "system"),
    "review_artifacts": ("界面验收截图", "开发验收生成的页面截图，不参与应用运行；无需保留验收记录时可逐项删除", "optional"),
    "database_sidecars": ("数据库事务与共享内存", "SQLite 的 WAL、SHM 和事务日志，可能含尚未写回的数据；禁止手动删除", "system"),
    "app_runtime_data": ("未归类的运行数据", "数据目录中未确认用途的文件，保留供原功能读取", "system"),
    "deployment_files": ("部署与许可文件", "容器部署、持续集成配置及第三方许可声明；保留", "system"),
    "project_files": ("未归类的本地文件", "运行目录内其余文件，可按路径检查来源", "system"),
}

# These groups expose only aggregate sources in the initial report. In particular,
# device keys, connector account files and archived material should not be listed.
_STORAGE_AGGREGATE = {
    "mail_attachments": ("邮箱发票与附件原件", "从邮箱下载的发票及附件，归集压缩包另计"),
    "recording_files": ("录音与音频文件", "录音转写和回放使用的音频原件与转换文件"),
    "article_workbooks": ("知识库工作簿", "表格编辑时保存的工作簿副本，可能含未导出的修改"),
    "case_entry_resources": ("案件台账与备忘录附件", "随案件台账或备忘录上传的资料"),
    "filing_materials": ("自动化立案证件与材料", "律师执业证、起诉材料等立案原件"),
    "maintenance_backups": ("专项维护备份", "数据修复或同步前留存的数据库快照，独立于常规定时备份"),
    "judicial_downloads": ("司法短信下载文书", "通过短信送达链接下载的法院文书，可能是本机唯一副本"),
    "judicial_profile": ("司法短信浏览器资料", "打开短信送达链接使用的浏览器会话、设置及页面数据"),
    "contract_previews": ("委托合同预览", "生成合同时保存的 Word、PDF 和网页预览，可能仍关联未定稿的合同"),
    "document_templates": ("合同模板与文书预设", "委托合同模板、诉讼文书填写预设及历史版本"),
    "agent_data": ("AI 任务中心数据", "Codex、Kimi、DeepSeek Harness 和 WorkBuddy 的会话库、检索索引、操作记录与连接设置，管理会话可单独筛选"),
    "phone_sync": ("手机同步与配对", "已配对设备记录和本机安全连接凭据"),
    "public_case_cache": ("公开案例检索库", "公开案例检索结果与来源页面，历史检索可复用"),
    "maintenance_records": ("维护与验收留档", "资料核对、功能验收和维护记录，可能包含业务材料"),
    "search_index": ("知识库检索索引", "清理后将按需重建全文和语义索引，重建期间搜索结果可能不完整"),
    "search_models": ("本地检索模型", "语义检索和相关性排序共用，移除后需重新联网安装"),
    "search_dependencies": ("检索运行组件", "本地检索使用的程序依赖，移除模型时保留"),
    "workspace_archive": ("工作区历史归档", "Stella/WorkspaceArchive 中的旧工作区资料，可能是历史文件的唯一副本"),
    "private_backups": ("独立维护备份", "工作区迁移、材料恢复等操作留下的副本，未纳入定时备份计划"),
}
_STORAGE_DATA_GROUPS = {
    "backups": "maintenance_backups",
    "judicial_downloads": "judicial_downloads",
    "contract_previews": "contract_previews",
    "contract_templates": "document_templates",
    "pleading-presets": "document_templates",
    "pleading-versions": "document_templates",
    "harness-connector": "agent_data",
    "kimi-connector": "agent_data",
    "codex-connector": "agent_data",
    "workbuddy-connector": "agent_data",
    "download-center": "download_records",
    "invoice_auto_collections": "invoice_collections",
    "mail-team-labels": "mail_invoice_data",
}

# Uploads also stores original documents for unrelated features. Both the
# upload inventory and legacy deletion paths must exclude those subtrees.
_STORAGE_UPLOAD_GROUPS = {
    "邮箱发票": "mail_attachments",
    "企业邮箱发票": "mail_attachments",
    "网易企业邮箱发票": "mail_attachments",
    "邮箱附件": "mail_attachments",
    "recordings": "recording_files",
    "case-entry-resources": "case_entry_resources",
    "article-workbooks": "article_workbooks",
    "article-images": "article_images",
    "filing_lawyer_certificates": "filing_materials",
    "automated_filing_complaint_uploads": "filing_materials",
}


def _storage_upload_group(parts: tuple[str, ...]) -> str:
    if len(parts) > 1:
        return _STORAGE_UPLOAD_GROUPS.get(parts[0].casefold(), "uploads")
    return "uploads"


def _storage_data_group(parts: tuple[str, ...]) -> str | None:
    if parts[:2] == ("judicial_downloads", "browser-profile"):
        return "judicial_profile"
    if parts and parts[0] in _STORAGE_DATA_GROUPS:
        return _STORAGE_DATA_GROUPS[parts[0]]
    if parts and parts[-1].startswith(("mail_", "invoice_")) and not parts[-1].endswith((".py", ".pyc")):
        return "mail_invoice_data"
    return None


def _storage_walkable_root(path: Path) -> bool:
    """Do not traverse a symlink or Windows junction, including at a root boundary."""
    try:
        return path.resolve(strict=True) == path.absolute() and path.is_dir()
    except (OSError, RuntimeError):
        return False


def _storage_is_review_artifact(path: Path, kb_dir: Path) -> bool:
    try:
        rel = path.relative_to(kb_dir)
        return (rel.parts[:2] == ("data", "dossier-ui-review") and len(rel.parts) == 3
                and path.name in _STORAGE_REVIEW_IMAGE_NAMES
                and not any((kb_dir.joinpath(*rel.parts[:index])).is_symlink()
                            for index in range(1, len(rel.parts) + 1)))
    except ValueError:
        return False


def _storage_format_size(b):
    if b < 1024:
        return f"{b} B"
    elif b < 1024 ** 2:
        return f"{b / 1024:.1f} KiB"
    elif b < 1024 ** 3:
        return f"{b / 1024 ** 2:.1f} MiB"
    return f"{b / 1024 ** 3:.2f} GiB"


def _storage_describe_history_backup(path: Path) -> tuple[str, str]:
    """Describe known producers without exposing internal operation identifiers."""
    name = path.name.lower()
    if name.startswith(("before-source-start-", "before-app-", "before-preview-")):
        return "应用更新前备份", "保留更新前的数据库状态，用于更新异常时回滚。"
    migration = re.search(r"-before-v([0-9]+)-", name)
    if migration:
        return "数据库迁移前备份", f"升级数据库结构到版本 {migration.group(1)} 前保存。"
    for operation, label in (
        ("court-dedup", "法院数据去重"), ("note-markup-repair", "阅读笔记格式修复"),
        ("hearing-case-numbers", "开庭案号同步"), ("repair", "数据修复"),
    ):
        if operation in name:
            return f"{label}前备份", "保留该次维护前的数据库状态，用于必要时回滚。"
    if "before-" in name or "before_" in name:
        return "维护操作前备份", "历史维护快照，具体操作请结合原始文件名核对。"
    return "历史数据库备份", "早期版本或维护工具留下的数据库快照。"


def _storage_source_label(path: Path, key: str) -> str:
    """Use bounded, non-identifying labels instead of account IDs or document names."""
    if key == "browser_runtime_cache":
        if "optimization_guide_model_store" in path.parts or "screen_ai" in path.parts:
            return "浏览器组件模型"
        if "Safe Browsing" in path.parts:
            return "安全浏览数据"
        if "Cache" in path.parts or "Code Cache" in path.parts:
            return "页面与脚本缓存"
        return "图形与组件缓存"
    if key == "agent_data":
        if "harness-connector" in path.parts:
            return "DeepSeek Harness"
        if "kimi-connector" in path.parts:
            return "Kimi"
        return "Codex" if "codex-connector" in path.parts else "WorkBuddy"
    if key == "mail_attachments":
        return "邮箱附件" if "邮箱附件" in path.parts else "发票文件"
    if key == "filing_materials":
        return "律师执业证" if "filing_lawyer_certificates" in path.parts else "立案材料"
    if key == "recording_files":
        return "WAV 音频" if path.suffix.lower() == ".wav" else "音频原件"
    if key == "case_entry_resources":
        return "上传附件"
    if key == "private_backups":
        # Classify by the maintenance folder only. Do not copy names from the
        # archive into the response, even when the original file is a document.
        folder = path.parts[path.parts.index("private-backups") + 1].casefold()
        for marker, label in (
            ("workspace-separation", "工作区迁移"), ("material-recovery", "材料恢复"),
            ("source-sync", "源码同步"), ("filing", "自动化立案维护"), ("court", "法院服务维护"),
        ):
            if marker in folder:
                return label
        return "其他维护备份"
    if key == "maintenance_backups" and path.name.startswith("before-hearing-case-numbers-"):
        return "开庭案号同步前备份"
    if key == "history_backups":
        return _storage_describe_history_backup(path)[0]
    if key == "phone_sync":
        return "配对设备记录" if path.name == "devices.json" else "安全连接凭据"
    if key == "document_templates":
        if "contract_templates" in path.parts:
            return "委托合同模板"
        return "文书预设" if "pleading-presets" in path.parts else "文书版本"
    if key in {"court_runtime_data", "judicial_profile"}:
        return "浏览器资料" if any(part in {"browser-profile", "browser-profiles"} for part in path.parts) else "服务记录"
    if key == "mail_invoice_data":
        return "发票数据" if path.name.startswith("invoice_") else "邮箱记录"
    if key == "runtime_logs":
        return "轮转日志" if ".log." in path.name else "服务运行记录"
    if key == "project_config":
        if path.name.startswith("local_ai_"):
            return "AI 设置"
        return "旧版配置" if "legacy" in path.parts else "应用设置与凭据"
    suffix = path.suffix.lower()
    if suffix in {".db", ".db3", ".sqlite3", ".sqlite", ".bak"}:
        return "数据库文件"
    if suffix in {".doc", ".docx"}:
        return "Word 文档"
    if suffix in {".xlsx", ".xls", ".csv"}:
        return "电子表格"
    if suffix in {".png", ".jpg", ".jpeg", ".heic", ".webp", ".gif", ".svg"}:
        return "图片"
    if suffix in {".tar", ".gz", ".zip", ".7z", ".rar"}:
        return "压缩包"
    if suffix in {".pdf", ".html", ".json", ".js", ".css", ".py", ".pyc", ".xml", ".md", ".txt", ".log"}:
        return suffix[1:].upper() + " 文件"
    if key == "database_sidecars":
        return "事务日志" if path.name.endswith(("-wal", "-journal")) else "共享内存"
    return "其他格式"


_STORAGE_TABLE_GROUPS = (
    (("agent_",), "workflow", "案件工作流任务", "案件材料分析的任务、步骤、指令与进度记录。"),
    (("case_manager_prepaid_",), "prepaid", "案件垫付款", "垫付费用、项目分类和飞书同步状态。"),
    (("case_manager_local_file_",), "case_index", "案件文件检索索引", "案件目录的文件元数据、分段内容和本地检索索引。"),
    (("case_manager_court_online_", "court_download_", "court_readings"), "court", "法院在线服务", "法院案件、排期、送达、下载任务和同步记录。"),
    (("case_manager_judicial_", "case_manager_message_", "judicial_"), "judicial", "司法短信与送达", "短信、文书关联、回执和自动归档设置。"),
    (("case_manager_series_", "case_archive_", "case_reading_"), "case_files", "系列案、归档与阅卷", "系列案表格、归档项目和阅卷笔记。"),
    (("automated_filing_", "case_manager_filing_"), "filing", "自动化立案", "立案草稿、材料、提交任务和案由目录。"),
    (("ai_ask_", "ai_context_", "user_memor", "memory_", "ai_strategy_"), "assistant", "AI 问答与记忆", "问答消息、对话上下文、记忆与策略。"),
    (("national_law_", "domain_", "relation_backfill_"), "law", "法律法规与专业领域", "法规条文与更新记录、领域目录、分类建议及关联任务。"),
    (("court_directory_",), "directory", "法院通讯录", "法院、部门、联系人及导入记录。"),
    (("pc_",), "personal", "个人中心", "个人设置、家庭收支与同步记录。"),
    (("recordings", "document_bundle_", "calculator_", "contract_", "scanner_inbox_", "mingsi_"), "productivity", "效率工具", "录音、文书模板、合并材料、计算器和扫描收件记录。"),
    (("phone_", "feishu_", "app_preferences", "recent_handoffs"), "sync", "设置与同步", "本地偏好、手机和飞书同步状态。"),
    (("health_", "integrity_", "schema_migrations"), "maintenance", "健康检查与恢复", "数据校验、修复记录和数据库版本信息。"),
)


def _storage_db_table_group(name: str):
    for prefixes, group, title, purpose in _STORAGE_TABLE_GROUPS:
        if name.startswith(prefixes):
            return {"id": group, "title": title, "purpose": purpose}
    if name.startswith("knowledge_"):
        return {
            "id": "legal_knowledge",
            "title": "法律知识层",
            "purpose": "法律问题、待审核/已审核结论、段落依据、关系、提取任务和审核日志。",
        }
    if name in {"articles", "article_paragraphs"} or name.startswith("articles_fts"):
        return {
            "id": "knowledge",
            "title": "知识库文章与全文检索",
            "purpose": "文章正文、摘要、段落和库内全文检索索引。",
        }
    if name == "notes" or name.startswith(("article_", "tag_")):
        return {
            "id": "article_meta",
            "title": "文章笔记、问答与标签",
            "purpose": "阅读笔记、选文问答、置顶状态、标签目录和分组信息。",
        }
    if name.startswith("case_manager_"):
        return {
            "id": "case_manager",
            "title": "案件管理数据",
            "purpose": "案件、当事人、开庭、保全、上诉期限和日历同步记录。",
        }
    if name.startswith(("research_", "case_search_")):
        return {
            "id": "research",
            "title": "案件研究数据",
            "purpose": "案件研究项目、备忘录、问题、关联文章和台账。",
        }
    if name.startswith("authority_watch") or name.startswith("expand_") or name in {"radar_digests", "recommendation_feedback"}:
        return {
            "id": "expand",
            "title": "扩展搜索/雷达/推荐",
            "purpose": "知识扩展检索历史、权威来源监控、雷达摘要和推荐反馈。",
        }
    if name.startswith("suohan_") or name.startswith("power_attorney_") or name == "document_history":
        return {
            "id": "tools",
            "title": "文书工具数据",
            "purpose": "所函、授权委托书、客户/法院/律师等工具配置与历史记录。",
        }
    if name.startswith("sqlite_"):
        return {
            "id": "sqlite_internal",
            "title": "SQLite 内部结构",
            "purpose": "SQLite 自动维护的表结构、序列和内部索引。",
        }
    return {
        "id": "other",
        "title": "其它业务数据",
        "purpose": "未单独分组的业务表或索引，可在表明细中核对。",
    }


class StorageInventory:
    def __init__(self, base_dir: Path, db_path: Path, upload_dir: Path, article_image_dir: Path):
        self.base_dir = base_dir
        self.db_path = db_path
        self.upload_dir = upload_dir
        self.backup_dir = backup_root()
        self.article_image_dir = article_image_dir
        self.data_dir = Path(os.environ.get("LEGAL_KB_DATA_DIR", base_dir / "backend")).expanduser().absolute()
        self.config_dir = Path(os.environ.get("LEGAL_KB_CONFIG_DIR", base_dir)).expanduser().absolute()
        self.court_roots = _storage_court_roots(base_dir)
        self._sidecars = self._database_sidecars()
        self._case_cache = db_path.with_name(f"{db_path.stem}_public_case_cache.db")

    @cached_property
    def _model_folders(self):
        """Only packaged weights and configured models belong to this installation."""
        from . import case_embeddings, knowledge_reranker

        support = Path.home() / "Library/Application Support"
        installed = self.base_dir in {support / "Stella/PersonalRuntime", support / "StellaSource"}
        if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
            installed = self.base_dir == Path(os.environ["LOCALAPPDATA"]) / "StellaSource"
        folders = {}
        if installed or os.environ.get("STELLA_CASE_EMBEDDING_DIR"):
            folders["向量检索模型"] = case_embeddings.model_directory().absolute()
        if installed or os.environ.get("STELLA_KNOWLEDGE_RERANKER_DIR"):
            folders["相关性排序模型"] = knowledge_reranker.directory().absolute()
        return folders

    def _external_sources(self):
        """Read-only adjuncts. Do not enumerate another workspace or an entire shared cache."""
        from . import knowledge_reranker, knowledge_search

        library = Path.home() / "Library"
        support = library / "Application Support"
        personal = support / "Stella/PersonalRuntime"
        directories = {}
        if sys.platform == "darwin" and self.base_dir == personal:
            directories[personal.parent / "private-backups"] = "private_backups"
            directories[personal.parent / "WorkspaceArchive"] = "workspace_archive"

        # CorpusIndex construction only derives the current database's versioned path.
        # It never opens SQLite, builds the index, or starts a background worker.
        index = knowledge_search.CorpusIndex(self.db_path).path.absolute()
        files = {index: "search_index", self._case_cache: "public_case_cache"}
        for db in (index, self._case_cache):
            for suffix in ("-shm", "-wal", "-journal"):
                files[db.with_name(db.name + suffix)] = "database_sidecars"

        if encoder := self._model_folders.get("向量检索模型"):
            for name in ("model_quantized.onnx", "vocab.txt"):
                files[encoder / name] = "search_models"
        if reranker := self._model_folders.get("相关性排序模型"):
            for name in knowledge_reranker.FILES:
                files[reranker / Path(name).name] = "search_models"
            directories[reranker / "python"] = "search_dependencies"
        return directories, files

    def is_history_backup_file(self, path: Path, kb_dir: Path) -> bool:
        """Recognize application-created rollback snapshots, never the live DB.

        Backups created by maintenance jobs use more than one naming convention.
        In particular, a pre-operation snapshot is named like
        ``legal_kb.db.before-court-dedup-YYYYMMDD-HHMM.bak``.  It must remain a
        first-class, selectable backup rather than falling into project files.
        """
        try:
            rel = path.relative_to(kb_dir)
        except ValueError:
            return False
        if (rel.as_posix() == "legal_kb.db" or path == self.db_path
                or path.name.endswith(("-wal", "-shm", "-journal"))):
            return False
        if len(rel.parts) == 1:
            name = path.name
            return (
                name.startswith("legal_kb.db.bak")
                or (name.startswith("legal_kb.db.before-") and name.endswith(".bak"))
                or (name.startswith("legal_kb.db.backup-") and name.endswith(".bak"))
                # 修复脚本会沿用当前数据库的 stem，生成
                # legal_kb.before-<operation>-<timestamp>.db。它同样是可回滚
                # 的操作前快照，不能落入「其它项目文件」。
                or (name.startswith("legal_kb.before-") and name.endswith(".db"))
            )
        if (
            len(rel.parts) == 2
            and rel.parts[0] == ".tmp"
            and path.name.startswith("legal_kb_backup_")
            and path.suffix.lower() == ".db"
        ):
            return True
        # ``schema_backups`` is the historic migration location. All future
        # migrations write to ``history_backups`` (see backend/migrations.py).
        # Both locations are deliberately narrow, application-owned allowlists.
        return (
            len(rel.parts) == 3
            and rel.parts[0] == "data"
            and rel.parts[1] in _STORAGE_HISTORY_BACKUP_DIRS
            and path.suffix.lower() in {".db", ".bak", ".sqlite", ".sqlite3"}
        )

    def history_backup_candidates(self, kb_dir: Path) -> list[Path]:
        candidates = [
            *kb_dir.glob("legal_kb.db.bak*"),
            *kb_dir.glob("legal_kb.db.before-*.bak"),
            *kb_dir.glob("legal_kb.db.backup-*.bak"),
            *kb_dir.glob("legal_kb.before-*.db"),
        ]
        candidates.extend((kb_dir / ".tmp").glob("legal_kb_backup_*.db"))
        for directory in {kb_dir, self.db_path.parent}:
            for name in _STORAGE_HISTORY_BACKUP_DIRS:
                candidates.extend((directory / "data" / name).glob("*"))
        return sorted({path for path in candidates if path.is_file() and path.resolve() == path.absolute()
                       and self.is_history_backup(path, kb_dir)})


    def is_history_backup(self, path: Path, kb_dir: Path) -> bool:
        return self.is_history_backup_file(path, kb_dir) or (
            self.db_path.parent != kb_dir and self.is_history_backup_file(path, self.db_path.parent)
        )

    def _database_sidecars(self) -> tuple[Path, ...]:
        return tuple(self.db_path.with_name(self.db_path.name + suffix) for suffix in ("-wal", "-shm", "-journal"))


    def inventory_files(self, kb_dir: Path, scheduled_paths=(), *, extra_roots=()):
        """Yield one regular file per canonical path with a single size snapshot."""
        roots = {kb_dir, self.upload_dir, self.article_image_dir, self.data_dir, self.config_dir,
                 *self.court_roots[1:], *extra_roots}
        covered = []
        seen = set()

        def record(path):
            if path in seen:
                return None
            try:
                info = path.lstat()
            except OSError:
                return None
            if not stat.S_ISREG(info.st_mode):
                return None
            seen.add(path)
            return path, info.st_size

        for root in sorted(roots, key=lambda path: len(path.parts)):
            if any(root.is_relative_to(parent) for parent in covered) or not _storage_walkable_root(root):
                continue
            covered.append(root)
            for walk_root, dirs, files in os.walk(root, followlinks=False):
                directory = Path(walk_root)
                dirs[:] = [name for name in dirs if name not in _STORAGE_IGNORED_PROJECT_DIRS
                           and not (directory / name).is_symlink()
                           and not (os.name == "nt" and getattr(directory / name, "is_junction", lambda: False)())
                           and not (directory / name / ".git").exists()]
                for name in files:
                    if name not in _STORAGE_IGNORED_UPLOAD_NAMES:
                        entry = record(directory / name)
                        if entry is not None:
                            yield entry

        for path in (self.db_path, *self._database_sidecars(), *self.history_backup_candidates(kb_dir), *scheduled_paths):
            if path in seen or not _storage_walkable_root(path.parent):
                continue
            entry = record(path)
            if entry is not None:
                yield entry

    def iter_classified_files(self):
        """One scan contract for totals, source breakdown and paged file details."""
        root = self.base_dir.resolve()
        scheduled = {path for _, path, _ in scheduled_backup_files(backup_root())}
        directories, files = self._external_sources()
        for path, size in self.inventory_files(root, scheduled | files.keys(), extra_roots=directories):
            key = files.get(path)
            if not key:
                key = next((group for folder, group in directories.items() if path.is_relative_to(folder)), None)
            if not key or path == self.db_path or path in self._sidecars:
                key = self.category_for_path(path, root)
            if path in scheduled and key not in {"legal_kb.db", "database_sidecars"}:
                key = "scheduled_backups"
            yield path, size, key

    def display_path(self, path: Path) -> str:
        for label, folder in self._model_folders.items():
            if path.is_relative_to(folder):
                return label + "/" + path.relative_to(folder).as_posix()
        for folder, label in ((self.base_dir, ""), (self.upload_dir, "上传目录/"),
                              (self.article_image_dir, "配图目录/"), (self.data_dir, "数据目录/"),
                              (self.config_dir, "配置目录/")):
            if path.is_relative_to(folder):
                return label + path.relative_to(folder).as_posix()
        return path.name

    def category_for_path(self, path: Path, kb_dir: Path) -> str:
        """Classify files using configured runtime locations before generic source rules."""
        if path == self.db_path:
            return "legal_kb.db"
        if path in self._sidecars:
            return "database_sidecars"
        if self.is_history_backup(path, kb_dir):
            return "history_backups"
        if path.is_relative_to(self.article_image_dir):
            return "article_images"
        if path.is_relative_to(self.upload_dir):
            # A custom backup location can be nested under uploads. The article
            # cleanup and its preview must never take ownership of this tree.
            if self.backup_dir.is_relative_to(self.upload_dir) and path.is_relative_to(self.backup_dir):
                return "project_config" if path.name == "backup-settings.json" else "maintenance_backups"
            return _storage_upload_group(path.relative_to(self.upload_dir).parts)
        for root in self.court_roots:
            if path.is_relative_to(root):
                return "browser_runtime_cache" if _browser_cache_root(path, root) else "court_runtime_data"
        if path == self._case_cache:
            return "public_case_cache"
        if path.is_relative_to(self.data_dir):
            parts = path.relative_to(self.data_dir).parts
            if group := _storage_data_group(parts):
                return group
            if parts == ("court-dossier-live-test.json",):
                return "maintenance_records"
            if path.name in {"mobile-brand.json", ".native-biometric-key", "quark_drive_usage.json"}:
                return "project_config"
            if not path.is_relative_to(kb_dir):
                return "app_runtime_data"
        if self.config_dir != kb_dir and path.is_relative_to(self.config_dir):
            return "project_config"
        return self.classify_path(path, kb_dir)

    def classify_path(self, path: Path, kb_dir: Path) -> str:
        """将单个文件归入储存管理分类，返回 categories 的 raw key。

        分类规则是 get_storage_info 的统计口径：每个文件只归入一个分类；
        新增目录/文件类型时在此登记，避免落入「其它项目文件」。
        """
        try:
            rel = path.relative_to(kb_dir)
        except ValueError:
            return "project_files"
        parts = rel.parts
        first = parts[0] if parts else path.name
        rel_posix = rel.as_posix()

        # A configured directory can take over a former output or temporary
        # tree without changing the current files' dates or revisions.
        if first in {"outputs", ".tmp"} and any(
            folder.is_relative_to(kb_dir / first) and path.is_relative_to(folder)
            for folder in (self.backup_dir, self.data_dir)
        ):
            return "app_runtime_data"
        if parts[:2] in {("data", "backups"), ("backend", "backups")}:
            return "maintenance_backups"
        if re.search(r"\.(?:db|bak|sqlite3?)-(?:wal|shm|journal)$", path.name):
            return "database_sidecars"
        if first in {"data", "backend"} and (group := _storage_data_group(parts[1:])):
            return group
        if _storage_is_review_artifact(path, kb_dir):
            return "review_artifacts"
        if first == ".phone-sync":
            return "phone_sync"
        if first == "maintenance":
            return "maintenance_records"
        if first in {"legacy", "credentials"} or rel_posix in {"source-ready-revision", "source-ready-channel.json", "source.lock"}:
            return "project_config"
        if path == self._case_cache:
            return "public_case_cache"
        if first == "docs":
            return "project_docs"
        if first in {"deploy", ".github", "third_party"} or rel_posix in {"LICENSE", ".dockerignore"}:
            return "deployment_files"
        if first == ".swift-module-cache":
            if path.name == "modules.timestamp" or path.suffix in {".pcm", ".swiftmodule", ".swiftdoc", ".swiftsourceinfo"}:
                return "swift_cache"
            return "project_files"
        if ((first == ".pycache_tmp" or path.parent.name == "__pycache__")
                and path.suffix in {".pyc", ".pyo"}
                and first in {"backend", "tests", "scripts", ".pycache_tmp", "__pycache__"}):
            return "safe_cache"
        if first == "uploads":
            return _storage_upload_group(parts[1:])
        if first == "article_images":
            return "article_images"
        if rel_posix == "legal_kb.db":
            return "legal_kb.db"
        if rel_posix == "backend/legal_kb.db":
            return "legacy_databases"
        if self.is_history_backup_file(path, kb_dir):
            return "history_backups"
        if first in {"data", "backend"} and "court_online_service" in parts and _storage_is_browser_runtime_cache(path, kb_dir):
            return "browser_runtime_cache"
        if first == "frontend":
            return "frontend"
        if first == "backend":
            return "backend"
        if first == "fada-wang":
            return "fada-wang"
        if first == "logos":
            return "logos"
        if first == "mcp-server":
            return "mcp-server"
        if len(parts) > 2 and parts[0] == "node_modules" and any(part in _STORAGE_NODE_AUX_DIRS for part in parts[1:-1]):
            return "node_aux"
        if first == "node_modules":
            return "node_modules"
        if first == "dist":
            return "dist"
        if len(parts) == 1 and path.name in {"pending_tasks.db", "pending_tags.db"}:
            return "pending_tasks.db"
        if path.name.startswith("feishu_") or path.name in {"README_Feishu.md", "README_Feishu_AutoFetch.md"}:
            return "feishu"
        if _storage_is_runtime_log_file(path):
            return "runtime_logs"
        if first == ".tmp":
            return "temp_files"
        if first == "tests":
            return "test_code"
        if first == "native-shell":
            return "native_shell"
        if first == "outputs":
            return "outputs"
        if first == ".swift-bin":
            return "swift_bin"
        if first == "scripts" or path.name in _STORAGE_PROJECT_SCRIPT_NAMES:
            return "project_scripts"
        if (
            path.name in _STORAGE_PROJECT_CONFIG_NAMES
            or (first == path.name and path.name.startswith("local_") and path.name.endswith(".json"))
        ):
            return "project_config"
        if path.name in _STORAGE_PACKAGE_FILE_NAMES:
            return "package_files"
        if first == path.name and path.name == "scripts.zip":
            return "project_archives"
        if first == path.name and (path.name in _STORAGE_LEGACY_DB_NAMES or path.name.endswith(".sqlite") or path.name.endswith(".sqlite3")):
            return "legacy_databases"
        if first == path.name and path.suffix.lower() in {".md", ".markdown"}:
            return "project_docs"
        return "app_runtime_data" if first == "data" else "project_files"

    def get_storage_info(self, *, compact=False):
        format_size = _storage_format_size

        kb_dir = self.base_dir.resolve()
        categories = {
            "uploads": {"name": "文章上传原件", "desc": "导入文章时上传的源文件，删除后将无法再从文章下载原件", "kind": "optional", "size": 0, "count": 0},
            "article_images": {"name": "文章配图", "desc": "文章插图与 PDF 逐页渲染图片（含可选中文字层），阅读页平铺展示直接引用", "kind": "system", "size": 0, "count": 0},
            "temp_files": {"name": "临时文件", "desc": "开发打包副本、更新工具及验收产物；请查看逐项用途与清理建议", "kind": "optional", "size": 0, "count": 0},
            "test_code": {"name": "测试代码", "desc": "后端功能自动化测试脚本", "kind": "system", "size": 0, "count": 0},
            "native_shell": {"name": "桌面应用壳", "desc": "macOS / Windows 桌面应用壳与图标资源", "kind": "system", "size": 0, "count": 0},
            "outputs": {"name": "导出文件", "desc": "公开版打包、发布副本、验收截图及业务导出；可查看完整列表并手动选择清理", "kind": "optional", "size": 0, "count": 0},
            "swift_bin": {"name": "本地桥接程序", "desc": "日历/通讯录桥接编译产物", "kind": "system", "size": 0, "count": 0},
            "legal_kb.db": {"name": "主数据库", "desc": "当前运行中的 SQLite 数据库：文章正文、标签、笔记、索引和问答记录", "kind": "system", "size": 0, "count": 0},
            "backend_db": {"name": "后端数据库", "desc": "后端数据库副本", "kind": "system", "size": 0, "count": 0},
            "frontend": {"name": "前端界面", "desc": "知识库页面、工具页、样式、图标和离线静态资源", "kind": "system", "size": 0, "count": 0},
            "backend": {"name": "后端代码", "desc": "服务器端程序代码（不含法院在线浏览器数据和缓存）", "kind": "system", "size": 0, "count": 0},
            "court_runtime_data": {"name": "法院在线运行数据", "desc": "登录资料、设置和下载记录", "kind": "system", "size": 0, "count": 0},
            "scheduled_backups": {"name": "定时备份文件", "desc": "定时保存的数据库和上传原件副本，可在备份管理中核对", "kind": "optional", "size": 0, "count": 0},
            "browser_runtime_cache": {"name": "法院在线浏览器缓存", "desc": "一张网的页面和组件缓存，保留登录信息与已下载文书", "kind": "cleanable", "size": 0, "count": 0},
            "fada-wang": {"name": "法答网数据", "desc": "法答网问答及阅读笔记", "kind": "system", "size": 0, "count": 0},
            "logos": {"name": "Logo 图片", "desc": "网站 Logo 图标文件", "kind": "system", "size": 0, "count": 0},
            "mcp-server": {"name": "MCP 服务", "desc": "WorkBuddy 知识库连接服务", "kind": "system", "size": 0, "count": 0},
            "node_modules": {"name": "Node 依赖", "desc": "MCP/本地工具运行依赖", "kind": "system", "size": 0, "count": 0},
            "node_aux": {"name": "Node 文档/示例/测试", "desc": "node_modules 中不参与运行的测试、示例和文档目录", "kind": "optional", "size": 0, "count": 0},
            "dist": {"name": "打包文件", "desc": "本机构建或打包产物，确认无需保留后再删除", "kind": "optional", "size": 0, "count": 0},
            "safe_cache": {"name": "程序运行缓存", "desc": "本地服务的 Python 编译缓存，下次运行时自动重建", "kind": "cleanable", "size": 0, "count": 0},
            "swift_cache": {"name": "Swift 编译缓存", "desc": "日历和通讯录桥接程序的编译缓存，可自动重建", "kind": "cleanable", "size": 0, "count": 0},
            "runtime_logs": {"name": "运行日志", "desc": "服务日志和运行记录，可清空日志内容", "kind": "optional", "size": 0, "count": 0},
            "pending_tasks.db": {"name": "任务缓存库", "desc": "飞书待处理任务和标签队列", "kind": "system", "size": 0, "count": 0},
            "history_backups": {"name": "历史备份文件", "desc": "更新、迁移或维护前创建的历史回滚快照；清理不影响当前运行", "kind": "optional", "size": 0, "count": 0},
            "feishu": {"name": "飞书集成", "desc": "飞书 Bot、监听和配置文件", "kind": "system", "size": 0, "count": 0},
            "project_docs": {"name": "说明文档", "desc": "安装、部署、修复和使用说明文档", "kind": "system", "size": 0, "count": 0},
            "project_scripts": {"name": "维护脚本", "desc": "启动、重启、部署、修复和数据维护脚本", "kind": "system", "size": 0, "count": 0},
            "project_config": {"name": "本地配置", "desc": "访问密钥、AI 配置、启动项和打包配置", "kind": "system", "size": 0, "count": 0},
            "package_files": {"name": "包管理文件", "desc": "Python/Node 依赖清单和锁定文件", "kind": "system", "size": 0, "count": 0},
            "project_archives": {"name": "部署压缩包", "desc": "部署或迁移时生成的脚本归档，不参与运行", "kind": "optional", "size": 0, "count": 0},
            "legacy_databases": {"name": "旧数据库文件", "desc": "非当前运行库的数据库，可能含有历史资料", "kind": "system", "size": 0, "count": 0},
            "project_files": {"name": "其它项目文件", "desc": "未归入上述类别的项目辅助文件", "kind": "system", "size": 0, "count": 0},
        }

        for raw, (name, desc, kind) in _STORAGE_DETAIL_CATEGORIES.items():
            categories[raw] = {"name": name, "desc": desc, "kind": kind, "size": 0, "count": 0}
        for raw, (name, desc) in _STORAGE_AGGREGATE.items():
            categories[raw] = {"name": name, "desc": desc, "kind": "system", "size": 0, "count": 0}
        for raw in MANUAL_CATEGORIES:
            categories[raw]["kind"] = "optional"
        for raw in ("search_index", "search_models"):
            categories[raw]["kind"] = "rebuildable"
        details = {raw: [] for raw in _STORAGE_DETAIL_CATEGORIES if not compact or raw == "review_artifacts"}
        sources = {}
        temporary_files = []
        total = 0
        file_types = {}
        backup_dir = backup_root()
        for path, size, key in self.iter_classified_files():
            total += size
            if key == "uploads":
                ext = path.suffix.lower()
                file_types[ext] = file_types.get(ext, 0) + 1
            categories[key]["size"] += size
            categories[key]["count"] += 1
            name = self.display_path(path).split("/", 1)[0] if key == "search_models" else _storage_source_label(path, key)
            group = sources.setdefault(key, {}).setdefault(name, {"name": name, "size": 0, "count": 0})
            group["size"] += size
            group["count"] += 1
            if key == "temp_files":
                temporary_files.append({"name": path.relative_to(kb_dir).as_posix(), "size": size})
            if key in details:
                entry = {"name": self.display_path(path), "size": size, "size_fmt": format_size(size),
                         "cleanable": key == "review_artifacts"}
                if key == "review_artifacts":
                    try:
                        entry.update(listed_fields(key, path, path.lstat()))
                    except OSError:
                        continue
                details[key].append(entry)

        from backend.storage_temporary import inventory as temporary_inventory
        temporary_rows = temporary_inventory(kb_dir, temporary_files)
        for row in temporary_rows:
            row["size_fmt"] = format_size(row["size"])
            row["disk_size_fmt"] = format_size(row["disk_size"])
        items = []
        for raw, item in categories.items():
            if not item["count"]:
                continue
            item_type = "dir" if raw in {"uploads", "article_images", "temp_files", "test_code", "native_shell", "outputs", "swift_bin", "frontend", "backend", "browser_runtime_cache", "fada-wang", "logos", "mcp-server", "node_modules", "node_aux", "dist", "safe_cache", "swift_cache"} else "file"
            configured_item_paths = {
                "legal_kb.db": self.db_path,
                "uploads": self.upload_dir,
                "article_images": self.article_image_dir,
                "scheduled_backups": backup_dir,
                "court_runtime_data": _storage_court_root(kb_dir),
            }
            path = configured_item_paths.get(raw) or (
                kb_dir / raw if raw not in {"backend_db", "node_aux", "safe_cache", "swift_cache", "runtime_logs", "history_backups", "browser_runtime_cache", "feishu", "project_docs", "project_scripts", "project_config", "package_files", "project_archives", "legacy_databases", "project_files", "article_images", "temp_files", "test_code", "native_shell", "outputs", "swift_bin"} else kb_dir
            )
            items.append({
                "name": item["name"],
                "raw": raw,
                "path": str(path) if raw not in _STORAGE_AGGREGATE else "",
                "size": item["size"],
                "size_fmt": format_size(item["size"]),
                "type": item_type,
                "kind": item["kind"],
                **({"manual_files": True} if raw in MANUAL_CATEGORIES else {}),
                "desc": item["desc"],
                "count": item["count"],
                "breakdown": sorted(sources[raw].values(), key=lambda group: (-group["size"], group["name"]))[
                    :6 if raw == "private_backups" else 3
                ],
                **({"temporary_items": temporary_rows} if raw == "temp_files" else {}),
                **({"files": sorted(details[raw], key=lambda f: (-f["size"], f["name"]))}
                   if raw in details else {}),
            })
        items.sort(key=lambda x: x['size'], reverse=True)
        listed_total = sum(i["size"] for i in items)
        return {
            "total": total,
            "total_fmt": format_size(total),
            "listed_total": listed_total,
            "listed_total_fmt": format_size(listed_total),
            "unclassified": max(total - listed_total, 0),
            "unclassified_fmt": format_size(max(total - listed_total, 0)),
            "items": items,
            "file_types": file_types,
            "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    def article_uploads(self):
        return (f for f in self.upload_dir.rglob('*') if _storage_is_upload_file(f) and f.resolve() == f
                and self.category_for_path(f, self.base_dir) == 'uploads')

    def get_upload_files(self, get_db):
        format_size = _storage_format_size
        uploads_dir = self.upload_dir
        files = []
        upload_paths = sorted(self.article_uploads(), key=lambda path: path.as_posix().lower())
        conn = get_db()
        try:
            associations = _storage_upload_associations(upload_paths, uploads_dir, self.base_dir, conn)
            for f in upload_paths:
                try:
                    rel_name = f.relative_to(uploads_dir).as_posix()
                    info = f.lstat()
                    size = info.st_size
                except (OSError, ValueError):
                    continue
                association = associations.get(f.resolve(), {"ids": set(), "titles": [], "ambiguous": False})
                files.append({
                    "name": rel_name,
                    "path": str(f),
                    **listed_fields("uploads", f, info),
                    "size": size,
                    "size_fmt": format_size(size),
                    "article_count": len(association["ids"]),
                    "article_titles": association["titles"],
                    "association_ambiguous": bool(association["ambiguous"]),
                })
        finally:
            conn.close()
        # 按文件大小排序
        files.sort(key=lambda x: x['size'], reverse=True)
        return {"files": files, "total": len(files)}

    def get_runtime_log_files(self):
        import os

        def format_size(b):
            if b < 1024:
                return f"{b} B"
            elif b < 1024 ** 2:
                return f"{b / 1024:.1f} KB"
            elif b < 1024 ** 3:
                return f"{b / 1024 ** 2:.1f} MB"
            else:
                return f"{b / 1024 ** 3:.2f} GB"

        log_notes = {
            "server.log": {
                "title": "法律操作系统服务日志",
                "purpose": "记录后端启动、接口报错、文件入库、AI增强和存储管理等运行信息。",
                "cleanup_note": "可清空。只会失去历史排障记录，不影响文章、数据库、上传文件和页面功能；服务会继续写入新的日志。",
            },
            "bridge.log": {
                "title": "WorkBuddy 桥接日志",
                "purpose": "记录桌面端/本地工具与法律操作系统之间的连接、调用和通信信息。",
                "cleanup_note": "可清空。适合在日志体积很大、近期不需要排查连接问题时清理；不影响知识库数据。",
            },
            "server.pid": {
                "title": "服务进程标记",
                "purpose": "记录当前法律操作系统服务的进程编号，重启脚本会用它识别正在运行的服务。",
                "cleanup_note": "不建议清理。文件很小，保留可让一键重启更可靠。",
            },
        }

        files = []
        for f in _storage_runtime_log_candidates(self.base_dir):
            try:
                info = f.lstat()
                size = info.st_size
            except OSError:
                continue
            note = log_notes.get(f.name, {
                "title": "运行日志",
                "purpose": "记录某个本地组件的运行过程和错误信息，主要用于排查问题。",
                "cleanup_note": "可清空。只会删除历史日志内容，不影响知识库正文和数据库。",
            })
            cleanable = bool(re.fullmatch(r".+\.log(?:\.\d+)?", f.name)) and size > 0
            display_name = f.relative_to(self.base_dir).as_posix()
            files.append({
                "name": display_name,
                "path": str(f),
                "size": size,
                "size_fmt": format_size(size),
                "title": note["title"],
                "purpose": note["purpose"],
                "cleanup_note": note["cleanup_note"],
                "cleanable": cleanable,
                **listed_fields("runtime_logs", f, info, allowed=cleanable),
                "action": "清空内容" if cleanable else ("已清空" if ".log" in f.name else "建议保留"),
            })

        files.sort(key=lambda x: x["size"], reverse=True)
        return {
            "files": files,
            "total": len(files),
            "cleanable_total": sum(1 for f in files if f["cleanable"]),
            "cleanable_size": sum(f["size"] for f in files if f["cleanable"]),
            "cleanable_size_fmt": format_size(sum(f["size"] for f in files if f["cleanable"])),
            "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    def get_history_backup_files(self, check_integrity: bool = True):
        files = []
        for path in self.history_backup_candidates(self.base_dir):
            try:
                info = path.lstat()
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(info.st_mode):
                continue
            article_count = None
            integrity = "未检查"
            if check_integrity and info.st_size:
                try:
                    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as conn:
                        integrity = conn.execute("PRAGMA quick_check(1)").fetchone()[0]
                        if integrity == "ok":
                            integrity = "通过快速检查"
                        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='articles'").fetchone():
                            article_count = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
                except sqlite3.Error:
                    integrity = "无法读取"
            label, reason = _storage_describe_history_backup(path)
            files.append({
                "name": path.name, "path": str(path), "category": "rollback",
                "size": info.st_size, "size_fmt": _storage_format_size(info.st_size),
                **backup_timestamp(path.name, info),
                **listed_fields("history_backups", path, info),
                "display_name": label, "file_type": "SQLite 数据库",
                "article_count": article_count, "integrity": integrity,
                "backup_kind": label, "backup_reason": reason,
            })
        files.sort(key=lambda item: (bool(item["created_at"]), item["created_at"] or item["modified_at"], item["path"]), reverse=True)
        newest = next((item for item in files if item["created_at"] and item["size"]
                       and (not check_integrity or item["integrity"] == "通过快速检查")), None)
        for item in files:
            note = backup_retention_note(item["size"], item is newest, "rollback")
            if check_integrity and item["size"] and item["integrity"] != "通过快速检查":
                note = "未通过快速检查。请先确认有其它可用的恢复点。"
            item["retention_note"] = note
            item["cleanup_note"] = note
        return {
            "files": files,
            "total": len(files),
            "total_size": sum(f["size"] for f in files),
            "total_size_fmt": _storage_format_size(sum(f["size"] for f in files)),
            "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    def get_main_database_details(self):
        db_path = self.db_path
        if not db_path.exists():
            return {
                "exists": False,
                "file": str(db_path),
                "message": "主数据库不存在",
                "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }

        file_size = db_path.stat().st_size
        conn = sqlite3.connect(db_path.absolute().as_uri() + "?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            page_size = conn.execute("PRAGMA page_size").fetchone()[0]
            page_count = conn.execute("PRAGMA page_count").fetchone()[0]
            freelist_count = conn.execute("PRAGMA freelist_count").fetchone()[0]

            objects = {
                row["name"]: {"type": row["type"], "tbl_name": row["tbl_name"]}
                for row in conn.execute(
                    "SELECT type, name, tbl_name FROM sqlite_master WHERE type IN ('table', 'index')"
                )
            }

            object_sizes = {}
            dbstat_available = True
            try:
                for row in conn.execute("SELECT name, SUM(pgsize) AS size FROM dbstat GROUP BY name"):
                    object_sizes[row["name"]] = int(row["size"] or 0)
            except sqlite3.DatabaseError:
                dbstat_available = False

            tables = [name for name, meta in objects.items() if meta["type"] == "table"]
            table_buckets = {}
            for name in tables:
                table_buckets[name] = {
                    "name": name,
                    "row_count": None,
                    "table_size": object_sizes.get(name, 0),
                    "index_size": 0,
                    "size": object_sizes.get(name, 0),
                }

            for object_name, size in object_sizes.items():
                meta = objects.get(object_name)
                if not meta:
                    continue
                owner = meta["tbl_name"] or object_name
                if owner not in table_buckets:
                    continue
                if meta["type"] == "index":
                    table_buckets[owner]["index_size"] += size
                    table_buckets[owner]["size"] += size

            for table in table_buckets.values():
                name = table["name"]
                try:
                    table["row_count"] = conn.execute(f"SELECT COUNT(*) FROM {quote_identifier(name)}").fetchone()[0]
                except sqlite3.DatabaseError:
                    table["row_count"] = None

            group_map = {}
            table_rows = []
            for table in table_buckets.values():
                if table["size"] <= 0 and table["row_count"] in {0, None}:
                    continue
                group = _storage_db_table_group(table["name"])
                group_item = group_map.setdefault(group["id"], {
                    "id": group["id"],
                    "title": group["title"],
                    "purpose": group["purpose"],
                    "size": 0,
                    "size_fmt": "0 B",
                    "table_count": 0,
                    "row_count": 0,
                })
                group_item["size"] += table["size"]
                group_item["table_count"] += 1
                if isinstance(table["row_count"], int):
                    group_item["row_count"] += table["row_count"]
                table_rows.append({
                    "name": table["name"],
                    "group_id": group["id"],
                    "group_title": group["title"],
                    "purpose": group["purpose"],
                    "row_count": table["row_count"],
                    "size": table["size"],
                    "size_fmt": _storage_format_size(table["size"]),
                    "table_size": table["table_size"],
                    "table_size_fmt": _storage_format_size(table["table_size"]),
                    "index_size": table["index_size"],
                    "index_size_fmt": _storage_format_size(table["index_size"]),
                })

            free_bytes = freelist_count * page_size
            if free_bytes > 0:
                group_map["free_pages"] = {
                    "id": "free_pages",
                    "title": "SQLite 空闲页",
                    "purpose": "删除或更新数据后留在数据库文件内的可复用空间；后续写入会优先复用，只有压缩数据库才会释放给磁盘。",
                    "size": free_bytes,
                    "size_fmt": _storage_format_size(free_bytes),
                    "table_count": 0,
                    "row_count": None,
                }

            groups = sorted(group_map.values(), key=lambda x: x["size"], reverse=True)
            for item in groups:
                item["size_fmt"] = _storage_format_size(item["size"])

            table_rows.sort(key=lambda x: x["size"], reverse=True)
            active_bytes = max(file_size - free_bytes, 0)
            return {
                "exists": True,
                "file": str(db_path),
                "file_name": db_path.name,
                "file_size": file_size,
                "file_size_fmt": _storage_format_size(file_size),
                "active_size": active_bytes,
                "active_size_fmt": _storage_format_size(active_bytes),
                "freelist_count": freelist_count,
                "freelist_size": free_bytes,
                "freelist_size_fmt": _storage_format_size(free_bytes),
                "page_size": page_size,
                "page_count": page_count,
                "dbstat_available": dbstat_available,
                "groups": groups,
                "tables": table_rows,
                "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "cleanup_note": "这是当前运行库，不提供删除；明细用于判断空间来源。空闲页会被 SQLite 后续复用。",
            }
        finally:
            conn.close()
