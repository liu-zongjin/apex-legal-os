"""Public Fada catalog and the installation-local notes and updates."""

from __future__ import annotations

import json
import re
from collections import Counter
from itertools import zip_longest
from pathlib import Path
from typing import Optional

import jieba

from .fada_resources import read_batches, with_verified_fada_batches


FADA_PROCEDURE_RULES = [
    ("执行程序", ["执行", "被执行人", "申请执行", "执行异议", "执行和解", "查封", "冻结", "拍卖"]),
    ("破产程序", ["破产", "破产受理", "管理人", "债权申报", "重整", "清算"]),
    ("仲裁司法审查", ["仲裁", "仲裁协议", "仲裁裁决", "撤销裁决", "不予执行"]),
    ("国家赔偿", ["国家赔偿", "刑事赔偿", "司法赔偿", "赔偿委员会", "赔偿义务机关"]),
    ("行政诉讼", ["行政诉讼", "行政机关", "行政复议", "行政行为", "工伤认定"]),
    ("民事诉讼", ["民事诉讼", "诉讼时效", "管辖", "举证责任", "保全", "立案"]),
    ("刑事审判", ["刑事", "犯罪", "量刑", "证据", "刑事诉讼"]),
    ("民商事实体", ["合同", "公司", "股权", "担保", "侵权", "婚姻", "抚养"]),
]


FADA_KEYWORD_POOL = [
    "执行异议", "执行和解", "以物抵债", "追加被执行人", "破产受理", "债权冻结",
    "国家赔偿", "误工费", "营运损失", "仲裁协议", "仲裁裁决", "管辖权",
    "股权转让", "出资义务", "工伤认定", "工伤保险", "惩罚性赔偿", "食品药品",
    "知识产权", "商业秘密", "人格权", "诉讼时效", "立案受理", "婚姻家庭",
    "未成年人", "行政诉讼", "串通投标", "反垄断", "环境资源", "公司法",
    "合同编通则", "民法典", "举证责任", "司法救助", "司法审查",
]

FADA_QUERY_STOPWORDS = {
    "如何", "是否", "能否", "应否", "什么", "怎么", "怎样", "可以", "应当",
    "进行", "处理", "认定", "问题", "有关", "以及", "或者", "如果", "需要",
}


