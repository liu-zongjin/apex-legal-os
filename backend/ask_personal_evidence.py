"""Selected mail and drive sources in mixed-source questions."""

from __future__ import annotations

from typing import Any, Dict, Tuple

from . import ask_single_source, qq_mail_mcp, quark_drive_mcp
from .ask_progress_routes import _ask_progress_event
from .ask_evidence import ExternalEvidence, ResearchScope


async def collect_personal(
    scope: ResearchScope, evidence: ExternalEvidence, research_trace: list, *, drive_items, quark_enabled,
) -> None:
    effective_mcp_sources = scope.effective_mcp_sources
    use_quark_drive_mcp = quark_enabled and "quark_drive" in effective_mcp_sources
    use_qq_mail_mcp = "qq_mail" in effective_mcp_sources
    use_qq_exmail_mcp = "qq_exmail" in effective_mcp_sources
    use_netease_exmail_mcp = "netease_exmail" in effective_mcp_sources
    # 夸克网盘在多来源模式下也先由官方助手完成文件范围检索与问答；其
    # 回答作为一个明确标注的数据包交给后续模型，不会扩大到未选文件夹。
    quark_drive_context = ""
    quark_drive_error = ""
    quark_drive_result: Dict[str, Any] = {}
    if use_quark_drive_mcp:
        _ask_progress_event(
            scope.request_id, "quark_drive_search", "正在读取所选夸克网盘材料" if drive_items else "正在夸克网盘中定位与问题相关的文件"
        )
        try:
            quark_drive_result = await quark_drive_mcp.answer_from_drive(scope.original_question, items=drive_items)
            scope_folders = int(quark_drive_result.get("scope_folders") or 0)
            scope_summary = ask_single_source.drive_scope_label(quark_drive_result)
            quark_drive_context = (
                "\n\n" + "=" * 60 + "\n"
                "【夸克网盘 MCP 问答结果】\n"
                f"范围：{scope_summary}。以下内容仅可作为夸克网盘材料依据：\n"
                + str(quark_drive_result.get("answer") or "")
                + "\n" + "=" * 60 + "\n\n"
            ) if str(quark_drive_result.get("answer") or "").strip() else ""
            research_trace.append("夸克网盘：" + scope_summary)
            _ask_progress_event(
                scope.request_id, "quark_drive_qa", "夸克网盘文件问答完成",
                data={"scope_folder_count": scope_folders, "scope_file_count": quark_drive_result.get("scope_files", 0)},
            )
        except quark_drive_mcp.QuarkDriveMCPError as exc:
            quark_drive_error = str(exc)

    # 邮箱来源在多来源模式下先由邮箱适配器完成任务，其结果作为一个
    # 明确标注的数据包交给后续模型，不会自动扩大范围。
    async def _run_mail_context(account: str) -> Tuple[str, str]:
        mail_config = qq_mail_mcp.MAILBOX_CONFIGS[account]
        mail_label = mail_config["label"]
        _ask_progress_event(
            scope.request_id, f"{account}_handle", f"正在连接{mail_label}处理任务"
        )
        try:
            mail_result = await qq_mail_mcp.answer_from_mail(scope.route.question, account=account)
        except qq_mail_mcp.QQMailMCPError as exc:
            return "", str(exc)
        executed_tools = [str(item) for item in (mail_result.get("executed_tools") or [])]
        context_text = (
            "\n\n" + "=" * 60 + "\n"
            f"【{mail_label} MCP 任务处理结果】\n"
            f"以下内容来自用户本人{mail_label}，仅可依据其中展示的邮件信息作答：\n"
            + str(mail_result.get("answer") or "")
            + "\n" + "=" * 60 + "\n\n"
        )
        research_trace.append(
            f"{mail_label}：已执行 {'、'.join(executed_tools) or '邮箱任务'}"
        )
        _ask_progress_event(
            scope.request_id, f"{account}_done", f"{mail_label}任务处理完成",
            data={"executed_tools": executed_tools},
        )
        return (context_text if str(mail_result.get("answer") or "").strip() else ""), ""

    qq_mail_context = ""
    qq_mail_error = ""
    qq_exmail_context = ""
    qq_exmail_error = ""
    netease_exmail_context = ""
    netease_exmail_error = ""
    if use_qq_mail_mcp:
        qq_mail_context, qq_mail_error = await _run_mail_context("qq_mail")
    if use_qq_exmail_mcp:
        qq_exmail_context, qq_exmail_error = await _run_mail_context("qq_exmail")
    if use_netease_exmail_mcp:
        netease_exmail_context, netease_exmail_error = await _run_mail_context("netease_exmail")

    evidence.quark_drive_result = quark_drive_result
    evidence.record("quark_drive", quark_drive_context, quark_drive_error)
    evidence.record("qq_mail", qq_mail_context, qq_mail_error)
    evidence.record("qq_exmail", qq_exmail_context, qq_exmail_error)
    evidence.record("netease_exmail", netease_exmail_context, netease_exmail_error)
