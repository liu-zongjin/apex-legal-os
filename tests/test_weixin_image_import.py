"""Anonymous extraction fixtures exercise the article web importer directly."""
import asyncio
from contextlib import redirect_stdout
from io import BytesIO, StringIO
import unittest
from unittest.mock import AsyncMock, Mock, patch

from bs4 import BeautifulSoup
from PIL import Image
import requests

from backend import article_web_import
from backend.web_article_html import extract_web_article_html


class WeixinImageImportTests(unittest.TestCase):
    def test_static_image_only_article_uses_body_and_ocr_before_validation(self):
        response = Mock(text='<h1>匿名文章</h1><div id="js_content"><figure><img '
                        'src="/placeholder.gif" data-src="https://example.com/page.jpg"></figure>'
                        '<p>来源：匿名资料</p></div><img src="https://example.com/footer.jpg">')
        response.headers = {}
        response.content = response.text.encode()
        text = '<p>' + '仲裁协议的效力应当根据当事人的约定依法审查。' * 15 + '</p>'
        with patch.object(requests, 'get', return_value=response), patch.object(
                article_web_import, '_ocr_weixin_images', return_value=text):
            result = article_web_import.fetch_webpage('https://mp.weixin.qq.com/s/anonymous', read_pdf=Mock())
            self.assertEqual(result['title'], '匿名文章')
            self.assertIn(text, result['content'])
            self.assertIn('https://example.com/page.jpg', result['content'])
            self.assertNotIn('placeholder', result['content'])
            self.assertNotIn('footer.jpg', result['content'])

    def test_extractor_preserves_downloaded_embedded_images(self):
        embedded = 'data:image/png;base64,' + 'a' * 600
        soup = BeautifulSoup('<div><img src="' + embedded + '" data-src="https://example.com/original"></div>', 'html.parser')
        self.assertIn(embedded, extract_web_article_html(soup.div, 'https://mp.weixin.qq.com/s/anonymous'))

    def test_footer_images_without_recognizable_body_still_fail(self):
        with patch.object(article_web_import, '_ocr_weixin_images', return_value=''):
            with self.assertRaisesRegex(Exception, '质量不足'):
                article_web_import._complete_weixin_content('<p>来源：匿名</p><img src="footer.jpg">', '')

    def test_text_article_does_not_need_ocr(self):
        content = '<p>' + '依法保障合同当事人的合法权益。' * 20 + '</p><img src="figure.jpg">'
        ocr = Mock()
        with patch.object(article_web_import, '_ocr_weixin_images', ocr):
            self.assertEqual(article_web_import._complete_weixin_content(content, ''), content)
        ocr.assert_not_called()

    def test_ocr_failure_logs_type_without_signed_url_or_exception_details(self):
        url = 'https://example.test/image?signature=private-token'
        error = requests.HTTPError(f'403 on {url} while reading /private/example.png')
        stdout = StringIO()
        with patch.object(requests, 'get', side_effect=error), redirect_stdout(stdout), \
                self.assertLogs(article_web_import.__name__, level='DEBUG') as logs:
            self.assertEqual(article_web_import._ocr_weixin_images(f'<img src="{url}">'), '')
        self.assertEqual(stdout.getvalue(), '')
        output = '\n'.join(logs.output)
        self.assertIn('HTTPError', output)
        self.assertNotIn('private-token', output)
        self.assertNotIn('example.png', output)

    def test_ocr_includes_seventh_image_and_rejects_limit_without_truncation(self):
        buf = BytesIO()
        Image.new('RGB', (600, 220), 'white').save(buf, format='PNG')
        response = Mock(content=buf.getvalue())
        content = ''.join('<img src="https://example.com/%d.png">' % i for i in range(7))
        with patch('backend.court_directory._vision_ocr_image', return_value=''), patch.object(requests, 'get', return_value=response) as get, patch(
                'pytesseract.image_to_string', return_value='合同应当依法履行。' * 20):
            self.assertTrue(article_web_import._ocr_weixin_images(content))
            self.assertEqual(get.call_count, 7)
            get.reset_mock()
            with self.assertRaisesRegex(ValueError, '分批导入'):
                article_web_import._ocr_weixin_images(content, max_images=6)
            get.assert_not_called()

    def test_missing_bundled_browser_falls_back_to_installed_chrome(self):
        browser = object()
        chromium = Mock(launch=AsyncMock(side_effect=[Exception("Executable doesn't exist"), browser]))
        self.assertIs(asyncio.run(article_web_import._launch_weixin_browser(chromium)), browser)
        self.assertEqual(chromium.launch.call_args.kwargs, dict(headless=True, channel='chrome'))

    def test_unrelated_browser_failure_is_not_hidden(self):
        chromium = Mock(launch=AsyncMock(side_effect=Exception('permission denied')))
        with self.assertRaisesRegex(Exception, 'permission denied'):
            asyncio.run(article_web_import._launch_weixin_browser(chromium))
        self.assertEqual(chromium.launch.call_count, 1)
