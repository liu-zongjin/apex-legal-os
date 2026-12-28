"""Disposable, local corpus index shared by article and verified-knowledge search.

Business SQLite is read-only here. A versioned sidecar holds segmented FTS5 and
chunk vectors; it can always be deleted and rebuilt. No implicit network calls.
"""
from __future__ import annotations

from contextlib import closing
import hashlib
import heapq
import json
import os
import re
import sqlite3
import sys
import threading
import time
from pathlib import Path

from .case_embeddings import MODEL_SHA256, local_embeddings
from .case_hybrid import terms
from .legal_knowledge import article_processing_text

VERSION = 'knowledge-v1-' + MODEL_SHA256[:12]
MAX_PENDING_ARTICLE_IDS = 900
# Global search uses a loose recall gate and the separate relevance model.
MIN_DENSE_SIMILARITY = .50
# Use a tighter gate for article suggestions when that model is unavailable.
MIN_RECOMMENDATION_SIMILARITY = .68
FIELDS = ('title', 'summary', 'content')
KNOWLEDGE_FIELDS = ('issue_titles', 'statement', 'conditions_text', 'exceptions_text', 'source_titles')
LABELS = {'title': '标题', 'summary': '摘要', 'content': '正文', 'issue_titles': '争点',
          'statement': '规则结论', 'conditions_text': '适用条件', 'exceptions_text': '例外与限制', 'source_titles': '来源'}
_MANAGERS = {}
_LOCK = threading.Lock()


def is_exact_lookup(query):
    text = str(query or '').strip()
    # Identifiers and explicit quoted phrases remain literal lookups.
    return bool(
        re.fullmatch(r'[（(]\d{4}[）)].{1,24}?\d+号', text)
        or re.fullmatch(r'.{1,80}第[一二三四五六七八九十百千万零〇\d]+条(?:之[一二三四五六七八九十\d]+)?', text)
        or (len(text) > 2 and (text[0], text[-1]) in {('"', '"'), ('“', '”')})
    )


def supports_semantics(query):
    return len(str(query or '').strip()) >= 3 and not is_exact_lookup(query)


def plain_text(value):
    return article_processing_text(value)


def document_fields(row, kind):
    return {field: plain_text(row.get(field)) for field in (FIELDS if kind == 'article' else KNOWLEDGE_FIELDS)}


def fingerprint(fields):
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _fuse_hits(sparse, dense, limit):
    sparse_order = list(sparse)[:limit]
    dense_order = sorted(dense, key=lambda i: -dense[i]['cosine'])[:limit]
    scores = {}
    matches = {}
    for channel, ids in (('keyword', sparse_order), ('semantic', dense_order)):
        for rank, doc_id in enumerate(ids):
            scores[doc_id] = scores.get(doc_id, 0) + 1 / (60 + rank + 1)
            if doc_id not in matches or channel == 'semantic':
                matches[doc_id] = sparse[doc_id] if channel == 'keyword' else dense[doc_id]
    hits = []
    for doc_id in sorted(scores, key=lambda i: (-scores[i], i))[:limit]:
        row = matches[doc_id]
        hits.append({'id': doc_id, 'score': scores[doc_id], 'digest': row['digest'],
            'channels': [c for c, values in (('keyword', sparse), ('semantic', dense)) if doc_id in values],
            'field': row['field'], 'label': LABELS[row['field']], 'text': row['text'],
            'offset': row['start'], 'cosine': dense.get(doc_id, {}).get('cosine')})
    return hits


def passages(fields):
    for field, text in fields.items():
        for start in range(0, len(text), 180):
            excerpt = text[start:start + 220]
            if excerpt.strip():
                yield field, start, excerpt
            if start + 220 >= len(text):
                break


def cache_directory():
    if os.environ.get('STELLA_SEARCH_CACHE_DIR'):
        return Path(os.environ['STELLA_SEARCH_CACHE_DIR']).expanduser()
    root = Path.home() / 'Library' / 'Caches' if sys.platform == 'darwin' else Path(os.environ.get('LOCALAPPDATA', str(Path.home() / '.cache')))
    return root / 'Stella' / 'knowledge-search'


