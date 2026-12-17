"""Offline cold-index retrieval benchmark. Run with python tests/benchmark_case_folder_recall.py.

Each fictional matter has its own folder and binding. Real inventory, parsing,
ranking, page selection and image rendering run with no model credentials. The
planner returns no additional actions, so misses measure unaided retrieval. A
vision request returns the exact transcription of that page, including decoys.
We count actual calls during retrieval, excluding answer generation. No claims
about recognition quality, answer correctness or provider latency are implied.
"""
import argparse
import asyncio
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import AsyncMock, patch

import fitz
from docx import Document
from fastapi import HTTPException


@dataclass(frozen=True)
class Matter:
    group: str
    actor: str
    topic: str
    question: str
    source: str
    page: int
    fact: str
    medium: str
    long_reply: bool = False
    scan_packet: tuple = ()


# Questions and answer keys are fixed before retrieval. The fake planner never
# receives the key, expected source name, expected locator or target phrase.
CASES = (
    Matter('陈述', '青棠厂', '屋面漏水', '青棠厂怎样陈述屋面漏水的原因？',
           '青棠厂/庭后补交/补充陈述.pdf', 2, '暴雨前排水沟已经堵塞', 'scan', True),
    Matter('陈述', '柏舟社', '返工', '对于返工次数，柏舟社当庭怎么说？',
           '法庭记录/询问笔录.pdf', 4, '只返修过两批木板', 'text'),
    Matter('陈述', '星帆站', '签收', '星帆站对签收人身份作了什么陈述？',
           '星帆站/庭后/书面回复.docx', 0, '收件人是临时门卫', 'docx', True),
    Matter('陈述', '浅岸行', '钥匙移交', '浅岸行就钥匙移交作何解释？',
           '补交/乙卷/042.txt', 0, '钥匙放在值班室抽屉', 'txt'),
    Matter('意见', '云沐社', '样品封存', '云沐社对样品封存提出了哪些质证意见？',
           '云沐社/第二次开庭/质证意见.pdf', 1, '封条没有见证人落款', 'scan', True),
    Matter('意见', '原野坊', '估价', '原野坊对估价基准日有什么异议？',
           '委托评估/补充意见书.pdf', 3, '应当以交屋当天为准', 'text'),
    Matter('意见', '静滩厂', '扣款', '静滩厂的代理人对扣款依据如何表态？',
           '静滩厂/代理词.pdf', 2, '只能按已验收数量扣减', 'mixed', True),
    Matter('意见', '映禾队', '装卸费', '映禾队是否同意承担装卸费？',
           '08/006.docx', 0, '同意承担南门的一半', 'docx'),
    Matter('承诺', '雪竹所', '返还保证金', '雪竹所承诺何时返还保证金？',
           '雪竹所/庭后提交/承诺函.png', 1, '交接后七个工作日内', 'scan', True),
    Matter('承诺', '青松坊', '修复', '青松坊书面承诺的修复范围是什么？',
           '青松坊/往来函件/回复.pdf', 1, '无偿更换西侧三块玻璃', 'scan', True),
    Matter('承诺', '西栈行', '运费', '西栈行就运费垫付给过什么承诺？',
           '卷三/082.pdf', 1, '先垫付回程船费', 'scan'),
    Matter('承诺', '宁澜社', '付款', '宁澜社在调解时就付款期限如何承诺？',
           '调解笔录.pdf', 2, '秋收之前结清尾款', 'text'),
    Matter('常规', '春榆厂', '仓储合同', '春榆厂的仓储合同约定保管费是多少？',
           '合同/仓储合同.pdf', 12, '每吨每天四元', 'text'),
    Matter('常规', '岸矶所', '发票', '只看《发票确认单》第2页，岸矶所开票金额是多少？',
           '报账/发票确认单.pdf', 2, '票面金额六千八百元', 'scan'),
    Matter('常规', '茉泉铺', '对账', '茉泉铺对账后尚欠几笔货款？',
           '财务/茉泉铺对账记录.txt', 0, '还有两笔未付', 'txt'),
    Matter('负例', '白洲社', '迁出', '白洲社是否承诺限期迁出？', '', 0, '', 'absent', True),
    Matter('负例', '梧秋坊', '通风', '梧秋坊如何陈述通风设备故障原因？', '', 0, '', 'absent'),
)


