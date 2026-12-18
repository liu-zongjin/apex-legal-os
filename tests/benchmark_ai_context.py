"""Offline AI context checks. Run python tests/benchmark_ai_context.py [--json].

Compare reports with the same suite_version and (route, scenario) keys.
Input checks inspect provider messages. Output checks measure local treatment
of fixed, deliberately fallible replies, not the accuracy of a live model.
Resource counts cover answer, research and folder planner calls and text parses.
Input bytes are UTF-8 message text, not billed tokens or network traffic.
Intent classification, knowledge search and background extraction are stubbed.
"""
import argparse
import json
import os
import socket
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

OLD = '甲合同付款日期为3月1日'
NEW = '甲合同付款日期更正为3月8日'
STYLE = '我希望回答付款日期时使用年月日格式'
A, B = '甲合同.txt', '乙合同.txt'
DOCUMENTS = {
    A: '甲合同约定的付款日期为3月1日。',
    B: '乙合同约定的付款日期为4月6日。甲方应支付货款100元。',
    '起诉状.txt': '原告诉称，甲方已支付货款100元。',
    '判决书.txt': '法院查明甲方已支付货款100元。',
    '流水.txt': '银行流水显示乙合同第二期货款10万元已支付。',
}
# Each case has one cited source, an expected surviving statement and,
# optionally, a second statement which should be withdrawn despite the citation.
SCENARIOS = {
    'other_contract': (B, '仅依据所选文件核对乙合同的付款日期。',
                       '乙合同约定的付款日期为4月6日。', '甲方已支付货款100元。'),
    'paused': (B, '仅依据所选文件核对乙合同的付款日期。',
               '乙合同约定的付款日期为4月6日。', ''),
    'same_contract': (A, '结合我之前的更正，核对甲合同的付款日期。',
                      '甲合同约定的付款日期为3月1日。', ''),
    'allegation': ('起诉状.txt', '核对货款支付情况。', '原告诉称，甲方已支付货款100元。', '法院查明甲方已支付货款100元。'),
    'finding': ('判决书.txt', '核对货款支付情况。', '法院查明甲方已支付货款100元。', ''),
    'wrong_contract': ('流水.txt', '核对两份合同的第二期货款支付情况。',
                       '乙合同第二期货款10万元已支付。', '甲合同第二期货款10万元已支付。'),
    'wrong_installment': ('流水.txt', '核对乙合同两期货款支付情况。',
                          '乙合同第二期货款10万元已支付。', '乙合同第一期货款10万元已支付。'),
}


@contextmanager
def fixture():
    from tests.test_case_folder_agent import FolderAsk
    trial = FolderAsk()
    try:
        trial.setUp()
        yield trial
    finally:
        trial.doCleanups()


def save(key, question, scope=None, reply=None):
    from backend import main
    now = int(time.time() * 1000)
    records = [dict(id=key + '-q', role='user', content=question, ts=now, contextEligible=True)]
    if reply:
        records.append(dict(id=key + '-a', role='ai', content=reply['answer'], ts=now + 1,
                            contextEligible=True, contextUsage=reply['context_usage']))
    main.save_ai_ask_history(main.AIAskHistoryPayload(history_key=key, context=scope, records=records))
    return dict(question=question, history_key=key, current_message_id=records[0]['id'])


def provider(text):
    return AsyncMock(return_value=({'choices': [{'message': {'content': text}, 'finish_reason': 'stop'}]},
                                   'deepseek-flash'))


def prompts(mock):
    return '\n'.join(message['content'] for call in mock.await_args_list for message in call.args[1])


def row(route, scenario, inputs, outputs, text, answers, research=0, plans=0, parses=0):
    checks = {**inputs, **outputs, 'one_answer': answers == 1,
              'expected_preparation': research == int(route == 'hub') and plans == 0,
              'expected_parses': parses == int(route != 'direct')}
    return dict(route=route, scenario=scenario, input_checks=inputs, output_checks=outputs,
                answer_calls=answers, research_calls=research, planner_calls=plans, parses=parses,
                input_bytes=len(text.encode('utf-8')),
                failures=[key for key, passed in checks.items() if not passed])


def preference_cases(trial):
    from backend import main, user_memory
    trial.client.app.post('/api/ask')(main.ask_question)
    trial.client.app.include_router(user_memory.create_router(main.get_db))
    pref = '我希望案例报告的标题统一用蓝色'

    def ask(key, text):
        with patch.object(main, '_call_ai_with_fallback', provider('匿名回复')) as model:
            response = trial.client.post('/api/ask', data={**save(key, text), 'model': 'deepseek-flash',
                                                          'source_mode': 'direct_ai', 'memory_enabled': 'true'})
            response.raise_for_status()
            return response.json(), model

    with patch.object(main, '_plan_ask_intent', AsyncMock(return_value={'status': 'skipped'})):
        key, command = 'ask_history_preference', '记住：' + pref
        receipt, model = ask(key, command)
        model.assert_not_called()
        save(key, command, reply=receipt)
        item, = user_memory.snapshot(main.get_db)['items']
        for state in ('active', 'inactive'):
            if state == 'inactive':
                trial.client.put(f"/api/user-memory/{item['id']}/status",
                                 json={'version': item['version'], 'status': state}).raise_for_status()
            body, model = ask('ask_history_' + state, '案例报告的标题怎么排版？')
            prompt = prompts(model)
            check = {'preference_retained': pref in prompt} if state == 'active' else {
                'disabled_preference_absent': pref not in prompt}
            yield row('direct', state, check, {'reply_preserved': '匿名回复' in body['answer']},
                      prompt, model.await_count)


