"""Exercise the mailbox reader with anonymous responses and bundled Chromium."""
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, expect, sync_playwright


FRONTEND = Path(__file__).resolve().parents[1] / 'frontend'
ORIGIN = 'https://mail-reader.test'
ACCOUNT_SCOPE = 'anonymous-mailbox'
FOLDER_SCOPE = 'anonymous-inbox'
FILE_NAME = '一份用于验证窄窗口正文及表格换行的匿名版材料文件名称' * 3 + '.pdf'
DOWNLOAD_URL = 'https://files.example.test/anonymous?download=1'
PIXEL = 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7'
PLAIN_BODY = '匿名纯文本正文\n' + '这是完整正文的一行。\n' * 650 + '纯文本末尾'
CLOUD_BODY = f'''<!doctype html><html><body>
<p>匿名邮件正文</p>
<div class="netease-cloudattach">
  <div>从 网易邮箱大师 发来的云附件</div>
  <table bgcolor="#ffffff" style="table-layout:fixed"><tbody><tr>
    <td style="width:56px;height:86.4px" valign="top">
      <table width="100%"><tbody><tr><td height="18"></td></tr><tr><td align="center">
        <span class="stella-mail-file-icon" aria-hidden="true"></span>
      </td></tr></tbody></table>
    </td>
    <td style="width:1373.2px;height:86.4px"><table width="1373.2" height="86.4"><tbody>
      <tr><td height="10"></td></tr>
      <tr><td style="white-space:nowrap!important"><a href="{DOWNLOAD_URL}" target="_blank" rel="noopener noreferrer">{FILE_NAME}</a></td></tr>
      <tr><td height="4"></td></tr>
      <tr><td style="white-space:nowrap!important">(200MB,2099年1月1日 到期)</td></tr>
      <tr><td height="10"></td></tr>
      <tr><td style="white-space:nowrap!important"><a href="{DOWNLOAD_URL}" target="_blank" rel="noopener noreferrer">下载</a></td></tr>
      <tr><td height="10"></td></tr>
    </tbody></table></td>
    <td style="width:12px;height:86.4px"></td>
  </tr></tbody></table>
</div>
<p><img id="good-image" alt="可用正文图片" src="{PIXEL}"></p>
<p><img alt="不可用图片的说明" src="data:image/gif;base64,AA==" width="160" height="70"></p>
<blockquote>{'<p>匿名历史回复内容</p>' * 100}<p>长邮件末尾</p></blockquote>
</body></html>'''


