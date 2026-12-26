"""Native diagram data for agent replies. No access to the case folder or native draft store."""
from __future__ import annotations

import json

from fastapi import HTTPException

from . import case_visualization as cv


def selection(ids):
    ids = cv._array(ids, cv.MAX_BATCH, "请按画布的数量限制选择模板。")
    if any(not isinstance(key, str) or key not in cv.TEMPLATE_BY_ID for key in ids) or len(set(ids)) != len(ids):
        raise HTTPException(422, "请重新选择图稿模板。")
    return ids


def instruction(ids, recommend=False):
    if recommend:
        return ('按材料推荐适合的图稿模板，按相关性从高到低排序，最多六种。仅在 stella_submit_task 的 result 字符串内交回 '
                '{"recommendations":[{"template_id":"模板id","reason":"说明值得画的内容和用途，限220字"}]}。\n'
                + '\n'.join(f"{t['id']} | {t['name']} | {t['description']}" for t in cv.TEMPLATES))
    templates = [cv.TEMPLATE_BY_ID[key] for key in ids] if ids else cv.TEMPLATES
    layouts = {item['layout'] for item in templates}
    parts = [
        '交付可由 Stella 原生画布显示的诉讼图稿。每图只回答模板指定的读者问题。'
        '图面简洁，主体、关系、方向和必要限定清晰。长案号、地址、账号、程序细节仅在回答该问题必需时入图。'
        '出处和待核事项分别放在 sources 和 warnings。无需 Markdown、Mermaid、字符画或另附报告。',
        '在 stella_submit_task 的 result 字符串内交回 JSON {"diagrams":[{"template_id":"模板id","document":图稿}]}。'
        '图稿含 title,subtitle?,layout,sources?,warnings?:[短句] 及下列对应版式字段。'
        '材料确实不足的模板交 document:null 和同级 reason，说明具体缺口。',
        '所选模板各交一份。' if ids else '按用户目标自选最合适的一种模板。',
        '模板（id | 名称 | layout | 目标）：',
        *(f"{t['id']} | {t['name']} | {t['layout']} | {t['description']}" for t in templates),
        'id 用英文字母、数字、下划线或短横线。sources:[{id,path:材料名称,locator:页码或条款等位置,quote:原文短引}]。'
        'source_ids 关联相应出处。准确保留否定、金额、日期精度和立场。status 使用 claimed（单方主张）、'
        'disputed（争议）或 uncertain（待核）；不得把主张画成认定事实。',
    ]
    if layouts - cv.LAYOUT_TABLES:
        parts.append(cv.NODE_SCHEMA)
    if layouts - cv.LAYOUT_TABLES - cv.LAYOUT_TIME:
        parts.append(cv.EDGE_SCHEMA + cv.EDGE_GUIDANCE)
    if layouts & cv.LAYOUT_TIME:
        parts.append('timeline、periods 仅含 nodes，不含连线。')
    if layouts & cv.LAYOUT_TABLES:
        parts.append(cv.TABLE_SCHEMA)
    if ids:
        parts.extend(f'{key}：{guide}' for key, guide in cv.LAYOUT_GUIDANCE.items() if key in layouts)
        parts.extend(cv.TEMPLATE_GUIDANCE[key] for key in ids if key in cv.TEMPLATE_GUIDANCE)
        if cv.PILOT_CELL_TEMPLATES.intersection(ids):
            parts.append(cv.CELL_GUIDANCE)
    else:
        parts.append('关系图用主体及必要标的作节点，角色写在 detail，主体间的直接关系写在连线上。')
    return '\n'.join(parts)


def _document(raw, template):
    raw = cv._parse_object(raw)
    sources = []
    seen = set()
    for value in cv._array(raw.get('sources', []), cv.MAX_EXCERPTS, '图稿出处过多'):
        source = cv._parse_object(value)
        key = cv._id(source.get('id'))
        if key in seen:
            raise HTTPException(422, '图稿出处编号重复')
        seen.add(key)
        # These are display-only citations, never paths for opening a file.
        name = cv._text(source.get('path'), 500, True).replace('\\', '/').split('/')[-1]
        sources.append(dict(id=key, path=name, locator=cv._text(source.get('locator', ''), 160),
                            quote=cv._text(source.get('quote'), 600, True)))
    for kind in cv.SEMANTIC:
        for value in cv._array(raw.get(cv.COLLECTIONS[kind], []), cv.LIMITS[kind], '图元数量超出限制'):
            element = cv._parse_object(value)
            cv._normalize_ai_display(element, kind)
            element.pop('x', None)
            element.pop('y', None)
            element.pop('reported_status', None)
            # Agent quotes have no version-checked native excerpt. Never imply verification.
            if element.get('status') not in ('claimed', 'disputed'):
                element['status'] = 'uncertain'
    doc = cv._layout_document(raw, template['layout'], sources, cell_pilot=template['id'] in cv.PILOT_CELL_TEMPLATES)
    if not (doc['rows'] or doc['nodes']):
        raise HTTPException(422, '图稿缺少图元或表格行')
    if template['id'] == 'party-relationships' and not any(
            e['from'] != e['to'] and e['label'] for e in doc['edges']):
        raise HTTPException(422, '当事人及法律关系图需要有具体关系的主体连线')
    return doc


def checked_result(text, ids, recommend=False):
    try:
        payload = json.loads(text)
    except (ValueError, RecursionError):
        raise HTTPException(422, '请按要求交回 recommendations JSON 字符串。' if recommend else '请按模板交回 diagrams JSON 字符串，勿附 Markdown 或其他正文。') from None
    if recommend:
        rows = cv._array(cv._parse_object(payload).get('recommendations'),cv.MAX_BATCH,'请交回模板建议。')
        items = [dict(template_id=cv._id(cv._parse_object(row).get('template_id')),
                      reason=cv._text(row.get('reason'),220,True)) for row in rows]
        if not selection([item['template_id'] for item in items]):
            raise HTTPException(422,'请至少推荐一种可用模板。')
        return json.dumps(dict(format='stella-visualization-v1', recommendations=items),
                          ensure_ascii=False,separators=(',',':'))
    items = cv._array(cv._parse_object(payload).get('diagrams'), cv.MAX_BATCH, '请交回 diagrams 数组。')
    results = {}
    for value in items:
        item = cv._parse_object(value)
        key = cv._id(item.get('template_id'))
        if key not in (ids or cv.TEMPLATE_BY_ID) or key in results:
            raise HTTPException(422, '图稿模板与选择不符或重复。')
        template = cv.TEMPLATE_BY_ID[key]
        entry = results[key] = dict(template_id=key, name=template['name'])
        if item.get('document') is None:
            entry['reason'] = cv._text(item.get('reason'), 320, True)
        else:
            entry['document'] = _document(item['document'], template)
    if len(results) != (len(ids) or 1):
        raise HTTPException(422, '请按所选模板各交一份图稿，自动选模时交一份。')
    return json.dumps(dict(format='stella-visualization-v1', diagrams=[results[key] for key in ids or results]),
                      ensure_ascii=False, separators=(',', ':'))