# Independently proposed questions, kept separate for comparisons with the
# original run. The answer location still follows the same fixture generator.
VARIATIONS = (
    Matter('发言', '澄屿社', '展品损坏', '澄屿社在协调会上发言时，把展品损坏归咎于什么？',
           '澄屿社/协调会/发言提纲.pdf', 2, '展架翻倒时外壳裂开', 'scan', True),
    Matter('发言', '木棉坊', '广告投放', '木棉坊的代表发言时说，广告投放为什么停了？',
           '卷乙/会议纪要.pdf', 5, '平台临时调整了审核规则', 'text'),
    Matter('回函', '溪砚行', '授权期限', '溪砚行给对方的回函里说授权期限到哪一天？',
           '溪砚行/往来/回函.pdf', 1, '授权有效至九月十五日', 'scan', True),
    Matter('回函', '风涧馆', '借展', '借展能不能延期，风涧馆是怎么回函的？',
           '往来/第二批/附件三.docx', 0, '最多可以多展出十天', 'docx', True),
    Matter('回复', '榆灯社', '撤稿', '榆灯社对撤稿要求的回复是什么？',
           '榆灯社/往来邮件/回复.pdf', 3, '已将全文转为仅作者可见', 'mixed', True),
    Matter('回复', '藤月厂', '开模', '对方问什么时候开模，藤月厂怎么回复的？',
           '聊天备份/记录.txt', 0, '图纸定稿后三天内开始', 'txt'),
    Matter('确认', '青扇队', '排练场地', '青扇队最后确认的排练场地在哪儿？',
           '青扇队/场地确认单.png', 1, '地点改在东楼二层小剧场', 'scan', True),
    Matter('确认', '松庭坊', '图样版本', '松庭坊确认用的是哪个版本的图样？',
           '内卷/文件四.pdf', 6, '按五月十二日修订稿制作', 'text', True),
    Matter('无关键词', '雾汀社', '库存报废', '雾汀社就库存报废是怎么回复的？',
           '03/A-018.pdf', 1, '发霉的二十箱已经销毁', 'scan'),
    Matter('无关键词', '岫石所', '底片归属', '岫石所的回函里，底片归属是怎么写的？',
           '08/037.pdf', 3, '底片由摄影师本人留存', 'scan', True),
    Matter('难题', '白沙馆', '闭馆检修', '白沙馆开会时提过，哪几天暂停对外开放？',
           '乙册/12.pdf', 7, '周二至周四不接待访客', 'mixed', True),
    Matter('难题', '苇渡社', '布景拆除', '散场以后是谁负责把舞台收拾干净的，苇渡社发言时说过吗？',
           '卷四/附件五.pdf', 4, '由剧组安排工人拆台清场', 'scan', True),
)


def middle_pages():
    """Move a single statement through every interior page of a 14-page image PDF."""
    other = (
        ('仓库保管费', '仓储公司'), ('场地租赁费', '承租单位'), ('钢材运输费', '供货单位'),
        ('二次搬运费', '装卸公司'), ('材料检测费', '送检单位'), ('线路改造费', '安装公司'),
        ('垃圾清运费', '清洁公司'), ('安保服务费', '物业公司'), ('设备调试费', '设备厂家'),
        ('临时用电费', '用电单位'), ('现场测量费', '勘查单位'), ('管道清洗费', '维修公司'),
        ('吊车进场费', '吊装公司'), ('样品制作费', '采购部门'),
    )

    def reply(topic, payer):
        return (f'岚谷厂关于{topic}的答复如下。根据双方签署的补充合同，'
                f'该笔款项由{payer}负责垫付。结算时凭相关票据核销。')

    target = reply('防水维修费', '施工单位')
    decoys = [reply(*pair) for pair in other]
    assert all(len(text) == len(target) and '防水维修费' not in text for text in decoys)
    for page in [*range(2, 14), 0]:
        # The same 13 distractors always surround the target. The negative
        # control adds a fourteenth unrelated reply instead of the target.
        pages = decoys[:-1] if page else decoys
        if page:
            pages.insert(page - 1, target)
        yield Matter('中间页' if page else '负例', '岚谷厂', '防水维修费',
                     '岚谷厂关于防水维修费是怎么答复的？', '情况说明.pdf' if page else '',
                     page, '由施工单位负责垫付' if page else '', 'scan', scan_packet=tuple(pages))


