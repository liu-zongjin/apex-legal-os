"""Adapt authorized replies to workbench records and the existing artifact writers."""
from __future__ import annotations

import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from fastapi import HTTPException, Response

from . import case_timeline
from .case_workflows import CaseWorkflowService, LABELS, STATEMENT_LABELS, public_job
from .citation_locations import display_locator
from .evidence_planning import gaps, normalize_entries
from .task_case_evidence import claim_gap, mark_page_read, verify_references

NOTICE = "智能体整理。仅标明逐字匹配的引句已核对原文，事实和证明力仍需复核。"
EVENTS = ('timeline_events:[{date_text:原日期或空串,actors:主体,description:事件及必要限定,'
          'category:事件类别,party:材料来自我方或对方或待确认,evidence:[出处]}]。'
          '同一事件按材料分别列示，日期不补全，单方主张写明主张人，矛盾及日期疑点写进事件。'
          '类别：' + '、'.join(sorted(case_timeline.CATEGORIES)) + '。')
FACTS = ('results:[{claim:文书原句,document_locator:文书位置,statement_type:fact或legal或request或opinion,'
         'status:supported或contradicted或not_found或inference,reason:理由及修改建议,evidence:[出处]}]。'
         '按原句顺序列全，缺证据留空数组，法律观点、请求、推测用 inference。')
GUIDES = {
    'timeline': EVENTS,
    'material_analysis': ('analysis_goal:分析目标,analysis_items:[{type:statement或issue或conflict或gap,'
                          'title:要点,analysis:分析,follow_up:核对建议,evidence:[出处]}]。'
                          '分别列出材料陈述、争点、矛盾和补证建议。另可附' + EVENTS),
    'fact_check': FACTS,
    'evidence_book': FACTS + ('另交 plan_entries:[{title:证据名称,summary:客观摘要,purpose:具体证明内容,'
                              'origin:来源,group:分组,claim_ids:["1"],materials:[{path:文件名,pages:原件页码范围}]}]。'
                              '按文书顺序，claim_ids 引用 results 从1开始的序号，未关联的待证事项保留在 results。'),
    'knowledge_match': ('knowledge_topics:[{question:研究问题}],knowledge_recommendations:[{title:文章标题,'
                        'topic_ids:["1"],types:["support"],reason:在本案中的用途,limits:适用边界,'
                        'article_evidence:[出处],case_evidence:[出处]}]。topic_ids 引用问题从1开始的序号，'
                        'types 取 support、risk、procedure、background。只用实际检索到的知识库文章，无命中交空数组。'),
}


def instruction(kind):
    if kind == 'case_research':
        from .research_routes import BRIEF_FORMAT
        return '按用户要求保留事实、主张、争议及各自出处，未知事项列为待核。6000 字内。' + BRIEF_FORMAT
    return ('由 Stella 按案件中台原生模板排版并生成文件。只在 stella_submit_task 的 result 字符串中交回一个 JSON 对象，'
            '键和文本均用双引号，不另制文件或附 Markdown。字段为 ' + GUIDES[kind] +
            ' 出处为 {path:材料文件名或文章标题,locator:页码或条款,quote:逐字短引}，不交本机路径。'
            '对 case_materials 的原件须同时填写 file_id（本任务原件编号）和 page（PDF物理页，从1开始；其他正文填1），'
            '按实际调阅的原页分别引用，保留主体、条件、数额和否定词。文章、附件不用原件编号。'
            '用户要求决定分析内容。无法完成时用 error 具体说明缺少的材料。')


def _require(ok, message):
    if not ok:
        raise HTTPException(422, message)


def _text(row, key, limit=2000, required=False):
    value = row.get(key, '')
    _require(isinstance(value, str) and len(value) <= limit and not re.search(
        r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]', value),
        f'{key} 应为不超过 {limit} 字的有效文字。')
    value = value.strip()
    _require(value or not required, f'请填写 {key}。')
    return value


def _rows(data, name, limit, required=False):
    rows = data.get(name, [])
    _require(isinstance(rows, list) and len(rows) <= limit and (rows or not required)
             and all(isinstance(r, dict) for r in rows), f'请检查 {name} 数组，最多 {limit} 项。')
    return rows


