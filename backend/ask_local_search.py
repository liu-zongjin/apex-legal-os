"""Prepare ranked article and paragraph evidence for local AI questions."""

from __future__ import annotations

import re
import sqlite3
from collections import Counter
from itertools import zip_longest

import jieba

from .article_paragraphs import _plain_article_text, rebuild_article_paragraphs
from .legal_provisions import (
    _int_to_chinese_number, _legal_provision_locators, _legal_provision_numbers,
    exact_provision_requests, law_title_key, matches_law_title,
)


_PROVISION_HEADING_RE = re.compile(
    r'(?m)^[ \t\u3000]*(第(?:\d{1,5}|[零〇一二两三四五六七八九十百千万]+)条(?:之[一二三四五六七八九十]+)?)'
    r'(?=[ \t\u3000\r【]|$)'
)


def _provision_spans(content, numbers):
    """Locate unique headings in one text pass, retaining subitems and exact offsets."""
    plain = _plain_article_text(content)
    wanted = {label: n for n in numbers for label in (f'第{n}条', f'第{_int_to_chinese_number(n)}条')}
    found = {}
    headings = list(_PROVISION_HEADING_RE.finditer(plain))
    for i, match in enumerate(headings):
        number = wanted.get(match[1])
        if number is None:
            continue
        start = match.start(1)
        end = headings[i + 1].start() if i + 1 < len(headings) else len(plain)
        text = plain[start:end].rstrip()
        if number in found or text == match[1]:
            found[number] = None
        else:
            found[number] = dict(number=number, text=text, heading=match[1],
                                 char_start=start, char_end=start + len(text))
    return found


def _extract_provision_from_text(content: str, number: int) -> str:
    """Extract one complete provision, including its list items, from article text."""
    return (_provision_spans(content, [number]).get(number) or {}).get('text', '')


def find_exact_provisions(question, conn, article_ids=None, *, requests=None):
    """Resolve every (title, number) or defer. One version must cover each title."""
    targets = requests if requests is not None else exact_provision_requests(question)
    if not targets or article_ids == []:
        return None
    allowed = set(article_ids) if article_ids is not None else None
    titles = [(row['id'], row['title']) for row in conn.execute("SELECT id,title FROM articles")
              if allowed is None or row['id'] in allowed]
    articles = {}
    for title, number in targets:
        key = law_title_key(title)
        if key not in articles:
            matches = [(i, t) for i, t in titles if matches_law_title(t, key)]
            if not key or len(matches) != 1:
                return None
            ident, actual_title = matches[0]
            row = conn.execute('SELECT content,source_url,source_filename FROM articles WHERE id=?', (ident,)).fetchone()
            source = row['source_url'] or row['source_filename'] or ''
            numbers = [n for name, n in targets if law_title_key(name) == key]
            spans = _provision_spans(row['content'] or '', numbers)
            articles[key] = (ident, actual_title, source, spans)
        if not articles[key][-1].get(number):
            return None

    provisions = []
    for title, number in targets:
        ident, actual_title, source, spans = articles[law_title_key(title)]
        span = spans[number]
        paragraph = conn.execute(
            """SELECT paragraph_index FROM article_paragraphs
               WHERE article_id=? AND char_start<=? AND char_end>?
               ORDER BY char_start DESC LIMIT 1""", (ident, span['char_start'], span['char_start'])).fetchone()
        provisions.append(dict(**span, article_id=ident, title=actual_title, source=source,
                               paragraph_index=paragraph['paragraph_index'] if paragraph else None))
    first = provisions[0]
    return dict(id=first['article_id'], title=first['title'], source=first['source'], provisions=provisions)


def escape_like_pattern(pattern: str) -> str:
    """转义LIKE查询中的特殊字符"""
    # 转义 SQLite LIKE 中的特殊字符
    return pattern.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')


_ARTICLE_KEYWORD_LIMIT = 20
_TASK_GENERIC_WORDS = {
    '本案', '案件', '情况', '问题', '争议', '争议焦点', '争点', '焦点', '相关', '观点',
    '依据', '法律依据', '证据', '证据材料', '材料', '事实', '结论', '规定', '法院',
    '裁判', '裁判理由', '裁判结果', '分析', '归纳', '比较', '分别', '同时', '另外',
    '说明', '检索', '查找', '列明', '报告', '用户', '要求', '范围', '是否', '能否',
    '有无', '成立', '有效', '理由', '适用', '条文', '原文',
}


def supports_task_article_search():
    # SQLite 3.35 added AS MATERIALIZED. Older engines keep the existing SELECT.
    return sqlite3.sqlite_version_info >= (3, 35, 0)


def _article_query_terms(question):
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
        seg_list = list(jieba.cut(clean_q, cut_all=False))
        # jieba 词：长度≥2 且不在停用词中，直接保留
        jieba_words = [w for w in seg_list if len(w) >= 2 and w not in STOPWORDS]
    except Exception:
        seg_list = clean_q.split()
        jieba_words = [w for w in seg_list if len(w) >= 2]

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

    if not final_keywords:
        final_keywords = [clean_q[:10]]
    return provision_locators, final_keywords, jieba_words


