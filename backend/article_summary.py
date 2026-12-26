"""Generate article summaries and persist them only on the expected revision."""

from __future__ import annotations

import json
import re
from typing import Callable, Optional

from fastapi import HTTPException

from . import ai_config, article_authors, knowledge_search
from .ai_responses import extract_choice
from .article_paragraphs import _plain_article_text
from .article_text import clean_ai_summary
from .legal_knowledge import parse_model_json


def summary_source_excerpt(content: str, max_chars: int = 30000) -> str:
    """为长文摘要保留前后文的规则、结论与例外；案例合集则均衡保留各案例。"""
    text = (content or "").strip()
    if len(text) <= max_chars:
        return text

    starts = [match.start() for match in re.finditer(
        r"(?m)^(?:\*{0,2})案例[一二三四五六七八九十\d]+(?:\s|$)", text
    )]
    if len(starts) < 2:
        head_size = max_chars // 2
        middle_size = max_chars // 4
        tail_size = max_chars - head_size - middle_size
        middle_start = max(head_size, len(text) // 2 - middle_size // 2)
        return (
            text[:head_size]
            + "\n…（中段节选）…\n"
            + text[middle_start:middle_start + middle_size]
            + "\n…（结尾节选）…\n"
            + text[-tail_size:]
        )

    intro_budget = min(1200, starts[0])
    sections = [text[starts[index]:starts[index + 1] if index + 1 < len(starts) else len(text)]
                for index in range(len(starts))]
    per_section = max(1800, (max_chars - intro_budget) // len(sections))
    excerpt_parts = [text[:intro_budget]]
    excerpt_parts.extend(section[:per_section] for section in sections)
    # The final case can push the article signature beyond the per-case excerpts.
    excerpt = "\n\n".join(excerpt_parts)
    tail = text[-min(600, max_chars // 10):]
    if len(excerpt) <= max_chars and excerpt.endswith(tail):
        return excerpt
    return excerpt[:max_chars - len(tail) - 2] + "\n\n" + tail


async def generate_ai_summary(
    title: str, content: str, metadata: Optional[dict] = None, *,
    call_ai: Callable, readable_error: Callable[[Exception], str],
) -> Optional[str]:
    """
    使用“文章摘要”当前配置的模型生成摘要。
    返回摘要字符串，若失败则返回 None（调用方回退到规则摘要）。
    长文会保留开头、中段和结尾；案例合集会按案例均衡取材。
    """
    content_snippet = summary_source_excerpt(content)
    case_count = len(re.findall(
        r"(?m)^(?:\*{0,2})案例[一二三四五六七八九十\d]+(?:\s|$)", content
    ))
    structure_instruction = (
        f"本文包含多个案例。按案例顺序一案一条，共提炼 {min(case_count, 4)} 条。"
        "每条必须写明会直接影响诉讼胜负或责任承担的核心裁判意见，"
        "优先提炼谁可以单独起诉或被诉、谁是否必须共同参加诉讼、诉请能否成立、责任承担、举证与抗辩等可操作规则；"
        "法律适用、协作机制和政策意义仅作为支撑，不得取代案例的核心裁判意见。"
    ) if case_count >= 2 else (
        "先判断文章类型再提炼："
        "裁判文书或案例，提炼争点、裁判结论、适用条件与决定性理由；"
        "法律法规或司法解释，提炼适用范围、要件、程序、法律后果与例外；"
        "答问、观点或论文，提炼所回答的问题、明确结论及依据；"
        "政策、通知或资讯，提炼实质变化、适用对象和执行要求。"
        "始终优先可直接用于判断权利义务、程序选择或责任承担的具体规则，"
        "不得用背景、口号、政策意义或空泛价值概括代替实质结论。"
    )

    schema = {"summary": "含有序列表的 Markdown 摘要", "author": article_authors.AUTHOR_SCHEMA}
    prompt = (
        f"请为以下法律文章生成高度凝练、准确的 Markdown 摘要，总长度控制在 180~320 字。"
        f"先用不超过 50 字的一小段概括核心结论，再根据实际内容用 1~5 条有序列表提炼实质规则；"
        f"{structure_instruction}"
        f"删去背景铺陈、重复表述、空泛意义和非关键案情。可用 **加粗** 标出规则名称。"
        f"{article_authors.AUTHOR_INSTRUCTION}"
        f"只返回 JSON 对象，摘要保留换行，不得复述指令或大段抄录正文。结构为 {json.dumps(schema, ensure_ascii=False)}\n\n"
        f"【文章标题】{title}\n\n"
        f"【正文节选】\n{content_snippet}"
    )

    configured_model = ai_config.effective_purpose_model("summary")
    try:
        data, actual_model = await call_ai(
            configured_model,
            [
                {"role": "system", "content": "你是一位专业的法律文章编辑，擅长提炼法律文章的核心要点，生成简洁准确的摘要。"},
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
            # Flash 在统一调用器中关闭深度思考，摘要正文不再被推理过程吞掉。
            max_tokens=1200,
        )
        content_text, _, finish_reason = extract_choice(data)
        if finish_reason in {"length", "max_tokens"}:
            print(f"[AI摘要] 模型 {actual_model} 输出因长度上限截断，保留原摘要")
            return None
        # Keep supporting providers that still respond with plain Markdown.
        if content_text.lstrip().startswith("{") or '"summary"' in content_text:
            result = parse_model_json(content_text)
            content_text = result.get("summary")
            if not isinstance(content_text, str):
                return None
            if metadata is not None:
                metadata["author"] = result.get("author")
        ai_summary = clean_ai_summary(content_text)
        if ai_summary:
            print(f"[AI摘要] 已使用模型 {actual_model} 生成摘要")
            return ai_summary
        print(f"[AI摘要] 模型 {actual_model} 输出未通过质量检查，保留原摘要")
    except Exception as e:
        print(f"[AI摘要] 模型 {configured_model} 生成失败，回退到规则摘要：{readable_error(e)}")

    return None


async def refresh_article_summary(
    article_id: int, *, get_db: Callable, generate_summary: Callable,
    title=None, content=None, expected_summary=None,
) -> dict:
    """Use the same author and revision checks for a new import and a reader refresh."""
    with get_db() as conn:
        article = conn.execute(
            "SELECT id, title, content, summary, tags, source_url FROM articles WHERE id=?", (article_id,)
        ).fetchone()
    if not article:
        raise HTTPException(404, "文章不存在")
    if title is not None and (article["title"] != " ".join(title.split()) or article["summary"] != expected_summary):
        raise HTTPException(409, "文章已修改，已保留当前内容")
    if content is None:
        content = _plain_article_text(article["content"] or "")
        if len(content.strip()) < 80:
            raise HTTPException(400, "正文内容过少，无法生成摘要")

    metadata = {}
    summary = await generate_summary(article["title"], content, metadata)
    if not summary:
        raise HTTPException(502, "AI 摘要生成失败，请稍后重试")
    author = article_authors.identify_author(
        article["title"], content, article["source_url"], model=metadata.get("author")
    )
    with get_db() as conn:
        cur = conn.execute(
            "UPDATE articles SET summary=? WHERE id=? AND title=? AND content=? AND summary IS ?",
            (summary, article_id, article["title"], article["content"], article["summary"]),
        )
        if not cur.rowcount:
            raise HTTPException(409, "文章已修改，已保留当前内容")
        saved_author = article_authors.apply_author(conn, article, author)
        conn.commit()
        knowledge_search.after_article_commit(conn, [article_id])
    return {"success": True, "summary": summary, "ai_summary": True, "author": saved_author}


async def generate_and_store_ai_summary(
    article_id: int,
    title: str,
    content: str,
    expected_summary: str,
    *,
    refresh: Callable,
) -> bool:
    """后台生成并写入 AI 摘要。

    仅当当前摘要仍是入库时的规则摘要时才更新，避免覆盖用户在后台任务
    运行期间做的手工修改。AI 失败时保留规则摘要，不影响正文入库。
    """
    try:
        await refresh(article_id, title=title, content=content, expected_summary=expected_summary)
        return True
    except Exception as e:
        print(f"[AI摘要] 文章 {article_id} 后台写入失败：{e}")
        return False