def _name(row):
    name = _text(row, 'path', 500, True).replace('\\', '/').split('/')[-1]
    _require(name and name not in ('.', '..'), '请填写出处名称。')
    return name


def _refs(row, field='evidence'):
    refs = []
    for ref in _rows(row, field, 12):
        name = '' if 'file_id' in ref and 'path' not in ref and field != 'article_evidence' else _name(ref)
        clean = dict(path=name, locator=display_locator(name, _text(ref, 'locator', 200)),
                     quote=_text(ref, 'quote', 1200, True), verified=False)
        if field != 'article_evidence':
            for key in ('file_id', 'page'):
                if key in ref:
                    value = ref[key]
                    clean[key] = value if type(value) is int and 0 < value <= 999999 else 0
            if 'version' in ref:
                version = ref['version']
                clean['version'] = version if isinstance(version, str) and re.fullmatch('[a-f0-9]{64}', version) else ''
        refs.append(clean)
    return refs


def check_claim(task, get_db, claim, evidence):
    """On-demand, read-only preflight with the same evidence checks as submission."""
    claim = _text({'claim': claim}, 'claim', 4000, True)
    refs = _refs({'evidence': evidence})
    contexts = verify_references(task, get_db, refs)
    gap = claim_gap(claim, refs, contexts)
    return dict(status='inference' if gap else 'supported', evidence=refs,
                reason=gap or '引文逐字命中，未检出明确冲突。事实和证明力仍需复核。')


def _ids(row, key, allowed, required=False):
    ids = row.get(key, [])
    _require(isinstance(ids, list) and len(ids) <= 80 and (ids or not required)
             and all(type(i) in (str, int) and str(i) in allowed for i in ids), f'请检查 {key} 的关联编号。')
    return list(dict.fromkeys(map(str, ids)))


def _events(data, required):
    events = []
    for i, row in enumerate(_rows(data, 'timeline_events', case_timeline.MAX_EVENTS, required), 1):
        fields = dict(date_text=_text(row, 'date_text', 100), actors=_text(row, 'actors', 300),
                      description=_text(row, 'description', 1200, True))
        category = _text(row, 'category', 60)
        party = _text(row, 'party', 80) or '待确认'
        refs = _refs(row)
        for ref in refs:
            ref['party'] = party
        events.append(dict(id=f'event-{i:03}', **fields, original=fields, party=party, topic=_text(row, 'topic', 200),
                           category=category if category in case_timeline.CATEGORIES else '其他',
                           evidence=refs, requires_review=True, review_status='pending', review_note='',
                           **case_timeline.date_bounds(fields['date_text'])))
    return case_timeline.ordered(events)


def _facts(data):
    results = []
    for i, row in enumerate(_rows(data, 'results', 500, True), 1):
        claim = _text(row, 'claim', 4000, True)
        kind = _text(row, 'statement_type', 24) or 'fact'
        status = _text(row, 'status', 24) or 'inference'
        _require(status in LABELS and kind in STATEMENT_LABELS, '请检查事项类型和初核分类。')
        refs, reason = _refs(row), _text(row, 'reason', 3000, True)
        if kind != 'fact':
            status = 'inference'
        results.append(dict(id=str(i), claim=claim, document_locator=_text(row, 'document_locator', 200),
                            statement_type=kind, status=status, reason=reason, evidence=refs,
                            review_status='pending', review_note=''))
    return results


def _knowledge(data, job):
    from .case_knowledge import TYPES
    _require('knowledge_recommendations' in data, '请提供 knowledge_recommendations 数组。')
    topics = [dict(id=str(i), question=_text(t, 'question', 1000, True), evidence=[])
              for i, t in enumerate(_rows(data, 'knowledge_topics', 48, True), 1)]
    items = []
    for i, row in enumerate(_rows(data, 'knowledge_recommendations', 100), 1):
        items.append(dict(article_id=-i, title=_text(row, 'title', 500, True),
                          topic_ids=_ids(row, 'topic_ids', {t['id'] for t in topics}, True),
                          types=_ids(row, 'types', TYPES, True), reason=_text(row, 'reason', 3000, True),
                          limits=_text(row, 'limits'), article_evidence=_refs(row, 'article_evidence'),
                          case_evidence=_refs(row, 'case_evidence')))
    job.update(knowledge_topics=topics, knowledge_recommendations=items,
               knowledge_question_only=not any(r['case_evidence'] for r in items),
               knowledge_coverage=dict(limitation=NOTICE))