class CorpusIndex:
    def __init__(self, db_path, cache_root=None, encoder=None, reranker=None):
        self.db_path = Path(db_path).resolve()
        key = hashlib.sha256((str(self.db_path) + VERSION).encode()).hexdigest()[:24]
        self.path = Path(cache_root or cache_directory()) / (key + '.sqlite3')
        self.encoder = encoder or local_embeddings
        if reranker is None and encoder is None:
            from .knowledge_reranker import relevance_scores
            self.reranker = relevance_scores
        else:
            self.reranker = reranker
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.thread = None
        self.last_run = 0.0
        self.dirty = True
        self.full_refresh_pending = False
        self.pending_articles = set()
        self.error = ''
        self.vector_error = ''
        self.processed = 0

    def connect(self, initialize=True):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        conn = sqlite3.connect(str(self.path), timeout=2)
        if os.name != 'nt':
            self.path.chmod(0o600)
        conn.row_factory = sqlite3.Row
        if not initialize:
            return conn
        conn.execute('PRAGMA journal_mode=WAL')
        conn.executescript('''
          CREATE TABLE IF NOT EXISTS documents(kind TEXT,id INTEGER,digest TEXT,vector_ready INTEGER,
            PRIMARY KEY(kind,id));
          CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY,kind TEXT,doc_id INTEGER,
            field TEXT,start INTEGER,text TEXT,vector BLOB);
          CREATE INDEX IF NOT EXISTS chunks_doc ON chunks(kind,doc_id);
          CREATE VIRTUAL TABLE IF NOT EXISTS chunk_fts USING fts5(tokens);
        ''')
        return conn

    def invalidate(self):
        with self.lock:
            self.dirty = True

    def schedule(self):
        with self.lock:
            if self.stop.is_set() or self.thread:
                return
            if not self.dirty and time.monotonic() - self.last_run < 60:
                return
            self.full_refresh_pending = True
            self._start_worker()

    def model_installed(self):
        """Retry sparse-only rows, even if installation finished during a sweep."""
        with self.lock:
            if not self.stop.is_set():
                self.full_refresh_pending = True
                self._start_worker()

    def articles_changed(self, article_ids):
        with self.lock:
            if self.stop.is_set():
                return
            self.pending_articles.update(article_ids)
            if len(self.pending_articles) > MAX_PENDING_ARTICLE_IDS:
                self.pending_articles.clear()
                self.full_refresh_pending = True
            if self.pending_articles or self.full_refresh_pending:
                self._start_worker()

    def _start_worker(self):
        if self.thread:
            return
        self.thread = threading.Thread(target=self._run, name='stella-knowledge-index', daemon=True)
        try:
            self.thread.start()
        except RuntimeError as exc:
            self.thread = None
            self.error = type(exc).__name__

    def _run(self):
        while True:
            with self.lock:
                if self.stop.is_set() or not (self.full_refresh_pending or self.pending_articles):
                    self.thread = None
                    return
                full_refresh = self.full_refresh_pending
                self.full_refresh_pending = False
                article_ids = sorted(self.pending_articles)
                self.pending_articles.clear()
                if full_refresh:
                    self.dirty = False
                    self.last_run = time.monotonic()
            try:
                self.refresh(None if full_refresh else article_ids)
                self.error = ''
            except Exception as exc:
                self.error = type(exc).__name__
                self.invalidate()

    def refresh(self, article_ids=None):
        """Finite incremental sweep, no idle polling; callable synchronously by tests."""
        import numpy as np
        self.processed = 0
        self.vector_error = ''
        source = sqlite3.connect(self.db_path.as_uri() + '?mode=ro', uri=True, timeout=2)
        source.row_factory = sqlite3.Row
        target = None
        try:
            target = self.connect()
            queries = []
            tables = {r[0] for r in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if {'knowledge_claims', 'knowledge_claim_issues', 'knowledge_issues', 'knowledge_claim_evidence'} <= tables:
                # Precompute verified task center cards on import. The eligible
                # set in knowledge_center still admits only reviewed cards.
                claim_sql = '''SELECT c.id,c.statement,c.conditions_text,c.exceptions_text,
                    GROUP_CONCAT(DISTINCT i.title) issue_titles,
                    GROUP_CONCAT(DISTINCT CASE WHEN e.verified=1 THEN a.title END) source_titles
                    FROM knowledge_claims c
                    JOIN knowledge_claim_issues ci ON ci.claim_id=c.id
                    JOIN knowledge_issues i ON i.id=ci.issue_id
                    LEFT JOIN knowledge_claim_evidence e ON e.claim_id=c.id
                    LEFT JOIN articles a ON a.id=e.article_id
                    WHERE i.status='active' AND (c.review_status='approved'
                        OR (c.model IN ('WorkBuddy','Codex','Kimi','Harness') AND c.review_status='pending' AND e.verified=1))'''
                if article_ids is not None:
                    marks = ','.join('?' for _ in article_ids)
                    claim_sql += f''' AND c.id IN (SELECT claim_id FROM knowledge_claim_evidence
                                     WHERE article_id IN ({marks}) AND verified=1)'''
                queries.append(('claim', claim_sql + ' GROUP BY c.id', article_ids or []))
            # Make the compact knowledge cards available before long article bodies.
            article_sql = 'SELECT id,title,summary,content FROM articles'
            if article_ids is not None:
                article_sql += ' WHERE id IN (' + ','.join('?' for _ in article_ids) + ')'
            queries.append(('article', article_sql, article_ids or []))
            seen = set()
            for kind, sql, params in queries:
                for row in source.execute(sql, params):
                    if self.stop.is_set():
                        return
                    doc_id = int(row['id']); seen.add((kind, doc_id))
                    fields = document_fields(dict(row), kind); digest = fingerprint(fields)
                    old = target.execute('SELECT digest,vector_ready FROM documents WHERE kind=? AND id=?', (kind, doc_id)).fetchone()
                    if old and old['digest'] == digest and (old['vector_ready'] or self.vector_error):
                        continue
                    # Store a complete document atomically. Encoding stays outside write transactions.
                    pending = list(passages(fields)); vectors = []; ready = True
                    for offset in range(0, len(pending), 8):
                        if self.stop.is_set():
                            return
                        batch = pending[offset:offset + 8]
                        try:
                            if self.vector_error:
                                raise RuntimeError(self.vector_error)
                            encoded = np.asarray(self.encoder([p[2] for p in batch]), dtype=np.float32)
                            norms = np.linalg.norm(encoded, axis=1, keepdims=True)
                            if encoded.ndim != 2 or encoded.shape[0] != len(batch) or not np.isfinite(encoded).all() or np.any(norms <= 0):
                                raise ValueError('invalid vectors')
                            vectors.extend(vector.astype('<f4').tobytes() for vector in encoded / norms)
                        except Exception as exc:
                            # Later chunks skipped in this sweep must retain the
                            # original cause, such as a missing encoder.
                            self.vector_error = self.vector_error or type(exc).__name__
                            ready = False
                            vectors.extend([None] * len(batch))
                        self.stop.wait(.015)
                    with target:
                        self._delete(target, kind, doc_id)
                        for (field, start, text), vector in zip(pending, vectors):
                            cursor = target.execute('INSERT INTO chunks(kind,doc_id,field,start,text,vector) VALUES (?,?,?,?,?,?)', (kind, doc_id, field, start, text, vector))
                            target.execute('INSERT INTO chunk_fts(rowid,tokens) VALUES (?,?)', (cursor.lastrowid, ' '.join(terms(text))))
                        target.execute('INSERT OR REPLACE INTO documents VALUES (?,?,?,?)', (kind, doc_id, digest, int(ready)))
                    self.processed += 1
            if article_ids is None:
                indexed = [(row['kind'], row['id']) for row in target.execute('SELECT kind,id FROM documents')]
            else:
                indexed = [('article', article_id) for article_id in article_ids]
            for kind, doc_id in indexed:
                if (kind, doc_id) not in seen:
                    with target:
                        self._delete(target, kind, doc_id)
        finally:
            source.close()
            if target is not None:
                target.close()

    @staticmethod
    def _delete(conn, kind, doc_id):
        conn.execute('DELETE FROM chunk_fts WHERE rowid IN (SELECT id FROM chunks WHERE kind=? AND doc_id=?)', (kind, doc_id))
        conn.execute('DELETE FROM chunks WHERE kind=? AND doc_id=?', (kind, doc_id))
        conn.execute('DELETE FROM documents WHERE kind=? AND id=?', (kind, doc_id))

    def search(self, query, kind, allowed_ids, fields=None, limit=100, *, allow_unreranked_dense=False):
        """Each channel searches the eligible corpus independently, then RRF fuses."""
        self.schedule()
        status = {'method': 'keywords', 'building': bool(self.thread),
                  'indexed_documents': 0, 'vector_documents': 0, 'notice': ''}
        if self.error:
            status['index_error'] = self.error
        if not allowed_ids or not self.path.exists():
            status['notice'] = ('本地索引暂不可用，当前使用关键词搜索' if self.error else
                                '本地索引正在准备，当前使用关键词搜索')
            return [], status
        conn = None
        try:
            import numpy as np
            conn = self.connect(initialize=False)
            conn.execute('CREATE TEMP TABLE eligible(id INTEGER PRIMARY KEY)')
            conn.executemany('INSERT OR IGNORE INTO eligible VALUES (?)', ((int(i),) for i in allowed_ids))
            counts = conn.execute('SELECT COUNT(*),COALESCE(SUM(vector_ready),0) FROM documents d JOIN eligible e ON e.id=d.id WHERE kind=?', (kind,)).fetchone()
            status.update(indexed_documents=counts[0], vector_documents=counts[1])
            fields = fields or (FIELDS if kind == 'article' else KNOWLEDGE_FIELDS)
            field_sql = ','.join('?' for _ in fields)
            params = [kind, *fields]
            base = f'''FROM chunks c JOIN eligible e ON e.id=c.doc_id
                JOIN documents d ON d.kind=c.kind AND d.id=c.doc_id
                WHERE c.kind=? AND c.field IN ({field_sql})'''
            sparse = {}; dense = {}
            # A single overlapping bigram is useful for recall, but it cannot
            # substantiate a text-only article result if review rejects it.
            strict_text = kind == 'article' and not allow_unreranked_dense
            words = query.casefold().split()
            literal = {}
            tokens = list(dict.fromkeys(terms(query)))[:48]
            expression = ' OR '.join('"' + token.replace('"', '""') + '"' for token in tokens)
            if expression:
                rows = conn.execute(f'''SELECT c.*,d.digest,bm25(chunk_fts) rank
                    FROM chunk_fts JOIN chunks c ON c.id=chunk_fts.rowid
                    JOIN eligible e ON e.id=c.doc_id
                    JOIN documents d ON d.kind=c.kind AND d.id=c.doc_id
                    WHERE chunk_fts MATCH ? AND c.kind=? AND c.field IN ({field_sql})
                    ORDER BY rank LIMIT 2000''', [expression, *params])
                for r in rows:
                    sparse.setdefault(r['doc_id'], dict(r))
                    if strict_text and r['doc_id'] not in literal:
                        text = r['text'].casefold()
                        if all(word in text for word in words):
                            literal[r['doc_id']] = dict(r)
            vector_failure = ''
            try:
                q = np.asarray(self.encoder(['为这个句子生成表示以用于检索相关文章：' + query]), dtype=np.float32)[0]
                norm = np.linalg.norm(q)
                if not np.isfinite(q).all() or norm <= 0:
                    raise ValueError('invalid query vector')
                q = q / norm
                cursor = conn.execute('SELECT c.*,d.digest ' + base + ' AND c.vector IS NOT NULL', params)
                # Bound intermediate RAM. Exact scan retains corpus-wide vector recall.
                while True:
                    batch = cursor.fetchmany(512)
                    if not batch:
                        break
                    matrix = np.stack([np.frombuffer(r['vector'], dtype='<f4') for r in batch])
                    scores = matrix @ q
                    for row, score in zip(batch, scores):
                        doc_id = row['doc_id']; score = float(score)
                        if score >= MIN_DENSE_SIMILARITY and (doc_id not in dense or score > dense[doc_id]['cosine']):
                            dense[doc_id] = dict(row, cosine=score)
                    if len(dense) > limit * 4:
                        dense = dict(heapq.nlargest(limit * 2, dense.items(), key=lambda pair: pair[1]['cosine']))
            except Exception as exc:
                vector_failure = type(exc).__name__
            hits = _fuse_hits(sparse, dense, limit)
            if self.reranker and hits:
                # Rebuild from the actual matching passage, not the vector
                # excerpt (which can even be from a different field).
                fallback = (_fuse_hits(literal, {}, limit) if strict_text else
                            [h for h in hits if 'keyword' in h['channels']])
                text_hits = {h['id']: h for h in fallback}
                try:
                    reviewed = hits[:48]
                    contexts = []
                    for hit in reviewed:
                        context_fields = ('title', 'summary') if kind == 'article' else ('issue_titles', 'statement', 'conditions_text', 'exceptions_text')
                        context = conn.execute('SELECT field,text FROM chunks WHERE kind=? AND doc_id=? AND start=0', (kind, hit['id'])).fetchall()
                        # Explicit field scopes must constrain the cross-encoder as well.
                        texts = [LABELS[r['field']] + '：' + r['text'][:100] for r in context if r['field'] in context_fields and r['field'] in fields]
                        contexts.append('\n'.join(texts) + '\n原文：' + hit['text'])
                    relevance = self.reranker(query, contexts)
                    if len(relevance) != len(reviewed) or not all(np.isfinite(value) for value in relevance):
                        raise ValueError('invalid relevance scores')
                    kept = []
                    for hit, value in zip(reviewed, relevance):
                        if value < 0:
                            hit = text_hits.get(hit['id'])
                            if hit is None:
                                continue
                        hit['relevance_logit'] = float(value)
                        kept.append(hit)
                    kept.sort(key=lambda hit: (-hit['relevance_logit'], -hit['score'], hit['id']))
                    for rank, hit in enumerate(kept):
                        hit['score'] = 2 / (61 + rank)
                    tail = [text_hits[h['id']] for h in hits[48:] if h['id'] in text_hits]
                    for rank, hit in enumerate(tail):
                        hit['score'] = 1 / (200 + rank)
                    hits = kept + tail
                    status['relevance_review'] = 'local_cross_encoder'
                except Exception as exc:
                    status['relevance_error'] = type(exc).__name__
                    status['notice'] = '本地相关性复核暂不可用，当前仅展示文字匹配结果'
                    if allow_unreranked_dense:
                        # Case recommendations are suggestions. Keep only stronger local
                        # vector matches when the optional cross-encoder is unavailable.
                        strong = {doc_id: row for doc_id, row in dense.items()
                                  if row['cosine'] >= MIN_RECOMMENDATION_SIMILARITY}
                        hits = _fuse_hits(sparse, strong, limit)
                        if any('semantic' in hit['channels'] for hit in hits):
                            status['relevance_review'] = 'vector_score_threshold'
                            status['notice'] = '本地相关性复核暂不可用，推荐结合关键词与高相似度向量'
                    else:
                        hits = fallback
            status['method'] = 'bm25+dense_rrf' if status['vector_documents'] and not vector_failure else 'bm25'
            if status.get('relevance_error') and not status.get('relevance_review'):
                status['method'] = 'bm25'
            elif not status['notice'] and (vector_failure or self.vector_error):
                status['notice'] = '本地语义模型暂不可用，当前使用关键词搜索'
            elif not status['notice'] and self.error:
                status['notice'] = '本地索引暂未更新，当前使用可用的索引结果'
            elif not status['notice'] and (status['indexed_documents'] < len(allowed_ids) or status['building']):
                status['notice'] = '本地索引正在更新，部分内容暂仅参与关键词搜索'
            status['vector_error'] = vector_failure or self.vector_error
            return hits, status
        except Exception as exc:
            status['notice'] = '本地索引暂不可用，当前使用关键词搜索'
            status['index_error'] = type(exc).__name__
            return [], status
        finally:
            if conn:
                conn.close()

    def close(self):
        self.stop.set()
        with self.lock:
            thread = self.thread
        if thread:
            thread.join(timeout=2)


def index_for(conn, create=True):
    path = conn.execute('PRAGMA database_list').fetchone()[2]
    if not path:
        return None
    key = str(Path(path).resolve())
    with _LOCK:
        if key not in _MANAGERS and not create:
            return None
        if key not in _MANAGERS:
            # A runtime has one business DB. Bound retained managers in test/multi-profile processes.
            if len(_MANAGERS) >= 4:
                oldest = next(iter(_MANAGERS)); _MANAGERS.pop(oldest).close()
            _MANAGERS[key] = CorpusIndex(key)
        return _MANAGERS[key]


def invalidate(conn):
    index = index_for(conn, create=False)
    if index:
        index.invalidate()


def after_article_commit(conn, article_ids, *, start=False):
    """Queue committed article changes on the runtime's existing local worker."""
    if not article_ids or os.environ.get('STELLA_SEARCH_INDEX_DISABLED') == '1':
        return
    index = index_for(conn, create=start)
    if index:
        index.articles_changed(article_ids)


def article_vector_states(conn, article_ids):
    """Report completed documents from the worker's cache, never inferred from a queued write."""
    index = index_for(conn, create=False)
    if not index:
        return {}
    states = {article_id: 'queued' if index.thread else 'unavailable' for article_id in article_ids}
    if not index.path.is_file():
        return states
    marks = ','.join('?' for _ in article_ids)
    cards = {article_id: [] for article_id in article_ids}
    for article_id, claim_id in conn.execute(f"""SELECT DISTINCT e.article_id,c.id
            FROM knowledge_claim_evidence e JOIN knowledge_claims c ON c.id=e.claim_id
            WHERE e.article_id IN ({marks}) AND e.verified=1 AND c.model IN ('WorkBuddy','Codex','Kimi','Harness')
              AND c.review_status IN ('pending','approved')""", article_ids):
        cards[article_id].append(claim_id)
    with closing(sqlite3.connect(index.path.as_uri() + '?mode=ro', uri=True, timeout=.2)) as cache:
        articles = dict(cache.execute(f"SELECT id,vector_ready FROM documents WHERE kind='article' AND id IN ({marks})",
                                      article_ids))
        for article_id, ids in cards.items():
            if not articles.get(article_id):
                continue
            if ids:
                query = "SELECT COUNT(*) FROM documents WHERE kind='claim' AND vector_ready=1 AND id IN ("
                ready = cache.execute(query + ','.join('?' for _ in ids) + ')', ids).fetchone()[0]
                if ready != len(ids):
                    continue
            states[article_id] = 'ready'
    return states


def retrieve(conn, query, kind, eligible, scope='all', *, limit=100, allow_unreranked_dense=False):
    index = index_for(conn)
    if not index:
        return [], {'method': 'keywords', 'notice': '当前存储不支持持久语义索引'}
    fields = [scope] if kind == 'article' and scope in FIELDS else None
    hits, status = index.search(query, kind, eligible, fields, limit, allow_unreranked_dense=allow_unreranked_dense)
    if not hits:
        return hits, status
    if kind == 'article':
        marks = ','.join('?' for _ in hits)
        rows = conn.execute('SELECT id,title,summary,content FROM articles WHERE id IN (' + marks + ')', [h['id'] for h in hits]).fetchall()
        current = {int(r['id']): fingerprint(document_fields(dict(r), kind)) for r in rows}
    else:
        current = {int(r['id']): fingerprint(document_fields(r, kind)) for r in eligible.values()}
    valid = [h for h in hits if current.get(h['id']) == h['digest']]
    if len(valid) != len(hits):
        index.invalidate(); index.schedule()
        status['notice'] = '内容已更新，相关语义索引正在刷新'
    return valid, status


def shutdown():
    with _LOCK:
        for index in _MANAGERS.values():
            index.close()
        _MANAGERS.clear()
    from .knowledge_reranker import shutdown as close_relevance
    close_relevance()
