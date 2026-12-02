"""Prepare ranked article and paragraph evidence for local AI questions."""

from __future__ import annotations

import re

import jieba

from .article_paragraphs import _plain_article_text, rebuild_article_paragraphs
from .legal_provisions import _int_to_chinese_number, _legal_provision_locators, _legal_provision_numbers


_PROVISION_HEADING_RE = re.compile(
    r'(?m)^[ \t\u3000]*第(?:\d{1,5}|[零〇一二两三四五六七八九十百千万]+)条'
    r'(?=[ \t\u3000]|$)'
)


def _extract_provision_from_text(content: str, number: int) -> str:
    """Extract one complete provision, including its list items, from article text."""
    plain = _plain_article_text(content)
    if not plain:
        return ""
    locators = (f'第{number}条', f'第{_int_to_chinese_number(number)}条')
    matches = []
    for locator in locators:
        pattern = re.compile(
            rf'(?m)^[ \t\u3000]*{re.escape(locator)}(?=[ \t\u3000]|$)'
        )
        match = pattern.search(plain)
        if match:
            matches.append(match)
    if not matches:
        return ""
    match = min(matches, key=lambda item: item.start())
    next_heading = _PROVISION_HEADING_RE.search(plain, match.end())
    end = next_heading.start() if next_heading else len(plain)
    return plain[match.start():end].strip()


def escape_like_pattern(pattern: str) -> str:
    """转义LIKE查询中的特殊字符"""
    # 转义 SQLite LIKE 中的特殊字符
    return pattern.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')