def _flag_for_review(row, note):
    """Keep the submitted opinion available without treating it as a verified finding."""
    if row.get('status') in ('supported', 'contradicted'):
        row.update(agent_status=row['status'], agent_reason=row['reason'], verification_note=note,
                   status='inference', reason=f"{note}\n智能体原意见（待核）\n{row['reason']}")
    elif row.get('type') == 'statement':
        row.update(agent_title=row['title'], agent_analysis=row['analysis'], verification_note=note,
                   type='gap', title='材料依据待核',
                   analysis=f"{note}\n智能体原意见（待核）\n{row['title']}\n{row['analysis']}")
    elif 'description' in row:
        row.update(verification_note=note, requires_review=True)


def checked_output(kind, text, *, task=None, get_db=None):
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        raise HTTPException(422, '请按本任务的原生格式交回 JSON 对象，勿附 Markdown。') from None
    _require(isinstance(data, dict), '请交回 JSON 对象。')
    job = dict(kind=kind, status='completed', revision=1, agent_preview=True, draft='',
               sources=[], coverage=dict(method=NOTICE), claims=[], results=[])
    if kind in ('timeline', 'material_analysis'):
        job['timeline_events'] = _events(data, kind == 'timeline')
        if kind == 'material_analysis':
            items = []
            for row in _rows(data, 'analysis_items', 300, True):
                category = _text(row, 'type', 20)
                _require(category in ('statement', 'issue', 'conflict', 'gap'), '请检查材料分析的 type。')
                items.append(dict(type=category, title=_text(row, 'title', 300, True),
                                  analysis=_text(row, 'analysis', 5000, True),
                                  follow_up=_text(row, 'follow_up'), evidence=_refs(row)))
            job.update(analysis_goal=_text(data, 'analysis_goal') or '综合分析', analysis_items=items)
    elif kind in ('fact_check', 'evidence_book'):
        job['results'] = _facts(data)
        job['claims'] = [{k: row[k] for k in ('id','claim','document_locator')} for row in job['results']]
        if kind == 'evidence_book':
            entries = []
            for row in _rows(data, 'plan_entries', 80, True):
                entry = {k:_text(row, k, limit, k == 'title') for k, limit in
                         [('title',200), ('purpose',2000), ('summary',3000), ('origin',600), ('group',200)]}
                entry['materials'] = [dict(path=_name(m), pages=_text(m, 'pages', 200))
                                      for m in _rows(row, 'materials', 40, True)]
                entry['claim_ids'] = _ids(row, 'claim_ids', {c['id'] for c in job['claims']})
                entries.append(entry)
            materials = [m for e in entries for m in e['materials']]
            job['plan_entries'] = normalize_entries(entries, materials, job['claims'])
    elif kind == 'knowledge_match':
        _knowledge(data, job)
    else:
        raise HTTPException(422, '请检查案件任务类型。')
    rows = job['results'] + job.get('timeline_events', []) + job.get('analysis_items', [])
    refs = [ref for row in rows for ref in row['evidence']]
    refs.extend(r for item in job.get('knowledge_recommendations',[]) for r in item['case_evidence'])
    contexts = verify_references(task or {}, get_db, refs)
    for row in job['results']:
        if row['status'] in ('supported', 'contradicted'):
            gap = claim_gap(row['claim'], row['evidence'], contexts, check_support=row['status'] == 'supported')
            if gap:
                _flag_for_review(row, gap)
    for row in job.get('timeline_events', []):
        gap = claim_gap(row['description'], row['evidence'], contexts)
        if not gap and row['date_text'] and not any(row['date_text'] in r['quote'] for r in row['evidence'] if r['verified']):
            gap = '所列日期未见于已核对的引文，请核对原件。'
        if gap:
            _flag_for_review(row, gap)
    for row in job.get('analysis_items', []):
        if row['type'] == 'statement':
            gap = claim_gap(row['title'] + '。' + row['analysis'], row['evidence'], contexts)
            if gap:
                _flag_for_review(row, gap)
    if kind == 'timeline':
        job = public_job(job)
    if kind == 'evidence_book':
        job['gaps'] = gaps(job['results'], job['plan_entries'])
    names = [ref['path'] for ref in refs if ref['path']]
    names.extend(m['path'] for entry in job.get('plan_entries', []) for m in entry['materials'])
    job['sources'] = [dict(path=name) for name in dict.fromkeys(names)]
    return job


