"""Pre-case material selection and AI suggestions; no case or party writes."""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from pathlib import Path

from fastapi import HTTPException, Request

from .case_automation import validate_case_folder
from .case_files import (_answer_complete_files, _located_chunks, _parse_ai_file,
                         _plain_text, _resolve_inside, _run_in_thread, SUPPORTED_AI_SUFFIXES)
from .ai_config import effective_purpose_model
from .ai_capabilities import document_model, resolve_image_input
from .file_vision import VISUAL_SUFFIXES, profile as visual_profile
from .platform_files import has_picker, run as run_desktop
from .case_stages import normalize_stage
from .cause_catalog import _cause_from_document_roles, material_cause_label
from .intake_materials import MATERIAL_GUIDE, contract_cause_hint, document_number, separate_intake_role
from .court_directory import GUANGDONG_BASIC, GUANGDONG_COURTS, PROVINCES

_SESSIONS = {}
_MAX_FILES = 100
_FRONTEND = Path(__file__).resolve().parent.parent / 'frontend'


def _court_names(get_db):
    """Use the existing court directory, without modifying or seeding it."""
    names = (set(GUANGDONG_BASIC) | {row[0] for row in GUANGDONG_COURTS} |
             {province + '高级人民法院' for province, _ in PROVINCES} | {'最高人民法院'})
    if get_db:
        try:
            with get_db() as conn:
                names.update(str(row[0]) for row in conn.execute(
                    "SELECT name FROM court_directory_courts WHERE court_level<>'分组'"
                ).fetchall() if row[0])
        except Exception:
            # An uninitialised directory must not block intake.
            pass
    return names


def _full_institution(value, evidence, court_names):
    """Expand an abbreviation only when a matching full name is in the material."""
    name = re.sub(r'\s+', '', str(value or ''))
    text = re.sub(r'\s+', '', str(evidence or ''))
    if not name:
        return ''
    simplify = lambda s: s.replace('人民法院', '法院')
    candidates = {full for full in court_names if full in text and simplify(name) in simplify(full)}
    # A directory can contain an old abbreviated entry as well as the full
    # court name. Prefer a longer evidenced name, but never choose between
    # two different full courts that share the same abbreviated district.
    candidates = {full for full in candidates if not any(
        other != full and simplify(other).endswith(simplify(full)) for other in candidates
    )}
    candidates = {full for full in candidates if not re.search(r'(?:区|县|市)法院$', full)}
    trusted_special = set(GUANGDONG_BASIC) | {row[0] for row in GUANGDONG_COURTS}
    candidates = {full for full in candidates if full in trusted_special or
                  not (re.fullmatch(r'[\u4e00-\u9fff]{1,8}(?:区|县)人民法院', full) and
                       not re.search(r'省|市|自治区', full))}
    if len(candidates) == 1:
        return next(iter(candidates))
    if len(candidates) > 1:
        return ''
    # Preserve a full, verbatim institution outside the locally known directory.
    if name in text and (re.search(r'(?:省|市|自治区).*(?:市|区|县|中级|高级|海事|知识产权|铁路).*人民法院$', name)
                         or re.search(r'(?:仲裁委员会|仲裁院)$', name)):
        return name
    return ''


def _session(token):
    now = time.monotonic()
    for key, value in list(_SESSIONS.items()):
        if now - value[1] > 12 * 3600:
            _SESSIONS.pop(key, None)
    entry = _SESSIONS.get(str(token or ''))
    if not entry:
        raise HTTPException(404, '文件夹选择已失效，请重新选择')
    root, _ = entry
    validate_case_folder(str(root))
    return root


def _files(root):
    items = []
    for current, dirs, names in os.walk(root, followlinks=False):
        folder = Path(current)
        dirs[:] = sorted(d for d in dirs if not d.startswith('.') and not (folder / d).is_symlink())
        for name in sorted(names):
            path = folder / name
            if name.startswith('.') or path.is_symlink() or path.suffix.lower() not in SUPPORTED_AI_SUFFIXES:
                continue
            if path.is_file():
                items.append(path.relative_to(root).as_posix())
                if len(items) > 1000:
                    raise HTTPException(413, '文件夹中可识别文件超过 1000 个，请选择更具体的文件夹')
    return items


