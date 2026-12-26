"""Restrict optional background to this question's materials. No file access."""

import hashlib
import json
import re

from fastapi import HTTPException

from .evidence_semantics import event_scope_values
from .quark_drive_mcp import QuarkDriveMCPError, folder_fid_key, parse_ask_items


_NO_HISTORY = re.compile(
    r'(?:不要|禁止|不得|别|无需|不再|不|勿)\s*(?:使用|参考|引用|结合|沿用|带入|调用|依赖|考虑|用)'
    r'(?:以往|之前的?|此前的?|过去的?)?(?:长期记忆|记忆|历史|旧对话|对话|聊天记录|上下文)')
_MATERIAL_ONLY = re.compile(
    r'(?<!不)(?:仅|只)(?:可|能|需|要)?\s*'
    r'(?:限于?|以|基于|依据|根据|使用|参考|查看|查阅|阅读|看|读|用|分析|在|从)'
    r'[^，,。；;！？!?\n]{0,60}?(?:文件|材料|文档|附件|原文|卷宗|案卷|证据|合同|协议|判决书|《|\.pdf|\.docx?)'
    r'|(?:所选文件|本次材料|原文)为(?:唯一依据|限|准)', re.I)


def no_history(question):
    return bool(_NO_HISTORY.search(question))


def material_only(question):
    return no_history(question) or bool(_MATERIAL_ONLY.search(question))


def comparison_scope(question):
    """Label the two inputs without treating an earlier question as a prior record."""
    if not re.search(r'此前|先前|之前|上次|以往|历史|原先|以前', question):
        return ''
    label = re.search(r'本[次轮](?:所选|提供的|上传的)?(?:材料|文件|凭证|单据|附件|证据|资料)', question)
    if not label:
        return ''
    return (f'\n【本轮对照范围】除非问题另指特定文件，以下所选文件就是问题中的“{label[0]}”。'
            '请先按其实际文种和内容说明本轮材料，再单列此前背景及其来源。'
            '当前文件中记载的过往事件仍属于本轮材料，不能充作此前对话记录。')


def quark_selection(raw):
    """The context log needs selection equality, never reusable drive IDs or names."""
    try:
        items = parse_ask_items(raw)
    except QuarkDriveMCPError as exc:
        raise HTTPException(400, str(exc)) from exc
    identities = sorted((folder_fid_key(item['fid']), item['is_folder']) for item in items)
    return {'type': 'quark_drive', 'selection': hashlib.sha256(json.dumps(identities).encode()).hexdigest()}


def memory_scope(context):
    if not isinstance(context, dict) or 'quarkScope' not in context:
        return context
    drive = context['quarkScope']
    mode = str(drive.get('sourceMode') or '') if isinstance(drive, dict) else ''
    if mode.startswith('mcp:') and 'quark_drive' in {s.strip() for s in mode[4:].split(',')}:
        return quark_selection(json.dumps(drive.get('items')))
    # A remembered picker choice may be inactive on this turn.
    return {k: v for k, v in context.items() if k != 'quarkScope'} or None


def _file_scope(context):
    if not isinstance(context, dict):
        return None
    if context.get('type') == 'combined' and 'files' in (context.get('kinds') or []):
        files = context.get('files')
        return files if isinstance(files, dict) else {}
    if context.get('type') in ('case_files', 'local_attachments', 'quark_drive'):
        return context
    return None


def _form_list(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return []
    return value if isinstance(value, list) else []


def request_scope(context, paths=None, session_id=None, file_ids=None):
    """Overlay the actual ask form on a saved context, never widening malformed input."""
    if paths is None and session_id is None and file_ids is None:
        return context
    previous = _file_scope(context) or {}
    if paths is not None:
        selected = {'type': 'case_files', 'paths': _form_list(paths), 'caseId': previous.get('caseId')}
    else:
        selected = {'type': 'local_attachments', 'sessionId': session_id,
                    'files': [{'id': value} for value in _form_list(file_ids)]}
    if isinstance(context, dict) and context.get('type') == 'combined' and 'files' in (context.get('kinds') or []):
        return {**context, 'files': selected}
    return selected


def _paths(scope):
    paths = scope.get('paths')
    if paths == ['__CASE_ROOT__']:
        return paths
    if not isinstance(paths, list):
        return []
    for path in paths:
        if not isinstance(path, str) or '\\' in path or '\0' in path:
            return []
        name = path[:-1] if path.endswith('/') else path
        if name == '__CASE_ROOT__' or any(not p or p.startswith('.') for p in name.split('/')):
            return []
    return paths


def _attachment_ids(scope):
    files = scope.get('files')
    if not isinstance(files, list) or not all(
            isinstance(f, dict) and isinstance(f.get('id'), str) and f['id'] for f in files):
        return set()
    return {f['id'] for f in files}


def same_selection(current, saved):
    """Compare only material identities. The caller already checked the case."""
    now, old = _file_scope(current), _file_scope(saved)
    if now is None or old is None:
        return now is old
    if now.get('type') != old.get('type'):
        return False
    if now.get('type') == 'quark_drive':
        return bool(now.get('selection')) and now['selection'] == old.get('selection')
    if now.get('type') == 'local_attachments':
        ids = _attachment_ids(now)
        return (bool(ids and now.get('sessionId')) and now['sessionId'] == old.get('sessionId')
                and ids == _attachment_ids(old))
    paths = _paths(now)
    return (now.get('type') == 'case_files' and bool(paths)
            and str(now.get('caseId')) == str(old.get('caseId')) and set(paths) == set(_paths(old)))


def _contained(current, source):
    # One old answer can combine many files. All must be in scope, not just one.
    if current is None:
        return source is None or source.get('type') == 'case_files'
    if current.get('type') == 'local_attachments':
        if not source or not current.get('sessionId') or current['sessionId'] != source.get('sessionId'):
            return False
        ids = _attachment_ids(source)
        return bool(ids) and ids <= _attachment_ids(current)
    if current.get('type') != 'case_files':
        return False
    paths = _paths(current)
    if source is None:
        return paths == ['__CASE_ROOT__']
    if source.get('type') != 'case_files':
        return False
    if current.get('caseId') and source.get('caseId') and str(current['caseId']) != str(source['caseId']):
        return False
    old = _paths(source)
    if not paths or not old:
        return False
    if paths == ['__CASE_ROOT__']:
        return True
    folders = tuple(p for p in paths if p.endswith('/'))
    return all(p in paths or p.startswith(folders) for p in old)


def allow_case_background(current, source, question, content):
    """Check after case authorization and before ranking histories and case memories."""
    selected, origin = _file_scope(current), _file_scope(source)
    if material_only(question) or not _contained(selected, origin):
        return False
    wanted = event_scope_values(question)
    if not wanted:
        return True
    # A filename can disqualify an unrelated lead, never establish a fact.
    # Prefer explicit references in the statement when multiple files were open.
    previous = event_scope_values(content)
    if wanted.keys() - previous.keys():
        names = '。'.join(re.sub(r'\.[a-zA-Z]{2,5}$', '', p) for p in _paths(origin or {}))
        for key, values in event_scope_values(names).items():
            previous.setdefault(key, values)
    return all(previous[k] <= wanted[k] for k in previous.keys() & wanted.keys())
