import unittest
from unittest.mock import AsyncMock, patch

from backend import main, national_law_workflow
from backend import national_law_mcp
from backend.library_law_review import law_candidate, law_document_kind, law_text_evidence, meeting_minutes_source


class NationalLawComparisonTests(unittest.IsolatedAsyncioTestCase):
    def test_kind_uses_enacting_body_and_publishing_instrument(self):
        for title, head, expected in (
            ('中华人民共和国行政诉讼法', '', '法律'),
            ('最高人民法院关于审理建设工程施工合同纠纷案件适用法律问题的解释（二）', '', '司法解释'),
            ('上海国际经济贸易仲裁委员会（上海国际仲裁中心）仲裁规则', '', '仲裁规则'),
            ('最高人民法院关于示例案件的规定', '法释〔2023〕11号', '司法解释'),
            ('中华人民共和国宪法', '', '宪法'),
            ('全国人民代表大会常务委员会关于《示例法》的解释', '', '法律解释'),
            ('示例管理办法', '中华人民共和国国务院令 第 321 号', '行政法规'),
            ('示例管理办法', '中华人民共和国司法部令第123号', '部门规章'),
            ('示例管理办法', '发文机关：国家税务总局 文号：国家税务总局令第61号', '部门规章'),
            ('示例项目规定', '（2018年3月27日国家发展改革委令第16号公布）已经国务院批准', '部门规章'),
            ('示例管理办法', '中华人民共和国国家监察委员会令第1号', '监察法规'),
            ('最高人民法院关于示例案件的规定', '文号：法〔2020〕202号 效力级别：司法解释', '司法文件'),
            ('最高人民法院关于示例案件的规定', '最高人民法院审判委员会第1888次会议通过', '司法解释'),
            ('示例市技术规定', '示例市人民政府发布（2012年5月17日示例市人民政府令第71号公布）', '地方政府规章'),
            ('示例管理办法', '示例市人民政府令 第12号', '地方政府规章'),
            ('示例管理办法', '示例省第十四届人民代表大会常务委员会第八次会议通过', '地方性法规'),
            ('示例管理办法', '第一条 参照国务院令第123号。', ''),
            ('示例管理办法', '示例市司法局关于印发本办法的通知', ''),
            ('最高人民法院关于示例工作的意见', '法发〔2022〕2号', '司法文件'),
            ('解读《中华人民共和国行政诉讼法》', '中华人民共和国主席令第一号', ''),
            ('中华人民共和国示例法（修订草案）', '', ''),
            ('示例仲裁规则新旧对比', '', ''),
        ):
            with self.subTest(title=title, head=head):
                self.assertEqual(law_document_kind({'title': title}, head), expected)
        self.assertEqual(law_document_kind({'title': '示例规则', 'category': '地方法规',
                         'issuer': '示例省人民代表大会常务委员会', 'bbbs': 'local'}), '地方性法规')
        self.assertEqual(law_document_kind({'title': '中华人民共和国示例法', 'bbbs': 'official',
                         'category': '行政法规'}), '行政法规')

    def test_court_meeting_minutes_sources_are_precise(self):
        nine = meeting_minutes_source('【九民纪要】最高人民法院关于印发《全国法院民商事审判工作会议纪要》的通知')
        eight = meeting_minutes_source('【八民纪要】最高人民法院关于印发《第八次全国法院民事商事审判工作会议（民事部分）纪要》的通知')
        self.assertIn('court.gov.cn', nine['url'])
        self.assertIn('sdcourt.gov.cn', eight['url'])
        self.assertIsNone(meeting_minutes_source('全国法院民商事审判工作会议纪要解读'))
        self.assertIsNone(meeting_minutes_source('全国法院民商事审判工作会议纪要实施意见'))
    async def evaluate(self, local, official):
        check = {'current': {'bbbs': 'law-1'}, 'preferred': None,
                 'status_changed': False, 'new_version_available': False}
        with patch.object(national_law_workflow, 'check_national_law_update', AsyncMock(return_value=check)), \
             patch.object(main._national_law_workflow, 'load_official_law_document', AsyncMock(return_value=({'bbbs': 'law-1'}, official, 'hash'))):
            return await main._national_law_workflow.evaluate_bound_law(
                {'title': '示例法规', 'content': local}, {'bbbs': 'law-1'})

    async def test_formatting_differences_do_not_report_revision(self):
        status, details = await self.evaluate('<p>第一条　示例规定。</p>', '<div><span>第一条</span> 示例规定。</div>')
        self.assertEqual(status, 'current')
        self.assertFalse(details['content_changed'])

    async def test_substantive_change_is_detected(self):
        status, details = await self.evaluate('<p>第一条 应当履行。</p>', '<p>第一条 可以履行。</p>')
        self.assertEqual(status, 'review')
        self.assertIn('应当履行', details['excerpts'][0]['local'])
        self.assertIn('可以履行', details['excerpts'][0]['official'])

    def test_library_candidates_exclude_commentary_drafts_and_slide_decks(self):
        for title in ('建工司法解释二培训笔记', '解读《公司法》', '中华人民共和国企业破产法（修订草案）'):
            self.assertFalse(law_candidate({'title': title}))
        title = '关于审理建设工程施工合同纠纷案件适用法律问题的解释'
        self.assertFalse(law_candidate({'title': title, 'source_filename': '建工司法解释二ppt(4).pdf'}))
        self.assertTrue(law_candidate({'title': title, 'source_filename': '司法解释.pdf'}))
        self.assertTrue(law_candidate({'title': '广州市城乡规划技术规定'}))

    def test_official_printed_contents_alone_are_not_a_difference(self):
        local = '示例法\n第一章 总则\n第一条 应当履行。'
        official = '示例法\n目 录\n第一章 总则\n第二章 附则\n第一章 总则\n第一条 应当履行。'
        self.assertEqual(law_text_evidence(local, official), [])
        self.assertTrue(law_text_evidence(local, official.replace('应当', '可以')))

    async def test_empty_text_requires_review(self):
        with self.assertRaises(main.NationalLawError):
            await self.evaluate('<p> </p>', '<p>第一条 示例规定。</p>')

    async def test_search_order_does_not_make_an_older_version_new(self):
        current = {'bbbs': 'new', 'published_at': '2024-01-01', 'status_code': 3}
        rows = [{'bbbs': 'old', 'published_at': '2020-01-01', 'status_code': 3,
                 'normalized_title': '示例法规'}, {**current, 'normalized_title': '示例法规'}]
        with patch.object(national_law_mcp, 'get_national_law_detail', AsyncMock(return_value=current)), \
             patch.object(national_law_mcp, 'search_national_laws', AsyncMock(return_value={'results': rows})):
            result = await national_law_mcp.check_national_law_update('new', '示例法规')
        self.assertFalse(result['new_version_available'])

    async def test_newer_published_version_is_detected(self):
        current = {'bbbs': 'old', 'published_at': '2020-01-01', 'status_code': 2}
        rows = [{'bbbs': 'new', 'published_at': '2024-01-01', 'status_code': 3,
                 'normalized_title': '示例法规'}]
        with patch.object(national_law_mcp, 'get_national_law_detail', AsyncMock(return_value=current)), \
             patch.object(national_law_mcp, 'search_national_laws', AsyncMock(return_value={'results': rows})):
            result = await national_law_mcp.check_national_law_update('old', '示例法规')
        self.assertTrue(result['new_version_available'])
        self.assertEqual(result['preferred']['bbbs'], 'new')
