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


class CasePickerBrowserTests(unittest.TestCase):
    @unittest.skipIf(
        sys.platform == 'darwin' and os.environ.get('STELLA_RUN_BROWSER_TESTS') != '1',
        'On macOS, opt in with STELLA_RUN_BROWSER_TESTS=1 outside the command sandbox',
    )
    def test_real_browser_interactions(self):
        from playwright.sync_api import sync_playwright

        source = (ROOT / 'frontend/apex-case-picker.js').read_text()
        style = (ROOT / 'frontend/apex-design-tokens.css').read_text() + (ROOT / 'frontend/apex-case-picker.css').read_text()
        harness = (ROOT / 'tests/case_picker_browser_harness.js').read_text()
        fixture = (
            f'<html><head><style>{style}</style></head><body><pre id="result">pending</pre>'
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

    def test_every_registered_menu_loads_the_same_assets(self):
        registry=json.loads((ROOT/'docs/architecture/shared-capabilities.json').read_text())
        capability=next(item for item in registry['capabilities'] if item['id']=='case-picker')
        for name in capability['consumers']:
            if name.endswith('.html'):
                content=(ROOT/name).read_text()
                self.assertIn('/static/apex-case-picker.js',content,name)
                self.assertIn('/static/apex-case-picker.css',content,name)


if __name__=='__main__': unittest.main()
