"""Domain-neutral BM25 + pretrained dense-vector reciprocal-rank fusion."""
from __future__ import annotations
import math
import re
from collections import Counter

_WINDOW_SIZE = 220
_WINDOW_STRIDE = 180


def terms(text):
    import jieba
    words=[word.lower() for word in jieba.cut(text) if re.search(r'[\w\u4e00-\u9fff]',word) and len(word.strip())>1]
    # Character bigrams remove segmentation-boundary dependence, not legal meaning.
    for run in re.findall(r'[\u4e00-\u9fff]+',text):words.extend('c2:'+run[i:i+2] for i in range(len(run)-1))
    return words


def _bm25_scores(queries, documents):
    """Reuse corpus statistics across query term sets and release each token list."""
    tracked_terms = set().union(*queries)
    rows, lengths = [], []
    frequencies = Counter()
    for text in documents:
        tokens = terms(text)
        lengths.append(len(tokens))
        row = Counter(token for token in tokens if token in tracked_terms)
        del tokens
        rows.append(row)
        frequencies.update(row.keys())
    count = len(rows)
    average = sum(lengths) / max(count, 1) or 1
    weights = {
        term: math.log(1 + (count - frequency + .5) / (frequency + .5))
        for term, frequency in frequencies.items()
    }
    return [
        [
            sum(
                weights[term] * row[term] * 2.2 / (row[term] + 1.2 * (.25 + .75 * length / average))
                for term in query if row[term]
            )
            for row, length in zip(rows, lengths)
        ]
        for query in queries
    ]


def bm25(query, documents):
    return _bm25_scores([set(terms(query))], documents)[0]


def _case_document(case):
    return '\n'.join(str(case.get(key) or '') for key in ('title', 'adjudicated_facts', 'holding', 'holding_conclusion'))


