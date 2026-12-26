"""Prepare ranked article and paragraph evidence for local AI questions."""

from __future__ import annotations

import re
import sqlite3
from collections import Counter
from contextlib import closing
from itertools import zip_longest

import jieba

from .article_paragraphs import _plain_article_text, rebuild_article_paragraphs
from .legal_provisions import (
    _int_to_chinese_number, _legal_provision_locators, _legal_provision_numbers, _number,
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
    # A failed query is not a successful search with zero hits.
    if not any(final_keywords):
        return []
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
            if not kw:
                continue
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

        # Slide the window once per excerpt. Rescoring every hit against every
        # other hit is quadratic on long statutes with repeated terminology.
        hits = sorted(hit_positions)
        ranges = []
        first_score = 0
        for threshold in (0, .15, .10):
            if not hits:
                break
            left = right = score = best = center = 0
            for pos, _ in hits:
                while right < len(hits) and hits[right][0] <= pos + window:
                    score += hits[right][1]
                    right += 1
                while hits[left][0] < pos - window:
                    score -= hits[left][1]
                    left += 1
                if score > best:
                    best, center = score, pos
            if best < first_score * threshold:
                break
            first_score = first_score or best
            start = max(0, center - SEGMENT // 3)
            end = min(len(content), start + SEGMENT)
            ranges.append((start, end))
            hits = [(p, w) for p, w in hits if p < start - 200 or p > end + 200]
        return "\n\n…（相关段落分隔）…\n\n".join(content[a:b] for a, b in sorted(ranges))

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


def build_paragraph_context(paragraphs: list, max_chars: int = 24000, *, single_article=False) -> tuple:
    parts, sources, paragraph_map = [], [], {}
    used_articles = set()
    total = 0
    for p in paragraphs:
        text = p.get("text") or ""
        if not text:
            continue
        line = f"[REF:{p['article_id']}:{p['paragraph_index']}]"
        if not single_article:
            line += f"《{p['title']}》"
        if p.get("heading") and not single_article:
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


_ITEM_NUMBER = r'[零〇一二两三四五六七八九十百千\d]{1,8}'
_ITEM_START = re.compile(rf'^(?:[（(]({_ITEM_NUMBER})[）)]|({_ITEM_NUMBER})(?:、|[.．](?!\d)))\s*(?=\S)')
_LIST_QUESTION = re.compile(
    rf'哪(?:些|几|{_ITEM_NUMBER})|(?:列出|列明|列举|逐[一条项点]|全部|所有|各项)|'
    rf'(?<![第零〇一二两三四五六七八九十百千\d]){_ITEM_NUMBER}(?:种|项|类|个(?:条件|要点|小点|情形|情况))')


def article_list_question(question):
    return bool(_LIST_QUESTION.search(re.sub(r'\s+', '', question)))


def _numbered_groups(paragraphs):
    """The lead and its children form a retrieval unit, even far past the first page."""
    for start, lead in enumerate(paragraphs):
        if not lead['text'].endswith(('：', ':')):
            continue
        end = start + 1
        style = None
        while end < len(paragraphs):
            match = _ITEM_START.match(paragraphs[end]['text'])
            if not match:
                break
            delimiter = match[0].rstrip()[-1]
            if style and delimiter != style:
                break
            style = delimiter
            if _number(match[1] or match[2]) != end - start:
                # Neither a gap nor a duplicate marks the end of a complete list.
                end = start
                break
            end += 1
        if end - start < 3:
            continue
        # An explanatory paragraph can interrupt the numbering. Do not treat
        # the prefix before it as the whole list when numbering resumes.
        interrupted = False
        for i in range(end, len(paragraphs)):
            text = paragraphs[i]['text']
            following = _ITEM_START.match(text)
            if following:
                interrupted = following[0].rstrip()[-1] == style
                break
            if text.endswith(('：', ':')):
                break
        if not interrupted:
            yield paragraphs[start:end]


def exact_article_list(question, paragraphs, content):
    """Only a simple lookup with an unambiguous original may bypass generation."""
    text = re.sub(r'\s+', '', question).rstrip('？?。')
    text = re.sub(r'^(?:请问|请)?(?:列出|列明|列举)?(?:这篇文章|本文|文中|该文|本通知|本通告)?'
                  r'(?:规定了?|列举了?|提到的?|有)?', '', text)
    marker = re.search(rf'(?:有?哪(?:些|几|{_ITEM_NUMBER})(?:种|项|类)?|{_ITEM_NUMBER}(?:种|项|类))'
                       r'(?:情况|情形|条件|措施|要求|材料|事项)?', text)
    if not marker:
        return None
    count = re.search(_ITEM_NUMBER, marker[0])
    requested = _number(count[0]) if count else None
    before = re.sub(r'的(?:情况|情形|条件|措施|要求|材料|事项)?$', '', text[:marker.start()])
    after = re.sub(r'(?:分别)?(?:是什么|有哪些|是哪些)$', '', text[marker.end():])
    topic = re.sub(r'^(?:下)?(?:可以|应当|需要|将)?', '', before or after)
    if (before and after) or (not topic and not requested) or (topic and len(topic) < 2):
        return None
    groups = [g for g in _numbered_groups(paragraphs) if topic in g[0]['text']]
    if len(groups) != 1:
        return None
    group = groups[0]
    if ((not topic and requested != len(group) - 1)
            or re.search(r'不得|不能|不予|禁止|无需', group[0]['text'])):
        return None
    return _original_list(group, content, requested)


def recover_partial_article_list(question, paragraphs, content, answer, citations):
    """Withdraw a false missing-text report only for the list the answer actually cites."""
    if re.search(r'其中|只(?:要|列|看|需)|仅(?:限|列|看|需)|筛选|哪几项属于|第[（(]?[^，。？]{1,6}[）)]?项', question):
        return None
    missing = re.search(
        r'(?:段落|原文|材料|节选).{0,12}(?:仅有|仅包含|未提供|不完整|未出现|缺失)|'
        r'无法(?:逐项|完整|全部|列出)|请.{0,8}(?:提供|补充).{0,12}(?:原文|全文|段落|其余)', answer)
    counts = [_number(n) for n in re.findall(rf'({_ITEM_NUMBER})\s*(?:项|种|类)', question)]
    if not missing and len(counts) != 1:
        return None
    cited = {c['paragraph_index'] for c in citations if c.get('verified')}
    groups = [g for g in _numbered_groups(paragraphs)
              if sum(p['paragraph_index'] in cited for p in g[1:]) >= 2]
    if len(groups) != 1:
        return None
    group = groups[0]
    indices = {p['paragraph_index'] for p in group[1:]}
    if not cited <= indices | {group[0]['paragraph_index']} or indices <= cited:
        return None
    if not missing:
        # A citation count alone says nothing about the number of items in prose.
        numbers = [_number(m[1] or m[2]) for line in answer.splitlines()
                   if (m := _ITEM_START.match(line.strip().lstrip('*')))]
        if (counts != [len(indices)] or not 2 <= len(numbers) < len(indices)
                or numbers != list(range(1, len(numbers) + 1))):
            return None
    original = _original_list(group, content, counts[0] if len(counts) == 1 else None)
    if original:
        original['warnings'].append('模型未完整列出所引条目，已改为展示核对后的整组原文。')
    return original


def _original_list(group, content, requested=None):
    if not group[-1]['text'].endswith(('。', '！', '.')):
        return None
    # Verify the entire contiguous block against the current body. Stale indexes,
    # truncated paragraphs and intervening unindexed text cannot supply a list.
    plain = _plain_article_text(content).replace('\r\n', '\n').replace('\r', '\n')
    previous = group[0]['char_start']
    for p in group:
        start, end = p['char_start'], p['char_end']
        if (start is None or end is None or not 0 <= previous <= start < end <= len(plain)
                or plain[previous:start].strip()
                or plain[start:end] != p['text'] or '```' in p['text'] or '[REF:' in p['text']):
            return None
        previous = end
    total = len(group) - 1
    heading = f'原文列明 **{total} 项**。'
    if requested and requested != total:
        heading = f'问题提到 {requested} 项，这段原文实际列明 **{total} 项**。'
    return dict(answer='\n\n'.join([heading, *(p['text'] for p in group)]),
                cited_sources=[dict(id=p['id'], article_id=p['article_id'], title=p['title'],
                                    heading=p['heading'], paragraph_index=p['paragraph_index'],
                                    char_start=p['char_start'], char_end=p['char_end'], verified=True,
                                    quote=p['text'], excerpt=p['text'][:240]) for p in group],
                retrieval_mode='exact_article_list', warnings=[], reasoning=None, is_reasoning_model=False)


def article_question_context(question, get_db, paragraphs, article_id, *, exhaustive):
    """Read ordinary articles in source order. Rank only when the whole text will not fit."""
    limit = 90000 if exhaustive else 28000
    context, _, mapping = build_paragraph_context(paragraphs, limit, single_article=True)
    if context and len(mapping) == len(paragraphs):
        truncated = any(len(p['text']) == 4000 and p['char_end'] is not None and p['char_start'] is not None
                        and p['char_end'] - p['char_start'] > 4000 for p in paragraphs)
        return context, mapping, not truncated

    with closing(get_db()) as conn:
        ranked = search_paragraphs_for_qa(question, conn, top_k=20, article_ids=[article_id])
    if ranked:
        # When a lead or any child matches, take its siblings with it. Keep the
        # best-ranked blocks first for budgeting, then restore document order.
        groups = {p['paragraph_index']: group for group in _numbered_groups(paragraphs) for p in group}
        chosen = {}
        for hit in ranked:
            index = hit['paragraph_index']
            if index not in chosen:
                for p in groups.get(index, [hit]):
                    chosen[p['paragraph_index']] = p
        _, _, mapping = build_paragraph_context(list(chosen.values()), limit, single_article=True)
        ordered = sorted(mapping.values(), key=lambda p: p['paragraph_index'])
        context, _, mapping = build_paragraph_context(ordered, limit, single_article=True)
    return context, mapping, False


def needs_collection_read(question):
    """A request about the selected set can have no lexical match in its contents."""
    return article_list_question(question) or bool(re.search(
        r'总结|汇总|概括|归纳|逐篇|逐份|逐个|逐则|每篇|每份|每条|对照|对比|比较|异同|梳理|提炼|整理', question))


def requests_entire_library(question):
    """A topic filter must not accidentally turn into a request to read every article."""
    return bool(re.fullmatch(
        r'(?:请|帮我)?(?:逐篇)?(?:概括|归纳|提炼|总结|整理|汇总)(?:一下)?'
        r'(?:本地|本|我的)?(?:知识库|全库)(?:里|中)?的?(?:全部|所有|每篇|各篇)文章(?:的?(?:内容|要点|摘要))?[。！？?]?',
        re.sub(r'\s+', '', question)))


def scoped_article_texts(conn, ids, ranked, budget, *, exhaustive):
    """Use complete originals for a bounded selection, even for generic questions.

    Keep ranked hits if the set is large. Fetch in small groups and stop reading
    once the budget is reached, without loading every body in a large category.
    """
    if ids is None and exhaustive:
        # Expand only the matched records in a topical, unscoped search.
        ids = [a['id'] for a in ranked]
    if not ids or (ranked and not exhaustive and len(ids) > 1):
        return ranked
    if len(ids) == len(ranked) and all(
        a.get('content') and len(a['content']) == a.get('content_len', len(a['content'])) and not a.get('tail')
        for a in ranked
    ):
        return ranked
    selected = []
    remaining = budget
    for start in range(0, len(ids), 64):
        batch = ids[start:start + 64]
        marks = ','.join('?' for _ in batch)
        rows = conn.execute(
            f"SELECT id,title,substr(content,1,?),length(content),source_url,source_filename "
            f"FROM articles WHERE id IN ({marks}) ORDER BY created_at DESC,id",
            (budget * 4, *batch))
        for ident, title, raw, length, url, filename in rows:
            text = _plain_article_text(raw or '').strip()
            if not text:
                continue
            remaining -= len(text) + len(title or '') + 32
            partial = (length or 0) > len(raw or '')
            if (remaining < 0 or partial) and ranked:
                return ranked
            if remaining < 0 and selected:
                return selected
            selected.append(dict(id=ident, title=title or '未命名文章', source=url or filename or '',
                                 content=text[:budget], content_len=len(text), partial=partial))
            if remaining < 0:
                return selected
    return selected or ranked


def article_evidence_parts(articles, budget, per_article):
    """Share the available space across candidates, returning only represented sources."""
    parts, sources = [], []
    sizes = [min(per_article, len(a.get('content') or '')) for a in articles]
    short_first = sorted(range(len(articles)), key=sizes.__getitem__)
    for pos, index in enumerate(short_first):
        sizes[index] = min(sizes[index], budget // (len(articles) - pos))
        budget -= sizes[index]
    partial = False
    for a, size in zip(articles, sizes):
        body = (a.get('content') or '')[:size]
        if not body:
            partial = True
            continue
        title = a.get('title') or '未命名文章'
        clipped = bool(a.get('partial') or len(body) < a.get('content_len', len(a['content'])) or a.get('tail'))
        partial |= clipped
        label = '正文节选' if clipped else '正文'
        part = f"【相关文章{len(parts)+1}】[{a['id']}]《{title}》\n"
        if a.get('summary') and clipped:
            part += f"摘要：{a['summary'][:300]}\n"
        part += f"{label}：\n{body}\n"
        if a.get('tail') and budget > 0:
            tail = a['tail'][-budget:]
            budget -= len(tail)
            part += f"【文末节选】\n{tail}\n"
        parts.append(part)
        sources.append(dict(id=a['id'], title=title, source=a.get('source') or ''))
    return parts, sources, partial
