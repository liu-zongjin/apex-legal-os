"""Exercise the contract workspace with anonymous, deterministic API responses."""
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
ORIGIN = 'https://stella-contract.test'
SCRIPT = ROOT / 'frontend/case-manager/contracts.js'
CSS = ROOT / 'frontend/styles/cases'
CASE = '/api/case-manager/cases/1'
LONG_TITLE = '示例委托代理合同案件名称' * 25


def run():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=True, executable_path=os.getenv('STELLA_TEST_CHROMIUM')
        )
        try:
            page = browser.new_page(viewport={'width': 1024, 'height': 768}, reduced_motion='reduce')
            errors = []
            requests = []
            saved_profile = {}
            profile_writes = []
            case_roles = {'suggestion': ''}
            page.on('pageerror', lambda error: errors.append(error))
            custom_name = '示例自定义 Word 模板'
            template = {
                'id': 4, 'name': custom_name, 'version': 1, 'kind': 'custom',
                'fields': ['client.name', 'engagement.payment_terms'],
            }

            def dispatch(route):
                path = route.request.url[len(ORIGIN):]
                if path == '/':
                    route.fulfill(content_type='text/html; charset=utf-8', body='''
                      <div id="drawerMask"></div><div class="drawer" id="drawer">
                        <div class="drawer-head"><h1 id="drawerTitle"></h1><div id="drawerHeadActions"></div></div>
                        <div class="drawer-body" id="drawerBody"></div><div class="drawer-foot" id="drawerFoot"></div>
                      </div>''')
                elif path == CASE + '/contract-profile' and route.request.method == 'PUT':
                    profile = route.request.post_data_json
                    profile_writes.append(profile)
                    saved_profile.update(profile)
                    route.fulfill(json=profile)
                elif path == CASE + '/contract-profile':
                    route.fulfill(json={
                        'default_template': template, 'updated_at': '2026-01-01', 'sign_date': '2026-01-01',
                        'authority_lines': [], 'representation_stage': '一审', 'entrust_type': 'plaintiff',
                        **saved_profile,
                        'context': {
                            'case': {'title': LONG_TITLE, 'stage': '一审', 'court': '示例法院'},
                            'suggested_entrust_type': case_roles['suggestion'],
                            'client': {'name': '示例委托人', 'address': '示例地址'},
                            'defaults': {'firm': {'name': '示例律师事务所', 'has_logo': True}},
                            'fee_plans': [
                                {'id': 'fixed', 'label': '固定收费'}, {'id': 'staged_fixed', 'label': '分阶段收费'},
                                {'id': 'base_risk', 'label': '基础费＋风险费'},
                                {'id': 'recovery_tiered', 'label': '基础费＋分段回款风险费'},
                            ],
                            'risk_methods': [
                                {'id': 'success_fixed', 'label': '达到特定结果收固定成功费'},
                                {'id': 'reduction_rate', 'label': '按减免金额比例'},
                            ],
                            'entrust_types': [
                                {'id': 'plaintiff', 'label': '原告', 'authority_lines': ['代理出庭']},
                                {'id': 'defendant', 'label': '被告', 'matter': '代为应诉', 'authority_lines': ['参加庭审']},
                            ],
                        },
                    })
                elif path == '/api/contract-profile-presets' and route.request.method == 'POST':
                    route.fulfill(json={'id': 3, **route.request.post_data_json})
                elif path == '/api/contract-profile-presets':
                    route.fulfill(json={'items': [{'id': 2, 'name': LONG_TITLE}]})
                elif path == CASE + '/contracts':
                    route.fulfill(json={'items': []})
                elif path == CASE + '/contracts/preview':
                    requests.append(route)
                elif path == '/word-preview':
                    route.fulfill(content_type='text/html; charset=utf-8', body='<p>示例合同预览</p>')
                else:
                    route.fulfill(status=404, json={'detail': 'fixture route missing'})

            page.route(ORIGIN + '/**', dispatch)

            def preview_request(index):
                # Playwright emits the request event before invoking the route callback.
                for _ in range(40):
                    if len(requests) > index:
                        return requests[index]
                    page.wait_for_timeout(25)
                raise AssertionError(f'preview request {index + 1} was not intercepted')

            page.goto(ORIGIN)
            for stylesheet in ('drawer-and-forms.css', 'judicial-messages-and-series-mobile.css'):
                page.add_style_tag(path=CSS / stylesheet)
            page.add_style_tag(content='[hidden]{display:none!important}.drawer{box-sizing:border-box;}')
            page.add_script_tag(content='''
                let caseDetailLoadSequence = 0;
                const state = {};
                const $ = id => document.getElementById(id);
                const esc = value => String(value ?? '').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;');
                const ApexCaseStagePicker = {markup:(value,attrs)=>`<input ${attrs} value="${esc(value)}">`};
                const notifyCaseManagerContext = () => {};
                const toast = message => { window.lastToast = message; };
                const api = async (url, options) => {
                    const response = await fetch(url,options);
                    const json = await response.json();
                    if (!response.ok) throw Object.assign(new Error(json.detail),{status:response.status});
                    return json;
                };
            ''')
            page.add_script_tag(path=SCRIPT)
            with page.expect_request('**/contracts/preview'):
                page.evaluate('async () => { await openContractWorkspace(1); }')
            expect(page.locator('#contractTemplateName')).to_have_text(custom_name)
            expect(page.locator('#contractExport')).to_be_disabled()
            expect(page.locator('[name=contractAuthorityLine]')).not_to_be_checked()
            assert 'template_id' not in preview_request(0).request.post_data_json
            assert preview_request(0).request.post_data_json['profile']['custom_values'] == {}
            assert preview_request(0).request.post_data_json['profile']['authority_lines'] == []

            page.locator('#contractPaymentTerms').fill('确认后付款')
            answer = {
                'preview_token': 'old', 'renderer': 'approximate', 'template_name': custom_name,
                'html_url': '/word-preview', 'download_url': '/word-download', 'can_export': True,
            }
            with page.expect_request('**/contracts/preview'):
                preview_request(0).fulfill(json=answer)
            expect(page.locator('#contractExport')).to_be_disabled()
            assert preview_request(1).request.post_data_json['supersedes_token'] == 'old'
            assert preview_request(1).request.post_data_json['profile']['payment_terms'] == '确认后付款'
            preview_request(1).fulfill(json={
                **answer, 'preview_token': 'current',
                'values': {'case.number': '示例新案号', 'case.court': '示例新审判机构'},
            })
            expect(page.locator('#contractExport')).to_be_enabled()
            expect(page.locator('#contractPreviewStatus')).to_contain_text('近似排版预览')
            expect(page.locator('[data-contract-value="case.number"]')).to_have_text('示例新案号')
            expect(page.locator('#contractCourt')).to_have_value('示例新审判机构')
            expect(page.frame_locator('.contract-pdf-frame').locator('p')).to_have_text('示例合同预览')

            for width in (1440, 1024, 600):
                page.set_viewport_size({'width': width, 'height': 768})
                assert page.locator('.contract-editor').evaluate('el => el.scrollWidth <= el.clientWidth + 1')
                assert page.locator('#contractPresetSelect').evaluate('el => el.getBoundingClientRect().right <= el.closest(".contract-card").getBoundingClientRect().right')

            with page.expect_request('**/contracts/preview'):
                page.locator('#contractClientAddress').fill('修改后的地址')
            assert preview_request(2).request.post_data_json['profile']['custom_values'] == {'client.address': '修改后的地址'}
            preview_request(2).fulfill(status=422, json={'detail': '模板读取失败'})
            expect(page.locator('#contractPreviewStatus')).to_have_text('模板读取失败')
            expect(page.locator('#contractExport')).to_be_disabled()
            with page.expect_request('**/contracts/preview'):
                page.locator('#contractRetry').click()
            preview_request(3).fulfill(json={**answer, 'preview_token': 'retry', 'renderer': 'exact'})
            expect(page.locator('#contractExport')).to_be_enabled()
            expect(page.locator('#contractPreviewStatus')).to_have_text('预览与待导出的 Word 为同一版本')

            template.update(id=None, name='内置合同', kind='builtin', fields=[])
            with page.expect_request('**/contracts/preview'):
                page.evaluate("window.dispatchEvent(new StorageEvent('storage',{key:'stella.contract-template.changed'}))")
            expect(page.locator('#contractTemplateName')).to_have_text('内置合同')
            expect(page.locator('#contractExport')).to_be_disabled()
            assert preview_request(4).request.post_data_json['profile']['payment_terms'] == '确认后付款'
            preview_request(4).fulfill(json={**answer, 'preview_token': 'builtin', 'template_name': template['name'], 'renderer': 'exact'})
            expect(page.locator('#contractExport')).to_be_enabled()

            page.locator('[name=contractFeePlan][value=staged_fixed]').check()
            with page.expect_request('**/contracts/preview'):
                page.locator('[data-stage-fee-check][data-stage="一审"]').check()
            stage_fees = preview_request(5).request.post_data_json['profile']['fee_config']['stage_fees']
            assert stage_fees == [{'stage': '一审', 'amount': ''}]
            preview_request(5).fulfill(json={
                **answer, 'preview_token': 'stage', 'missing': ['一审阶段律师费'], 'can_export': False,
            })
            expect(page.locator('#contractPreviewStatus')).to_contain_text('待核对项 一审阶段律师费')
            expect(page.locator('#contractExport')).to_be_disabled()

            saved_profile.update(
                fee_plan='pure_risk', fee_type='纯风险代理',
                fee_config={'risk_method': 'success_fixed', 'success_condition': '达成样例结果', 'success_amount': '1800'},
            )
            with page.expect_request('**/contracts/preview'):
                page.evaluate('async () => { await openContractWorkspace(1); }')
            pure_risk = preview_request(6).request.post_data_json['profile']
            assert pure_risk['fee_plan'] == 'pure_risk'
            assert pure_risk['fee_config']['risk_method'] == 'success_fixed'
            assert pure_risk['fee_config']['success_amount'] == '1800'
            assert pure_risk['fee_config']['success_condition'] == '达成样例结果'
            expect(page.locator('input[name=contractFeePlan][value=pure_risk]')).to_be_checked()
            expect(page.locator('#feeLegacySuccessAmount')).to_have_value('1800')
            preview_request(6).fulfill(json={**answer, 'preview_token': 'legacy'})
            expect(page.locator('#contractExport')).to_be_enabled()
            with page.expect_request('**/contracts/preview'):
                page.locator('#feeLegacySuccessAmount').fill('2000')
            preview_request(7).fulfill(json={**answer, 'preview_token': 'legacy-edited'})
            page.locator('#contractSave').click()
            expect(page.locator('#contractSave')).to_be_enabled()
            assert profile_writes[-1]['fee_plan'] == 'pure_risk'
            assert profile_writes[-1]['fee_config']['success_amount'] == '2000'

            saved_profile.update(
                fee_plan='base_risk', fee_config={'base_amount': '3000', 'risk_method': 'reduction_rate', 'rate': '12'},
            )
            with page.expect_request('**/contracts/preview'):
                page.evaluate('async () => { await openContractWorkspace(1); }')
            base_risk = preview_request(8).request.post_data_json['profile']
            assert base_risk['fee_config']['risk_method'] == 'reduction_rate'
            assert base_risk['fee_config']['rate'] == '12'
            assert base_risk['fee_config']['base_amount'] == '3000'
            preview_request(8).fulfill(json={**answer, 'preview_token': 'legacy-base'})

            saved_profile.update(
                fee_plan='staged_fixed', fee_config={'stage_fees': [{'name': '一审', 'amount': '800'}]},
            )
            with page.expect_request('**/contracts/preview'):
                page.evaluate('async () => { await openContractWorkspace(1); }')
            legacy_stage = preview_request(9).request.post_data_json['profile']
            assert legacy_stage['fee_config']['stage_fees'] == [{'stage': '一审', 'amount': '800'}]
            assert legacy_stage['fee_amount'] == ''
            preview_request(9).fulfill(json={**answer, 'preview_token': 'legacy-stage'})

            saved_profile.clear()
            saved_profile.update(updated_at=None, entrust_type='')
            case_roles['suggestion'] = 'defendant'
            with page.expect_request('**/contracts/preview'):
                page.evaluate('async () => { await openContractWorkspace(1); }')
            suggested_role = preview_request(10).request.post_data_json['profile']
            assert suggested_role['entrust_type'] == 'defendant'
            assert suggested_role['engagement_scope'] == '代为应诉'
            expect(page.locator('#contractEntrustType')).to_have_value('defendant')
            preview_request(10).fulfill(json={**answer, 'preview_token': 'suggested-role'})

            case_roles['suggestion'] = ''
            with page.expect_request('**/contracts/preview'):
                page.evaluate('async () => { await openContractWorkspace(1); }')
            unknown_role = preview_request(11).request.post_data_json['profile']
            assert unknown_role['entrust_type'] == ''
            assert unknown_role['authority_lines'] == []
            preview_request(11).fulfill(json={**answer, 'preview_token': 'unknown-role'})
            assert errors == []
        finally:
            browser.close()


if __name__ == '__main__':
    run()
