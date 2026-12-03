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
            pagination_requests = []
            saved_profile = {}
            profile_writes = []
            company_queries = []
            company = {'name': '匿名示例有限公司'}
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
                        'available_templates': [{'id': 8, 'name': '备用合同版式', 'version': 1, 'kind': 'custom'}],
                        'authority_lines': [], 'representation_stage': '一审', 'entrust_type': 'plaintiff',
                        **saved_profile,
                        'context': {
                            'case': {'title': LONG_TITLE, 'stage': '一审', 'court': '示例法院', 'type': '示例纠纷'},
                            'suggested_entrust_type': case_roles['suggestion'],
                            'client': {'name': '匿名示例有限公司', 'type': '单位', 'address': '示例送达地址'},
                            'lawyers': [{'name': '示例代理律师'}],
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
                elif path == '/api/case-manager/clients/ai-lookup':
                    company_queries.append(route.request.post_data_json)
                    route.fulfill(json={
                        'name': company['name'], 'identity_code': 'EXAMPLE-UNIFIED-ID',
                        'legal_representative': '匿名登记代表', 'address': '示例登记地址',
                        'data_source': '匿名工商来源',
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
                elif path == '/word-paginate':
                    pagination_requests.append(route)
                elif path.startswith('/word-pages'):
                    route.fulfill(content_type='text/html; charset=utf-8', body=f'''
                        <p>示例 Word 分页 {path}</p>
                        <div data-section="matter-scope">具体委托代理事项</div>
                        <div data-section="lawyer">乙方委派示例代理律师</div>
                        <script>
                        addEventListener('message', (event) => {{
                          if (event.data?.type !== 'contract-focus') return;
                          document.body.dataset.focus = event.data.section;
                        }});
                        </script>
                    ''')
                else:
                    route.fulfill(status=404, json={'detail': 'fixture route missing'})

            page.route(ORIGIN + '/**', dispatch)

            def intercepted_request(routes, index):
                # Playwright emits the request event before invoking the route callback.
                for _ in range(40):
                    if len(routes) > index:
                        return routes[index]
                    page.wait_for_timeout(25)
                raise AssertionError(f'preview request {index + 1} was not intercepted')

            def preview_request(index):
                return intercepted_request(requests, index)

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
            expect(page.locator('#contractPreviewStatus')).to_contain_text('合同阅读预览')
            expect(page.locator('#contractCaseNumber')).to_have_value('示例新案号')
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
            expect(page.locator('#contractPreviewStatus')).to_have_text('按当前 Word 文件分页预览')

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
            saved_profile.update(updated_at=None, entrust_type='', engagement_scope='')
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

            company['name'] = '不同的匿名有限公司'
            with page.expect_response('**/clients/ai-lookup'):
                page.get_by_role('button', name='导入工商信息').click()
            expect(page.locator('#contractClientRepresentative')).to_have_value('')
            assert page.evaluate('window.lastToast').startswith('工商查询未匹配')

            company['name'] = '匿名示例有限公司'
            request_count = len(requests)
            with page.expect_request('**/contracts/preview'):
                page.get_by_role('button', name='导入工商信息').click()
            imported = preview_request(request_count)
            assert company_queries[-1] == {'action': 'profile', 'name': company['name']}
            assert imported.request.post_data_json['profile']['custom_values'] == {
                'client.identity_code': 'EXAMPLE-UNIFIED-ID', 'client.legal_representative': '匿名登记代表',
            }
            imported.fulfill(json={**answer, 'preview_token': 'imported'})
            expect(page.locator('#contractClientAddress')).to_have_value('示例送达地址')
            expect(page.locator('#contractClientRepresentative')).to_have_value('匿名登记代表')
            expect(page.locator('#contractClientIdentityCode')).to_have_value('EXAMPLE-UNIFIED-ID')
            with page.expect_request('**/contracts/preview'):
                page.locator('#contractCaseNumber').fill('手动修改案号')
                page.locator('#contractClientRepresentative').fill('手动修改代表人')
                page.locator('#contractClientIdentityCode').fill('MANUAL-UNIFIED-ID')
            edited = preview_request(request_count + 1)
            assert edited.request.post_data_json['profile']['custom_values'] == {
                'case.number': '手动修改案号', 'client.identity_code': 'MANUAL-UNIFIED-ID',
                'client.legal_representative': '手动修改代表人',
            }
            edited.fulfill(json={**answer, 'preview_token': 'manual'})
            with page.expect_request('**/contracts/preview'):
                page.get_by_role('button', name='恢复自动案号').click()
            reset = preview_request(request_count + 2)
            assert 'case.number' not in reset.request.post_data_json['profile']['custom_values']
            reset.fulfill(json={**answer, 'preview_token': 'reset', 'values': {'case.number': '自动案号'}})
            expect(page.locator('#contractCaseNumber')).to_have_value('自动案号')
            assert reset.request.post_data_json['preview_mode'] == 'live'
            expect(page.locator('#contractExport')).to_be_enabled()

            page.get_by_text('选用模板', exact=True).click()
            with page.expect_request('**/contracts/preview'):
                page.get_by_role('button', name='备用合同版式').click()
            switched = preview_request(request_count + 3)
            assert switched.request.post_data_json['profile']['custom_values']['template.selection'] == '8'
            with page.expect_request('**/word-paginate'):
                switched.fulfill(json={**answer, 'preview_token': 'alt', 'template_name': '备用合同版式',
                                       'pagination_url': '/word-paginate'})
            visible = page.frame_locator('iframe.contract-pdf-frame:not([hidden])')
            expect(visible.locator('p')).to_have_text('示例合同预览')
            expect(page.locator('#contractExport')).to_be_disabled()
            intercepted_request(pagination_requests, 0).fulfill(json={'html_url': '/word-pages-one'})
            expect(visible.locator('p')).to_have_text('示例 Word 分页 /word-pages-one')
            expect(page.locator('#contractTemplateName')).to_have_text('备用合同版式')
            expect(page.locator('#contractExport')).to_be_enabled()

            with page.expect_request('**/contracts/preview'):
                page.locator('input[name="contractLawyer"]').check()
            expect(visible.locator('body')).to_have_attribute('data-focus', 'lawyer')
            lawyer_edit = preview_request(request_count + 4)
            assert lawyer_edit.request.post_data_json['profile']['lawyers'] == [{'name': '示例代理律师'}]
            with page.expect_request('**/word-paginate'):
                lawyer_edit.fulfill(json={**answer, 'preview_token': 'lawyer', 'pagination_url': '/word-paginate'})
            intercepted_request(pagination_requests, 1).fulfill(json={'html_url': '/word-pages-two'})
            expect(visible.locator('p')).to_have_text('示例 Word 分页 /word-pages-two')
            expect(visible.locator('body')).to_have_attribute('data-focus', 'lawyer')

            with page.expect_request('**/contracts/preview'):
                page.locator('#contractMatterKind').select_option('matter')
                page.locator('#contractScope').fill('代为办理匿名示例事项')
            scope_edit = preview_request(request_count + 5)
            assert scope_edit.request.post_data_json['profile']['engagement_scope'] == '代为办理匿名示例事项'
            assert scope_edit.request.post_data_json['profile']['background_matter'] == '示例纠纷'
            with page.expect_request('**/word-paginate'):
                scope_edit.fulfill(json={**answer, 'preview_token': 'scope', 'pagination_url': '/word-paginate'})
            intercepted_request(pagination_requests, 2).fulfill(json={'html_url': '/word-pages-three'})
            expect(visible.locator('p')).to_have_text('示例 Word 分页 /word-pages-three')
            expect(visible.locator('body')).to_have_attribute('data-focus', 'matter-scope')
            page.get_by_role('button', name='保存本案合同').click()
            expect(page.locator('#contractSave')).to_be_enabled()
            assert profile_writes[-1]['custom_values']['template.selection'] == '8'
            assert errors == []
        finally:
            browser.close()


if __name__ == '__main__':
    run()