def _chunk_offsets_by_query(document, queries):
    # Head/tail and term-focused windows together; no legal-topic dictionaries.
    offsets = range(0, len(document) or 1, _WINDOW_STRIDE)
    count = len(offsets)
    if count <= 6:
        return [offsets] * len(queries)
    fixed_indices = {0, count - 1, count // 3, 2 * count // 3}
    windows = (document[start:start + _WINDOW_SIZE] for start in offsets)
    groups = []
    for lexical in _bm25_scores(queries, windows):
        focused_indices = sorted(range(count), key=lambda index: -lexical[index])[:2]
        groups.append([offsets[index] for index in sorted(fixed_indices.union(focused_indices))])
    return groups


def chunks(case, query):
    document = _case_document(case)
    offsets = _chunk_offsets_by_query(document, [set(terms(query))])[0]
    return [document[start:start + _WINDOW_SIZE] for start in offsets]


def _dense_scores(query, documents, groups, encoder, np):
    texts = ['为这个句子生成表示以用于检索相关文章：' + query]
    texts.extend(document[start:start + _WINDOW_SIZE] for document, group in zip(documents, groups) for start in group)
    vectors = encoder(texts)
    del texts
    vectors = np.asarray(vectors, dtype=float)
    if vectors.ndim != 2 or vectors.shape[0] != 1 + sum(map(len, groups)) or not np.isfinite(vectors).all():
        raise ValueError('向量维度或数值无效')
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    if np.any(norms <= 0):
        raise ValueError('空向量')
    vectors = vectors / norms
    offset = 1
    dense = []
    for group in groups:
        scores = vectors[offset:offset + len(group)] @ vectors[0]
        dense.append(float(np.max(scores)))
        offset += len(group)
    return dense


def _fused_ranking(sparse, dense):
    count = len(sparse)
    sparse_order = sorted(range(count), key=lambda index: -sparse[index])
    fused = [0.0] * count
    for rank, index in enumerate(sparse_order):
        if sparse[index] > 0:
            fused[index] += 1 / (60 + rank + 1)
    if dense is not None:
        for rank, index in enumerate(sorted(range(count), key=lambda index: -dense[index])):
            fused[index] += 1 / (60 + rank + 1)
    tie_breaker = dense if dense is not None else sparse
    order = sorted(range(count), key=lambda index: (-fused[index], -tie_breaker[index]))
    scores = [
        {'bm25': round(sparse[i], 6), 'cosine': round(dense[i], 6) if dense is not None else None, 'rrf': round(fused[i], 6)}
        for i in range(count)
    ]
    return order, scores


def hybrid_rank(query, cases, encoder=None, paths=None):
    if not cases:
        return [], {'method': 'empty', 'vector_available': False}
    cases = cases[:64]
    # Each OR path competes in its own retrieval space. No legal-topic rules.
    queries, path_ids = [query], []
    for path in (paths or [])[:3]:
        path_id = path.get('id')
        parts = [path.get('context', ''), path.get('label', '')] + list(path.get('required_facts', []))
        path_query = ' '.join(part for part in parts if isinstance(part, str) and part.strip())
        if isinstance(path_id, str) and path_query:
            path_ids.append(path_id)
            queries.append(path_query)

    tokens_by_query = {text: set(terms(text)) for text in dict.fromkeys(queries)}
    query_terms = [tokens_by_query[text] for text in queries]
    documents = [_case_document(case) for case in cases]
    sparse_scores = _bm25_scores(query_terms, documents)
    dense_groups, preparation_error = None, ''
    try:
        import numpy as np
        if encoder is None:
            from .case_embeddings import local_embeddings
            encoder = local_embeddings
        # Work on one document's windows at a time. Keep only the selected
        # offsets until each channel builds its independent encoder batch.
        groups = [[] for _ in queries]
        for document in documents:
            for channel, selected in zip(groups, _chunk_offsets_by_query(document, query_terms)):
                channel.append(selected)
        dense_groups = groups
    except Exception as exc:
        preparation_error = f'{type(exc).__name__}: {exc}'

    path_channels = []
    for channel_index, channel_query in enumerate(queries):
        dense, error = None, preparation_error
        if dense_groups is not None:
            try:
                dense = _dense_scores(channel_query, documents, dense_groups[channel_index], encoder, np)
            except Exception as exc:
                error = f'{type(exc).__name__}: {exc}'
        method = 'bm25+dense_rrf' if dense is not None else 'bm25_only'
        order, scores = _fused_ranking(sparse_scores[channel_index], dense)
        if channel_index == 0:
            root_order = order
            for case, score in zip(cases, scores):
                case['retrieval_scores'] = score
            info = {
                'method': method, 'vector_available': dense is not None,
                'vector_model': 'bge-small-zh-v1.5-local' if dense is not None else None,
                'fallback_reason': error, 'candidate_count': len(cases),
            }
        else:
            path_id = path_ids[channel_index - 1]
            for case, score in zip(cases, scores):
                case['retrieval_scores'].setdefault('paths', {})[path_id] = score
            path_channels.append({'id': path_id, 'method': method, 'candidate_count': len(cases)})
    if path_channels:
        info['path_channels'] = path_channels
    return [cases[index] for index in root_order], info



def hybrid_shortlist(cases,limit):
    """Reserve places for BOTH channels instead of trusting any single ranking."""
    if not cases:return []
    limit=max(1,int(limit));selected=[];seen=set()
    channels=[]
    path_ids=list(dict.fromkeys(p for c in cases for p in c.get('retrieval_scores',{}).get('paths',{})))
    def orders(path_id=None):
        def score(index,kind):
            row=cases[index].get('retrieval_scores',{})
            if path_id is not None:row=row.get('paths',{}).get(path_id,{})
            value=row.get(kind)
            return float(value) if value is not None else -math.inf
        result=[sorted(range(len(cases)),key=lambda i:-score(i,'bm25'))]
        if any(score(i,'cosine')!=-math.inf for i in range(len(cases))):result.append(sorted(range(len(cases)),key=lambda i:-score(i,'cosine')))
        return result
    for path_id in path_ids:channels.extend(orders(path_id))
    channels.extend(orders())
    for rank in range(len(cases)):
        for order in channels:
            if order[rank] not in seen:
                seen.add(order[rank]);selected.append(cases[order[rank]])
                if len(selected)>=limit:return selected
    return selected


def balance_case_issues(cases, shortlist, limit, issue_groups, *, preferred=None):
    """Reserve bounded shortlist places using source text already in memory."""
    groups = [tuple(dict.fromkeys(term for term in group if isinstance(term, str) and term))[:3]
              for group in issue_groups[:3]]
    groups = [group for group in groups if len(group) >= 2 or (group and len(group[0]) >= 4)]
    if not groups or limit < 2 or len(shortlist) >= len(cases):
        return shortlist
    protected = max(1, limit - len(groups))
    selected = shortlist[:protected]
    selected_ids = {id(case) for case in selected}

    def matches(case, group):
        if preferred and preferred.get(group):
            return id(case) in preferred[group]
        # Allegations and results-page snippets do not earn a shortlist place.
        facts = str(case.get('adjudicated_facts') or '')
        holding = str(case.get('holding') or '')
        title = str(case.get('title') or '')
        body_hits = {term for term in group if term in facts or term in holding}
        return bool(body_hits) and len(body_hits.union(term for term in group if term in title)) >= min(2, len(group))

    for group in groups:
        if any(matches(case, group) for case in selected):
            continue
        for pool in (shortlist, cases):
            candidate = next((case for case in pool if id(case) not in selected_ids and matches(case, group)), None)
            if candidate is not None:
                candidate['issue_shortlist_slot'] = True
                selected.append(candidate)
                selected_ids.add(id(candidate))
                break
        if len(selected) >= limit:
            return selected
    selected.extend(case for case in shortlist if id(case) not in selected_ids)
    return selected[:limit]
