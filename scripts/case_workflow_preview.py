"""Disposable anonymous workbench demo. Never imports backend.main or live data.

Run: python3 scripts/case_workflow_preview.py --port 8769
Model/OCR responses are clearly labeled fixtures; PDF/Office output is real.
"""
from __future__ import annotations
import argparse
import json
import re
import sqlite3
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fitz
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from backend.case_workflows import register_case_workflow_routes
from backend.case_files import register_case_file_routes
from backend.case_automation import ensure_case_automation_schema, get_folder_binding
from backend.agent_tasks import add_schema, register_agent_task_routes
from backend.agent_policy import before_request
from backend import download_center
from backend.research_routes import CaseResearchBriefPayload, create_case_brief_ai_router, persist_case_research_brief


def create_preview_app(runtime=None, *, vision=False):
    temporary = None
    if runtime is None:
        temporary = tempfile.TemporaryDirectory(prefix='stella-workflow-preview-')
        runtime = Path(temporary.name)
    runtime = Path(runtime); runtime.mkdir(exist_ok=True, parents=True)
    root = runtime / '匿名材料';root.mkdir(exist_ok=True)
    db = runtime / 'fixture.db'
    with sqlite3.connect(db) as conn:
        add_schema(conn)
        conn.execute("""CREATE TABLE IF NOT EXISTS research_projects(
            id INTEGER PRIMARY KEY,case_id INTEGER,name TEXT,issues TEXT DEFAULT '',case_info TEXT DEFAULT '',updated_at TEXT DEFAULT '')""")
        conn.execute("INSERT OR IGNORE INTO research_projects (id,case_id,name,case_info) VALUES (1,1,'匿名研究项目','合同约定的价款为10000元。')")
        conn.execute('CREATE TABLE IF NOT EXISTS articles(id INTEGER PRIMARY KEY,title TEXT,summary TEXT,content TEXT)')
        conn.execute('INSERT OR REPLACE INTO articles VALUES(1,?,?,?)', ('合同履行与付款抗辩研究', '匿名夹具',
                     '合同价款与实际付款应结合合同约定及付款凭证核对，不能将请求直接当作已证明事实。' * 5))
        conn.execute('CREATE TABLE IF NOT EXISTS research_project_articles(case_id INTEGER,article_id INTEGER, UNIQUE(case_id,article_id))')
        conn.execute("""CREATE TABLE IF NOT EXISTS case_manager_cases(
            id INTEGER PRIMARY KEY,title TEXT,case_type TEXT,source_status TEXT,memo TEXT DEFAULT '')""")
        conn.execute('INSERT OR IGNORE INTO case_manager_cases (id,title,case_type,source_status) VALUES(1,?,?,?)',('匿名合同纠纷','民事','active'))
        conn.execute('INSERT OR IGNORE INTO case_manager_cases (id,title,case_type,source_status) VALUES(2,?,?,?)',('另案演示（匿名）','民事','active'))
        conn.execute("""CREATE TABLE IF NOT EXISTS case_manager_parties(
            id INTEGER PRIMARY KEY,case_id INTEGER,party_group TEXT,role TEXT,name TEXT,sort_order INTEGER)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS case_manager_case_numbers(
            id INTEGER PRIMARY KEY,case_id INTEGER,number_type TEXT,case_no TEXT,court TEXT,sort_order INTEGER)""")
    def raw_db():
        conn = sqlite3.connect(db)
        conn.row_factory = sqlite3.Row
        return conn
    @contextmanager
    def get_db():
        conn=raw_db()
        try:yield conn
        finally:conn.close()
    ensure_case_automation_schema(get_db)
    with get_db() as conn:
        path = str(root.resolve())
        identity = root.stat()
        conn.executemany(
            "INSERT OR REPLACE INTO case_manager_folder_bindings "
            "(case_id,folder_path,real_path,inode,device_id,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
            [(case_id,path,path,identity.st_ino,identity.st_dev,'','') for case_id in (1, 2)]
        )
        conn.commit()
    for name,lines in [('01_合同.pdf',['匿名合同','价款为10000元。','付款日期为2026年1月1日。']),('02_付款凭证.pdf',['匿名付款凭证','2026年1月1日付款10000元。'])]:
        if not (root/name).exists():
            with fitz.open() as document:
                page=document.new_page()
                for i,line in enumerate(lines):page.insert_text((60,90+i*32),line,fontname='china-s',fontsize=14)
                document.save(root/name)
    (root/'03_草稿.txt').write_text('价款为10000元。付款日期为2026年1月1日。已支付全部价款。',encoding='utf-8')
    def parse(path,consent):
        if path.suffix=='.pdf':
            with fitz.open(path) as document:return {'content':'\n'.join(page.get_text() for page in document)}
        if path.suffix == '.png':
            if vision:
                raise AssertionError('a configured vision model must receive the image directly')
            return {'needs_ocr': not consent, 'content': '甲公司向乙公司支付货款10000元。' if consent else ''}
        return {'content':path.read_text(encoding='utf-8')}
    analysis_attempts = {}
    async def ai(model,messages):
        before_request(model)
        if any(isinstance(message['content'], list) for message in messages):
            return '甲公司向乙公司支付货款10000元。', '', model
        data=next(json.loads(message['content']) for message in messages if message['role']=='user' and 'validation' not in json.loads(message['content']));rows=[]
        if 'excerpts' in data and ('templates' in data or 'template' in data):
            excerpt = next((item for item in data['excerpts'] if item['path'] == '可视化核验.txt'), data['excerpts'][0])
            quote = excerpt['text'].strip().splitlines()[0]
            if 'templates' in data:
                return json.dumps({'recommendations': [
                    {'template_id': identity, 'reason': reason, 'chunk_id': excerpt['id'], 'quote': quote}
                    for identity, reason in [('fund-flow', '材料记录付款双方和金额，适合标注资金方向。'),
                                             ('payment-ledger', '逐笔核对金额及凭证。')]
                ]}), '', model
            template = data['template']
            ref = {'id': 'ref1', 'chunk_id': excerpt['id'], 'quote': quote}
            grounded = {'status': 'supported', 'source_ids': ['ref1']}
            document = {'title': template['name'], 'layout': template['layout'], 'sources': [ref], 'warnings': []}
            if template['layout'] in {'table', 'comparison'}:
                document.update(columns=[{'id': 'item', 'label': '项目'}, {'id': 'amount', 'label': '金额'}],
                                rows=[{'id': 'receipt', 'cells': ['货款', '10000元'], **grounded}])
            else:
                document.update(nodes=[{'id': 'payer', 'label': '甲公司', **grounded}, {'id': 'payee', 'label': '乙公司', **grounded}],
                                edges=[{'id': 'payment', 'from': 'payer', 'to': 'payee', 'label': '货款10000元', **grounded}])
            return json.dumps({'document': document}), '', model
        if 'positions' in data and 'target' in data and 'document' in data:
            return json.dumps({'operations': [{'op': 'update', 'kind': 'node', 'id': data['target']['id'],
                                              'fields': {'label': '乙公司（收款方）'}}]}), '', model
        if 'events' in data:
            items=data['events']
            return json.dumps({'conflicts':[{'event_ids':[items[0]['id'],items[1]['id']], 'reason':'匿名测试：不同文件对同一付款事项的说法待核对'}] if len(items)>1 else []}), '', model
        if 'goal' in data:
            source=data['sources'][0]
            goal=data['goal'];analysis_attempts[goal]=analysis_attempts.get(goal,0)+1
            if '匿名校验纠正' in goal and analysis_attempts[goal]==1:
                return 'invalid-json', '', model
            suggestions = [
                ('合同与付款凭证的对应关系', 'issue', '合同记载价款10000元，需结合付款凭证核对是否属于本合同。', '核对付款备注与合同编号。'),
                ('款项归属', 'issue', '仅凭合同文字不能确认具体款项的归属，需核对付款主体。', '核对付款方及收款方。'),
                ('付款期限', 'issue', '合同记载付款日期为2026年1月1日；实际履行时间尚待凭证核对。', '核对凭证日期与合同期限。'),
                ('履行情况', 'issue', '当前材料包含合同约定，实际交付情况仍需相应记录支持。', '补充交付记录。'),
                ('材料版本', 'gap', '签章与补充协议是否齐全，仍需回看原件确认。', '核对签章页和补充协议。'),
                ('送达记录', 'gap', '如需分析催告效果，应另行核对相应送达材料。', '按分析目标补充送达凭证。'),
                ('结算依据', 'issue', '合同价款与最终结算是否一致，不能仅凭本段判断。', '核对结算确认材料。'),
                ('款项用途', 'issue', '款项对应哪项合同义务仍待核对，不能直接视为全部履行。', '核对款项用途。'),
                ('合同载明的价款', 'statement', '合同载明价款10000元，属于材料陈述。', '回看合同原件。')]
            return json.dumps({'items':[{'title': title, 'type': kind, 'analysis': analysis,
                'evidence':[{'source_id':source['id'],'passage_id':source['passages'][0]['id']}],
                'follow_up': action} for title, kind, analysis, action in suggestions]}), '', model
        if '案件关联知识助手' in messages[0]['content']:
            if 'article' not in data:
                source=data['sources'][0]
                return json.dumps({'topics':[{'question':'合同价款与付款履行如何核对','terms':['合同','付款','价款'],
                    'evidence':[{'source_id':source['id'],'quote':source['text'].strip()[:700]}]}]}),'','匿名演示模型'
            article=data['article'];fragment=article['fragments'][0];sources=data['sources']
            return json.dumps({'article_id':article['id'],'applicability':'direct','types':['support','risk'],
                'topic_ids':[data['topics'][0]['id']],
                'reason':'匿名演示：文章讨论合同价款与实际付款的对应关系，可用于核查本案合同约定和付款凭证，并提醒不能将尚未核实的请求当作已证明事实。此处为测试夹具，不代表真实模型分析。',
                'limits':'须核对实际付款对应关系，文章所引法源未作现行效力核验。',
                'article_evidence':[{'fragment_id':fragment['id'],'quote':fragment['text'][:100]}],
                'case_evidence':[{'source_id':sources[0]['id'],'quote':sources[0]['text'].strip()[:700]}] if sources else []}),'','匿名演示模型'
        if 'claims' not in data and 'document_items' not in data:
            rows=[]
            for source in data['sources']:
                dates=re.findall(r'2026年\s*1月\s*1日',source['text'])
                date=dates[0] if dates else ''
                rows.append({'source_id':source['id'],'date_text':date,'actors':'','description':'匿名事件：'+source['text'].strip()[:200],'topic':'付款','category':'履行付款' if '付款' in source['path'] else '合同订立','quote':source['text'].strip()})
            return json.dumps({'events':rows}), '', '匿名演示模型'
        if 'document_items' in data:
            source=data['sources'][0]
            return json.dumps({'title':Path(data['path']).stem,'summary':'匿名夹具：'+source['text'].strip(),'purpose':'证明文书中对应的合同约定或付款情况','quotes':[{'source_id':source['id'],'quote':source['text'].strip()}]}), '', '匿名演示模型'
        for claim in data['claims']:
            # A deliberate disagreement, only for the anonymous review example.
            if claim['claim']=='合同约定价款为10万元。':
                contract = next((s for s in data['sources'] if '价款为10000元。' in re.sub(r'\s+', '', s['text'])), None)
                if contract:
                    quote = next(line for line in contract['text'].splitlines() if '价款为10000元。' in re.sub(r'\s+', '', line))
                    rows.append(dict(id=claim['id'], status='contradicted',
                        reason='合同写的是 1 万元，文书写的是 10 万元，相差 9 万元。请核实是否另有变更价款的补充协议。',
                        evidence=[dict(source_id=contract['id'], quote=quote)]))
                    continue
            source=next((s for s in data['sources'] if re.sub(r'\s+','',claim['claim']) in re.sub(r'\s+','',s['text'])),None)
            quote = source['text'].strip() if source else ''
            rows.append({'id':claim['id'],'status':'supported' if source else 'not_found','reason':'匿名演示：逐字匹配；不代表真实AI能力。','evidence':[{'source_id':source['id'],'quote':quote}] if source else []})
        return json.dumps({'results':rows}), '', '匿名演示模型'
    frontend=Path(__file__).resolve().parents[1]/'frontend'
    app=FastAPI();app.state.preview_temp=temporary;app.state.preview_root=root
    async def fixture_vision(_model):
        return vision
    # Keep the offline model selected through document_model and the task's model check.
    from backend import ai_config
    fixture_models = patch.object(ai_config, 'ALLOWED_MODELS', ai_config.ALLOWED_MODELS | {'fixture-model'})
    app.router.add_event_handler('startup', fixture_models.start)
    app.router.add_event_handler('shutdown', fixture_models.stop)
    vision_patch = patch('backend.ai_capabilities.resolve_image_input', fixture_vision)
    app.router.add_event_handler('startup', vision_patch.start)
    app.router.add_event_handler('shutdown', vision_patch.stop)
    with patch.object(download_center, '_store', download_center.DownloadStore(runtime / 'downloads')):
        download_center.register_download_center_routes(app, get_db)
    register_case_file_routes(app,get_db,frontend,parse_file=parse,call_ai=ai)
    workflows=register_case_workflow_routes(app,get_db,frontend,parse_file=parse,call_ai=ai,require_action=lambda request:None)
    async def brief_ai(model, messages):
        data = json.loads(messages[-1]['content'])
        text = data.get('现有草稿') or '合同约定的价款为10000元。实际付款情况待核。'
        if data.get('修改要求'):
            text += '\n待补核查：' + data['修改要求']
        return text, '', '匿名演示模型'
    app.include_router(create_case_brief_ai_router(
        raw_db, workflows=workflows, call_ai=brief_ai, require_action=lambda request:None,
    ))
    register_agent_task_routes(app,get_db,workflows,require_action=lambda request:None,
        models=lambda:{'items':[{'value':'fixture-model','label':'匿名演示模型'}],'default_model':'fixture-model'})
    app.mount('/static',StaticFiles(directory=frontend),name='static')
    @app.get('/api/case-research/cases/{case_id}/articles')
    def linked_articles(case_id:int, recommend:bool=True):
        with get_db() as conn:
            rows = conn.execute('SELECT article_id FROM research_project_articles WHERE case_id=?', (case_id,))
            project = conn.execute('SELECT * FROM research_projects WHERE case_id=?', (case_id,)).fetchone()
            case = conn.execute('SELECT * FROM case_manager_cases WHERE id=?', (case_id,)).fetchone()
            return {'articles': [{'id': row['article_id']} for row in rows],
                    'project': dict(project) if project else None,
                    'case': dict(case) if case else None, 'recommendations': [], 'search_info': {}}
    @app.put('/api/case-research/cases/{case_id}/brief')
    def save_brief(case_id:int, payload:CaseResearchBriefPayload):
        def ensure_project(conn, identifier):
            return conn.execute('INSERT INTO research_projects (case_id,name) VALUES (?,?)',
                                (identifier,'匿名研究项目')).lastrowid
        return persist_case_research_brief(raw_db, ensure_project, case_id, payload)
    @app.post('/api/case-research/cases/{case_id}/articles/{article_id}')
    def link_article(case_id:int,article_id:int):
        with get_db() as conn:
            conn.execute('INSERT OR IGNORE INTO research_project_articles VALUES(?,?)',(case_id,article_id));conn.commit()
        return {'success':True}
    @app.get('/api/case-manager/case-lookup')
    def lookup():return {'items':[{'id':1,'title':'匿名合同纠纷','case_type':'民事'},
                                 {'id':2,'title':'另案演示（匿名）','case_type':'民事'}],'has_more':False}
    @app.get('/api/case-manager/cases/{case_id}/folder-binding')
    def binding(case_id:int):return get_folder_binding(get_db,case_id,required=True)
    @app.middleware('http')
    async def fixture_banner(request,call_next):
        response=await call_next(request)
        # Display a clear fixture banner in the workbench, without editing product code.
        if request.url.path=='/case-workflows':
            body=b''.join([chunk async for chunk in response.body_iterator]).decode('utf-8')
            body=body.replace('STELLA · 办案工作台','匿名调试预览 · AI响应为测试夹具，未调用真实模型')
            from fastapi.responses import HTMLResponse
            return HTMLResponse(body,headers={'Cache-Control':'no-store'})
        return response
    return app

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=8769);parser.add_argument('--runtime',type=Path)
    parser.add_argument('--vision', action='store_true')
    args=parser.parse_args()
    import uvicorn
    uvicorn.run(create_preview_app(args.runtime,vision=args.vision),host='127.0.0.1',port=args.port,log_level='warning')