def _parse_result(answer):
    text = re.sub(r'^```(?:json)?\s*|\s*```$', '', str(answer or '').strip(), flags=re.I)
    try:
        data = json.loads(text)
    except ValueError:
        start, end = text.find('{'), text.rfind('}')
        try:
            data = json.loads(text[start:end + 1]) if start >= 0 and end > start else None
        except ValueError:
            data = None
    if not isinstance(data, dict):
        raise HTTPException(502, 'AI 未返回完整的识别结果，请重试或改用手动立案')
    return data


def _split_case_numbers(value):
    """Split a legacy combined case-number value into one number per entry.

    New recognition returns a structured list; this guards older prompts and
    models that still put several numbers into one string. A value is only
    split when every resulting part contains a number marker, so genuine
    single numbers with punctuation stay intact.
    """
    text = str(value or '').strip()
    if not text:
        return []
    found = re.findall(r'[（(]\s*\d{4}\s*[）)][^、，,;；\n]{0,80}?号', text)
    if len(found) >= 2:
        rest = text
        for part in found:
            rest = rest.replace(part, '', 1)
        if not re.sub(r'[\s、，,;；。]', '', rest):
            return [part.strip() for part in found]
    parts = [part.strip() for part in re.split(r'[、，,;；\n]+', text) if part.strip()]
    if len(parts) >= 2 and all('号' in part for part in parts):
        return parts
    return [text]


def _current_execution_objection(complaint):
    """Recognize a current pleading from its capacities, relief and context.

    A prior contract case often appears earlier in the facts.  It is not the
    cause of this suit.  Only override the model when all three independent
    signals are present in one pleading; a stray mention in another document,
    a historical request, or uncertain party capacities is not enough.
    """
    text = str(complaint or '')
    titles = list(re.finditer(r'(?m)^[ \t　]*(?:民事)?起诉(?:状|书)[ \t　]*$', text))
    if len(titles) != 1:
        return None
    pleading = text[titles[0].start():]
    requests = list(re.finditer(r'(?m)^[ \t　]*(?:诉讼请求|请求事项)[ \t　]*[：:]?', pleading))
    facts_headers = list(re.finditer(r'(?m)^[ \t　]*事实(?:与|和|及)理由[ \t　]*[：:]?', pleading))
    if len(requests) != 1 or len(facts_headers) != 1 or requests[0].end() >= facts_headers[0].start():
        return None
    roles = pleading[:requests[0].start()]
    claim = pleading[requests[0].end():facts_headers[0].start()]
    facts = pleading[facts_headers[0].end():]
    if '执行异议' not in facts:
        return None
    specific, _ = _cause_from_document_roles(roles + '\n执行异议')
    if specific not in {'申请执行人执行异议之诉', '案外人执行异议之诉'}:
        return None

    # The request, not an earlier case's relief in the facts, must support the
    # direction of this claim.  Abstain on negative/contradictory wording.
    relief = None
    for part in re.finditer(r'[^。；;！？\n]+', claim):
        sentence = part.group()
        if specific == '申请执行人执行异议之诉':
            match = re.search(r'(?:继续|恢复).{0,100}?(?:执行|保全|查封)', sentence)
            if match and not re.search(r'(?:不(?:予|准|得|能|应|可|宜|支持|允许|继续|再)|无须|无需|拒绝|禁止|停止|中止|排除|撤销|解除)', sentence):
                relief = sentence[max(0, match.start() - 40):min(len(sentence), match.end() + 40)].strip()
                break
        else:
            match = re.search(r'(?:排除|停止|中止|不得|不予|禁止|解除).{0,100}?(?:执行|保全|查封)', sentence)
            negated = re.search(r'(?:不予|不准|不得|不能|不应|禁止|拒绝).{0,8}(?:排除|停止|中止|解除)', sentence)
            if match and not negated and not re.search(r'(?:不予|不准|不得|不能|不应|禁止|拒绝)', sentence[:match.start()]):
                relief = sentence[max(0, match.start() - 40):min(len(sentence), match.end() + 40)].strip()
                break
    if not relief:
        return None

    # Link the objection/ruling to the current suit; a historical objection or
    # a citation to an interpretation elsewhere in the material is insufficient.
    linked = re.search(
        r'(?P<objection>执行异议|执行裁定|异议裁定|执异[^\n。；;]{0,20}号)[\s\S]{0,240}?'
        r'(?P<action>(?:现|故|遂|特)(?:依法)?(?:向[^\n。；;]{0,30})?提起[^\n。；;]{0,20}?(?:本案诉讼|本诉|诉讼|执行异议之诉))',
        facts,
    )
    if not linked:
        linked = re.search(r'(?P<action>(?:现|故|遂|特)(?:依法)?提起[^\n。；;]{0,20}?执行异议之诉)', facts)
    if not linked:
        return None

    role_matches = list(re.finditer(
        r'(?m)^[ \t　]*(原告|被告)[ \t　]*[（(]([^）)\n]{1,32})[）)][ \t　]*[：:]', roles
    ))
    applicant = ('申请执行人', '执行申请人', '保全申请人')
    capacities = {'原告': applicant if specific.startswith('申请执行人') else ('案外人',),
                  '被告': ('案外人',) if specific.startswith('申请执行人') else applicant}
    role_quotes = [next((m.group().strip() for m in role_matches
                         if m.group(1) == role and any(term in re.sub(r'\s+', '', m.group(2)) for term in terms)), '')
                   for role, terms in capacities.items()]
    if not all(role_quotes):
        return None
    context_quotes = ([linked.group('objection')] if 'objection' in linked.groupdict() else []) + [linked.group('action')]
    # Each excerpt remains an exact substring of the same source document.
    return specific, [*role_quotes, relief, *context_quotes]


