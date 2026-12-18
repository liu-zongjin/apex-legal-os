"""Local, opt-in reminders attached to the original fact review, never model input."""
from __future__ import annotations

from fastapi import HTTPException


def _citations(row, sources):
    refs = row.get('evidence') or []
    if not refs or any(not ref.get('quote') or not ref.get('sha256')
                       or (ref.get('path'), ref['sha256']) not in sources for ref in refs):
        return None
    # Chunk IDs in a prompt may change when the user reorders the inputs.
    return {(ref['path'], ref['sha256'], ref['locator'], ref['chunk_index'], ref['quote']) for ref in refs}


def _sources(job):
    return {(item['path'], item['sha256']) for item in job['sources']}


def set_review_reminder(job, row, update, status, note, at):
    """Called only from a revision-checked manual review, before replacing the note."""
    key = row['id']
    previous = job.get('review_reminders', {}).get(key)
    unchanged = (status, note) == (row['review_status'], row['review_note'])
    # An older client can save an unrelated row. It cannot opt a changed note in.
    enabled = update.get('remind', bool(previous and previous['enabled'] and unchanged))
    if type(enabled) is not bool:
        raise HTTPException(422, '请明确选择是否在本案提醒')
    if enabled:
        if (status not in ('amended', 'rejected') or not note or row.get('statement_type') != 'fact'
                or not _citations(row, _sources(job))):
            raise HTTPException(422, '仅可对有原文依据且已填写纠正意见的事实开启提醒')
        if sum(item['claim'] == row['claim'] for item in job['results']) != 1:
            raise HTTPException(422, '同一句在文书中出现多次，无法区分适用范围')
    if (not enabled and not previous) or (previous and previous['enabled'] == enabled and (unchanged or not enabled)):
        return
    # Conditions, note and citations already live in this task. Keep just the
    # user's choice and its revision here, including an explicit withdrawal.
    job.setdefault('review_reminders', {})[key] = {
        'enabled': enabled, 'revision': job['revision'] + 1, 'at': at,
    }


def previous_correction(job, row, history):
    """Return a candidate in this case only. The caller also verifies the live files."""
    if sum(item['claim'] == row['claim'] for item in job['results']) != 1:
        return {'reason': '本次文书有重复原句，无法区分适用范围。'}
    # The newest reviewed task for this sentence takes precedence. Do not
    # resurrect an older correction after withdrawal or a different review.
    previous = sorted((task for task in history if task['case_id'] == job['case_id']
                       and task['kind'] == 'fact_check' and task['status'] == 'completed'
                       and task['created_at'] < job['created_at'] and task['id'] != job['id']),
                      key=lambda task: task['created_at'], reverse=True)
    for task in previous:
        matches = [old for old in task['results'] if old['claim'] == row['claim']]
        choices = task.get('review_reminders', {})
        if not any(old['review_status'] != 'pending' or old['id'] in choices for old in matches):
            continue
        if len(matches) != 1:
            return {'reason': '此前文书有重复原句，请单独复核。'}
        old = matches[0]
        choice = choices.get(old['id'])
        if not choice or choice.get('enabled') is not True:
            return {'reason': '最近一次同句复核未开启提醒或已撤回。'}
        if (old['review_status'] not in ('amended', 'rejected') or not old['review_note']
                or old.get('statement_type') != 'fact' or row.get('statement_type') != 'fact'
                or old['status'] != row['status']):
            return {'reason': '初核结论或事项类型已变，请重新判断。'}
        sources = _sources(job)
        if _sources(task) != sources:
            return {'reason': '所选材料或文件版本已变，旧意见不再适用。'}
        refs = _citations(row, sources)
        if not refs or _citations(old, sources) != refs:
            return {'reason': '引文或原文位置不一致，请重新核对。'}
        return {'correction': {'task_id': task['id'], 'revision': choice['revision'], 'at': choice['at'],
                               'item_id': old['id'], 'status': old['review_status'], 'note': old['review_note']}}
    return {'reason': '近期任务中没有可用的同案纠正意见。'}
