"""Single-source ask responses for the drive and mail adapters.

The caller retains request, database and source-selection ownership.
"""

from __future__ import annotations

from . import qq_mail_mcp, quark_drive_mcp


def drive_scope_label(result):
    folders = int(result.get("scope_folders") or 0)
    files = int(result.get("scope_files") or 0)
    if not folders and not files:
        return f"按问题检索命中的 {int(result.get('matched_files') or 0)} 项材料"
    counts = [f"{count} 个{kind}" for count, kind in ((folders, "文件夹"), (files, "文件")) if count]
    names = result.get("scope_names") or []
    return "仅限所选 " + "、".join(counts) + ("（" + "、".join(names) + "）" if names else "")


async def answer_drive(question, request_id, source_mode, strategy, strategy_version_id, classification, progress, *, items=None):
    progress(
        request_id, "quark_drive_search", "正在读取所选夸克网盘材料" if items else "正在夸克网盘中定位与问题相关的文件"
    )
    try:
        quark_result = await quark_drive_mcp.answer_from_drive(question, items=items)
    except quark_drive_mcp.QuarkDriveMCPError as exc:
        # 夸克助手会用业务状态表示“文件仍在分析”等可恢复情况。
        # 按官方 Skill 约定直接展示原始提示，不把它升级成 HTTP 500/502。
        message = str(exc)
        is_analysis_pending = "分析你的网盘" in message or "24小时" in message
        requested = items or []
        folders = sum(item["is_folder"] for item in requested)
        names = [item["name"] for item in requested]
        progress(request_id, "complete", message[:180], status="complete")
        return {
            "answer": message,
            "reasoning": None,
            "is_reasoning_model": False,
            "sources": [],
            "cited_sources": None,
            "external_sources": [{
                "name": "夸克网盘 MCP",
                "title": "夸克网盘材料" + ("（" + "、".join(names) + "）" if names else ""),
                "url": "https://pan.quark.cn",
            }],
            "articles_found": 0,
            "approved_knowledge_used": 0,
            "quark_drive_used": False,
            "quark_drive_error": message,
            "quark_drive_scope_folders": folders,
            "quark_drive_scope_files": len(requested) - folders,
            "quark_drive_scope_names": names,
            "source_mode": source_mode,
            "case_search_enabled": False,
            "model_used": "夸克网盘 AI 助手",
            "research_trace": [
                "夸克网盘正在为材料建立内容索引，已返回官方处理状态"
                if is_analysis_pending else
                "夸克网盘未能完成本次文件问答，已返回具体原因"
            ],
            "strategy_version_id": strategy_version_id,
            "strategy_version": strategy["version_label"],
            "strategy_decision": classification,
        }
    matched_files = int(quark_result.get("matched_files") or 0)
    scope_folders = int(quark_result.get("scope_folders") or 0)
    scope_files = int(quark_result.get("scope_files") or 0)
    scope_names = [str(item) for item in (quark_result.get("scope_names") or [])]
    scope_summary = drive_scope_label(quark_result)
    research_trace = ["夸克网盘：" + scope_summary]
    progress(
        request_id,
        "quark_drive_qa",
        "夸克网盘文件问答完成",
        data={"matched_file_count": matched_files, "scope_folder_count": scope_folders, "scope_file_count": scope_files},
    )
    progress(request_id, "complete", "问答完成", status="complete")
    return {
        "answer": "\n\n".join([str(quark_result.get("answer") or ""), *(quark_result.get("notices") or [])]),
        "reasoning": None,
        "is_reasoning_model": False,
        "sources": [],
        "cited_sources": None,
        "external_sources": [{
            "name": "夸克网盘 MCP",
            "title": scope_summary,
            "url": "https://pan.quark.cn",
        }],
        "articles_found": 0,
        "approved_knowledge_used": 0,
        "quark_drive_used": True,
        "quark_drive_matched_files": matched_files,
        "quark_drive_scope_folders": scope_folders,
        "quark_drive_scope_files": scope_files,
        "quark_drive_scope_names": scope_names,
        "source_mode": source_mode,
        "case_search_enabled": False,
        "model_used": "夸克网盘 AI 助手",
        "research_trace": research_trace,
        "strategy_version_id": strategy_version_id,
        "strategy_version": strategy["version_label"],
        "strategy_decision": classification,
    }


async def answer_mail(question, request_id, account, source_mode, strategy, strategy_version_id, classification, progress):
    mail_config = qq_mail_mcp.MAILBOX_CONFIGS[account]
    mail_label = mail_config["label"]
    mail_host = mail_config["host"]
    mail_url = mail_config["portal_url"]
    progress(
        request_id, f"{account}_handle", f"正在连接{mail_label}处理任务"
    )
    try:
        mail_result = await qq_mail_mcp.answer_from_mail(question, account=account)
    except qq_mail_mcp.QQMailMCPError as exc:
        message = str(exc)
        progress(request_id, "complete", message[:180], status="complete")
        return {
            "answer": message,
            "reasoning": None,
            "is_reasoning_model": False,
            "sources": [],
            "cited_sources": None,
            "external_sources": [{
                "name": f"{mail_label} MCP",
                "title": f"{mail_label}（IMAP）",
                "url": mail_url,
            }],
            "articles_found": 0,
            "approved_knowledge_used": 0,
            f"{account}_used": False,
            f"{account}_error": message,
            "source_mode": source_mode,
            "case_search_enabled": False,
            "model_used": f"{mail_label} 助手",
            "research_trace": [f"{mail_label}未能完成本次任务，已返回具体原因"],
            "strategy_version_id": strategy_version_id,
            "strategy_version": strategy["version_label"],
            "strategy_decision": classification,
        }
    executed_tools = [str(item) for item in (mail_result.get("executed_tools") or [])]
    research_trace = [
        f"{mail_label}：通过 IMAP 直连 {mail_host} 处理任务",
        f"{mail_label}：已执行 {len(executed_tools)} 个邮箱工具（{'、'.join(executed_tools) or '无'}）",
    ]
    progress(
        request_id, f"{account}_done", f"{mail_label}任务处理完成",
        data={"executed_tools": executed_tools},
    )
    progress(request_id, "complete", "问答完成", status="complete")
    return {
        "answer": str(mail_result.get("answer") or ""),
        "reasoning": None,
        "is_reasoning_model": False,
        "sources": [],
        "cited_sources": None,
        "external_sources": [{
            "name": f"{mail_label} MCP",
            "title": f"{mail_label}（IMAP）",
            "url": mail_url,
        }],
        "articles_found": 0,
        "approved_knowledge_used": 0,
        f"{account}_used": True,
        f"{account}_executed_tools": executed_tools,
        "source_mode": source_mode,
        "case_search_enabled": False,
        "model_used": f"{mail_label} 助手",
        "research_trace": research_trace,
        "strategy_version_id": strategy_version_id,
        "strategy_version": strategy["version_label"],
        "strategy_decision": classification,
    }