def _allocate_task_terms(question, task_queries, locators, original_terms):
    """Share the existing term budget among the overall query and specific tasks."""
    queries = list(dict.fromkeys(query.strip() for query in (task_queries or ())[:6]
                                 if isinstance(query, str) and query.strip() and query.strip() != question.strip()))
    if not queries:
        return locators, original_terms[:_ARTICLE_KEYWORD_LIMIT], []
    task_terms = []
    for query in queries:
        task_locators, keywords, words = _article_query_terms(query)
        locators = list(dict.fromkeys(locators + task_locators))
        anchors = {word for word in words if not word.isdigit()} - _TASK_GENERIC_WORDS
        task_terms.append(list(dict.fromkeys(task_locators + [
            term for term in keywords if any(word in term for word in anchors)
        ])))
    origins = Counter(term for terms in task_terms for term in terms)
    unique_terms = [[term for term in terms if origins[term] == 1] for terms in task_terms]
    selected = dict.fromkeys(locators[:_ARTICLE_KEYWORD_LIMIT])
    for term_group in zip_longest(original_terms, *unique_terms):
        for term in term_group:
            if term and len(selected) < _ARTICLE_KEYWORD_LIMIT:
                selected[term] = None
        if len(selected) == _ARTICLE_KEYWORD_LIMIT:
            break
    groups = [(query, [term for term in terms if term in selected]) for query, terms in zip(queries, unique_terms)]
    return locators, list(selected) or original_terms[:_ARTICLE_KEYWORD_LIMIT], groups


def _task_match_terms(terms, locators):
    # The same provision number can occur in unrelated statutes. When there is
    # a substantive topic, require a match on it to give the task a ranking slot.
    return [term for term in terms if term not in locators] or terms


def _task_article_sql(score_cases, scope_clause, keywords, locators, groups):
    """Rank one pass over the scoped corpus, keeping only IDs in the ranking tables."""
    aliases = {term: f'term_{index}' for index, term in enumerate(keywords)}
    columns = ', '.join(f'{score} AS term_{index}' for index, score in enumerate(score_cases))
    relevance = ' + '.join(f'term_{index}' for index in range(len(score_cases)))

    def has_text_match(term):
        # The existing title/summary/body weights are 3/2/1, or twice that for a longer word.
        # A summary-only match is useful for overall ranking, but does not claim a task slot.
        weight = 2 if len(term) >= 3 else 1
        name = aliases[term]
        return f'({name} >= {3 * weight} OR {name} = {weight})'

    lanes, task_scores = [], []
    for index, (_query, terms) in enumerate(groups, 1):
        if not terms:
            continue
        match_terms = _task_match_terms(terms, locators)
        long_words = [has_text_match(term) for term in match_terms if len(term) >= 3]
        short_words = [has_text_match(term) for term in match_terms if len(term) == 2]
        if len(short_words) >= 2:
            long_words.append(f"({' + '.join(short_words)} >= 2)")
        if long_words:
            lanes.append(f"WHEN {' OR '.join(long_words)} THEN {index}")
            task_scores.append(f"WHEN {index} THEN {' + '.join(aliases[term] for term in terms)}")
    if not lanes:
        return None
    lane_expr = 'CASE ' + ' '.join(lanes) + ' ELSE 0 END'
    task_score = 'CASE task_lane ' + ' '.join(task_scores) + ' ELSE 0 END'
    exact = ' OR '.join(has_text_match(term) for term in locators if term in aliases) or '0'
    return f"""
        WITH candidates AS MATERIALIZED (
            SELECT id, created_at, {columns}
            FROM articles {scope_clause}
        ), ranked AS (
            SELECT candidates.*, ({relevance}) AS relevance_score,
                   ({exact}) AS exact_provision, {lane_expr} AS task_lane
            FROM candidates
        ), rounds AS (
            SELECT id, created_at, relevance_score, exact_provision, task_lane, ROW_NUMBER() OVER (
                PARTITION BY task_lane ORDER BY exact_provision DESC, ({task_score}) DESC,
                relevance_score DESC, created_at DESC, id
            ) AS task_rank
            FROM ranked WHERE relevance_score > 0
        ), picked AS (
            SELECT * FROM rounds
            ORDER BY task_rank, exact_provision DESC, task_lane = 0, relevance_score DESC, created_at DESC, id
            LIMIT ?
        )
        SELECT a.id, a.title, a.summary, a.content, a.source_url, a.source_filename, a.created_at,
               picked.task_lane
        FROM picked JOIN articles AS a ON a.id = picked.id
        ORDER BY picked.task_rank, picked.exact_provision DESC, picked.task_lane = 0,
                 picked.relevance_score DESC, picked.created_at DESC, picked.id
    """