def copy_text(job):
    """Plain text for copy, history search and continuation. Files use the native writers below."""
    lines = [NOTICE]
    for row in job.get('analysis_items', []) + job.get('timeline_events', []) + job['results']:
        lines.append(' · '.join(row[k] for k in ('date_text','actors','description','title','analysis','follow_up',
                                                  'document_locator','claim','reason') if row.get(k)))
        if 'description' in row and row.get('verification_note'):
            lines.append(row['verification_note'])
        for ref in row['evidence']:
            note = ref.get('verification_note')
            lines.append(' · '.join(filter(None, [ref['path'], ref['locator'], ref['quote'],
                                                   note if note != row.get('verification_note') else ''])))
    for entry in job.get('plan_entries', []):
        lines.append(' · '.join([entry['title'], entry['summary'], entry['purpose']]))
        lines.extend(m['path'] + ' ' + m['pages'] for m in entry['materials'])
    lines.extend(t['question'] for t in job.get('knowledge_topics', []))
    for row in job.get('knowledge_recommendations', []):
        lines.extend([row['title'], row['reason'], row['limits']])
        lines.extend(' · '.join([ref['path'], ref['locator'], ref['quote']])
                     for ref in row['article_evidence'] + row['case_evidence'])
    return '\n'.join(filter(None, lines))


FILES = {
    'timeline': ('事实经过表.docx','事实经过表.xlsx','事实时间轴.pdf','事实时间轴.svg','事实经过.md','时间轴核验底稿.json'),
    'fact_check': ('事实核对报告.docx','事实核对表.xlsx','事实核对报告.md','核验底稿.json'),
    'material_analysis': ('材料分析草稿.docx','材料分析草稿.md','材料分析来源.json'),
    'knowledge_match': ('案件关联知识报告.docx','案件关联知识核验底稿.json'),
    'evidence_book': ('证据目录.docx','证据目录.xlsx','文书与证据对应表.md','证据编排草案.json'),
}


def present(view):
    if view.get('case_output'):
        view['case_files'] = FILES[view['workflow']]
    return view


