"""Anonymous local evidence, persisted message, opt-in summary and native Word checks."""
import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from fastapi import HTTPException
from PIL import Image

from backend import case_search_report as report, main


def judgment(index=1):
    return dict(title="甲公司与乙公司买卖合同纠纷案", case_number=f"（2025）示民终{index}号",
                court="示例市中级人民法院", source_kind="public_web", source_url=f"https://example.invalid/{index}",
                cause="买卖合同纠纷", body_fetched=True, judgment_date="2025-04-03",
                holding_original="凭证只载明箱数，不能单独据此认定合同约定货物已交付。其他理由。",
                semantic_assessment={"stance": "support", "reason": "签收时货品未经核对，不能单独认定交付。",
                                     "quote": "不能单独据此认定合同约定货物已交付。"})


def saved():
    cases = [judgment(1), judgment(2)]
    return {"question": "签收是否足以认定交付？", "model": "fixture", "context": {"type": "public_web_cases"},
            "sources": [{"source_type": "public_case", "url": c["source_url"], **report.report_evidence(c)} for c in cases]}


def fields(data, profile="standard"):
    return dict(report.report_draft(data), profile=profile, opinion="缺少品名的凭证不足以证明交付。",
                reference="应核对清单内容。", date="2026-10-09", submitter="测试提交人")