def search_articles_for_qa(question: str, conn, top_k: int = 8, article_ids: list = None, *, task_queries=()):
    """Rank article excerpts within the requested scope and one shared term/result budget."""
    if article_ids is not None and not article_ids:
        return []
    if task_queries and not supports_task_article_search():
        task_queries = ()
    provision_locators, original_terms, _words = _article_query_terms(question)
    provision_locators, final_keywords, task_groups = _allocate_task_terms(
        question, task_queries, provision_locators, original_terms)

    # 精确短语（≥3字）权重是普通关键词的2倍。
    score_cases, score_params = [], []
    for kw in final_keywords:
        like = f"%{escape_like_pattern(kw)}%"
        w_title = 6 if len(kw) >= 3 else 3
        w_summary = 4 if len(kw) >= 3 else 2
        w_content = 2 if len(kw) >= 3 else 1
        score_cases.append(
            f"(CASE WHEN title   LIKE ? ESCAPE '\\' THEN {w_title}   ELSE 0 END + "
            f" CASE WHEN summary LIKE ? ESCAPE '\\' THEN {w_summary} ELSE 0 END + "
            f" CASE WHEN content LIKE ? ESCAPE '\\' THEN {w_content} ELSE 0 END)"
        )
        score_params.extend([like, like, like])

    scope_filter = ""
    id_params = []
    if article_ids:
        placeholders = ",".join("?" * len(article_ids))
        scope_filter = f"id IN ({placeholders})"
        id_params = list(article_ids)

    task_sql = _task_article_sql(
        score_cases, f'WHERE {scope_filter}' if scope_filter else '', final_keywords, provision_locators, task_groups,
    ) if task_groups else None
    try:
        if task_sql:
            # A score of zero already means that all three fields missed every term.
            # Reuse that result rather than evaluating the same LIKE terms in WHERE.
            cursor = conn.execute(task_sql, [*score_params, *id_params, top_k])
        else:
            score_expr = ' + '.join(score_cases)
            condition = "(title LIKE ? ESCAPE '\\' OR content LIKE ? ESCAPE '\\' OR summary LIKE ? ESCAPE '\\')"
            where_clause = ' OR '.join([condition] * len(final_keywords))
            sql = f"""
                SELECT id, title, summary, content, source_url, source_filename, created_at,
                       ({score_expr}) AS relevance_score
                FROM articles
                WHERE ({where_clause}){f' AND {scope_filter}' if scope_filter else ''}
                ORDER BY relevance_score DESC, created_at DESC
                LIMIT {top_k}
            """
            cursor = conn.execute(sql, score_params + score_params + id_params)
        rows = cursor.fetchall()
    except Exception as e:
        print(f"[search_articles_for_qa] SQL 执行出错: {e}")
        return []

    # 短文保留全文，长文优先精确条文或最多三个命中密集的片段。
    task_numbers = [_legal_provision_numbers(query) for query, _terms in task_groups]
    all_numbers = list(dict.fromkeys(_legal_provision_numbers(question) + [
        number for numbers in task_numbers for number in numbers
    ]))

    def _extract_relevant_snippet(content: str, keywords: list, numbers: list, max_len: int = 6000) -> str:
        if not content:
            return ""

        # 精确条号问题优先返回目标条文，而不是让通用滑窗被法规名称、年份等高频词带偏。
        spans = _provision_spans(content, numbers) if numbers else {}
        exact_parts = [spans[n]['text'] for n in numbers if spans.get(n)]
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
        lane = row["task_lane"] if task_sql else 0
        lane_terms = task_groups[lane - 1][1] if lane else final_keywords
        numbers = task_numbers[lane - 1] if lane else all_numbers
        content_snippet = _extract_relevant_snippet(plain_content, lane_terms, numbers, max_len=6000)
        # 对于超长文章（>10000字），额外附加尾部800字，避免条文总数等关键信息被截断
        tail_snippet = ""
        if len(plain_content) > 10000 and not numbers:
            tail_raw = plain_content[-800:].strip()
            # 只有尾部内容与关键片段不重叠时才附加
            if tail_raw and tail_raw[-150:] not in content_snippet:
                tail_snippet = tail_raw
        result = {
            "id": row["id"],
            "title": row["title"] or "（无标题）",
            "summary": row["summary"] or "",
            "content": content_snippet,
            "tail": tail_snippet,   # 超长文章的尾部片段
            "content_len": len(plain_content),  # 纯文本全文字数
            "source": row["source_url"] or row["source_filename"] or "",
        }
        if lane:
            visible_text = '\n'.join((result['title'], content_snippet)).casefold()
            task_hits = [term for term in _task_match_terms(lane_terms, provision_locators) if term.casefold() in visible_text]
            if any(len(term) >= 3 for term in task_hits) or len(task_hits) >= 2:
                result["task_query"] = task_groups[lane - 1][0]
        results.append(result)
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
    if article_ids is not None and not article_ids:
        return []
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