def export(task, fmt, options=None):
    from . import case_knowledge, material_analysis
    from .timeline_presentation import options as timeline_options
    kind = task['workflow']
    job = dict(task['case_output'], case_id=(task.get('case') or {}).get('case_id'))
    if fmt == 'preview' and kind == 'timeline':
        name = '预览.pdf'
    else:
        name = next((n for n in FILES[kind] if n.endswith('.' + fmt)), None) if isinstance(fmt, str) else None
    _require(name, '请选择该成果支持的文件格式。')
    with TemporaryDirectory(prefix='stella-case-output-') as directory:
        folder = Path(directory)
        if kind == 'timeline':
            from .case_workflows import timeline_selected_events
            from .timeline_presentation import fishbone_pdf, svg
            opts = {} if options is None else options
            _require(isinstance(opts, dict), '请检查导出选项。')
            style, include = opts.get('style','axis'), opts.get('include_evidence',True)
            _require(type(include) is bool, '请选择是否附原文。')
            headers = {'Cache-Control':'no-store', 'X-Content-Type-Options':'nosniff'}
            if style == 'dual':
                import fitz
                orientation = opts.get('orientation', 'landscape')
                _require(fmt in ('pdf','preview') and orientation in ('portrait','landscape'), '双侧时间轴仅支持 PDF。')
                events = timeline_selected_events(job['timeline_events'], opts.get('filter','all'),
                                                  opts.get('party',''), opts.get('category',''), {})
                _require(events, '没有可导出的事件。')
                fishbone_pdf(events, {}, folder/name, include_evidence=include, orientation=orientation)
                if fmt == 'preview':
                    page = opts.get('page', 1)
                    with fitz.open(folder/name, filetype='pdf') as doc:
                        _require(type(page) is int and 1 <= page <= len(doc), '请选择有效页码。')
                        headers['X-Timeline-Pages'] = str(len(doc))
                        return Response(doc[page-1].get_pixmap(matrix=fitz.Matrix(1.5,1.5), alpha=False).tobytes('png'),
                                        media_type='image/png', headers=headers)
            else:
                try:
                    job['export_options'] = timeline_options(dict(style=style,include_evidence=include))
                    if fmt == 'preview':
                        headers['Content-Security-Policy'] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
                        return Response(svg(job['timeline_events'], job['export_options'], preview=True),
                                        media_type='image/svg+xml', headers=headers)
                    case_timeline.artifacts(job, folder, formats={fmt})
                except ValueError as exc:
                    raise HTTPException(422, str(exc)) from None
        elif kind == 'material_analysis':
            material_analysis.build_artifacts(job, folder)
        elif kind == 'fact_check':
            CaseWorkflowService.fact_artifacts(job, folder)
        elif kind == 'knowledge_match':
            case_knowledge.build_report(job, folder)
        elif kind == 'evidence_book':
            if fmt in ('json', 'md'):
                CaseWorkflowService.plan_artifacts(job, folder)
            else:
                mapping = [dict(entry, number=i, start='', end='', sha256='',
                                path='、'.join(m['path'] for m in entry['materials']),
                                pages='、'.join(m['pages'] or '待核' for m in entry['materials']))
                           for i, entry in enumerate(job['plan_entries'], 1)]
                CaseWorkflowService.evidence_catalog(job, mapping, folder)
        from mimetypes import guess_type
        return Response((folder / name).read_bytes(), media_type=guess_type(name)[0] or 'application/octet-stream',
                        headers={'Cache-Control':'no-store', 'X-Content-Type-Options':'nosniff'})


def source_bindings(task):
    """Remember only selected files actually cited, never a path proposed by the agent."""
    from .case_visualization import _review_digest
    scope = task.get('materials')
    if not scope or getattr(scope, 'case_id', None) == 0:
        return
    names = {item['path'] for item in task.get('case_output', {}).get('sources', [])}
    if task.get('diagram_templates') is not None and not task.get('recommend_templates'):
        names.update(ref['path'] for item in json.loads(task['result'])['diagrams']
                     for ref in item.get('document', {}).get('sources', []))
    links = {}
    folders = getattr(scope, 'folders', {})
    for item in scope.entries.values():
        name = Path(item.relative).name
        if name in names:
            # A local attachment must never open a same-named case file.
            if name in links or name in task.get('names', []) or item.relative.partition('/')[0] in folders:
                links[name] = None
            else:
                links[name] = dict(path=item.relative, version=_review_digest([item.relative,item.version]))
    task['case_links'] = {key: value for key, value in links.items() if value}


def record_id(key, archived=False):
    from .workbuddy_activity import _digest
    return (key if archived else _digest(key))[:32]


