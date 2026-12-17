import datetime as dt
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import zipfile

from openpyxl import Workbook

from backend.case_local_compute import calculate, table_query


class LocalCalculationTests(unittest.TestCase):
    def test_decimal_literals_rounding_and_dates(self):
        for expression, result in [
            ('0.1 + 0.2', '0.3'),
            ('9007199254740993.01 - 9007199254740993', '0.01'),
            ('1e60 + 0.0001 - 1e60', '0.0001'),
            ('round(-1.005, 2)', '-1.01'),
            ('sum([1, 2**3, abs(-3)]) + max(3, 4) - min(5, 1)', '15'),
            ('days("2024-02-28", "2024-03-01")', '2'),
            ("days('2024-03-01', '2024-02-28')", '-2'),
            ("days('20240228', '2024年3月1日')", '2'),
            ("days('2024-02-28T12:05:06Z', '20240301')", '2'),
            ("round(531722.35 * 0.0385 * days('2024-01-01','2025-01-01') / 365, 2)", '20527.4'),
            ("round(10000 * 0.05 * days('2025-01-01','2025-02-01') / 365, 2)", '42.47'),
        ]:
            with self.subTest(expression=expression):
                self.assertEqual(calculate(expression), result)

    def test_rejects_programs_objects_and_resource_amplification(self):
        for expression in [
            '', None, True, '1/0', '0 ** -1', 'days("2025-02-29","2025-03-01")',
            'open("x")', '__import__("os")', '1; x=2', '(1).__class__', 'True + 2',
            'sum([i for i in range(3)])', '(lambda:1)()', 'sum(*[1,2])', 'abs(x=3)', '1 # 注释',
            'f"{1+1}"', '"ab" * 40000', '[1] * 1000000', '2**2**100',
            '10 ** 500', '1e99999', '1e-99999', '1.2 ** .3', 'round(1, 99999)',
            '1+' * 100 + '1', '-' * 35 + '1', '3' * 1100,
        ]:
            with self.subTest(expression=expression), self.assertRaises(ValueError):
                calculate(expression)


class LocalTableTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.csv = self.root / '匿名流水.csv'
        self.csv.write_text('日期,流水号,姓名,摘要,金额\n'
                            '2024/2/1,01,甲,一月租金,"1,000.10"\n'
                            '2024-02-02,02,甲,二月租金,0.20\n'
                            '2024-02-02,02,甲,二月租金,0.20\n'
                            '2024-03-01,03,乙,三月租金,500\n'
                            '2024-03-03,04,甲,押金,900\n', encoding='utf-8-sig')

    def test_csv_filter_group_month_deduplicate_and_decimal_sum(self):
        result = table_query(self.csv, {
            'tool': 'table', 'id': 2, 'filters': [['摘要', 'contains', '租金']],
            'group_by': ['姓名'], 'month': '日期', 'distinct': ['流水号'], 'sum': '金额',
        })
        self.assertIn('工作表《CSV》', result)
        self.assertIn('第2–6行，计入3行，去重剔除1行', result)
        self.assertIn('["甲","2024-02"] 计数=2 金额合计=1000.3', result)
        self.assertIn('["乙","2024-03"] 计数=1 金额合计=500', result)
        self.assertIn('来源单元格 E2、E3', result)
        self.assertIn('来源单元格 E5', result)
        self.assertNotIn('900', result)

    def test_projection_ranges_filters_and_limit(self):
        result = table_query(self.csv, {
            'filters': [['金额', '>=', 500], ['日期', '<', '2024-03-02']],
            'select': ['流水号', '金额'], 'limit': 1,
        })
        self.assertIn('第2行 ["01","1,000.10"]', result)
        self.assertIn('仅展示1/2条结果', result)
        self.assertNotIn('甲', result)
        result = table_query(self.csv, {'filters': [['姓名', '=', '甲']], 'start_row': 2,
                                        'end_row': 5, 'count': True})
        self.assertIn('计数=3', result)
        self.assertIn('指定范围外未统计', result)
        self.assertNotIn('第6行', result)
        result = table_query(self.csv, {'filters': [['金额', '=', 0.2]], 'count': True})
        self.assertIn('计数=2', result)
        preview = table_query(self.csv, {'limit': 1})
        self.assertIn('后续行未读取', preview)
        self.assertNotIn('二月租金', preview)

    def test_xlsx_sheet_formula_omissions_and_dates(self):
        path = self.root / '明细.xlsx'
        book = Workbook()
        book.active.title = '说明'
        book.active.append(['字段'])
        book.active.append(['不应展示'])
        sheet = book.create_sheet('明细')
        sheet.append(['匿名示例'])
        sheet.append(['摘要', '日期', '金额'])
        sheet.append(['A', dt.date(2024, 2, 29), 1.01])
        sheet.append(['B', dt.date(2024, 2, 12), '=SUM(C3:C3)'])
        sheet.append(['C', dt.date(2024, 3, 1), '未核实'])
        sheet.append(['D', dt.datetime(2024, 3, 2, 12, 15), -0.5])
        book.save(path)
        original = path.read_bytes()
        result = table_query(path, {'sheet': '明细', 'header_row': 2, 'month': '日期', 'sum': '金额'})
        self.assertIn('工作表《明细》 表头第2行，第3–6行', result)
        self.assertIn('["2024-02"] 计数=1 金额合计=1.01', result)
        self.assertIn('["2024-03"] 计数=1 金额合计=-0.5', result)
        self.assertIn('未计入2行', result)
        self.assertIn('[4, 5]', result)
        self.assertIn('其他表未读取', result)
        self.assertNotIn('不应展示', result)
        self.assertNotIn('SUM', table_query(path, {'sheet': '明细', 'header_row': 2}))
        self.assertEqual(path.read_bytes(), original)

    def test_reconcile_ledger_without_double_counting_subtotals_or_losing_credits(self):
        self.csv.write_text('日期,流水号,摘要,金额\n'
                            '2024/2/29 10:30:45,001,租金,"人民币 1,000.01元"\n'
                            '2024年2月29日,002,退还押金,（￥３０．２１）\n'
                            ',,本月合计,969.80\n'
                            '20240301,003,尾款,-¥0.10\n'
                            '2024-03-01,003,凭证冲突,100.00\n'
                            ',,总计,969.70\n', encoding='utf-8')
        result = table_query(self.csv, {'sum': '金额', 'distinct': ['流水号']})
        self.assertIn('金额合计=969.7 来源单元格 D2、D3、D5', result)
        self.assertIn('疑似小计或合计行2行，行号示例 [4, 7]', result)
        self.assertIn('冲突1行', result)
        self.assertIn('(5, 6)', result)
        one_day = table_query(self.csv, {'sum': '金额', 'filters': [['日期', '=', '2024-02-29']]})
        self.assertIn('金额合计=969.8 来源单元格 D2、D3', one_day)

    def test_do_not_add_different_currencies(self):
        self.csv.write_text('摘要,币种,金额\n租金,人民币,20\n押金,美元,30\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '币种或金额单位不一致'):
            table_query(self.csv, {'sum': '金额'})
        result = table_query(self.csv, {'sum': '金额', 'group_by': ['币种']})
        self.assertIn('["人民币"] 计数=1 金额合计=20', result)
        self.assertIn('["美元"] 计数=1 金额合计=30', result)
        self.assertNotIn('金额合计=50', result)

    def test_malformed_csv_fields_do_not_turn_thousands_into_ones(self):
        self.csv.write_text('流水号,金额\n01,1,200.00\n02,1万元\n03,999999999999999999.99\n'
                            '04,0.01\n05,(-2)\n', encoding='utf-8')
        result = table_query(self.csv, {'sum': '金额'})
        self.assertIn('未计入3行', result)
        self.assertIn('[2, 3, 6]', result)
        self.assertIn('金额合计=1000000000000000000 来源单元格 B4、B5', result)
        incomplete = table_query(self.csv, {'sum': '金额', 'end_row': 3})
        self.assertIn('不能据此认定金额为零', incomplete)
        self.assertNotIn('金额合计=0', incomplete)

    def test_group_and_row_limits_are_disclosed(self):
        self.csv.write_text('姓名,金额\n' + '甲,1.00\n' * 30 + '乙,1.00\n', encoding='utf-8')
        result = table_query(self.csv, {'sum': '金额', 'group_by': ['姓名'], 'limit': 1})
        self.assertIn('计数=30 金额合计=30 来源单元格示例', result)
        self.assertIn('仅展示1/2条结果', result)
        self.csv.write_text('姓名,金额\n' + '甲,0.10\n' * 100_000, encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '10 万行'):
            table_query(self.csv, {'count': True})
        self.assertIn('金额合计=1', table_query(self.csv, {'sum': '金额', 'end_row': 11}))

    def test_preview_includes_header_after_blank_and_title_rows(self):
        self.csv.write_text('\n标题\n日期,金额\n2026-01-02,123.45\n', encoding='utf-8')
        result = table_query(self.csv, {})
        self.assertIn('表头第2行', result)
        self.assertIn('第3行 ["日期","金额"]', result)
        self.assertIn('金额合计=123.45', table_query(self.csv, {'header_row': 3, 'sum': '金额'}))

    def test_legacy_xls_uses_cached_values_only(self):
        result = table_query(Path(__file__).parent / 'fixtures/article-workbook.xls', {'sum': '金额'})
        self.assertIn('工作表《匿名旧表》', result)
        self.assertIn('金额合计=123.5', result)
        self.assertIn('公式缓存未经复核', result)

    def test_never_interprets_csv_formulas_or_omits_invalid_values_silently(self):
        self.csv.write_text('流水号,金额\n01,=1+1\n02,NaN\n03,\n,4\n05,2.00\n', encoding='gb18030')
        result = table_query(self.csv, {'sum': '金额', 'distinct': ['流水号']})
        self.assertIn('未计入4行', result)
        self.assertIn('计数=1 金额合计=2', result)
        self.assertNotIn('NaN', result)

    def test_invalid_spec_and_archive_fail_closed(self):
        for spec in [
            {'path': '../test.csv'}, {'sheet': '缺失'}, {'header_row': 0}, {'limit': True},
            {'sheet': ''}, {'id': False}, {'tool': 'bash'}, {'filters': [['金额', '>=', '无效']]},
            {'filters': [['姓名', 'contains', '']]}, {'filters': [['日期', '<', '2023-02-29']]},
            {'filters': [['金额', '=', float('nan')]]}, {'filters': [['金额', '>', float('inf')]]},
            {'group_by': '姓名'}, {'select': ['未知列']}, {'filters': [['姓名', 'exec', '甲']]},
            {'filters': [['姓名', [], '甲']]}, {'sum': ['未知列']}, {'end_row': 1},
        ]:
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                table_query(self.csv, spec)
        self.csv.write_text('x,x\n1,2\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '重复'):
            table_query(self.csv, {'sum': 'x'})
        bad = self.root / '恶意.xlsx'
        with zipfile.ZipFile(bad, 'w') as archive:
            archive.writestr('xl/workbook.xml', '<!DOCTYPE x><x/>')
        with self.assertRaisesRegex(ValueError, 'XML'):
            table_query(bad, {})
        with zipfile.ZipFile(bad, 'w') as archive:
            for n in range(1025):
                archive.writestr(str(n), '')
        with self.assertRaisesRegex(ValueError, '部件'):
            table_query(bad, {})
        bad.write_bytes(b'not a workbook')
        with self.assertRaises(ValueError):
            table_query(bad, {})

    def test_output_and_input_are_bounded(self):
        self.csv.write_text('摘要\n' + ('示例' * 500 + '\n') * 40, encoding='utf-8')
        result = table_query(self.csv, {'limit': 30})
        self.assertLessEqual(len(result), 4000)
        self.assertIn('仅展示', result)
        self.csv.write_text('金额,' * 257, encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '256 列'):
            table_query(self.csv, {})
