"""Synthetic PDFs and an in-memory HTTP peer. No login, network or database."""
import io
import re
import unittest
from unittest.mock import patch

import fitz

from backend import ima_pdf as pdf


MEDIA = {'url': 'https://docs.ima.myqcloud.com/pdf?test=placeholder',
         'headers': {'Cookie': 'ignore', 'Range': 'ignore', 'X-IMA-Platform': 'fixture'}}


def book(labels=('41', '42'), encrypted=False):
    with fitz.open() as doc:
        doc.new_page().insert_text((36, 55), 'outside')
        doc.new_page().insert_text((36, 55), '附加条件\n需要核实', fontname='china-s')
        doc.new_page().insert_text((36, 55), 'two words\n\nanother paragraph')
        doc.new_page()  # no native text
        if labels:
            doc.set_toc([[1, label, i + 2] for i, label in enumerate(labels)])
        if encrypted:
            return doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw='owner', user_pw='reader')
        return doc.tobytes()


def footered_book(labels, *, duplicate_bookmark=False, texts=None):
    with fitz.open() as doc:
        for index, label in enumerate(labels):
            sheet = doc.new_page()
            sheet.insert_text((36, 80), texts[index] if texts else 'Quoted text')
            # A number in the body must never be mistaken for a page label.
            sheet.insert_text((36, 420), '4')
            for x, value in zip((36, 510), str(label).split('/')):
                if value:
                    sheet.insert_text((x, 815), value)
        if duplicate_bookmark:
            doc.set_toc([[1, '4', 3], [1, '4', 5]])
        return doc.tobytes()


class Peer:
    """Emulate object storage; a bad status must be rejected before reading."""
    def __init__(self, data, status=206):
        self.data = data
        self.status = status
        self.requests = []
        self.closed = False
        self.tag = 'v1'

    def request(self, method, path, headers):
        assert method == 'GET' and path.startswith('/pdf?')
        assert set(headers) == {'X-IMA-Platform', 'Range'}
        start, end = re.fullmatch(r'bytes=(\d+)-(\d+)', headers['Range']).groups()
        self.requests.append((int(start), min(len(self.data) - 1, int(end))))

    def getresponse(self):
        start, end = self.requests[-1]
        response = io.BytesIO(self.data[start:end + 1])
        response.status = self.status
        response.getheader = {'Content-Range': f'bytes {start}-{end}/{len(self.data)}',
                              'Content-Length': str(end - start + 1), 'ETag': self.tag}.get
        if self.status != 206:
            response.read = lambda *_: self.fail_read()
        return response

    def fail_read(self):
        self.read_invalid = True

    def close(self):
        self.closed = True