def write_source(root, relative, pages, scans, transcriptions):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == '.docx':
        doc = Document()
        doc.add_paragraph(pages[0])
        doc.save(path)
    elif path.suffix == '.txt':
        path.write_text(pages[0], encoding='utf-8')
    else:
        with fitz.open() as pdf:
            for number, text in enumerate(pages, 1):
                page = pdf.new_page(width=320, height=145)
                box = fitz.Rect(10, 10, 310, 135)
                space = page.insert_textbox(box, text, fontsize=10, fontname='china-s')
                if space < 0 or ''.join(page.get_text().split()) != ''.join(text.split()):
                    raise ValueError(f'测试原文未正确写入 {relative} 第{number}页')
                if number in scans:
                    png = page.get_pixmap(matrix=fitz.Matrix(2, 2)).tobytes('png')
                    transcriptions[path.name, number] = text
                    if path.suffix == '.png':
                        path.write_bytes(png)
                        return
                    pdf.delete_page(-1)
                    page = pdf.new_page(width=320, height=145)
                    page.insert_image(page.rect, stream=png)
                    assert not page.get_text()
            pdf.save(path)


def populate(root, case, product):
    scans = {}
    if case.scan_packet:
        write_source(root, '情况说明.pdf', case.scan_packet, range(1, len(case.scan_packet) + 1), scans)
        return scans
    if case.source:
        body = [f'记录续页。到场人员已核对。第{i + 1}项。' for i in range(max(case.page, 1))]
        body[-1] = f'{case.actor}就{case.topic}答复如下。{case.fact}。'
        images = range(1, len(body) + 1) if case.medium == 'scan' else [case.page] if case.medium == 'mixed' else []
        write_source(root, case.source, body, images, scans)
    reply = f'对方代理人答辩。不同意{case.actor}关于{case.topic}的主张，要求另行举证。'
    count = 9 if case.long_reply else 1
    write_source(root, f'对方提交/针对{case.actor}{case.topic}的答辩状.pdf',
                 [f'第{i}项。{reply}' for i in range(1, count + 1)],
                 range(1, count + 1) if case.long_reply else [], scans)
    write_source(root, f'参考资料/{case.topic}法规及案例摘录.txt',
                 [f'其他案件涉及{case.topic}，本摘录不记载本案事实。'], [], scans)
    write_source(root, '程序材料/送达回证.pdf', ['本次邮寄材料均已收到。'], [], scans)
    write_source(root, f'{product}/{case.actor}{case.topic}陈述意见承诺.txt',
                 ['隔离校验文稿不得入选。'], [], scans)
    other = root / '存档'
    other.mkdir()
    for i in range(101):
        (other / f'卷号{i:03d}.txt').write_text('收件目录复印件。', encoding='utf-8')
    return scans