def native_record(task, agent, service=None, commit=False, diagram_id=None):
    """Translate an authorized reply. Only a user write promotes it to a normal case record."""
    from copy import deepcopy
    from .case_visualization import _review_digest, _stat_version
    from .workbuddy_activity import _digest
    case_id = (task.get('case') or {}).get('case_id',0)
    key = record_id(task['id'], task.get('archived'))
    props = dict(generated_by=agent, created_at=task['created_at'], revision=1)
    if task['workflow'] == 'case_research':
        return dict(id=key, draft=task['result'], **props)
    diagrams = task['workflow'] == 'case_visualization'
    if diagrams:
        if not task['result'].startswith('{"format":"stella-visualization-v1",'):
            return {}
        if not case_id:
            from .case_visualization import _brief_templates
            props['templates'] = _brief_templates()
        payload = json.loads(task['result'])
        if 'recommendations' in payload:
            return dict(diagrams=[], recommendations=payload['recommendations'], warnings=[], **props)
        rows = payload['diagrams']
        docs = [dict(id=_digest(key + item['template_id'])[:32], template_id=item['template_id'],
                     document=item['document'], updated_at=task['created_at'], generated_by=agent,
                     created_at=task['created_at'], revision=1)
                for item in rows if item.get('document')]
        refs = [ref for doc in docs for ref in doc['document']['sources']]
        for ref in refs:
            ref.update(verified=False, locator=ref['locator'] or '位置待核')
    else:
        output = present(task).get('case_output')
        if not output:
            return {}
        job = dict(deepcopy(output), id=key, case_id=case_id, versions=[], artifacts=[], steps=[],
                   updated_at=task['created_at'], message='已交付', **props)
        if job['kind'] == 'evidence_book':
            job['kind'] = 'evidence_plan'
        refs = [ref for row in job['results'] + job.get('timeline_events', []) + job.get('analysis_items', [])
                for ref in row['evidence']]
        refs.extend(ref for row in job.get('knowledge_recommendations', []) for ref in row['case_evidence'])
        for i, ref in enumerate(refs):
            ref.update(id=f'quote-{i+1}', chunk_index=i)
    links = {}
    if service and (task.get('case_links') or task.get('case_versions')):
        try:
            root = service.root(case_id)
        except HTTPException:
            if commit:
                raise
            root = None
        candidates = list(task.get('case_links',{}).items())
        versions = task.get('case_versions',{})
        if versions:
            with service.get_db() as conn:
                if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='case_manager_local_file_index'").fetchone():
                    for name, relative in conn.execute('SELECT display_name,relative_path FROM case_manager_local_file_index WHERE case_id=?',(case_id,)):
                        if name in versions:
                            candidates.append((name,dict(path=relative,version=versions[name])))
        for name, item in candidates:
            if not root:
                break
            try:
                path, relative = service._source_path(root, item['path'])
                stat = path.stat()
                if (relative.parts[0] != service.output_name(root) and path.is_file()
                        and _review_digest([relative.as_posix(),_stat_version(stat)]) == item['version']):
                    links[name] = dict(path=relative.as_posix(), bound=True, modified_ns=str(stat.st_mtime_ns),
                                       version=item['version'])
            except (HTTPException, OSError):
                continue
    stale = '原件已变化或当前无法核对所引版本，请重新复核。'
    for ref in refs:
        link = links.get(ref['path'])
        if ref.get('verified') and case_id and (not link or ref.get('version') != link['version']):
            ref.update(verified=False, verification_note=stale)
        if link:
            ref.update(link)
    if diagrams:
        if commit:
            doc = next((d for d in docs if d['id'] == diagram_id), None)
            _require(doc, '请选择本次生成的图稿。')
            _save_diagram(service, case_id, doc)
        return dict(diagrams=docs, warnings=[item['reason'] for item in rows if 'reason' in item], **props)
    for row in job['results'] + job.get('timeline_events', []) + job.get('analysis_items', []):
        if any(ref.get('verification_note') == stale for ref in row['evidence']):
            _flag_for_review(row, stale)
        elif not row.get('verification_note') and not any(ref.get('verified') for ref in row['evidence']):
            _flag_for_review(row, '旧版引句尚未核对原件，请复核。')
    if job['kind']=='knowledge_match' and service and task.get('can_match_articles'):
        from .case_knowledge import match_cited_articles
        match_cited_articles(service, job['knowledge_recommendations'])
    for entry in job.get('plan_entries', []):
        for item in entry['materials']:
            item.update(links.get(item['path'], {}))
    if job['kind'] == 'evidence_plan':
        job['gaps'] = gaps(job['results'], job['plan_entries'])
    job['source_count'] = len(job['sources'])
    job['sources'] = [links[item['path']] for item in job['sources'] if item['path'] in links]
    if commit:
        return _save_job(service, job, refs)
    job['artifacts'] = [dict(name=name) for name in task['case_files']]
    return job


