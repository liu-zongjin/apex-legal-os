"""Read shipped public answers separately from the recipient's notes and updates."""
from __future__ import annotations
import json
import logging
import re

FADA_27_TITLE = "法答网精选答问（第二十七批）——未成年人司法保护专题"
FADA_27_URL = (
    "https://mp.weixin.qq.com/s?__biz=MzA3MjEwNzYzOQ%3D%3D"
    "&mid=2650840633&idx=1&sn=addc8407f66c4aea84b66b4c6ec27138"
)
FADA_27_MIRROR_URL = "https://smxsxfy.hncourt.gov.cn/public/detail.php?id=2751"
FADA_27_LABEL = "最高人民法院微信公众号"
FADA_27_DATE = "2025-08-28"
FADA_27_REVISION = "spc-2025-08-28"
FADA_27_OLD_Q4 = "问题4：人民法院应当如何开展家庭教育指导，以实现案件办理政治效果、社会效果、法律效果统一？"
FADA_27_OLD_Q5 = "问题5：刑事案件中未成年人心理测评报告的证据属性如何认定？"
_BATCH_FIELDS = ("source_label", "source_revision", "source_summary")
_QUESTION_FIELDS = ("identity_question", "previous_question")
logger = logging.getLogger(__name__)


def is_fada_batch_27(title: str) -> bool:
    return bool(re.search(r"[（(]\s*第\s*(?:二十七|27)\s*批\s*[）)]", title or ""))


def is_stale_fada_batch(batch: dict) -> bool:
    return is_fada_batch_27(batch.get("title", "")) and batch.get("source_revision") != FADA_27_REVISION


def with_verified_fada_batches(batches: list[dict], source_path) -> list[dict]:
    if not any(map(is_stale_fada_batch, batches)):
        return batches
    try:
        bundled = batches_from_page(source_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError, KeyError):
        bundled = []
    corrected = next((batch for batch in bundled if is_fada_batch_27(batch["title"])
                      and batch.get("source_revision") == FADA_27_REVISION), None)
    if not corrected:
        logger.warning("未找到法答网第 27 批核验版本，暂不显示已更正的旧缓存。")
        return [batch for batch in batches if not is_stale_fada_batch(batch)]
    return [
        {**corrected, "title": batch["title"]} if is_stale_fada_batch(batch) else batch
        for batch in batches
    ]


def embedded_answers(page):
    marker = 'const qaData = '
    start = page.find(marker)
    if start < 0:
        raise ValueError('Missing public Fada answer catalog')
    value, _ = json.JSONDecoder().raw_decode(page[start + len(marker):])
    if not isinstance(value, list):
        raise ValueError('Invalid public Fada catalog')
    return value


def batches_from_page(page):
    batches = {}
    for item in embedded_answers(page):
        title = item['batch']
        batch = batches.setdefault(title, {'title': title, 'url': item.get('url', ''),
            'publish_date': item.get('date', ''), 'qa_pairs': [],
            **{key: item[key] for key in _BATCH_FIELDS if key in item}})
        # Never export local notes, case links or any other record fields.
        batch['qa_pairs'].append({'question': item['question'], 'answer': item['answer'],
                                  **{key: item[key] for key in _QUESTION_FIELDS if key in item}})
    return list(batches.values())


def read_batches(data_path, source_path):
    if data_path.is_file():
        data = json.loads(data_path.read_text(encoding='utf-8'))
        return data if isinstance(data, list) else []
    if source_path.is_file():
        return batches_from_page(source_path.read_text(encoding='utf-8'))
    return []


def fada_page_answers(batches: list[dict]) -> list[dict]:
    return [{'batch': batch.get('title', ''), 'url': batch.get('url', ''),
             'date': batch.get('publish_date', ''), 'question': qa.get('question', ''),
             'answer': qa.get('answer', ''),
             **{key: batch[key] for key in _BATCH_FIELDS if key in batch},
             **{key: qa[key] for key in _QUESTION_FIELDS if key in qa}}
            for batch in batches for qa in batch.get('qa_pairs', [])]


def render_page(page, batches):
    marker = 'const qaData = '
    start = page.find(marker)
    if start < 0:
        raise ValueError('Missing public Fada answer catalog')
    start += len(marker)
    _, length = json.JSONDecoder().raw_decode(page[start:])
    value = json.dumps(fada_page_answers(batches), ensure_ascii=False).replace('<', '\\u003c')
    return page[:start] + value + page[start + length:]