class ImaPdfTests(unittest.TestCase):
    def setUp(self):
        connect = patch.object(pdf, '_connect')
        self.connect = connect.start()
        self.addCleanup(connect.stop)
        self.peer = self.connect.return_value = Peer(book())

    def test_related_prefers_a_matching_heading_and_highlights_its_actual_words(self):
        heading = '三、租赁期限届满后的房屋交付'
        with fitz.open() as doc:
            for text in ('目录\n' + heading + '……23', '本书认为应当分析有关问题的具体情况。',
                         '租赁期限届满后应当交付房屋。', heading + '\n租赁期限届满时，交付房屋应留存记录。'):
                doc.new_page().insert_text((36, 55), text, fontname='china-s')
            self.peer.data = doc.tobytes()
        result = pdf.verify(MEDIA, 1, 4, 'pdf', '租赁期限届满时如何交付房屋？', 'related')
        pages = result['pages']
        self.assertEqual([p['page'] for p in pages], [1, 2, 3, 4])
        self.assertEqual([p['matched'] for p in pages], [False, False, True, True])
        self.assertGreater(pages[3]['score'], pages[2]['score'])
        self.assertEqual(pages[3]['quote'], heading)
        self.assertIn('留存记录', pages[3]['snippet'])
        hit = pdf.reader_page(MEDIA, 4, 'pdf', pages[3]['quote'])
        self.assertTrue(hit['matched'] and hit['highlights'])

    def test_related_generic_question_does_not_trigger_ocr_or_create_matches(self):
        with patch.object(pdf, '_ocr', side_effect=AssertionError):
            row = pdf.verify(MEDIA, 4, 4, 'pdf', '如何理解？', 'related')['pages'][0]
        self.assertFalse(row['matched'] or row['quote'] or row['score'])
        self.assertIn('主题词', row['warning'])

    def test_related_only_returns_observed_text_and_preserves_scan_warning(self):
        with patch.object(pdf, '_ocr', return_value=['四、仓储费用应当如何承担']):
            row = pdf.verify(MEDIA, 4, 4, 'pdf', '仓储费用由谁承担？', 'related')['pages'][0]
        self.assertEqual(row['quote'], '四、仓储费用应当如何承担')
        self.assertTrue(row['ocr'] and row['matched'])
        self.assertIn('OCR', row['warning'])
        with self.assertRaises(pdf.PdfError):
            pdf.verify(MEDIA, 1, 11, 'pdf', '仓储费用', 'related')
        with self.assertRaises(pdf.PdfError):
            pdf.verify(MEDIA, 1, 1, 'pdf', '字' * 257, 'related')

    def test_numeric_bookmarks_read_only_the_right_pages_and_preserve_original_text(self):
        with patch.object(pdf, '_ocr', side_effect=AssertionError):
            result = pdf.verify(MEDIA, 41, 42, 'print', '附加条件需要核实', 'phrase')
        a, b = result['pages']
        self.assertEqual(result['total'], 4)
        self.assertEqual(result['bytes'], len(self.peer.data))
        self.assertEqual((a['printed'], a['page'], a['matched'], a['ocr']), ('41', 2, True, False))
        self.assertIn('附加条件\n需要核实', a['snippet'])
        self.assertEqual((b['printed'], b['page'], b['matched']), ('42', 3, False))
        self.assertEqual(len(self.peer.requests), 1)
        self.assertTrue(self.peer.closed)

    def test_last_page_of_thousand_page_book_skips_large_unrelated_stream(self):
        with fitz.open() as doc:
            first = doc.new_page()
            unused = doc.get_new_xref()
            doc.update_object(unused, '<<>>')
            doc.update_stream(unused, b' ' * 3000000, compress=False)
            first.set_contents(unused)
            for _ in range(1000):
                doc.new_page()
            doc[-1].insert_text((30, 50), 'last paragraph')
            doc.set_toc([[1, '980', 1001]])
            self.peer.data = doc.tobytes()
        result = pdf.verify(MEDIA, 980, 980, 'print', 'last paragraph', 'phrase')
        self.assertEqual(result['pages'][0]['page'], 1001)
        self.assertTrue(result['pages'][0]['matched'])
        self.assertLess(result['bytes'], len(self.peer.data) // 4)
        self.assertFalse(any(start <= 1500000 <= end for start, end in self.peer.requests))

    def test_same_page_does_not_claim_same_paragraph_or_match_different_pages(self):
        result = pdf.verify(MEDIA, 2, 3, 'pdf', '附加条件、words', 'all')
        self.assertFalse(any(p['matched'] for p in result['pages']))
        hit = pdf.verify(MEDIA, 3, 3, 'pdf', 'words paragraph', 'all')['pages'][0]
        self.assertTrue(hit['matched'])
        self.assertIn('同页', hit['warning'])
        self.assertEqual(hit['printed'], '')
        result = pdf.verify(MEDIA, 2, 3, 'pdf', '附加条件，words', 'any')
        self.assertTrue(all(p['matched'] for p in result['pages']))

    def test_missing_duplicate_or_out_of_range_page_never_uses_a_guessed_offset(self):
        for labels in [(), ('41',), ('41', '41'), ('42', '41')]:
            self.connect.return_value = Peer(book(labels))
            with self.assertRaisesRegex(pdf.PdfError, '书签'):
                pdf.verify(MEDIA, 41, 42, 'print', 'words', 'any')
        with self.assertRaisesRegex(pdf.PdfError, '超出'):
            pdf.preview(MEDIA, 5)

    def test_preview_is_a_png_and_encrypted_documents_stay_protected(self):
        self.assertTrue(pdf.preview(MEDIA, 2).startswith(b'\x89PNG'))
        self.connect.return_value = Peer(book(encrypted=True))
        with self.assertRaisesRegex(pdf.PdfError, '受保护'):
            pdf.preview(MEDIA, 2)

    def test_reader_resolves_printed_page_and_marks_only_quoted_glyphs_across_lines(self):
        with patch.object(pdf, '_ocr_rows', side_effect=AssertionError):
            result = pdf.reader_page(MEDIA, 41, 'print', '条 件需 要')
        self.assertEqual((result['page'], result['total'], result['printed']), (2, 4, '41'))
        self.assertTrue(result['matched'])
        self.assertFalse(result['ocr'] or result['warning'])
        self.assertEqual(result['image'], pdf.preview(MEDIA, 2))
        first, second = result['highlights']
        self.assertGreater(first[0], second[0])
        self.assertLess(first[1], second[1])
        self.assertAlmostEqual(first[2] * 595, 22, places=1)
        self.assertAlmostEqual(second[2] * 595, 22, places=1)

    def test_reader_rotated_page_tracks_rendered_coordinates_and_literal_punctuation(self):
        with fitz.open() as doc:
            page = doc.new_page(width=300, height=500)
            page.insert_text((36, 55), '1,000 and 1,000')
            page.set_rotation(90)
            self.peer.data = doc.tobytes()
        result = pdf.reader_page(MEDIA, 1, 'pdf', '１，０００')
        self.assertIn('多处', result['warning'])
        ((x, y, w, h),) = result['highlights']
        self.assertGreater(x, 0.8)
        self.assertAlmostEqual(y, 36 / 300, places=3)
        self.assertGreater(h, w)
        miss = pdf.reader_page(MEDIA, 1, 'pdf', '1000')
        self.assertFalse(miss['matched'] or miss['ocr'] or miss['highlights'])
        self.assertIn('未定位', miss['warning'])

    def test_phrase_does_not_join_unrelated_blocks_or_a_footer(self):
        self.peer.data = footered_book(['5'])
        for needle in ('Quoted text4', '45'):
            with self.subTest(needle=needle):
                read = pdf.reader_page(MEDIA, 1, 'pdf', needle)
                row = pdf.verify(MEDIA, 1, 1, 'pdf', needle, 'phrase')['pages'][0]
                self.assertFalse(read['matched'] or read['highlights'] or row['matched'])
        # Keywords may occur in separate parts of the same page.
        self.assertTrue(pdf.verify(MEDIA, 1, 1, 'pdf', 'Quoted 4', 'all')['pages'][0]['matched'])
        self.assertFalse(pdf.verify(MEDIA, 1, 1, 'pdf', '45', 'any')['pages'][0]['matched'])

    def test_phrase_keeps_wrapped_lines_distinct_from_columns(self):
        with fitz.open() as doc:
            sheet = doc.new_page()
            sheet.insert_text((36, 100), 'header')
            sheet.insert_text((490, 100), '331')
            sheet.insert_text((36, 125), 'first')
            sheet.insert_text((36, 146), 'second')
            self.peer.data = doc.tobytes()
        for needle, expected in [('header331', False), ('first second', True)]:
            read = pdf.reader_page(MEDIA, 1, 'pdf', needle)
            row = pdf.verify(MEDIA, 1, 1, 'pdf', needle, 'phrase')['pages'][0]
            self.assertEqual((read['matched'], row['matched']), (expected, expected))

    def test_local_scan_does_not_join_a_body_line_and_a_footer(self):
        lines = [{'text': '已支付费用', 'rect': (20, 20, 120, 30)},
                 {'text': '14', 'rect': (90, 90, 110, 100)}]
        with patch.object(pdf, '_ocr_rows', return_value=(lines, 200, 100)):
            read = pdf.reader_page(MEDIA, 4, 'pdf', '费用14')
            row = pdf.verify(MEDIA, 4, 4, 'pdf', '费用14', 'phrase')['pages'][0]
        self.assertFalse(read['matched'] or read['highlights'] or row['matched'])

    def test_conflicting_bookmark_is_not_reported_as_the_printed_page(self):
        # This file's numeric outlines denote physical sheet numbers.
        with fitz.open(stream=footered_book(['', 1, 2, 3]), filetype='pdf') as doc:
            doc.set_toc([[1, '2', 2], [1, '3', 3]])
            self.peer.data = doc.tobytes()
        with self.assertRaisesRegex(pdf.PdfError, '书签'):
            pdf.reader_page(MEDIA, 2, 'print', 'Quoted text')
        with self.assertRaisesRegex(pdf.PdfError, '书签'):
            pdf.verify(MEDIA, 2, 3, 'print', 'Quoted text', 'phrase')
        read = pdf.reader_page(MEDIA, 2, 'pdf', 'Quoted text')
        self.assertTrue(read['matched'])
        self.assertEqual((read['page'], read['printed']), (2, ''))

    def test_reader_scan_uses_local_rows_and_clips_boxes_to_page(self):
        lines = [{'text': '第一行引文', 'rect': (20, 20, 120, 30)},
                 {'text': '跨行后继续', 'rect': (0, 30, 210, 40)}]
        with patch.object(pdf, '_ocr_rows', return_value=(lines, 200, 100)):
            result = pdf.reader_page(MEDIA, 4, 'pdf', '引文跨行')
            self.assertEqual(result['highlights'], [[.1, .2, .5, .1], [0., .3, 1., .1]])
            self.assertTrue(result['matched'] and result['ocr'])
            self.assertIn('OCR', result['warning'])
            self.assertTrue(pdf.verify(MEDIA, 4, 4, 'pdf', '引文跨行', 'phrase')['pages'][0]['matched'])
            missing = pdf.reader_page(MEDIA, 4, 'pdf', '未出现的原句')
            self.assertFalse(missing['matched'])
            self.assertIn('未定位', missing['warning'])
        with patch.object(pdf, '_ocr_rows', return_value=([], 200, 100)):
            unknown = pdf.reader_page(MEDIA, 4, 'pdf', '测试')
            self.assertFalse(unknown['matched'])
            self.assertTrue(unknown['image'].startswith(b'\x89PNG'))
            self.assertIn('未读出', unknown['warning'])

    def test_reader_empty_query_skips_ocr_and_missing_bookmarks_are_never_guessed(self):
        with patch.object(pdf, '_ocr_rows', side_effect=AssertionError), \
                patch.object(fitz.Page, 'get_text', side_effect=AssertionError):
            page = pdf.reader_page(MEDIA, 4, 'pdf', ' ')
            self.assertFalse(page['matched'] or page['ocr'] or page['highlights'] or page['warning'])
            self.assertEqual(page['printed'], '')
        for labels in [(), ('41', '41')]:
            self.peer.data = book(labels)
            with self.assertRaisesRegex(pdf.PdfError, '书签'):
                pdf.reader_page(MEDIA, 41, 'print', '附加条件')

    def test_printed_reader_confirms_target_and_neighbor_footers_without_a_bulk_scan(self):
        self.peer.data = footered_book(['', '', 1, 2, 3, 4, 5])
        with patch.object(pdf, '_ocr_rows', side_effect=AssertionError):
            result = pdf.reader_page(MEDIA, 4, 'print', 'Quoted text')
            end = pdf.reader_page(MEDIA, 5, 'print', '')
        self.assertEqual((result['page'], result['printed'], result['total']), (6, '4', 7))
        self.assertTrue(result['matched'] and result['highlights'])
        self.assertIn('页脚', result['warning'])
        self.assertEqual((end['page'], end['printed']), (7, '5'))
        self.assertEqual(self.connect.call_count, 2)
        with self.assertRaisesRegex(pdf.PdfError, '书签'):
            pdf.verify(MEDIA, 4, 4, 'print', 'Quoted text', 'phrase')

    def test_neighbor_already_read_for_footer_is_available_without_another_fetch(self):
        self.peer.data = footered_book(['', '', 1, 2, 3, 4, 5])
        first = pdf.reader_page(MEDIA, 4, 'print', 'Quoted text', defer_ocr=True)
        self.assertEqual(self.connect.call_count, 1)
        other = first['companion']
        self.assertEqual((other['page'], other['printed']), (7, '5'))
        self.assertFalse(other['matched'] or other['highlights'])
        self.assertEqual(other['image'], pdf.preview(MEDIA, 7))
        self.assertIsNone(pdf.reader_page(MEDIA, 4, 'pdf', '', defer_ocr=True)['companion'])

    def test_reader_corrects_only_a_unique_long_quote_with_a_continuous_neighbor_footer(self):
        quote = 'a long exact passage'
        labels = ('', '', '1', '2', '3', '4', '5')
        for hit in (4, 6):
            with self.subTest(hit=hit):
                texts = [quote if i == hit else 'other' for i in range(len(labels))]
                self.peer.data = footered_book(labels, texts=texts)
                result = pdf.reader_page(MEDIA, 4, 'print', quote)
                self.assertEqual((result['page'], result['printed']), (hit + 1, labels[hit]))
                self.assertTrue(result['matched'] and result['highlights'])
                self.assertIn('标注印刷页 4', result['warning'])
                self.assertEqual(result['image'], pdf.preview(MEDIA, hit + 1))
                self.assertFalse(pdf.reader_page(MEDIA, 4, 'print', 'exact')['matched'])
                self.assertFalse(pdf.reader_page(MEDIA, 6, 'pdf', quote)['matched'])
        for prev, following in [('3', quote), ('9', 'other')]:
            self.peer.data = footered_book((*labels[:4], prev, '4', '5'),
                                           texts=['other'] * 4 + [quote, 'other', following])
            result = pdf.reader_page(MEDIA, 4, 'print', quote)
            self.assertFalse(result['matched'])
            self.assertEqual(result['page'], 6)

    def test_neighbor_correction_stops_on_overlapping_matches(self):
        labels = ('', '', '1', '2', '3', '4', '5')
        self.peer.data = footered_book(labels, texts=['other'] * 6 + ['abc' * 5])
        result = pdf.reader_page(MEDIA, 4, 'print', 'abc' * 4)
        self.assertEqual(result['page'], 6)
        self.assertFalse(result['matched'])

    def test_neighbor_check_does_not_swallow_version_change(self):
        self.peer.data = footered_book(['', '', 1, 2, 3, 4, 5])
        with patch.object(pdf, '_adjacent_quote', side_effect=pdf.PdfError('原件发生变化')), \
                self.assertRaisesRegex(pdf.PdfError, '原件发生变化'):
            pdf.reader_page(MEDIA, 4, 'print', 'other missing text')

    def test_printed_reader_rejects_ambiguous_missing_or_inconsistent_footers_and_bookmarks(self):
        for anchor, target, neighbor in [('', 4, 5), ('2/8', 4, 5), (2, '', 5), (2, '4/4', 5),
                                         (2, 3, 5), (2, 4, 7), (2, 4, ''), (2, 'item 4', 5)]:
            with self.subTest(anchor=anchor, target=target, neighbor=neighbor):
                self.peer.data = footered_book(['', '', 1, anchor, 3, target, neighbor])
                with self.assertRaisesRegex(pdf.PdfError, '书签'):
                    pdf.reader_page(MEDIA, 4, 'print', '')
        self.peer.data = footered_book(['', '', 1, 2, 3, 4, 5], duplicate_bookmark=True)
        with patch.object(pdf, '_page_by_footer', side_effect=AssertionError), self.assertRaisesRegex(pdf.PdfError, '书签'):
            pdf.reader_page(MEDIA, 4, 'print', '')

    def test_unreadable_scan_ocr_warning_and_cancellation(self):
        with patch.object(pdf, '_ocr', return_value=None):
            page = pdf.verify(MEDIA, 4, 4, 'pdf', '条件', 'phrase')['pages'][0]
            self.assertFalse(page['matched'])
            self.assertIn('不可用', page['warning'])
        with patch.object(pdf, '_ocr', return_value=['附 加 条 件']):
            page = pdf.verify(MEDIA, 4, 4, 'pdf', '条件', 'phrase')['pages'][0]
            self.assertTrue(page['ocr'] and page['matched'])
            self.assertIn('OCR', page['warning'])
        self.peer.requests.clear()
        with self.assertRaisesRegex(pdf.PdfError, '取消'):
            pdf.preview(MEDIA, 1, lambda: bool(self.peer.requests))

    def test_paragraph_candidates_are_distinct_from_page_coincidences(self):
        hit = pdf.verify(MEDIA, 2, 2, 'pdf', '条件 核实', 'paragraph')['pages'][0]
        self.assertEqual((hit['matched'], hit['hits'], hit['page_only']), (True, 1, False))
        self.assertIn('候选', hit['warning'])
        miss = pdf.verify(MEDIA, 3, 3, 'pdf', 'words paragraph', 'paragraph')['pages'][0]
        self.assertEqual((miss['matched'], miss['hits'], miss['page_only']), (False, 0, True))
        self.assertIn('仅同页', miss['warning'])
        with patch.object(pdf, '_ocr', return_value=['条件\n核实', '另一个条件需要核实']):
            page = pdf.verify(MEDIA, 4, 4, 'pdf', '条件，核实', 'paragraph')['pages'][0]
            self.assertEqual(page['hits'], 2)
            self.assertIn('部分', page['warning'])
            self.assertIn('OCR', page['warning'])

    def test_exact_phrase_includes_punctuation_and_handles_long_excerpt(self):
        hit = pdf._excerpt(['总计1，000\n总计1,000'], ['总计1,000'], 'phrase')
        self.assertEqual(hit[1], 2)
        self.assertEqual(pdf._excerpt(['1，000'], ['1000'], 'phrase')[1], 0)
        text = '条件' + '中' * 600 + '核实'
        excerpt, hits, _ = pdf._excerpt([text], ['条件', '核实'], 'all')
        self.assertLess(len(excerpt), 490)
        self.assertEqual(hits, 1)
        self.assertTrue(excerpt.startswith('条件') and excerpt.endswith('核实'))

    def test_indented_scan_lines_start_a_new_paragraph(self):
        lines = [{'text': '上一段', 'rect': (20, 10, 100, 20)},
                 {'text': '接上文', 'rect': (0, 23, 100, 33)},
                 {'text': '下一段', 'rect': (20, 36, 100, 46)}]
        self.assertEqual(pdf._scan_paragraphs(lines), ['上一段\n接上文', '下一段'])

    def test_reader_groups_sparse_requests_but_stays_within_the_byte_ceiling(self):
        # End of file, a nearby xref table, a page image and a large stream.
        self.peer.data = b'x' * (220 * pdf._BLOCK + 37)
        stream = pdf._Ranges(MEDIA, None, reading=True)
        stream.block(0)
        stream.seek(-1, 2)
        self.assertEqual(stream.read(1), b'x')
        for i in range(215, 220):
            stream.seek(i * pdf._BLOCK)
            self.assertEqual(stream.read(32), b'x' * 32)
        stream.seek(90 * pdf._BLOCK + 15)
        self.assertEqual(stream.read(5 * pdf._BLOCK), b'x' * (5 * pdf._BLOCK))
        self.assertLessEqual(len(self.peer.requests), 4)
        self.assertFalse(any(a <= 40 * pdf._BLOCK <= b for a, b in self.peer.requests))
        with self.assertRaisesRegex(pdf.PdfError, '2 MiB'):
            stream.read()
        self.assertLessEqual(sum(b - a + 1 for a, b in self.peer.requests), pdf._LIMIT)

    def test_scan_can_paint_before_ocr_then_identify_the_same_original(self):
        with patch.object(pdf, '_recognize_page', side_effect=AssertionError):
            view = pdf.reader_page(MEDIA, 4, 'pdf', 'sample quote', defer_ocr=True)
        self.assertTrue(view['pending'])
        self.assertFalse(view['matched'] or view['highlights'])
        count = len(self.peer.requests)
        with patch.object(pdf, '_recognize_page', return_value=[
                {'rect': (2, 10, 128, 30), 'text': 'sample quote'}]):
            result = pdf.finish_marks(view, 'sample quote')
        self.assertTrue(result['matched'] and result['ocr'] and result['highlights'])
        self.assertIs(result['image'], view['image'])
        self.assertEqual(len(self.peer.requests), count)
        self.assertFalse(result.get('pending'))

    def test_fragment_highlight_is_unique_and_never_claims_a_full_match(self):
        passage = 'a sufficiently long fragment'
        self.peer.data = footered_book(['1', '2'], texts=[passage, passage + ' and ' + passage])
        view = pdf.reader_page(MEDIA, 1, 'pdf', 'other ' + passage)
        self.assertFalse(view['matched'])
        self.assertTrue(view['highlights'])
        self.assertIn('部分', view['warning'])
        self.assertFalse(pdf.reader_page(MEDIA, 2, 'pdf', 'other ' + passage)['highlights'])
        self.assertFalse(pdf.reader_page(MEDIA, 1, 'pdf', 'different fragment')['highlights'])

    def test_invalid_ranges_unsafe_hosts_and_cancelled_calls_never_connect(self):
        with self.assertRaises(pdf.PdfError):
            pdf.reader_page(MEDIA, 1, 'pdf', '字' * 257)
        with self.assertRaisesRegex(pdf.PdfError, '取消'):
            pdf.reader_page(MEDIA, 2, 'pdf', '附加条件', lambda: True)
        for args in [(1, 11), (0, 1), (3, 2), (True, 2)]:
            with self.assertRaises(pdf.PdfError):
                pdf.verify(MEDIA, *args, 'pdf', 'words', 'any')
        for host in ('127.0.0.1', 'docs.ima.qq.com.invalid', 'x@docs.ima.qq.com', 'docs.ima.qq.com:8080'):
            with self.assertRaises(pdf.PdfError):
                pdf.preview({'url': 'https://' + host + '/pdf'}, 1)
        with self.assertRaisesRegex(pdf.PdfError, '取消'):
            pdf.preview(MEDIA, 1, lambda: True)
        self.connect.assert_not_called()

    def test_unsupported_ranges_redirects_and_error_bodies_not_fetched(self):
        for status in (200, 301, 403, 416, 500):
            peer = self.connect.return_value = Peer(b'untrusted', status)
            with self.assertRaises(pdf.PdfError) as exc:
                pdf.preview(MEDIA, 1)
            self.assertNotIn('placeholder', str(exc.exception))
            self.assertFalse(getattr(peer, 'read_invalid', False))
            self.assertTrue(peer.closed)
            self.assertEqual(len(peer.requests), 1)

    def test_sparse_reads_reuse_blocks_stop_at_two_mib_and_reject_version_changes(self):
        self.peer.data = b'0' * (pdf._LIMIT + pdf._BLOCK)
        stream = pdf._Ranges(MEDIA, None)
        stream.block(0)
        stream.seek(-1, 2)
        self.assertEqual(stream.read(1), b'0')
        stream.seek(5)
        stream.read(5)
        self.assertEqual(len(self.peer.requests), 2)
        with self.assertRaisesRegex(pdf.PdfError, '2 MiB'):
            stream.read()
        self.assertEqual(stream.bytes, 2 * 1024 * 1024)
        self.assertEqual(len(stream.blocks), 64)
        self.assertLessEqual(len(self.peer.requests), 10)
        stream = pdf._Ranges(MEDIA, None)
        stream.block(0)
        self.peer.tag = 'v2'
        with self.assertRaisesRegex(pdf.PdfError, '变化'):
            stream.block(1)


class MediaHostTests(unittest.TestCase):
    def test_nonpublic_dns_answers_are_rejected(self):
        with patch('socket.getaddrinfo', return_value=[(2, 1, 6, '', ('192.168.1.50', 443))]), \
                patch('http.client.HTTPSConnection') as connect, self.assertRaises(pdf.PdfError):
            pdf.preview(MEDIA, 1)
        connect.assert_not_called()