def material_preview(service, job, body):
    """Use the native converter and page renderer without publishing a case task."""
    from .case_workflows import case_folder_lock, render_material_page
    material = body.get('material')
    item = next((m for m in job.get('sources',[]) if m.get('bound') and m['path']==material),None)
    if not item or not service:
        raise HTTPException(409, '请检查原件是否变化或仍在授权范围内。')
    page = body.get('page')
    _require(page is None or type(page) is int, '请检查原件页码。')
    rows = job['results'] + job.get('timeline_events',[]) + job.get('analysis_items',[])
    ref = next((ref for row in rows for ref in row['evidence']
                if ref['id']==body.get('quote_id') and ref['path']==material),{})
    with TemporaryDirectory(prefix='stella-citation-') as temp:
        with service.build_lock, case_folder_lock:
            root = service.root(job['case_id'])
            original, source = service.source(root, material)
            if str(original.stat().st_mtime_ns) != item['modified_ns']:
                raise HTTPException(409, '请重新核对已变化的原件。')
            pdf, count = service._material_pdf_locked(root, job['id'], source, original, staging=Path(temp))
        if page is None:
            return dict(pages=count, page_basis='Word转换后PDF页码' if original.suffix.lower() in ('.doc','.docx') else '原件物理页码')
        return render_material_page(pdf,count,page,ref,body.get('locate') is True)


def _save_diagram(service, case_id, doc):
    from .case_visualization import CaseVisualizationService, _validate_saved_sources
    from .case_workflows import case_folder_lock
    diagrams = CaseVisualizationService(service)
    with service.lock, case_folder_lock:
        location = diagrams.root(case_id, writable=True)
        if any(row['id'] == doc['id'] for row in diagrams.read(case_id,location[0])):
            return
        try:
            _validate_saved_sources(doc['document']['sources'])
        except ValueError:
            raise HTTPException(422, '请核对图稿的材料名称和出处。') from None
        diagrams.write(case_id,location,drafts=[doc])


def _save_job(service, job, refs):
    from .case_workflows import case_folder_lock, _atomic_json, digest, stamp
    from . import case_knowledge, material_analysis
    import shutil
    with service.lock, case_folder_lock:
        root = service.root(job['case_id'],writable=True)
        directory = service.directory(root,job['id'])
        if (directory/'task.json').exists():
            return public_job(service.load(job['case_id'],job['id'])[1])
        if directory.exists():
            raise HTTPException(409, '已有同名目录，请检查案件文件夹。')
        from .case_visualization import _review_digest, _stat_version
        sources = []
        for item in job['sources']:
            if item.get('bound'):
                path, source = service.source(root, item['path'])
                if _review_digest([item['path'], _stat_version(path.stat())]) != item['version']:
                    raise HTTPException(409, '原件已变化，请重新核对后保存。')
                sources.append(source)
        job['sources'] = sources
        hashes = {item['path']:item['sha256'] for item in job['sources']}
        for ref in refs:
            if ref.get('bound'):
                ref['sha256'] = hashes[ref['path']]
        if job['kind'] == 'evidence_plan':
            job['plan_materials'] = [dict(path=m['path']) for row in job['plan_entries'] for m in row['materials']]
        writers = dict(timeline=case_timeline.artifacts, fact_check=service.fact_artifacts,
                       evidence_plan=service.plan_artifacts, knowledge_match=case_knowledge.build_report,
                       material_analysis=material_analysis.build_artifacts)
        directory = service.directory(root,job['id'],create=True)
        try:
            cache = directory/'parsed-sources.json'
            _atomic_json(cache,dict(sources=[]))
            job['parsed_sha256'] = digest(cache)
            folder = directory/'v1'
            folder.mkdir()
            writers[job['kind']](job,folder)
            # Existing toolbar links use artifact indices. Preserve the order the
            # user saw before the first save, even for Chinese file names.
            names = FILES['evidence_book' if job['kind']=='evidence_plan' else job['kind']]
            order = {name:i for i,name in enumerate(names)}
            files = sorted(folder.iterdir(), key=lambda p: (order.get(p.name,len(order)),p.name))
            job['artifacts'] = [dict(name=p.name, path=p.relative_to(directory).as_posix(),sha256=digest(p))
                                for p in files]
            job['versions'].append(dict(revision=1,artifacts=job['artifacts'],at=stamp()))
            if service.root(job['case_id']) != root:
                raise HTTPException(409, '案件文件夹绑定已变化。')
            for item in job['sources']:
                service.source(root,item['path'],item['sha256'])
            service.save(root,job)
        except Exception:
            shutil.rmtree(directory,ignore_errors=True)
            raise
    return public_job(job)