async def measure(base, case):
    from backend import ai_capabilities, ai_input, case_files, case_folder_agent
    from backend.case_automation import bind_case_folder, ensure_case_automation_schema, get_case_folder_names
    from backend.file_text import read_docx

    def db():
        conn = sqlite3.connect(base / 'anonymous.db')
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys=ON')
        return conn

    root = base / 'case'
    root.mkdir(parents=True)
    with db() as conn:
        conn.executescript("CREATE TABLE case_manager_cases(id INTEGER PRIMARY KEY,title TEXT);"
                           "INSERT INTO case_manager_cases VALUES(1,'匿名样本');")
    case_files._ensure_schema(db)
    ensure_case_automation_schema(db)
    bind_case_folder(db, 1, str(root), root, root.stat())
    product = get_case_folder_names(db, root)['ai_answer']
    transcriptions = populate(root, case, product)
    calls, visual = [], []

    def parse(path, consent):
        assert not consent and path.suffix in {'.txt', '.docx'}
        return {'content': read_docx(path) if path.suffix == '.docx' else path.read_text(encoding='utf-8')}

    async def model(name, messages):
        ai_input.before_request()
        content = messages[-1]['content']
        if isinstance(content, list):
            assert any(part['type'] == 'image_url' and part['image_url']['url'].startswith('data:image/')
                       for part in content)
            match = re.search(r'文件：(.+)，第\s*(\d+)\s*页', content[0]['text'])
            key = match[1], int(match[2])
            visual.append(key)
            calls.append('vision')
            return transcriptions[key], '', name
        calls.append('planner')
        return '{"calls":[]}', '', name

    scope = {'case_id': 1, 'paths': ['__CASE_ROOT__'], 'case_read_mode': 'smart', 'planner': model}
    token = ai_input.SCOPE.set(ai_input.new_scope(case.question))
    error = None
    start = time.perf_counter()
    try:
        with patch.object(ai_capabilities, 'resolve_image_input', AsyncMock(return_value=True)):
            rows, _ = await case_folder_agent.retrieve(
                scope, case.question, 'offline-vision', db, parse, model, None, 20_000)
    except HTTPException as exc:
        if exc.status_code != 422:
            raise
        error = str(exc.detail)
        rows = []
    finally:
        elapsed = time.perf_counter() - start
        ai_input.SCOPE.reset(token)
    assert not any('隔离校验文稿' in r['chunk_text'] or Path(r['relative_path']).parts[0] == product for r in rows)
    matched = [r['locator'] for r in rows if r['relative_path'] == case.source
               and case.fact in ''.join(r['chunk_text'].split())
               and (not case.page or re.match(fr'第\s*{case.page}\s*页', r['locator']))]
    coverage = scope.get('file_reading', {})
    return dict(group=case.group, question=case.question, medium=case.medium,
                hit=bool(matched) if case.source else None, expected=case.source, page=case.page,
                matched=matched, error=error, opened=coverage.get('opened'), discovered=coverage.get('discovered'),
                returned=sorted({r['relative_path'] for r in rows}), visual_pages=visual,
                vision=len(visual), planner=calls.count('planner'), requests=len(calls), ms=round(elapsed * 1000, 1))


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--json', action='store_true', help='Include returned paths and visual page numbers')
    suite = parser.add_mutually_exclusive_group()
    suite.add_argument('--variations', action='store_true', help='Run the second set of phrasings and filenames')
    suite.add_argument('--middle-pages', action='store_true', help='Rotate a reply through pages 2–13 of a scanned PDF')
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    with tempfile.TemporaryDirectory(prefix='stella-recall-') as tmp:
        base = Path(tmp).resolve()
        os.environ.update(LEGAL_KB_RUNTIME_DIR=tmp, LEGAL_KB_DB_PATH=str(base / 'unused.db'),
                          LEGAL_KB_PRIVATE_ENV_PATH=str(base / 'empty.env'), STELLA_SEARCH_INDEX_DISABLED='1',
                          RADAR_SCHEDULER_DISABLED='1', STELLA_AI_MAX_FOREGROUND_REQUESTS='24')
        batch = middle_pages() if args.middle_pages else VARIATIONS if args.variations else CASES
        results = [await measure(Path(tempfile.mkdtemp(dir=base)), case) for case in batch]
    positives = [r for r in results if r['hit'] is not None]
    negative = [r for r in results if r['hit'] is None]
    summary = dict(hits=sum(r['hit'] for r in positives), positives=len(positives), negatives=len(negative),
                   negative_with_distractors=sum(bool(r['returned']) for r in negative),
                   empty_retrievals=sum(bool(r['error']) for r in results),
                   **{key: round(sum(r[key] for r in results), 1) for key in ('vision', 'planner', 'requests', 'ms')})
    summary['by_group'] = {}
    if args.middle_pages:
        summary['hit_pages'] = [r['page'] for r in positives if r['hit']]
        summary['max_vision_per_question'] = max(r['vision'] for r in results)
    for group in dict.fromkeys(r['group'] for r in positives):
        group_rows = [r for r in positives if r['group'] == group]
        summary['by_group'][group] = f"{sum(r['hit'] for r in group_rows)}/{len(group_rows)}"
    if args.json:
        print(json.dumps({'summary': summary, 'cases': results}, ensure_ascii=False, indent=2))
        return
    print('编号 题型 载体  命中 视觉 规划 请求 耗时ms ', '页码' if args.middle_pages else '问题')
    for i, r in enumerate(results, 1):
        label = {True: '命中', False: '漏检', None: '负例'}[r['hit']]
        detail = f"目标 {r['page'] or '无'} 识读 {[n for _, n in r['visual_pages']]}" if args.middle_pages else r['question']
        print(f"{i:02d} {r['group']} {r['medium']:6s} {label} {r['vision']:3d} {r['planner']:3d}"
              f" {r['requests']:3d} {r['ms']:7.1f}  {detail}")
    print(summary)
    print('只测召回。规划不追加工具，视觉按请求页返回模拟转写。负例仅统计召回干扰材料的次数。')


if __name__ == '__main__':
    asyncio.run(main())
