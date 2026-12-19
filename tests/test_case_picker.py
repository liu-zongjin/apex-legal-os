"""Case-picker contract checks use anonymous fixtures and disposable databases."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from tests.case_manager_fixture import case_manager_client

ROOT = Path(__file__).resolve().parents[1]


class CaseLookupTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.client, get_db = case_manager_client(Path(temporary.name) / 'anonymous.sqlite')
        self.addCleanup(self.client.close)
        with get_db() as db:
            db.executemany(
                'INSERT INTO case_manager_cases(id,title,created_at,updated_at) VALUES(?,?,?,?)',
                [(i,f'匿名案件{i}','2026-10-01','2026-10-01') for i in range(1,206)],
            )
            db.executescript("""
                UPDATE case_manager_cases SET case_kind='series' WHERE id=1;
                INSERT INTO case_manager_cases(id,title,case_kind,parent_series_id,series_code,series_display_name,created_at,updated_at)
                VALUES(300,'匿名系列案件·匿名自然人甲完整子案名称','series_child',1,'22','22','2026-10-01','2026-10-02');
                INSERT INTO case_manager_cases(id,title,source_status,case_kind,parent_series_id,created_at,updated_at)
                VALUES(301,'已归档子案','archived','series_child',1,'2026-10-01','2026-10-01');
                INSERT INTO case_manager_cases(id,title,source_status,created_at,updated_at)
                VALUES(302,'已归档案件','archived','2026-10-01','2026-10-01');
                INSERT INTO case_manager_clients(id,name,created_at,updated_at)
                VALUES(1,'匿名自然人甲','2026-10-01','2026-10-01');
                INSERT INTO case_manager_opponents(id,name,created_at,updated_at)
                VALUES(1,'匿名对方','2026-10-01','2026-10-01');
                INSERT INTO case_manager_parties(case_id,party_group,name,role,client_id,opponent_id,created_at,updated_at) VALUES
                    (300,'client','匿名自然人甲','委托人',NULL,NULL,'2026-10-01','2026-10-01'),
                    (2,'client','匿名委托人别名','委托人',1,NULL,'2026-10-01','2026-10-01'),
                    (2,'other','匿名对方历史名称','被告',NULL,1,'2026-10-01','2026-10-01');
                INSERT INTO case_manager_case_numbers(case_id,number_type,case_no,court,created_at,updated_at)
                VALUES(300,'仲裁','（2026）匿名仲案字22号','匿名仲裁委','2026-10-01','2026-10-01');
                INSERT INTO case_manager_folder_bindings(case_id,folder_path,real_path,created_at,updated_at)
                VALUES(300,'/anonymous/folder','/anonymous/folder','2026-10-01','2026-10-01');
            """)

    def test_pagination_reaches_every_active_case_and_keeps_ids(self):
        first=self.client.get('/api/case-manager/case-lookup?limit=200').json()
        self.assertEqual(len(first['items']),200)
        self.assertTrue(first['has_more']); self.assertEqual(first['next_offset'],200)
        last=self.client.get('/api/case-manager/case-lookup?limit=200&offset=200').json()
        self.assertFalse(last['has_more'])
        roots=first['items']+last['items']
        self.assertEqual({item['id'] for item in roots},set(range(1,206)))
        children=next(item for item in roots if item['id']==1)['children']
        self.assertEqual([child['id'] for child in children],[300])
        self.assertEqual(children[0]['title'],'匿名系列案件·匿名自然人甲完整子案名称')
        self.assertTrue(children[0]['folder_bound'])
        self.assertNotIn('real_path',children[0])

    def test_child_party_and_case_number_search_preserve_full_context(self):
        for query in ('匿名自然人甲','案号:（2026）匿名仲案字22号','法院:匿名仲裁委'):
            data=self.client.get('/api/case-manager/case-lookup',params={'q':query}).json()
            self.assertEqual([item['id'] for item in data['items']],[1])
            self.assertEqual(data['items'][0]['children'][0]['clients'][0]['name'],'匿名自然人甲')

    def test_legacy_items_contract_and_bounded_requests(self):
        result=self.client.get('/api/case-manager/case-lookup?limit=1&offset=-5').json()
        self.assertEqual(len(result['items']),1); self.assertEqual(result['next_offset'],1)
        capped=self.client.get('/api/case-manager/case-lookup?limit=10000').json()
        self.assertEqual(len(capped['items']),200)

    def test_party_picker_uses_archive_records_and_counts_legacy_associations(self):
        clients = self.client.get('/api/case-manager/party-lookup', params={'party_group': 'client', 'q': '匿名'})
        self.assertEqual(clients.json()['items'], [
            {'name': '匿名自然人甲', 'party_group': 'client', 'updated_at': '2026-10-01', 'use_count': 2},
        ])
        opponents = self.client.get('/api/case-manager/party-lookup', params={'party_group': 'other', 'q': '匿名'})
        self.assertEqual(opponents.json()['items'], [
            {'name': '匿名对方', 'party_group': 'other', 'updated_at': '2026-10-01', 'use_count': 1},
        ])


requires_browser = unittest.skipIf(
    sys.platform == 'darwin' and os.environ.get('STELLA_RUN_BROWSER_TESTS') != '1',
    'On macOS, opt in with STELLA_RUN_BROWSER_TESTS=1 outside the command sandbox',
)


class CasePickerBrowserTests(unittest.TestCase):
    @requires_browser
    def test_real_browser_interactions(self):
        from playwright.sync_api import sync_playwright

        source = (ROOT / 'frontend/apex-case-picker.js').read_text()
        style = (ROOT / 'frontend/apex-design-tokens.css').read_text() + (ROOT / 'frontend/apex-case-picker.css').read_text()
        harness = (ROOT / 'tests/case_picker_browser_harness.js').read_text()
        fixture = (
            f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><style>{style}</style></head><body><pre id="result">pending</pre>'
            f'<script>{source}</script><script>{harness}</script></body></html>'
        )
        with sync_playwright() as driver:
            browser = driver.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.route('http://case-picker.test/', lambda route: route.fulfill(body=fixture, content_type='text/html'))
                page.goto('http://case-picker.test/')
                page.wait_for_function("document.getElementById('result').textContent !== 'pending'")
                result = json.loads(page.locator('#result').text_content())
                self.assertTrue(result.get('ok'), result)
            finally:
                browser.close()

    @requires_browser
    def test_article_and_note_link_dialogs(self):
        from io import BytesIO
        from PIL import Image
        from playwright.sync_api import expect, sync_playwright

        fixture = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
            <button onclick="openArticleCaseLinkModal(1)">关联文章</button>
            <button onclick="openNoteCaseLinkModal(2)">关联笔记</button>
            <script>
              async function apiFetch(url, options) { return (await fetch(url, options)).json(); }
              function showToast() {}
            </script></html>"""
        cases = [{'id': i, 'title': f'匿名案件{i} · ' + '匿名建设工程施工合同纠纷' * 4,
                  'current_stage': '再审审查', 'case_numbers': [{'case_no': f'（2026）匿名民初{i}号'}]}
                 for i in range(1, 78)]
        with sync_playwright() as driver, driver.chromium.launch(headless=True) as browser:
            page = browser.new_page(reduced_motion='reduce')
            page.set_default_timeout(5000)
            page.route('**/*', lambda route: route.abort())
            page.route('http://case-picker.test/', lambda r: r.fulfill(body=fixture, content_type='text/html'))
            page.route('**/static/apex-design-tokens.css*', lambda r: r.fulfill(path=ROOT / 'frontend/apex-design-tokens.css'))
            page.route('**/case-lookup?*', lambda r: r.fulfill(json={'items': cases}))
            page.route('**/reading-note-links/2', lambda r: r.fulfill(json=[1]))
            page.goto('http://case-picker.test/')
            for name in ('style.min.css', 'apex-design-tokens.css', 'apex-case-picker.css', 'navigation-glass.css'):
                page.add_style_tag(path=ROOT / 'frontend' / name)
            for name in ('apex-case-picker.js', 'app-source/case-research-workbench.js'):
                page.add_script_tag(path=ROOT / 'frontend' / name)

            article = page.get_by_role('button', name='关联文章')
            dialog = page.get_by_role('dialog')
            results = dialog.get_by_role('listbox')
            save = dialog.locator('#article-case-link-save-btn')
            selected = results.get_by_role('option', selected=True)
            for width, height in ((1024, 768), (320, 568)):
                with self.subTest(width=width):
                    page.set_viewport_size({'width': width, 'height': height})
                    article.press('Enter')
                    expect(save).to_be_disabled()
                    # A centered line box can still paint a small, low cross.
                    close = dialog.get_by_role('button', name='关闭', exact=True)
                    pixels = Image.open(BytesIO(close.screenshot(animations='disabled'))).convert('L')
                    ink = pixels.point(lambda luma: 255 if luma < 185 else 0).getbbox()
                    self.assertIsNotNone(ink)
                    left, top, right, bottom = ink
                    for start, end, extent in ((left, right, pixels.width), (top, bottom, pixels.height)):
                        self.assertAlmostEqual(end - start, 14, delta=1)
                        self.assertAlmostEqual((start + end) / 2, extent / 2, delta=0.5)
                    options = results.get_by_role('option')
                    options.nth(14).click()
                    options.nth(15).click()
                    expect(selected).to_have_count(2)
                    self.assertTrue(results.evaluate('el => el.clientHeight > 0 && el.scrollTop > 0'))
                    self.assertTrue(dialog.evaluate('el => el.scrollWidth <= el.clientWidth + 1'))
                    expect(save).to_be_enabled()
                    expect(save).to_be_in_viewport(ratio=1)
                    if width == 1024:
                        close.press('Enter')
                    else:
                        page.keyboard.press('Escape')
                    expect(article).to_be_focused()

                    page.get_by_role('button', name='关联笔记').press('Enter')
                    # The existing link (id=1) sorts beyond the first 60 results.
                    expect(dialog.get_by_role('status').filter(has_text='已选择 1 个案件')).to_be_visible()
                    dialog.get_by_role('button', name='显示更多').click()
                    selected.click()
                    expect(selected).to_have_count(0)
                    with page.expect_request('**/reading-note-links/2') as saved:
                        save.click()
                    self.assertEqual(saved.value.post_data_json['case_ids'], [])
                    expect(dialog).to_be_hidden()

    def test_every_registered_menu_loads_the_same_assets(self):
        registry=json.loads((ROOT/'docs/architecture/shared-capabilities.json').read_text())
        capability=next(item for item in registry['capabilities'] if item['id']=='case-picker')
        for name in capability['consumers']:
            if name.endswith('.html'):
                content=(ROOT/name).read_text()
                self.assertIn('/static/apex-case-picker.js',content,name)
                self.assertIn('/static/apex-case-picker.css',content,name)


if __name__=='__main__': unittest.main()