class ReportTests(unittest.TestCase):
    def test_rejects_leads_wrong_quote_and_shallow_hits(self):
        for change in ({"body_fetched": False}, {"case_number": ""}, {"source_kind":"digest"},
                       {"semantic_assessment":{"stance":"related","quote":judgment()["semantic_assessment"]["quote"]}},
                       {"semantic_assessment":{"stance":"support","quote":"这是完全不在裁判文书中的另一句话。"}},
                       {"semantic_assessment":{"stance":"support","quote":"单独据此认定合同约定货物已交付。"}}):
            with self.subTest(change=change):
                self.assertEqual(report.report_evidence({**judgment(), **change}), {})
        with self.assertRaisesRegex(ValueError, "原文"):
            report.report_draft({"sources":[{"source_type":"public_case","title":"摘要","quote":"网页报道"}]})

    def test_combination_only_accepts_cited_judicial_passages(self):
        c = judgment()
        evidence = report.report_evidence(c, passages="凭证只载明箱数，不能单独据此认定合同约定货物已交付。")
        self.assertTrue(evidence)
        data = saved()
        src = dict(source_type="public_web", citation_status="cited", url=c["source_url"], **evidence)
        data["sources"] = [src, src.copy(), {**src,"citation_status":"candidate"}, {**src,"source_type":"local_file"}]
        data["context"] = {"type":"combined", "kinds":["publicweb","files"],"files":{"caseTitle":"匿名案件"}}
        draft = report.report_draft(data)
        self.assertEqual(draft["profile"], "standard")
        self.assertEqual(len(draft["cases"]), 1)
        self.assertEqual(draft["cover"], "案件：匿名案件")
        data["sources"] = data["sources"][2:]
        with self.assertRaises(ValueError):
            report.report_draft(data)

    def test_date_fallback_must_be_signed(self):
        self.assertEqual(report._decision_date({"disposition":"发布日期2025年10月8日"}), "")
        self.assertEqual(report._decision_date({"disposition":"审判员 甲 二〇二五年十月二十一日 书记员 乙"}), "2025-10-21")
        self.assertEqual(report._decision_date({"judgment_date":"2025-02-30"}), "")

    def test_cause_uses_the_caption_not_the_search_question(self):
        data = saved()
        data["question"] = "仓储合同纠纷"
        data["sources"][0]["report_case"].update(cause="")
        data["sources"][1]["report_case"].update(cause="", title="匿名民事判决书")
        first, second = report.report_draft(data)["cases"]
        self.assertEqual(first["cause"], "买卖合同纠纷")
        self.assertEqual(second["cause"], "")

    def test_all_three_profiles_use_native_word_and_no_template_mark(self):
        data = saved()
        for profile in report.PROFILES:
            with self.subTest(profile=profile):
                content = report.render_report(data, fields(data, profile))
                with ZipFile(io.BytesIO(content)) as z:
                    self.assertFalse(any("media/" in f for f in z.namelist()))
                    self.assertIn(b"PAGE",z.read("word/footer1.xml"))
                    self.assertNotIn("〔".encode(), z.read("word/document.xml"))
                doc = Document(io.BytesIO(content))
                self.assertEqual(len(doc.sections),2)
                self.assertEqual(len(doc.tables),2)
                self.assertEqual([cell.text for cell in doc.tables[0].columns[0].cells],
                                 ["案号","审理法院","裁判日期","案由","审判程序","裁判要旨"])
                self.assertEqual(doc.tables[0].cell(2,1).text, "2025年4月3日")
                texts=[p.text for p in doc.paragraphs]
                self.assertIn("二〇二六年十月九日",texts)
                self.assertEqual("裁判观点及案例检索报告" in texts,profile=="topic")
                self.assertEqual(any(t.startswith("对本案的参考价值") for t in texts),profile!="compact")
                first = next(p for p in doc.paragraphs if p.text.endswith("纠纷案"))
                self.assertEqual(bool(first.paragraph_format.page_break_before),profile!="compact")
                quote=next(p for p in doc.paragraphs if p.text.startswith("“"))
                self.assertEqual(quote.text,"“凭证只载明箱数，不能单独据此认定合同约定货物已交付。”")
                self.assertTrue(any(run.bold and run.underline for run in quote.runs))

    def test_deletion_renumbers_and_original_cannot_be_replaced(self):
        data=saved()
        payload=fields(data, "compact")
        payload["cases"]=[dict(payload["cases"][1],digest="用户补正后的要旨。",date="")]
        doc=Document(io.BytesIO(report.render_report(data,payload)))
        self.assertEqual(doc.tables[0].cell(0,1).text,judgment(2)["case_number"])
        self.assertEqual(doc.tables[0].cell(2,1).text,"")
        self.assertIn("此项未填写", doc.part.part_related_by(RT.COMMENTS).blob.decode())
        self.assertEqual(len(doc.tables[0].cell(2,1)._tc.xpath(".//w:commentReference")), 1)
        self.assertEqual(doc.tables[0].cell(5,1).text,"用户补正后的要旨。")
        self.assertTrue(any(p.text.startswith("案例1：") for p in doc.paragraphs))
        for change in ({"cases":[]},{"profile":"../other"},{"cases":[{"number":"虚假案号"}]},
                       {"cases":[{**payload["cases"][0],"excerpt":"拼接引文"}]}):
            with self.assertRaises(ValueError):
                report.render_report(data,{**payload,**change})

    def test_origin_of_indexed_copy_stays_visible_outside_the_quote(self):
        data = saved()
        data["sources"][0]["report_case"]["indexed_copy"] = True
        payload = fields(data)
        payload["cases"][0] = dict(payload["cases"][0], indexed_copy=False)
        doc = Document(io.BytesIO(report.render_report(data,payload)))
        self.assertNotIn("原站待核", doc.tables[0].cell(5,1).text)
        self.assertIn("原站待核", doc.part.part_related_by(RT.COMMENTS).blob.decode())
        self.assertEqual(len(doc.tables[0].cell(5,1)._tc.xpath(".//w:commentReference")), 1)
        self.assertEqual(len(doc.tables[1].cell(5,1)._tc.xpath(".//w:commentReference")), 0)
        self.assertNotIn("原站待核", doc.tables[1].cell(5,1).text)
        self.assertFalse(any("原站待核" in p.text for p in doc.paragraphs))

    def test_saved_history_to_export_uses_current_logo_only(self):
        data=saved()
        key="ask_history_public_web_cases__chat_test"
        records=[{"id":"u1","role":"user","content":data["question"],"ts":1000},
                 {"id":"a1","role":"ai","content":"答案不能当作原文","sources":data["sources"],"ts":1001}]
        output=io.BytesIO()
        Image.new("RGB",(80,30),"blue").save(output,"PNG")
        logo="data:image/png;base64,"+base64.b64encode(output.getvalue()).decode()
        with tempfile.TemporaryDirectory() as tmp, patch.object(main,"DB_PATH",Path(tmp)/"test.db"), \
                patch("backend.ai_context.CALL_AI", None), patch.object(main,"_call_ai_with_fallback",new_callable=AsyncMock) as ai:
            main.init_db()
            main.save_ai_ask_history(main.AIAskHistoryPayload(history_key=key, context=data["context"], records=records))
            draft=main.prepare_case_report("a1")
            self.assertEqual(draft["profile"],"compact")
            self.assertEqual(len(draft["cases"]),2)
            for value in ("",logo):
                with patch("backend.appearance.get_appearance",return_value={"firm_logo":value}):
                    response=main.export_case_report("a1", dict(draft, opinion="交付有待核实。"))
                doc=Document(io.BytesIO(response.body))
                self.assertEqual(len(doc.sections[0].header._element.xpath(".//w:drawing")),int(bool(value)))
                self.assertEqual(len(doc.sections[1].header._element.xpath(".//w:drawing")),0)
                self.assertNotIn("答案不能当作原文",doc._element.xml)
                self.assertTrue(any('交付有待核实。' in p.text for p in doc.paragraphs))
            with self.assertRaises(HTTPException):
                main.export_case_report("a1", {"profile":"bad"})
            ai.assert_not_awaited()


class ReportSummaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_six_saved_decisions_four_old_cards_and_two_verified_comparisons(self):
        from backend.public_case_discovery import _parse_document
        from backend.public_case_sources import preview_source, result_sources, saved_reference, cached_judgment
        data = dict(context={'type':'public_web_cases'},question='检索支持《验收书》不足以证明交付的案例',answer='',sources=[])
        cases=[]
        for i in range(6):
            number=f'（2024）示民申{i+1}号'
            title='买卖合同纠纷再审审查民事裁定书'
            url=f'https://www.chinalawyer.co/blog/anonymous-{i}'
            term='收据' if i==2 else '验收书'
            quote=f'仅凭{term}无法证明货物已实际交付。'
            body=('某省高级人民法院\n'+number+'\n再审申请人甲。被申请人乙。'+'甲申请再审称，货物已经交付。'*20+
                  '本院经审查认为，'+quote+'裁定如下：驳回甲的再审申请。审判长 王某 二〇二四年五月十日 书记员 李某')
            case=_parse_document(title,url,body,[],indexed=True,keep_text=True)
            case['semantic_assessment']=dict(stance='analogy' if i<4 else 'related',quote=quote,
                point='只记载箱数不足以认定完成交付。',difference='未披露是否另行复验。',counter_review={'verdict':'analogous'})
            cases.append(case)
            data['answer']+=f'## {i+1}. {title}\n案号：{number}；法院：某省高级人民法院\n法院说理：\n> {quote}\n来源：索引留存\n[查看原文]({url})\n'
            src=dict(title=title,url=url,source_type='public_case')
            if i<4:src.update(report.report_evidence(case))
            data['sources'].append(src)
        with tempfile.TemporaryDirectory() as tmp,patch('backend.public_case_web._cache_path',return_value=Path(tmp)/'anonymous.db'):
            initial=report.report_draft(data)
            self.assertEqual(len(initial['cases']),4)
            self.assertEqual([x['position'] for x in initial['unavailable']],[4,5])
            self.assertEqual(initial['cases'][2]['stance'],'different')
            saved_sources=result_sources(cases)
            self.assertTrue(all(c.get('report_case') and '_source_text' not in c for c in saved_sources))
            self.assertTrue(all('_source_text' not in c for c in cases))
            with patch('backend.public_case_sources._restore',side_effect=AssertionError('must reuse verified cache')):
                for i in range(6):
                    response=await preview_source(data,i)
                    self.assertIn(cases[i]['case_number'],response['body_text'])
                    self.assertTrue(response['indexed_copy'])
                draft=report.report_draft(data)
                self.assertEqual([c['source_position'] for c in draft['cases']],list(range(6)))
                self.assertEqual([c['stance'] for c in draft['cases'][-2:]],['related','related'])
                self.assertFalse(draft['unavailable'])
                records=[dict(id='u6',role='user',content=data['question'],ts=1000),
                         dict(id='a6',role='ai',content=data['answer'],sources=data['sources'],ts=1001)]
                with patch.object(main,'DB_PATH',Path(tmp)/'history.db'),patch('backend.ai_context.CALL_AI',None):
                    main.init_db()
                    main.save_ai_ask_history(main.AIAskHistoryPayload(history_key='ask_history_public_web_cases__chat_six',
                        context=data['context'], records=records))
                    self.assertEqual(main.prepare_case_report('a6')['cases'],draft['cases'])
                    for i in range(6):
                        preview=await main.preview_public_case_source('a6',i)
                        self.assertEqual(preview['case_number'],cases[i]['case_number'])
                    with self.assertRaises(HTTPException) as exc:
                        await main.preview_public_case_source('a6',6)
                    self.assertEqual(exc.exception.status_code,422)
                    with patch('backend.appearance.get_appearance',return_value={}):
                        exported=main.export_case_report('a6',fields(data))
                    self.assertEqual(len(Document(io.BytesIO(exported.body)).tables),6)
                for profile in report.PROFILES:
                    doc=Document(io.BytesIO(report.render_report(data,fields(data,profile))))
                    self.assertEqual([table.cell(0,1).text for table in doc.tables],[c['case_number'] for c in cases])
                    self.assertIn('文书对象有别',doc.tables[2].cell(5,1).text)
                    self.assertIn('仅作对照',doc.tables[5].cell(5,1).text)
            ref=saved_reference(data,5)
            for change in [dict(number=cases[0]['case_number']),dict(quote='本院未认定交付事实，故而支持全部请求。'),
                           dict(url='https://example.invalid/another')]:
                self.assertIsNone(cached_judgment(dict(ref,**change)))
            with patch('backend.public_case_sources._restore',return_value=None):
                bad=dict(data,answer=data['answer'].replace('无法证明货物已实际交付','可以证明货物已实际交付'))
                self.assertTrue((await preview_source(bad,5))['excerpt_only'])
                self.assertEqual(len(report.report_draft(bad)['cases']),4)
            self.assertIsNone(saved_reference(dict(data,context={'type':'other'}),5))
            self.assertIsNone(saved_reference(dict(data,answer=data['answer']*2),5))

    async def test_preview_uses_saved_source_only_and_never_accepts_a_different_decision(self):
        from backend.public_case_sources import preview_source
        data=saved()
        data['sources'][0].update(title='裁判原文',url='https://example.invalid/1')
        with tempfile.TemporaryDirectory() as tmp,patch('backend.public_case_web._cache_path',return_value=Path(tmp)/'anonymous.db'),\
                patch('backend.public_case_transport.CaseRoutes') as client:
            result=await preview_source(data,0)
            self.assertTrue(result['excerpt_only'])
            self.assertNotIn('body_text',result)
            client.assert_not_called()
            with self.assertRaises(ValueError):
                await preview_source(data,-1)

    async def test_archive_timeout_then_exact_docket_and_passage_are_cached(self):
        from backend.public_case_sources import preview_source
        import httpx
        title = '买卖合同纠纷再审审查民事裁定书'
        url = 'https://zh.wikisource.org/zh-hans/' + title
        quote = '仅凭对账单无法证明货物已实际交付。'
        body = ('某省高级人民法院\n（2024）示民申1号\n再审申请人甲。被申请人乙。' +
                '甲申请再审称，货物已经交付。'*20 + '本院经审查认为，'+quote+
                '裁定如下：驳回甲的再审申请。审判长 王某 二〇二四年五月十日 书记员 李某')
        data = dict(question='不应发送的问题',sources=[dict(source_type='public_case',url=url,title=title,
                    case_number='（2024）示民申1号',excerpt=quote)])
        other = body.replace('示民申1号','示民申2号')
        mismatch = body.replace('无法证明','足以证明')
        with tempfile.TemporaryDirectory() as tmp,patch('backend.public_case_web._cache_path',return_value=Path(tmp)/'anonymous.db'),\
                patch('backend.public_case_transport.CaseRoutes.public_get',side_effect=httpx.ConnectTimeout('timeout')) as site,\
                patch('backend.public_case_indexes.search_exa',return_value=[(title,url,'',t) for t in [other,mismatch,body]]) as lookup:
            for _ in range(2):
                checked=await preview_source(data,0)
                self.assertEqual(checked['body_text'],body)
                self.assertTrue(checked['indexed_copy'])
            site.assert_awaited_once()
            lookup.assert_awaited_once_with([title,'（2024）示民申1号'],('zh.wikisource.org',),page_chars=15000)

    async def test_ai_receives_only_issue_and_passages_and_validates_each_anchor(self):
        data=saved()
        data["sources"][1]["report_case"].update(excerpt="第二案中签收凭证足以证明交付。",focus="足以证明交付。")
        payload=fields(data)
        model_json={"cases":[{"id":i,"digest":"限定条件。","support":c["excerpt"]} for i,c in enumerate(payload["cases"],1)],
                    "opinion":"仅凭签字能否认定交付取决于签收单是否记载品名。","reference":"核实品名。"}
        model=AsyncMock(return_value=({}, "fixture"))
        async def run():
            return await report.summarize_report(data,payload,model="fixture",call=model,
                                                  extract=lambda content:(json.dumps(model_json),"","stop"))
        self.assertEqual((await run())["reference"],model_json["reference"])
        self.assertTrue(model.await_args.kwargs["single_attempt"])
        user=json.loads(model.await_args.args[1][1]["content"])
        self.assertEqual(set(user),{"issue","cases"})
        self.assertEqual(set(user["cases"][0]),{"id","text"})
        model_json["cases"][1]["support"]=model_json["cases"][0]["support"]
        with self.assertRaisesRegex(ValueError,"原文核对"):
            await run()