def test_mail_reader(browser):
    page = browser.new_page(viewport={'width': 1440, 'height': 900})
    summaries = {
        uid: {'uid': uid, 'subject': subject, 'date': '2026-12-10 10:00',
              'from': 'sender@example.test', 'to': 'recipient@example.test', 'read': True}
        for uid, subject in [('3', '长邮件与云附件'), ('2', '短 HTML 正文'), ('1', '纯文本邮件')]
    }
    details = {
        '3': {'body_html': CLOUD_BODY, 'body': '匿名回复引用'},
        '2': {'body_html': '<p>短 HTML 正文</p>', 'body': '短 HTML 正文'},
        '1': {'body_html': '', 'body': PLAIN_BODY},
    }
    detail_requests = []
    scopes = {'account_scope': ACCOUNT_SCOPE, 'cache_scope': FOLDER_SCOPE}
    page.add_init_script('''
        localStorage.setItem('qqmail_cache_v3_netease_exmail_inbox', %s)
    ''' % json.dumps(json.dumps({
        'scope': FOLDER_SCOPE, 'order': ['3'], 'mails': {'3': {
            **summaries['3'], '_detail': {**scopes, 'body_render_version': 2, 'body': '旧版缓存正文'},
        }},
    })))

    def handle(route):
        url = urlsplit(route.request.url)
        if url.hostname != 'mail-reader.test':
            route.fulfill(status=404, body='')
        elif url.path == '/qq-mail':
            route.fulfill(path=FRONTEND / 'qq-mail.html', content_type='text/html; charset=utf-8')
        elif url.path.startswith('/static/'):
            asset = FRONTEND / Path(url.path).name
            if asset.is_file():
                route.fulfill(path=asset)
            else:
                route.fulfill(status=404, body='')
        elif url.path == '/api/mcp-servers':
            route.fulfill(json={'servers': [{'id': 'netease_exmail', 'usable': True}]})
        elif url.path == '/api/qq-mail/status':
            route.fulfill(json={**scopes, 'ok': True, 'latency_ms': 1, 'total': len(summaries)})
        elif url.path == '/api/qq-mail/mails':
            route.fulfill(json={**scopes, 'mails': list(summaries.values())})
        elif url.path.startswith('/api/qq-mail/mails/'):
            uid = url.path.rsplit('/', 1)[1]
            cached = parse_qs(url.query).get('verify_cached') == ['true']
            detail_requests.append((uid, cached))
            body = {'uid': uid, 'cached_body_valid': True} if cached else {
                **summaries[uid], **details[uid], 'body_render_version': 3, 'attachments': [],
            }
            route.fulfill(json={**scopes, **body})
        else:
            route.fulfill(json={})

    page.route('**/*', handle)
    page.goto(ORIGIN + '/qq-mail?account=netease_exmail')
    expect(page.locator('.mail-item')).to_have_count(3)
    frame = page.frame_locator('.mail-html-frame')
    scroller = page.locator('#detail-scroll')

    def open_mail(uid):
        page.locator(f'[data-uid="{uid}"] .mail-open').click()
        expect(page.locator('#detail-subject')).to_have_text(summaries[uid]['subject'])

    def wait_for_cloud_layout():
        measure_layout = '''() => {
            const doc = document.querySelector('.mail-html-frame')?.contentDocument;
            const block = doc?.querySelector('.netease-cloudattach');
            if (!block) return null;
            const row = block.querySelector('table').rows[0];
            const links = row.querySelectorAll('a');
            const filename = links[0];
            const download = links[links.length - 1];
            return {
                blockWidth: block.clientWidth, blockContentWidth: block.scrollWidth,
                readingWidth: doc.documentElement.clientWidth,
                rowRight: row.getBoundingClientRect().right, rowBottom: row.getBoundingClientRect().bottom,
                filenameRight: filename.getBoundingClientRect().right,
                downloadBottom: download.getBoundingClientRect().bottom,
            };
        }'''
        try:
            page.wait_for_function(f'''() => {{
                const size = ({measure_layout})();
                return size && size.blockContentWidth <= size.blockWidth + 1 &&
                    size.rowRight <= size.readingWidth && size.filenameRight <= size.readingWidth &&
                    size.downloadBottom <= size.rowBottom;
            }}''', timeout=5000)
        except PlaywrightTimeoutError as exc:
            raise AssertionError(f'Cloud attachment exceeds the reading pane: {page.evaluate(measure_layout)}') from exc

    open_mail('3')
    expect(frame.get_by_text(FILE_NAME, exact=True)).to_be_visible()
    expect(frame.get_by_text('(200MB,2099年1月1日 到期)', exact=True)).to_be_visible()
    link = frame.get_by_role('link', name='下载', exact=True)
    expect(link).to_have_attribute('href', DOWNLOAD_URL)
    expect(link).to_have_attribute('target', '_blank')
    assert detail_requests == [('3', False)], detail_requests
    wait_for_cloud_layout()
    assert frame.locator('#good-image').evaluate('img => img.complete && img.naturalWidth > 0')
    expect(frame.get_by_text('不可用图片的说明', exact=True)).to_be_visible()

    page.wait_for_function('''() => {
        const frame = document.querySelector('.mail-html-frame');
        const root = frame.contentDocument.documentElement;
        return frame.clientHeight > 2200 && root.scrollHeight <= root.clientHeight + 1;
    }''')
    scroller.evaluate('pane => { pane.scrollTop = pane.scrollHeight; }')
    expect(frame.get_by_text('长邮件末尾', exact=True)).to_be_in_viewport()

    open_mail('2')
    expect(frame.get_by_text('短 HTML 正文', exact=True)).to_be_visible()
    page.wait_for_function("document.querySelector('.mail-html-frame').clientHeight < 400")

    open_mail('1')
    expect(page.locator('#detail-body-text')).to_contain_text('纯文本末尾')
    expect(page.locator('.mail-html-frame')).to_have_count(0)
    page.locator('#reply-btn').click()
    expect(page.locator('#compose-body')).to_contain_text('纯文本末尾')
    page.locator('#compose-close').click()

    page.set_viewport_size({'width': 390, 'height': 844})
    page.locator('#detail-back').click()
    open_mail('3')
    expect(frame.get_by_text(FILE_NAME, exact=True)).to_be_visible()
    assert detail_requests[-1] == ('3', True), detail_requests
    wait_for_cloud_layout()
    page.close()


if __name__ == '__main__':
    with sync_playwright() as playwright:
        with playwright.chromium.launch(headless=True) as browser:
            test_mail_reader(browser)
    print('Mailbox reader: cloud attachments, images, long-body scrolling, reply and cache passed')