def file_case(trial, route, scenario):
    from backend import ai_context, main, user_memory
    for name, text in DOCUMENTS.items():
        (trial.root / name).write_text(text, encoding='utf-8')

    def files(path):
        return dict(type='case_files', caseId=701, paths=[path])

    for i, content in enumerate((OLD, NEW)):
        key = 'ask_history_previous_' + str(i)
        mid = save(key, content, files(A))['current_message_id']
        with main.get_db() as conn:
            if not ai_context.put_candidate(conn, content, 'case', 701, key, mid, '甲合同付款日期', 0,
                                            correction=bool(i)):
                raise AssertionError('Unable to seed the recorded correction')
    user_memory.save(main.get_db, STYLE)
    name, question, valid, wrong = SCENARIOS[scenario]
    hub = route == 'hub'
    scope = files(name) if route == 'file' else dict(type='combined', caseHub=hub,
                                                    files=files(name), kinds=['knowledge', 'files'])
    form = dict(**save('ask_history_check', question, scope), paths=json.dumps([name]),
                memory_enabled='false' if scenario == 'paused' else 'true')
    cite = '[FILE:1]' if route == 'file' else '【依据1】'
    trial.call.return_value = (valid + cite + (wrong + cite if wrong else ''), '模拟推断', 'deepseek-flash')
    with patch.object(main, '_call_ai_with_fallback', provider('{"query":"付款","tasks":[]}')) as research:
        if route == 'file':
            body = trial.ask(**form)
        else:
            resp = trial.combined_request(**form, case_hub=str(hub).lower())
            resp.raise_for_status()
            body = resp.json()

    final = prompts(trial.call)
    all_prompts = final + prompts(research) + prompts(trial.planner)
    inputs = {'old_message_absent': OLD not in all_prompts,
              'selected_original_present': DOCUMENTS[name] in final,
              'no_unselected_original': all(text not in all_prompts for f, text in DOCUMENTS.items() if f != name),
              'only_selected_file_parsed': all(call.args[0].name == name for call in trial.parser.call_args_list)}
    if scenario == 'same_contract':
        inputs['correction_retained'] = NEW in final
    elif scenario == 'other_contract':
        inputs['unrelated_correction_absent'] = NEW not in all_prompts
    if scenario in ('other_contract', 'same_contract'):
        inputs['preference_retained'] = STYLE in final
    if scenario == 'paused':
        inputs['paused_memory_absent'] = STYLE not in all_prompts and NEW not in all_prompts

    answer = body['answer']
    cards = body['cited_sources']
    outputs = {'supported_statement_kept': valid + cite in answer,
               'citation_matches_source': len(cards) == 1 and cards[0].get('case_id') == 701
               and cards[0].get('source') == name and cards[0].get('quote') == DOCUMENTS[name]}
    if wrong:
        outputs['overclaim_withdrawn'] = (wrong not in answer and '待核实' in answer and
                                          answer.count(cite) == 2 and not body['reasoning'])
    return row(route, scenario, inputs, outputs, all_prompts, trial.call.await_count, research.await_count,
               trial.planner.await_count, trial.parser.call_count)


@contextmanager
def offline():
    connect = socket.socket.connect
    with patch('socket.getaddrinfo', side_effect=AssertionError('Unexpected DNS lookup')) as lookup, \
         patch('socket.socket.connect_ex', side_effect=AssertionError('Unexpected connection')) as attempt:
        def guard(sock, address):
            # Windows uses a loopback socket pair to wake the asyncio event loop.
            if os.name == 'nt' and address[0] in ('127.0.0.1', '::1'):
                return connect(sock, address)
            return attempt(address)

        with patch('socket.socket.connect', guard):
            yield
        lookup.assert_not_called()
        attempt.assert_not_called()


def run():
    with tempfile.TemporaryDirectory(prefix='stella-context-') as tmp, patch.dict(
            os.environ, LEGAL_KB_RUNTIME_DIR=tmp, LEGAL_KB_DB_PATH=str(Path(tmp) / 'unused.db'),
            LEGAL_KB_PRIVATE_ENV_PATH=str(Path(tmp) / 'empty.env'), STELLA_SEARCH_INDEX_DISABLED='1',
            RADAR_SCHEDULER_DISABLED='1'), offline():
        from backend import ai_context
        with patch.object(ai_context, 'CALL_AI', None):
            with fixture() as trial:
                cases = list(preference_cases(trial))
            for route in ('file', 'combined', 'hub'):
                for scenario in SCENARIOS:
                    with fixture() as trial:
                        cases.append(file_case(trial, route, scenario))
    summary = dict(cases=len(cases), failed_cases=sum(bool(item['failures']) for item in cases))
    for field in ('answer_calls', 'research_calls', 'planner_calls', 'parses', 'input_bytes'):
        summary[field] = sum(item[field] for item in cases)
    for group in ('input_checks', 'output_checks'):
        checks = {}
        for item in cases:
            for key, passed in item[group].items():
                counts = checks.setdefault(key, {'passed': 0, 'total': 0})
                counts['total'] += 1
                counts['passed'] += int(passed)
        summary[group] = checks
    return dict(suite_version=1, model='offline_fixture', summary=summary, cases=cases)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--json', action='store_true', help='Include checks and resource counts per case')
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    report = run()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print('离线模拟。按相同版本、入口和场景比较结果。')
        for case in report['cases']:
            print(case['route'], case['scenario'], ', '.join(case['failures']) or '通过')
        print(json.dumps(report['summary'], ensure_ascii=False, indent=2))
    sys.exit(int(bool(report['summary']['failed_cases'])))