def search_articles_for_qa(question: str, conn, top_k: int = 8, article_ids: list = None):
    """根据问题检索最相关的文章片段。

    策略：
    1. jieba 精确分词 + n-gram 滑窗补全（捕获「取回权」「优先权」等被分词切断的法律词汇）
    2. 精确短语（≥3字）给予更高权重（title×6，summary×4，content×2）
    3. 普通关键词（title×3，summary×2，content×1）
    4. top_k 扩大到 8，确保长尾相关文章不被遗漏
    5. 对每篇文章截取与问题最相关的段落，而不是简单取正文前N字
    6. article_ids：若提供，则只在这些文章 ID 范围内检索（用于标签模式）
    """
    import re

    # 法律常见停用词（只过滤通用虚词，保留法律专业词）
    STOPWORDS = {
        '的', '了', '是', '在', '和', '有', '也', '与', '等', '对', '中', '为', '以',
        '及', '或', '但', '被', '将', '能', '应', '不', '可', '其', '我', '你', '他',
        '她', '它', '这', '那', '些', '什么', '怎么', '如何', '哪些', '哪个', '为什么',
        '帮我', '分析', '介绍', '解释', '请问', '之', '于', '并', '且',
        '而', '则', '若', '当', '因', '由', '自', '向', '从', '至', '到', '后', '前',
        '请', '告诉', '说明',
        # 问句常见词（不是法律词汇，不用于搜索）
        '多少', '几条', '几个', '几种', '哪里', '哪儿', '什么时候', '多久',
    }

    # ── 1. jieba 分词（精确模式）──────────────────────────────
    clean_q = re.sub(r'[\s，。？！、；："【】《》\(\)（）\-—…]+', ' ', question).strip()

    try:
        import jieba
        seg_list = list(jieba.cut(clean_q, cut_all=False))
        # jieba 词：长度≥2 且不在停用词中，直接保留
        jieba_words = [w for w in seg_list if len(w) >= 2 and w not in STOPWORDS]
    except Exception:
        jieba_words = [w for w in clean_q.split() if len(w) >= 2]

    # ── 2. 相邻词拼接，补全 jieba 切断的法律合成词 ──────────────
    # 策略：把相邻的 jieba 词（包括单字）两两或三个拼接，生成可能的法律合成词
    # 例："取回" + "权" → "取回权"；"行政" + "诉讼" + "法" → "行政诉讼法"
    # 注意：只拼接相邻的、且拼接结果有意义（至少一端不是纯停用词）的词
    ALL_STOPWORDS_CHARS = {'的', '了', '是', '在', '和', '有', '也', '与', '等', '对',
                           '中', '为', '以', '及', '或', '但', '被', '将', '能', '应',
                           '不', '可', '其', '之', '于', '并', '且', '而', '则', '若',
                           '当', '因', '由', '自', '向', '从', '至', '到', '后', '前',
                           '人', '者', '又', '此', '该', '该', '各', '其'}
    combo_ngrams = set()
    for i in range(len(seg_list) - 1):
        a = seg_list[i]
        b = seg_list[i + 1]
        # 两词都不是停用词字符时才拼接
        if a not in ALL_STOPWORDS_CHARS and b not in ALL_STOPWORDS_CHARS:
            combo = a + b
            if len(combo) >= 3:
                combo_ngrams.add(combo)
        # 三词拼接（捕获"行政诉讼法"等）
        if i + 2 < len(seg_list):
            c = seg_list[i + 2]
            if a not in ALL_STOPWORDS_CHARS and c not in ALL_STOPWORDS_CHARS:
                combo3 = a + b + c
                if len(combo3) >= 4:
                    combo_ngrams.add(combo3)

    # ── 3. 合并关键词 ──────────────────────────────────────────
    # jieba_words 直接全部保留（它们是 jieba 识别的完整词，优先级最高）
    # combo_ngrams 中去掉被 jieba_words 中某词完全包含的词（减少噪音）
    jieba_set_long = {w for w in jieba_words if len(w) >= 2}
    extra_combos = []
    for gram in sorted(combo_ngrams, key=len, reverse=True):
        if any(gram in jw for jw in jieba_set_long):
            continue  # 已被 jieba 词覆盖，跳过
        extra_combos.append(gram)

    # 条号必须放在普通分词前。正文通常写作“第一百条”，而用户更常输入“第100条”；
    # 若不归一化，长法规只会因标题命中而返回文首或随机段落。
    provision_locators = _legal_provision_locators(question)
    final_keywords = list(provision_locators) + list(jieba_words)  # jieba 词全部保留
    seen = set(final_keywords)
    for gram in extra_combos:
        if gram not in seen:
            final_keywords.append(gram)
            seen.add(gram)

    # 限制总数，防止 SQL 过长
    final_keywords = final_keywords[:20]

    if not final_keywords:
        final_keywords = [clean_q[:10]]

    # ── 4. 构建 WHERE 条件（OR 关系，任意命中即入选）──────────
    def _esc(s):
        return s.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')

    conditions, where_params = [], []
    for kw in final_keywords:
        like = f"%{_esc(kw)}%"
        conditions.append(
            "(title LIKE ? ESCAPE '\\' OR content LIKE ? ESCAPE '\\' OR summary LIKE ? ESCAPE '\\')"
        )
        where_params.extend([like, like, like])

    if not conditions:
        return []

    # ── 5. 构建评分表达式 ────────────────────────────────────
    # 精确短语（≥3字）权重是普通关键词的2倍
    score_cases, score_params = [], []
    for kw in final_keywords:
        like = f"%{_esc(kw)}%"
        w_title   = 6 if len(kw) >= 3 else 3
        w_summary = 4 if len(kw) >= 3 else 2
        w_content = 2 if len(kw) >= 3 else 1
        score_cases.append(
            f"(CASE WHEN title   LIKE ? ESCAPE '\\' THEN {w_title}   ELSE 0 END + "
            f" CASE WHEN summary LIKE ? ESCAPE '\\' THEN {w_summary} ELSE 0 END + "
            f" CASE WHEN content LIKE ? ESCAPE '\\' THEN {w_content} ELSE 0 END)"
        )
        score_params.extend([like, like, like])

    score_expr = " + ".join(score_cases)
    where_clause = " OR ".join(conditions)

    # 若指定了 article_ids，在 WHERE 中增加 id IN (...) 限制
    id_filter = ""
    id_params = []
    if article_ids:
        placeholders = ",".join("?" * len(article_ids))
        id_filter = f" AND id IN ({placeholders})"
        id_params = list(article_ids)

    sql = f"""
        SELECT id, title, summary, content, source_url, source_filename, created_at,
               ({score_expr}) AS relevance_score
        FROM articles
        WHERE ({where_clause}){id_filter}
        ORDER BY relevance_score DESC, created_at DESC
        LIMIT {top_k}
    """
    try:
        all_params = score_params + where_params + id_params
        cursor = conn.execute(sql, all_params)
        rows = cursor.fetchall()
    except Exception as e:
        print(f"[search_articles_for_qa] SQL 执行出错: {e}")
        return []

    # ── 6. 截取正文中与问题最相关的段落 ────────────────────────
    # 对短文：直接返回全文
    # 对长文：找命中最密集的最多两段（每段1500字），拼接返回（总共≤3500字）
    def _extract_relevant_snippet(content: str, keywords: list, max_len: int = 6000) -> str:
        if not content:
            return ""

        # 精确条号问题优先返回目标条文，而不是让通用滑窗被法规名称、年份等高频词带偏。
        exact_parts = []
        for number in _legal_provision_numbers(question):
            part = _extract_provision_from_text(content, number)
            if part and part not in exact_parts:
                exact_parts.append(part)
        if exact_parts:
            exact_text = "\n\n".join(exact_parts)
            return exact_text[:max_len]
        if len(content) <= max_len:
            return content

        SEGMENT = max_len // 3  # 每段最多2000字

        # 收集所有关键词的所有命中位置，按长度加权
        hit_positions = []
        for kw in keywords:
            weight = len(kw)  # 长词权重更高
            start_idx = 0
            while True:
                pos = content.find(kw, start_idx)
                if pos < 0:
                    break
                hit_positions.append((pos, weight))
                start_idx = pos + 1

        if not hit_positions:
            return content[:max_len]

        window = SEGMENT // 2  # 以候选中心为基准，前后各看 window 距离内的命中数

        # ── 找第一段：命中最密集的中心 ──────────────────────────
        best_center1 = hit_positions[0][0]
        best_score1 = 0
        for center_pos, _ in hit_positions:
            score = sum(w for p, w in hit_positions if abs(p - center_pos) <= window)
            if score > best_score1:
                best_score1 = score
                best_center1 = center_pos

        start1 = max(0, best_center1 - SEGMENT // 3)
        end1 = min(len(content), start1 + SEGMENT)
        seg1 = content[start1:end1]

        # ── 找第二段：排除第一段覆盖范围，再找次密集的中心 ────────
        # 只考虑不与第一段重叠的命中点
        remaining_hits = [(p, w) for p, w in hit_positions if p < start1 - 200 or p > end1 + 200]

        seg2 = ""
        if remaining_hits:
            best_center2 = remaining_hits[0][0]
            best_score2 = 0
            for center_pos, _ in remaining_hits:
                score = sum(w for p, w in remaining_hits if abs(p - center_pos) <= window)
                if score > best_score2:
                    best_score2 = score
                    best_center2 = center_pos

            # 只有次段得分达到第一段的15%才有价值
            if best_score2 >= best_score1 * 0.15:
                start2 = max(0, best_center2 - SEGMENT // 3)
                end2 = min(len(content), start2 + SEGMENT)
                seg2 = content[start2:end2]

        if seg2:
            # 按照在文章中的先后顺序拼接
            if start1 <= (max(0, best_center2 - SEGMENT // 3) if seg2 else start1):
                parts = [seg1, seg2]
            else:
                parts = [seg2, seg1]

            # ── 找第三段：排除前两段覆盖范围，再找次密集的中心 ────────
            remaining_hits2 = [(p, w) for p, w in hit_positions
                               if p < min(start1, best_center2 - SEGMENT // 3) - 200
                               or p > max(end1, end2 if seg2 else end1) + 200]
            seg3 = ""
            if remaining_hits2:
                best_center3 = remaining_hits2[0][0]
                best_score3 = 0
                for center_pos, _ in remaining_hits2:
                    score = sum(w for p, w in remaining_hits2 if abs(p - center_pos) <= window)
                    if score > best_score3:
                        best_score3 = score
                        best_center3 = center_pos
                if best_score3 >= best_score1 * 0.10:
                    start3 = max(0, best_center3 - SEGMENT // 3)
                    end3 = min(len(content), start3 + SEGMENT)
                    seg3 = content[start3:end3]
                    if seg3:
                        # 按位置排序插入
                        parts.append(seg3)
                        parts.sort(key=lambda p: content.find(p[:20]) if p[:20] in content else 0)

            return "\n\n…（相关段落分隔）…\n\n".join(parts)
        return seg1

    results = []
    for row in rows:
        raw_content = row["content"] or ""
        plain_content = _plain_article_text(raw_content)
        content_snippet = _extract_relevant_snippet(plain_content, final_keywords, max_len=6000)
        # 对于超长文章（>10000字），额外附加尾部800字，避免条文总数等关键信息被截断
        tail_snippet = ""
        if len(plain_content) > 10000 and not provision_locators:
            tail_raw = plain_content[-800:].strip()
            # 只有尾部内容与关键片段不重叠时才附加
            if tail_raw and tail_raw[-150:] not in content_snippet:
                tail_snippet = tail_raw
        results.append({
            "id": row["id"],
            "title": row["title"] or "（无标题）",
            "summary": row["summary"] or "",
            "content": content_snippet,
            "tail": tail_snippet,   # 超长文章的尾部片段
            "content_len": len(plain_content),  # 纯文本全文字数
            "source": row["source_url"] or row["source_filename"] or "",
        })
    return results


def _question_keywords(question: str) -> list:
    clean_q = re.sub(r'[\s，。？！、；："【】《》\(\)（）\-—…]+', ' ', question or '').strip()
    stop = {'的', '了', '是', '在', '和', '有', '与', '对', '中', '为', '以', '及', '或', '但', '请', '如何', '哪些', '什么'}
    try:
        words = [w for w in jieba.cut(clean_q, cut_all=False) if len(w) >= 2 and w not in stop]
    except Exception:
        words = [w for w in clean_q.split() if len(w) >= 2]
    if clean_q and len(clean_q) >= 3:
        words.insert(0, clean_q[:24])
    aliases = {
        '一审': '第一审', '二审': '第二审', '再审': '审判监督程序',
        '终审': '第二审', '诉前保全': '申请保全',
    }
    for short, formal in aliases.items():
        if short in clean_q:
            words.append(formal)
    if '上诉' in clean_q and ('期限' in clean_q or '多久' in clean_q or '多少天' in clean_q):
        words.extend(['不服', '提起上诉', '判决书送达', '裁定书送达'])
    deduped = []
    # 精确条号的中、阿拉伯数字形式拥有最高检索优先级。
    for w in _legal_provision_locators(question) + words:
        if w not in deduped:
            deduped.append(w)
    return deduped[:16]


def search_paragraphs_for_qa(question: str, conn, top_k: int = 10, article_ids: list = None) -> list:
    """Return paragraph-level snippets with stable REF ids for verifiable answers."""
    keywords = _question_keywords(question)
    if not keywords:
        return []

    if article_ids:
        missing = conn.execute(
            f"""
            SELECT a.id, a.content
            FROM articles a
            WHERE a.id IN ({','.join('?' * len(article_ids))})
              AND NOT EXISTS (SELECT 1 FROM article_paragraphs p WHERE p.article_id = a.id)
            """,
            list(article_ids),
        ).fetchall()
    else:
        missing = conn.execute(
            """
            SELECT a.id, a.content
            FROM articles a
            WHERE NOT EXISTS (SELECT 1 FROM article_paragraphs p WHERE p.article_id = a.id)
            ORDER BY a.id DESC LIMIT 25
            """
        ).fetchall()
    for row in missing:
        rebuild_article_paragraphs(conn, row["id"], row["content"] or "")

    conditions, params = [], []
    for kw in keywords:
        like = f"%{escape_like_pattern(kw)}%"
        conditions.append("(a.title LIKE ? ESCAPE '\\' OR a.summary LIKE ? ESCAPE '\\' OR p.heading LIKE ? ESCAPE '\\' OR p.text LIKE ? ESCAPE '\\')")
        params.extend([like, like, like, like])
    id_filter = ""
    if article_ids:
        id_filter = f" AND a.id IN ({','.join('?' * len(article_ids))})"
        params.extend([int(i) for i in article_ids])
    score_parts, score_params = [], []
    provision_locators = set(_legal_provision_locators(question))
    for kw in keywords:
        like = f"%{escape_like_pattern(kw)}%"
        # A direct provision locator is far more selective than a title word such as
        # “公司法”; otherwise every paragraph in a matching statute receives the same
        # title score and can outrank the requested article.
        if kw in provision_locators:
            prefix_like = f"{escape_like_pattern(kw)}%"
            score_parts.append(
                "(CASE WHEN a.title LIKE ? ESCAPE '\\' THEN 150 ELSE 0 END + "
                "CASE WHEN a.summary LIKE ? ESCAPE '\\' THEN 30 ELSE 0 END + "
                "CASE WHEN p.heading LIKE ? ESCAPE '\\' THEN 10 ELSE 0 END + "
                "CASE WHEN p.text LIKE ? ESCAPE '\\' THEN 60 ELSE 0 END + "
                "CASE WHEN p.text LIKE ? ESCAPE '\\' THEN 240 ELSE 0 END)"
            )
            score_params.extend([like, like, like, like, prefix_like])
        else:
            weight = 3 if len(kw) >= 3 else 1
            score_parts.append(
                f"(CASE WHEN a.title LIKE ? ESCAPE '\\' THEN {weight * 5} ELSE 0 END + "
                f"CASE WHEN a.summary LIKE ? ESCAPE '\\' THEN {weight * 3} ELSE 0 END + "
                f"CASE WHEN p.heading LIKE ? ESCAPE '\\' THEN {weight} ELSE 0 END + "
                f"CASE WHEN p.text LIKE ? ESCAPE '\\' THEN {weight * 2} ELSE 0 END)"
            )
            score_params.extend([like, like, like, like])
    sql = f"""
        SELECT p.article_id, p.paragraph_index, p.text, p.char_start, p.char_end, p.heading,
               a.title, a.source_url, a.source_filename, ({' + '.join(score_parts)}) AS score
        FROM article_paragraphs p
        JOIN articles a ON a.id = p.article_id
        WHERE ({' OR '.join(conditions)}){id_filter}
        ORDER BY score DESC, a.created_at DESC
        LIMIT ?
    """
    rows = conn.execute(sql, score_params + params + [top_k]).fetchall()
    result = []
    for r in rows:
        result.append({
            "article_id": r["article_id"],
            "id": r["article_id"],
            "paragraph_index": r["paragraph_index"],
            "title": r["title"],
            "text": r["text"],
            "quote": r["text"],
            "char_start": r["char_start"],
            "char_end": r["char_end"],
            "heading": r["heading"] or "",
            "source": r["source_url"] or r["source_filename"] or "",
        })
    return result


def build_paragraph_context(paragraphs: list, max_chars: int = 24000) -> tuple:
    parts, sources, paragraph_map = [], [], {}
    used_articles = set()
    total = 0
    for p in paragraphs:
        text = p.get("text") or ""
        if not text:
            continue
        line = f"[REF:{p['article_id']}:{p['paragraph_index']}]《{p['title']}》"
        if p.get("heading"):
            line += f"（{p['heading']}）"
        line += f"\n{text}\n"
        if total + len(line) > max_chars:
            break
        total += len(line)
        parts.append(line)
        paragraph_map[(p["article_id"], p["paragraph_index"])] = p
        if p["article_id"] not in used_articles:
            used_articles.add(p["article_id"])
            sources.append({"id": p["article_id"], "title": p["title"], "source": p.get("source", "")})
    return "\n".join(parts), sources, paragraph_map


def load_all_article_paragraphs_for_qa(conn, article_id: int, title: str = "") -> list:
    """Return every indexed paragraph of one article in its source order.

    This is deliberately separate from semantic retrieval: requests such as
    “逐一提炼 31 个小点” require an exhaustive reading of the selected article,
    not the most similar handful of paragraphs.
    """
    rows = conn.execute(
        """SELECT article_id, paragraph_index, text, char_start, char_end, heading
           FROM article_paragraphs WHERE article_id=? ORDER BY paragraph_index""",
        (article_id,),
    ).fetchall()
    if not rows:
        rebuild_article_paragraphs(conn, article_id)
        rows = conn.execute(
            """SELECT article_id, paragraph_index, text, char_start, char_end, heading
               FROM article_paragraphs WHERE article_id=? ORDER BY paragraph_index""",
            (article_id,),
        ).fetchall()
    return [{
        "article_id": row["article_id"],
        "id": row["article_id"],
        "paragraph_index": row["paragraph_index"],
        "title": title,
        "text": row["text"],
        "quote": row["text"],
        "char_start": row["char_start"],
        "char_end": row["char_end"],
        "heading": row["heading"] or "",
        "source": "",
    } for row in rows]