def _fada_clean_text(text: str) -> str:
    text = (text or "").replace("\u00a0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def _fada_stable_id(batch: str, question: str) -> str:
    value = f"{batch}\n{question}"
    h = 2166136261
    for ch in value:
        h ^= ord(ch)
        h = (h * 16777619) & 0xFFFFFFFF
    return f"fada-{h:08x}"


def _extract_fada_topic(batch: str) -> str:
    title = _fada_clean_text(batch)
    match = re.search(r"——(.+?)(?:专题|$)", title)
    if match:
        topic = re.sub(r"（第[一二三四五六七八九十百]+批）", "", match.group(1)).strip(" -—")
        return topic or "综合"
    return "综合"


def _extract_fada_people(answer: str) -> tuple[str, str]:
    text = _fada_clean_text(answer)
    consult = re.search(r"咨询人[:：]\s*([^\n]+)", text)
    expert = re.search(r"(?:答疑专家|点评专家)[:：]\s*([^\n]+)", text)
    return (
        consult.group(1).strip() if consult else "",
        expert.group(1).strip() if expert else "",
    )


def _extract_fada_legal_basis(text: str) -> list[str]:
    seen = set()
    bases = []
    for item in re.findall(r"《([^》]{2,60})》", text or ""):
        item = _fada_clean_text(item)
        if item and item not in seen:
            seen.add(item)
            bases.append(item)
        if len(bases) >= 8:
            break
    return bases


def _extract_fada_procedure(text: str) -> str:
    for label, words in FADA_PROCEDURE_RULES:
        if any(word in text for word in words):
            return label
    return "综合研判"


def _fada_strip_meta(answer: str) -> str:
    text = _fada_clean_text(answer)
    text = re.sub(r"^(答疑意见|答疑|参考意见)[:：]\s*", "", text)
    text = re.split(r"\n\s*(咨询人|答疑专家|点评专家)[:：]", text)[0]
    return text.strip()


def _fada_first_sentence(text: str, max_len: int = 120) -> str:
    text = _fada_strip_meta(text)
    if not text:
        return ""
    parts = re.split(r"(?<=[。！？；])", text)
    summary = ""
    for part in parts:
        if not part.strip():
            continue
        if len(summary) + len(part) > max_len and summary:
            break
        summary += part
        if len(summary) >= max_len:
            break
    if not summary:
        summary = text[:max_len]
    return summary[:max_len].strip()


def _extract_fada_holding(answer: str) -> str:
    body = _fada_strip_meta(answer)
    sentences = [s.strip() for s in re.split(r"(?<=[。！？；])", body) if s.strip()]
    priority_words = ["应当", "可以", "不能", "不应", "不予", "应予", "不支持", "予以支持", "需要", "原则上"]
    for sentence in sentences:
        if any(word in sentence for word in priority_words):
            return sentence[:160]
    return _fada_first_sentence(answer, 160)


def _extract_fada_risk(answer: str) -> str:
    body = _fada_strip_meta(answer)
    sentences = [s.strip() for s in re.split(r"(?<=[。！？；])", body) if s.strip()]
    risk_words = ["但是", "但", "如果", "除非", "不能一概而论", "需要指出", "应当注意", "需", "不得"]
    for sentence in sentences:
        if any(word in sentence for word in risk_words):
            return sentence[:150]
    return ""


def _extract_fada_keywords(text: str, legal_basis: list[str]) -> list[str]:
    words = []
    for word in FADA_KEYWORD_POOL:
        if word in text:
            words.append(word)
    for basis in legal_basis[:3]:
        short = re.sub(r"^(最高人民法院关于|中华人民共和国|关于)", "", basis).strip()
        if short:
            words.append(short[:12])
    seen = set()
    result = []
    for word in words:
        if word not in seen:
            seen.add(word)
            result.append(word)
        if len(result) >= 8:
            break
    return result


def _fada_query_tokens(query: str) -> list[str]:
    query = _fada_clean_text(query)
    if not query:
        return []
    try:
        tokens = [w.strip() for w in jieba.cut(query) if len(w.strip()) >= 2 and w.strip() not in FADA_QUERY_STOPWORDS]
    except Exception:
        tokens = []
    tokens.extend(w for w in re.findall(r"[\u4e00-\u9fffA-Za-z0-9]{2,}", query) if w not in FADA_QUERY_STOPWORDS)
    seen = set()
    result = []
    for token in tokens:
        if token not in seen:
            seen.add(token)
            result.append(token)
    return result


def _fada_make_snippet(text: str, tokens: list[str], field: str) -> Optional[dict]:
    if not text or not tokens:
        return None
    lower = text.lower()
    positions = []
    for token in tokens:
        pos = lower.find(token.lower())
        if pos >= 0:
            positions.append((pos, token))
    if not positions:
        return None
    pos, token = min(positions, key=lambda x: x[0])
    start = max(0, pos - 45)
    end = min(len(text), pos + len(token) + 75)
    snippet = text[start:end]
    if start > 0:
        snippet = "..." + snippet
    if end < len(text):
        snippet += "..."
    return {"field": field, "text": snippet, "tokens": [t for _, t in positions[:6]]}


def _fada_score_item(item: dict, tokens: list[str], search_field: str = "all") -> tuple[int, list[dict]]:
    if not tokens:
        return 0, []
    fields = {
        "question": item.get("question", ""),
        "answer": item.get("answer", ""),
        "legal_basis": " ".join(item.get("legal_basis", [])),
        "note": item.get("note", ""),
        "meta": " ".join([
            item.get("batch", ""),
            item.get("topic", ""),
            item.get("procedure", ""),
            item.get("expert", ""),
            " ".join(item.get("keywords", [])),
        ]),
    }
    selected = fields if search_field == "all" else {search_field: fields.get(search_field, "")}
    weights = {"question": 9, "legal_basis": 8, "note": 7, "meta": 5, "answer": 3}
    score = 0
    snippets = []
    for field, text in selected.items():
        if not text:
            continue
        hits = [token for token in tokens if token.lower() in text.lower()]
        if not hits:
            continue
        score += len(hits) * weights.get(field, 2)
        snippet = _fada_make_snippet(text, hits, field)
        if snippet:
            snippets.append(snippet)
    return score, snippets


def rank_fada_answers(question, scoped, *, plan_tasks, explicit, exhaustive, limit, budget):
    """Balance verified subquestions under one scoring pass for either answer route."""
    tokens = _fada_query_tokens(question)
    task_tokens = []
    if plan_tasks and len(plan_tasks) >= 2 and len(tokens) >= 4:
        groups = [_fada_query_tokens(task) for task in plan_tasks]
        term_uses = Counter(token for group in groups for token in group)
        groups = [[token for token in group if term_uses[token] == 1] for group in groups]
        if sum(bool(group) for group in groups) >= 2:
            interleaved = (token for row in zip_longest(*groups) for token in row if token is not None)
            lead = tokens[:len(tokens) // 2]
            tokens = list(dict.fromkeys([*lead, *interleaved, *tokens]))[:len(tokens)]
            selected_tokens = set(tokens)
            task_tokens = [terms for group in groups if len(terms := selected_tokens.intersection(group)) >= 2]
    scored = []
    for item in scoped:
        score, snippets = _fada_score_item(dict(item), tokens, "all")
        hit_tokens = set()
        for snippet in snippets:
            hit_tokens.update(snippet.get("tokens", []))
        lanes = sum(1 << index for index, terms in enumerate(task_tokens) if len(terms & hit_tokens) >= 2)
        scored.append((score, len(hit_tokens), lanes, item))
    scored.sort(key=lambda row: (-row[0], row[3].get("idx", 0)))
    # 与法答网单独问答一致：明确勾选时放宽，否则要求真正的相关性，
    # 避免把不相关答问塞进组合回答。
    threshold = 1 if explicit else 8
    ranked = [(lanes, item) for score, hits, lanes, item in scored
              if score >= threshold and (explicit or len(tokens) < 3 or hits >= 2)]
    if explicit and (not ranked or exhaustive):
        # A manually scoped comparison may use no word from one of the selected answers.
        ranked = [(lanes, item) for _score, _hits, lanes, item in scored]
        if exhaustive and sum(len(i.get('answer') or '') + len(i.get('question') or '') + 200
                              for i in scoped) <= budget:
            limit = len(scoped)
    chosen = []
    for lane in range(len(task_tokens)):
        bit = 1 << lane
        best = next((index for index, (matches, _) in enumerate(ranked) if matches & bit), None)
        if best is not None and best not in chosen:
            chosen.append(best)
    order = list(dict.fromkeys([*chosen, *range(min(limit, len(ranked)))]))[:limit]
    return [ranked[index][1] for index in order], len(ranked)


def _filter_fada_items(
    items: list[dict],
    q: str = "",
    topic: str = "",
    batch: str = "",
    legal_basis: str = "",
    procedure: str = "",
    expert: str = "",
    ids: str = "",
    search_field: str = "all",
) -> list[dict]:
    id_set = {x.strip() for x in ids.split(",") if x.strip()}
    result = []
    tokens = _fada_query_tokens(q)
    for item in items:
        if id_set and item.get("id") not in id_set:
            continue
        if topic and item.get("topic") != topic:
            continue
        if batch and item.get("batch") != batch:
            continue
        if legal_basis and legal_basis not in item.get("legal_basis", []):
            continue
        if procedure and item.get("procedure") != procedure:
            continue
        if expert and expert not in item.get("expert", ""):
            continue
        item_copy = dict(item)
        score, snippets = _fada_score_item(item_copy, tokens, search_field)
        if tokens and score <= 0:
            continue
        item_copy["_score"] = score
        item_copy["snippets"] = snippets
        result.append(item_copy)
    if tokens:
        result.sort(key=lambda x: (-x.get("_score", 0), x.get("idx", 0)))
    else:
        result.sort(key=lambda x: x.get("idx", 0))
    return result


def _fada_facets(items: list[dict]) -> dict:
    from collections import Counter

    topic_counter = Counter(item.get("topic") or "综合" for item in items)
    batch_counter = Counter(item.get("batch") or "未知批次" for item in items)
    procedure_counter = Counter(item.get("procedure") or "综合研判" for item in items)
    expert_counter = Counter(item.get("expert") for item in items if item.get("expert"))
    legal_counter = Counter()
    for item in items:
        for basis in item.get("legal_basis", []):
            legal_counter[basis] += 1

    def pack(counter, limit=80):
        return [{"name": name, "count": count} for name, count in counter.most_common(limit)]

    return {
        "topics": pack(topic_counter),
        "batches": pack(batch_counter, 120),
        "procedures": pack(procedure_counter),
        "legal_basis": pack(legal_counter, 120),
        "experts": pack(expert_counter, 120),
    }


class FadaCatalog:
    def __init__(self, resource_dir: Path, runtime_dir: Path):
        self.resource_dir = resource_dir
        self.source_path = resource_dir / "fada_wang_search.html"
        self.data_path = runtime_dir / "data" / "fada_wang_data.json"
        self.notes_path = runtime_dir / "data" / "user_notes.json"

    def load_raw_batches(self) -> list[dict]:
        return read_batches(self.data_path, self.source_path)

    def load_public_batches(self) -> list[dict]:
        return with_verified_fada_batches(self.load_raw_batches(), self.source_path)

    def save_raw_batches(self, data: list[dict]) -> None:
        self.data_path.parent.mkdir(parents=True, exist_ok=True)
        self.data_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def load_notes(self) -> dict:
        """加载法答网用户笔记"""
        if self.notes_path.exists():
            try:
                with open(str(self.notes_path), 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception:
                return {}
        return {}

    def save_notes(self, notes: dict):
        """保存法答网用户笔记"""
        self.notes_path.parent.mkdir(parents=True, exist_ok=True)
        with open(str(self.notes_path), 'w', encoding='utf-8') as f:
            json.dump(notes, f, ensure_ascii=False, indent=2)

    def load_note_entries(self) -> list[dict]:
        """将法答网笔记转换为首页“我的笔记”可直接消费的统一结构。"""
        try:
            items = self.load_structured_items(include_notes=True, include_history=True)
        except Exception:
            return []

        entries = []
        for item in items:
            content = (item.get("note") or "").strip()
            if not content:
                continue
            fada_id = item.get("id", "")
            entries.append({
                "id": f"fada:{fada_id}",
                "source_type": "fada",
                "article_id": None,
                "article_title": item.get("question") or "法答网精选答问",
                "source_title": item.get("batch") or "法答网精选答问",
                "content": content,
                "selected_text": item.get("holding") or item.get("summary") or "",
                "created_at": item.get("date") or "",
                "fada_id": fada_id,
            })
        return entries

    def load_structured_items(self, include_notes: bool = False, *, include_history: bool = False) -> list[dict]:
        batches = self.load_public_batches()
        notes = self.load_notes() if include_notes else {}
        items = []
        order = 1
        batch_counters = {}
        for batch_item in batches:
            batch = batch_item.get("title", "")
            topic = _extract_fada_topic(batch)
            for qa in batch_item.get("qa_pairs", []):
                question = _fada_clean_text(qa.get("question", ""))
                answer = _fada_clean_text(qa.get("answer", ""))
                if not question or not answer:
                    continue
                batch_index = batch_counters.get(batch, 0)
                batch_counters[batch] = batch_index + 1
                item_id = _fada_stable_id(batch, _fada_clean_text(qa.get("identity_question") or question))
                previous_question = qa.get("previous_question")
                text = f"{batch}\n{question}\n{answer}"
                legal_basis = _extract_fada_legal_basis(text)
                consulting_court, expert = _extract_fada_people(answer)
                item = {
                    "id": item_id,
                    "idx": order,
                    "batchIndex": batch_index,
                    "batch": batch,
                    "url": batch_item.get("url", ""),
                    "date": batch_item.get("publish_date", "未知日期"),
                    "question": question,
                    "answer": answer,
                    "topic": topic,
                    "summary": _fada_first_sentence(answer, 130),
                    "holding": _extract_fada_holding(answer),
                    "risk": _extract_fada_risk(answer),
                    "legal_basis": legal_basis,
                    "keywords": _extract_fada_keywords(text, legal_basis),
                    "procedure": _extract_fada_procedure(text),
                    "expert": expert,
                    "consulting_court": consulting_court,
                }
                for key in ("source_label", "source_revision", "source_summary"):
                    if key in batch_item:
                        item[key] = batch_item[key]
                legacy_note = ""
                if include_notes:
                    legacy_note = notes.get(f"note-{batch}-{order - 1}") or notes.get(f"note-{batch}-{batch_index}") or ""
                    item["note"] = notes.get(item_id) or ("" if previous_question else legacy_note)
                items.append(item)
                if include_history and previous_question:
                    historical_id = _fada_stable_id(batch, previous_question)
                    history = {
                        "id": historical_id, "question": previous_question, "batch": batch,
                        "date": item["date"], "archived": True,
                    }
                    if include_notes:
                        history["note"] = notes.get(historical_id) or legacy_note
                    items.append(history)
                order += 1
        return items