def register_case_intake_routes(app, *, parse_file, call_ai, require_management, get_db=None):
    @app.post('/api/case-manager/intake/folder')
    def select_folder(request: Request):
        require_management(request)
        if not has_picker():
            raise HTTPException(501, '当前系统不支持文件夹选择')
        result = run_desktop(['osascript', '-e', 'POSIX path of (choose folder with prompt "选择案件文件夹")'],
                             text=True, capture_output=True, timeout=120)
        if result.returncode:
            if '-128' in result.stderr:
                return {'cancelled': True}
            raise HTTPException(500, result.stderr.strip() or '选择文件夹失败')
        root, _ = validate_case_folder(result.stdout.strip())
        token = uuid.uuid4().hex
        if len(_SESSIONS) >= 100:
            _SESSIONS.pop(min(_SESSIONS, key=lambda key: _SESSIONS[key][1]), None)
        _SESSIONS[token] = (root, time.monotonic())
        return {'session': token, 'folder_path': str(root), 'files': _files(root)}

    @app.post('/api/case-manager/intake/recognize')
    async def recognize(request: Request):
        require_management(request)
        body = await request.json()
        root = _session(body.get('session'))
        paths = body.get('paths')
        if not isinstance(paths, list) or not paths:
            raise HTTPException(400, '请选择案件材料')
        if len(paths) > _MAX_FILES:
            raise HTTPException(400, f'一次最多识别 {_MAX_FILES} 个文件，请缩小选择范围')
        allowed = set(_files(root))
        if any(not isinstance(p, str) or p not in allowed for p in paths):
            raise HTTPException(400, '所选文件已变更或不在案件文件夹中，请重新选择')
        selected_model = document_model(effective_purpose_model('case_intake'))
        selected = [(relative, _resolve_inside(root, relative, allow_root=False)) for relative in dict.fromkeys(paths)]
        inspections, fingerprints = {}, {}
        for relative, path in selected:
            stat = path.stat()
            if stat.st_size > 100 * 1024 * 1024:
                raise HTTPException(413, f'文件超过 100 MB：{relative}')
            fingerprints[relative] = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
            if path.suffix.lower() == '.pdf':
                inspections[relative] = await _run_in_thread(visual_profile, path, '')
        needs_vision = any(path.suffix.lower() in VISUAL_SUFFIXES and
                           (path.suffix.lower() != '.pdf' or inspections[relative].get('visual_pages'))
                           for relative, path in selected)
        can_see = await resolve_image_input(selected_model) if needs_vision else False
        rows, visual_files, needs_ocr, source_texts, source_contents, visual_pages, text_modes = [], [], [], {}, {}, {}, {}
        for relative, path in selected:
            native_pdf = path.suffix.lower() == '.pdf' and not inspections[relative].get('visual_pages')
            text_modes[relative] = 'text'
            if native_pdf or (can_see and path.suffix.lower() in VISUAL_SUFFIXES):
                inspection = inspections.get(relative) or await _run_in_thread(visual_profile, path, '')
                content = _plain_text(str(inspection.get('text') or ''))
                pages = inspection.get('visual_pages') or []
                if pages:
                    visual_files.append({'name': relative, 'path': path, 'relative_path': relative, 'visual_pages': pages})
                    visual_pages[relative] = {page + 1 for page in pages}
            else:
                parsed = await _parse_ai_file(parse_file, path, body.get('allow_cloud_ocr') is True)
                if parsed.get('needs_ocr'):
                    needs_ocr.append(relative)
                    continue
                content = _plain_text(str(parsed.get('content') or ''))
                if parsed.get('ocr_used'):
                    text_modes[relative] = 'ocr'
                pages = []
            source_texts[relative] = re.sub(r'\s+', '', content)
            source_contents[relative] = content
            chunks = _located_chunks(content)
            if not chunks and not pages:
                raise HTTPException(400, f'文件无法提取文字：{relative}')
            rows.extend({'relative_path': relative, 'display_name': relative, 'chunk_index': i,
                         'chunk_text': text, 'locator': locator} for i, (text, locator) in enumerate(chunks))
        if needs_ocr:
            return {'consent_required': needs_ocr}
        question = '''完整阅读材料，提取用于新建案件的信息，只依据材料，不猜测。返回一个完整 JSON 对象，不要 Markdown：
{"parties":[{"name":"名称","role":"材料中的诉讼地位或空","material_role":"合同等材料中的称谓或空","type":"单位或个人","file":"材料相对路径","page":1,"source":"原文逐字摘录"}],
 "case_numbers":[{"case_no":"完整案号","court":"受理机构，不确定时为空","number_type":"一审/二审/再审/执行/仲裁等，不确定时为空","file":"材料相对路径","page":1,"source":"原文逐字摘录"}],
 "questions":[{"field":"case_type/current_stage/court_contact/party_contact/memo 中之一","question":"根据材料提出的确认问题","value":"材料支持的候选值","file":"材料相对路径","page":1,"source":"原文逐字摘录"}]}。
file 必须是所选材料的完整相对路径，source 必须是该文件中连续的原文逐字摘录。
视觉页面必须准确提供 page 页码，文字文件没有页码时 page 可以为空。识别不清的内容不得猜测。
当事人仅列确实出现的主体，不判断委托关系。案号一律放入 case_numbers：识别到几个案号就输出几条，每条只写一个完整案号，禁止把多个案号合并进一个字符串或一条记录；受理机构须写材料中可确认的法院或仲裁机构全称，不能确认全称时留空。案件类型填写当前拟新建案件的规范、具体案由或罪名，不要把事实中提及的基础合同案件、此前裁判或关联案件案由当作本案案由；结合当前起诉状中的当事人诉讼地位、诉讼请求和提起本案的原因判断。执行异议之诉应区分申请执行人和案外人提起的诉讼；不能确定时不要猜测。case_type 的 source 应摘录支持本案而非关联案件的原文。名称不要添加括号备注；诉讼阶段填写简洁的程序名称，不要附解释或括号备注。每个非空字段最多一题（案号除外），缺少依据的字段不要出题。联系方式仅在有明确原文时提出，不要推断。'''
        question += MATERIAL_GUIDE + '建议案由放入 questions 的 case_type，source 摘录体现交易性质或诉请的原文。'
        from . import ai_context, ai_input
        context_token = ai_context.CURRENT.set(None)
        input_token = ai_input.SCOPE.set(ai_input.new_scope(question))
        try:
            answer, _, model, _, _ = await _answer_complete_files(question, rows, selected_model, '', call_ai, visual_files=visual_files, visual_repeat_text=False)
        finally:
            ai_input.SCOPE.reset(input_token)
            ai_context.CURRENT.reset(context_token)
        for relative, path in selected:
            try:
                stat = path.stat()
                unchanged = fingerprints[relative] == (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
            except OSError:
                unchanged = False
            if not unchanged:
                raise HTTPException(409, f'材料在识别期间发生变化，请重新识别：{relative}')
        data = _parse_result(answer)
        parties = data.get('parties') if isinstance(data.get('parties'), list) else []
        questions = data.get('questions') if isinstance(data.get('questions'), list) else []
        suggested_numbers = data.get('case_numbers') if isinstance(data.get('case_numbers'), list) else []
        fields = {'case_type', 'current_stage', 'case_no', 'court', 'court_contact', 'party_contact', 'memo'}
        def evidence(item):
            file = str(item.get('file') or '').strip()
            quote = re.sub(r'\s+', '', str(item.get('source') or ''))
            if file not in source_texts or len(quote) < 2:
                return None
            if quote in source_texts[file]:
                return {'mode': text_modes[file], 'file': file, 'quote': quote}
            try:
                page = int(item.get('page'))
            except (TypeError, ValueError, OverflowError):
                return None
            if page not in visual_pages.get(file, set()):
                return None
            return {'mode': 'vision', 'file': file, 'quote': quote, 'page': page}

        def source_label(item, proof, excerpts=None):
            suffix = (f"第 {proof['page']} 页，模型视觉识别，请核对原件" if proof['mode'] == 'vision'
                      else ('OCR识别文字，请核对原件' if proof['mode'] == 'ocr' else '文字层核对'))
            if excerpts:
                suffix += '，多处原文'
            quote = '；'.join(excerpts) if excerpts else str(item['source']).strip()
            return f"{proof['file']}（{suffix}）：{quote}"[:700]

        def reference(proof):
            return proof['quote'] if proof['mode'] == 'vision' else source_texts[proof['file']]

        court_names = _court_names(get_db)
        clean_numbers = []
        seen_numbers = set()
        def add_number(item, proof, case_no, court='', number_type=''):
            case_no = str(case_no or '').strip()
            key = re.sub(r'\s+', '', case_no)
            if not key or key in seen_numbers or document_number(key, reference(proof)):
                return
            seen_numbers.add(key)
            raw_court, raw_type = str(court or '').strip(), str(number_type or '').strip()
            full_court = _full_institution(raw_court, reference(proof), court_names)
            stage = normalize_stage(raw_type)
            clean_numbers.append({'case_no': case_no[:200], 'court': full_court[:200],
                                  'number_type': stage[:50],
                                  'court_hint': raw_court[:200] if raw_court and not full_court else '',
                                  'number_type_hint': raw_type[:200] if raw_type and not stage else '',
                                  'source': source_label(item, proof), 'source_mode': proof['mode']})

        for item in suggested_numbers[:50]:
            if not isinstance(item, dict):
                continue
            case_no = str(item.get('case_no') or '').strip()
            proof = evidence(item)
            if not case_no or not proof or re.sub(r'\s+', '', case_no) not in reference(proof):
                continue
            add_number(item, proof, case_no, item.get('court'), item.get('number_type'))

        seen = set()
        clean_questions = []
        pending_numbers = []
        pending_court = None
        for item in questions:
            if not isinstance(item, dict):
                continue
            field = str(item.get('field') or '')
            value, source = str(item.get('value') or '').strip(), str(item.get('source') or '').strip()
            proof = evidence(item)
            if field not in fields or field in seen or not value or not source or not proof:
                continue
            if field == 'case_no':
                parts = _split_case_numbers(value)
                if not all(re.sub(r'\s+', '', part) in reference(proof) for part in parts):
                    continue
                seen.add(field)
                pending_numbers.append((item, proof, parts))
                continue
            if field == 'court':
                seen.add(field)
                pending_court = (item, proof)
                continue
            seen.add(field)
            raw_value = value
            derived_excerpts = None
            if field == 'case_type':
                complaint = '' if proof['mode'] == 'vision' else source_contents[proof['file']]
                derived = _current_execution_objection(complaint)
                if derived and material_cause_label(derived[0], _FRONTEND):
                    value, derived_excerpts = derived
                else:
                    value = material_cause_label(value, _FRONTEND, proof['quote'], complaint)
            elif field == 'current_stage':
                value = normalize_stage(value)
            question_text = '本案的案由是什么？' if derived_excerpts else str(item.get('question') or field)[:300]
            clean_questions.append({'field': field, 'question': question_text,
                                    'value': value[:2000], 'unmatched_value': raw_value[:500] if not value else '',
                                    'source': source_label(item, proof, derived_excerpts), 'source_mode': proof['mode']})
        total_parts = sum(len(parts) for _, _, parts in pending_numbers)
        for item, proof, parts in pending_numbers:
            for part in parts:
                court = str(pending_court[0].get('value') or '').strip() if total_parts == 1 and pending_court else ''
                add_number(item, proof, part, court, item.get('number_type'))
        # A court suggestion that cannot be tied to one number is dropped rather
        # than becoming a number-less row; the new prompt asks for court per number.
        if pending_court:
            court_value = _full_institution(pending_court[0].get('value'), reference(pending_court[1]), court_names)
            if len(clean_numbers) == 1 and not clean_numbers[0]['court'] and court_value:
                clean_numbers[0]['court'] = court_value[:200]
            elif not clean_numbers:
                item, proof = pending_court
                clean_questions.append({'field': 'court', 'question': str(item.get('question') or '受理机构')[:300],
                                        'value': court_value[:2000],
                                        'unmatched_value': str(item.get('value') or '').strip()[:500] if not court_value else '',
                                        'source': source_label(item, proof),
                                        'source_mode': proof['mode']})
        clean_parties = []
        for item in parties[:50]:
            if not isinstance(item, dict) or not str(item.get('name') or '').strip():
                continue
            proof = evidence(item)
            if not proof or re.sub(r'\s+', '', str(item['name'])) not in (proof['quote'] if proof['mode'] == 'vision' else source_texts[proof['file']]):
                continue
            party = {k: str(item.get(k) or '').strip()[:500] for k in ('name', 'role', 'type')}
            label = str(item.get('material_role') or '').strip()[:100]
            if label and re.sub(r'\s+', '', label) in reference(proof):
                party['material_role'] = label
            separate_intake_role(party, reference(proof))
            party['source'] = source_label(item, proof)
            party['source_mode'] = proof['mode']
            clean_parties.append(party)
        cause = next((q for q in clean_questions if q['field'] == 'case_type'), None)
        if (len(source_texts) == 1 and not clean_numbers and not any(p['role'] for p in clean_parties)
                and not any(visual_pages.values()) and 'current_stage' not in seen and not (cause and cause['unmatched_value'])):
            file, text = next(iter(source_texts.items()))
            hint = contract_cause_hint(text, cause['value'] if cause else '')
            if hint:
                item = {'file': file, 'source': hint[1]}
                proof = evidence(item)
                if proof:
                    if not cause:
                        cause = {'field': 'case_type', 'unmatched_value': ''}
                        clean_questions.append(cause)
                    cause.update(question='建议案由', value=hint[0], source=source_label(item, proof),
                                 source_mode=proof['mode'])
        return {'parties': clean_parties, 'case_numbers': clean_numbers, 'questions': clean_questions,
                'model': model, 'files': list(dict.fromkeys(paths))}
