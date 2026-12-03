"""Verify the research brief's AI draft, manual edits, and explicit save."""
import argparse
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

from playwright.sync_api import sync_playwright, expect


ROOT = Path(__file__).resolve().parents[1]


def exercise(page, base, output):
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    research = base + '/api/case-research/cases/'
    suggestion = page.locator('#caseResearchSuggestion')
    editor = page.locator('#caseResearchIssues')
    ai = page.locator('#caseResearchStartAI')
    generate = page.locator('#caseResearchGenerateAI')

    def saved_brief(case_id):
        data = page.request.get(research + f'{case_id}/articles?recommend=false').json()
        return (data.get('project') or {}).get('issues') or ''

    page.goto(base + '/case-workflows?case_id=1&mode=research')
    expect(ai).to_be_enabled()
    expect(ai).to_have_text('AI 起草')
    ai.click()
    expect(page.locator('#caseResearchInstruction')).to_be_focused()
    expect(generate).to_have_text('生成 AI 初稿')
    original = editor.input_value()
    markdown_draft = '# 案件要点\n## 已了解案情\n合同约定的价款为**10000元**。实际付款情况待核。\n- 核对付款凭证\n<script>window.briefInjected = true</script>'
    page.route(research + '1/brief/ai', lambda route: route.fulfill(json={'draft': markdown_draft, 'sources': []}))
    generate.click()
    expect(suggestion).to_contain_text('合同约定的价款为10000元。实际付款情况待核。')
    expect(page.locator('#caseResearchSuggestionText h1')).to_have_text('案件要点')
    expect(page.locator('#caseResearchSuggestionText h2')).to_have_text('已了解案情')
    expect(page.locator('#caseResearchSuggestionText strong')).to_have_text('10000元')
    expect(page.locator('#caseResearchSuggestionText li')).to_have_text('核对付款凭证')
    assert page.locator('#caseResearchSuggestionText script').count() == 0
    assert page.evaluate('window.briefInjected') is None
    assert not saved_brief(1), 'AI must not save before the user accepts and confirms'
    expect(editor).to_have_value(original)
    editor.fill('生成后新补的手工内容。')
    expect(page.locator('#caseResearchSuggestionDiverged')).to_be_visible()
    editor.fill(original)
    expect(page.locator('#caseResearchSuggestionDiverged')).to_be_hidden()

    if output:
        output.mkdir(parents=True, exist_ok=True)
    for width, height, dark in [(1440, 900, False), (1024, 768, True), (390, 844, False)]:
        page.set_viewport_size({'width': width, 'height': height})
        page.evaluate("dark=>window.postMessage({type:'theme',dark},location.origin)", dark)
        page.wait_for_function("dark=>document.documentElement.classList.contains('dark-mode')===dark", arg=dark)
        page.evaluate('window.scrollTo(0,0)')
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
        if output:
            page.screenshot(path=str(output / f'案件要点-{width}-{"dark" if dark else "light"}.png'), animations='disabled')

    page.locator('#caseResearchUseAI').click()
    expect(editor).to_have_value(markdown_draft)
    assert not saved_brief(1), 'accepting a suggestion fills the editor only'
    page.locator('#caseResearchUndoAI').click()
    expect(editor).to_have_value(original)
    generate.click()
    expect(suggestion).to_be_visible()
    page.locator('#caseResearchUseAI').click()
    page.locator('#caseResearchSave').click()
    expect(page.locator('#caseResearchBrief h1')).to_have_text('案件要点')
    assert saved_brief(1) == markdown_draft
    page.unroute(research + '1/brief/ai')
    page.reload()
    expect(page.locator('#caseResearchBrief h2')).to_have_text('已了解案情')
    page.locator('#caseResearchEdit').click()
    expect(editor).to_have_value(markdown_draft)
    editor.fill('手动修订：另需核对验收材料。')
    instruction = page.locator('#caseResearchInstruction')
    instruction.fill('列出付款凭证')
    generate.click()
    expect(suggestion).to_contain_text('手动修订：另需核对验收材料。')
    expect(suggestion).to_contain_text('待补核查：列出付款凭证')
    page.locator('#caseResearchKeepDraft').click()
    expect(editor).to_have_value('手动修订：另需核对验收材料。')
    generate.click()
    expect(suggestion).to_be_visible()
    page.locator('#caseResearchUseAI').click()
    page.locator('#caseResearchSave').click()
    expect(page.locator('#caseResearchBrief')).to_contain_text('待补核查：列出付款凭证')
    assert saved_brief(1).startswith('手动修订')
    page.reload()
    expect(page.locator('#caseResearchBrief')).to_contain_text('待补核查：列出付款凭证')
    expect(ai).to_have_text('AI 完善')

    page.locator('#caseResearchEdit').click()
    long_brief = '# 案件概况\n## 事实\n**重点**与*说明*\n- 第一项\n- 第二项\n<script>window.briefInjected = true</script>\n[不安全](javascript:alert(1))\n[安全](https://example.com)\n\n' + '\n'.join(f'第 {i} 行：需要核对的案件事实。' for i in range(50))
    editor.fill(long_brief)
    page.locator('#caseResearchSave').click()
    brief = page.locator('#caseResearchBrief')
    toggle = page.locator('#caseResearchBriefToggle')
    expect(toggle).to_be_visible()
    expect(toggle).to_have_text('展开全文')
    expect(toggle).to_have_attribute('aria-expanded', 'false')
    expect(brief.locator('h1')).to_have_text('案件概况')
    expect(brief.locator('h2')).to_have_text('事实')
    expect(brief.locator('strong')).to_have_text('重点')
    expect(brief.locator('em')).to_have_text('说明')
    expect(brief.locator('li')).to_have_count(2)
    assert brief.locator('script').count() == 0
    assert page.evaluate('window.briefInjected') is None
    assert brief.locator('a[href^="javascript:"]').count() == 0
    expect(brief.locator('a')).to_have_attribute('tabindex', '-1')
    assert saved_brief(1) == long_brief
    assert brief.evaluate('(el) => el.clientHeight <= innerHeight * 4 / 15 + 1 && el.scrollHeight > el.clientHeight')
    toggle.click()
    expect(toggle).to_have_text('收起')
    expect(toggle).to_have_attribute('aria-expanded', 'true')
    assert brief.evaluate('(el) => el.clientHeight == el.scrollHeight')
    assert brief.locator('a').get_attribute('tabindex') is None
    page.emulate_media(reduced_motion='no-preference')
    page.evaluate('window.scrollTo(0, document.body.scrollHeight)')
    assert page.evaluate('window.scrollY') > 0
    assert toggle.evaluate("el => { el.click(); return document.querySelector('#caseResearchBrief').getAnimations().length > 0; }")
    page.wait_for_function("window.scrollY === 0 && document.querySelector('#caseResearchBrief').getAnimations().length === 0")
    expect(toggle).to_have_text('展开全文')
    page.set_viewport_size({'width': 1024, 'height': 600})
    assert brief.evaluate('(el) => el.clientHeight <= innerHeight * 4 / 15 + 1')
    page.emulate_media(reduced_motion='reduce')
    toggle.click()
    page.evaluate('window.scrollTo(0, document.body.scrollHeight)')
    assert toggle.evaluate("el => { el.click(); return document.querySelector('#caseResearchBrief').getAnimations().length === 0 && window.scrollY === 0; }")
    page.locator('#caseResearchEdit').click()
    editor.fill('\n'.join('普通文本' for _ in range(7)))
    page.locator('#caseResearchSave').click()
    page.wait_for_function("document.querySelector('#caseResearchBrief').textContent.startsWith('普通文本') && !document.querySelector('#caseResearchBrief').classList.contains('is-collapsed')")
    expect(toggle).to_be_hidden()
    assert brief.evaluate('(el) => el.clientHeight > innerHeight * 4 / 15 && el.clientHeight < innerHeight / 3')
    page.locator('#caseResearchEdit').click()
    editor.fill('简短要点。')
    page.locator('#caseResearchSave').click()
    expect(toggle).to_be_hidden()

    second = page.context.new_page()
    try:
        second.goto(base + '/case-workflows?case_id=1&mode=research')
        second.locator('#caseResearchEdit').click()
        page.locator('#caseResearchEdit').click()
        editor.fill('当前窗口未保存的整理。')
        second.locator('#caseResearchIssues').fill('另一窗口保存的验收情况。')
        second.locator('#caseResearchSave').click()
        expect(second.locator('#caseResearchBrief')).to_have_text('另一窗口保存的验收情况。')

        page.locator('#caseResearchSave').click()
        expect(page.locator('#caseResearchLatestBrief')).to_have_text('另一窗口保存的验收情况。')
        expect(editor).to_have_value('当前窗口未保存的整理。')
        expect(page.locator('#caseResearchSave')).to_be_disabled()
        assert saved_brief(1) == '另一窗口保存的验收情况。'
        editor.fill('另一窗口保存的验收情况。补充当前窗口的整理。')
        page.locator('#caseResearchConfirmBaseline').click()
        page.locator('#caseResearchSave').click()
        expect(page.locator('#caseResearchBrief')).to_contain_text('补充当前窗口的整理。')
    finally:
        second.close()

    def hold(route):
        pending.append(route)

    pending = []
    page.route(research + '1/brief/ai', hold)
    ai.click()
    generate.click()
    expect(page.locator('#caseResearchStopAI')).to_be_visible()
    page.locator('#caseResearchStopAI').click()
    expect(generate).to_be_enabled()
    assert pending
    pending.pop().fulfill(json={'draft': '取消后的建议', 'sources': []})
    expect(suggestion).to_be_hidden()

    generate.click()
    expect(page.locator('#caseResearchStopAI')).to_be_visible()
    page.locator('#caseTitleSwitch').click()
    page.locator('#caseSearch').fill('另案演示')
    page.locator('#caseResults [role="option"]').filter(has_text='另案演示').click()
    expect(ai).to_be_enabled()
    pending.pop().fulfill(json={'draft': '另案不能收到这条建议', 'sources': []})
    expect(suggestion).to_be_hidden()
    assert not saved_brief(2)

    page.route(research + '2/articles*', lambda route: route.abort())
    page.locator('#refresh').click()
    expect(page.locator('#caseResearchLinkedStatus')).to_have_text('刷新已关联文章失败，显示上次读取的列表。')
    expect(page.locator('#caseResearchRecommendedStatus')).to_have_text('刷新推荐失败，显示上次读取的列表。')

    page.goto(base + '/case-workflows?case_id=1&mode=research')
    page.locator('#caseResearchEdit').click()
    editor.fill('')
    page.locator('#caseResearchSave').click()
    expect(page.locator('#caseResearchBrief')).to_have_text('还没有整理案件要点。')
    page.reload()
    expect(ai).to_be_enabled()
    expect(page.locator('#caseResearchBrief')).to_have_text('还没有整理案件要点。')
    page.locator('#caseResearchEdit').click()
    expect(editor).to_have_value('合同约定的价款为10000元。')
    expect(page.locator('#caseResearchSave')).to_be_enabled()
    page.locator('#caseResearchSave').click()
    expect(page.locator('#caseResearchBrief')).to_have_text('合同约定的价款为10000元。')
    assert not errors, errors


def run(engine, output=None):
    with tempfile.TemporaryDirectory(prefix='stella-brief-browser-') as tmp:
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        base = f'http://127.0.0.1:{port}'
        command = [sys.executable, str(ROOT / 'scripts/case_workflow_preview.py'), '--port', str(port), '--runtime', tmp]
        server = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(80):
                try:
                    urllib.request.urlopen(base + '/case-workflows', timeout=1).close()
                    break
                except OSError:
                    time.sleep(.1)
            else:
                raise RuntimeError('anonymous fixture server did not start')

            with sync_playwright() as playwright:
                if engine == 'webkit':
                    executable = os.environ.get('STELLA_TEST_WEBKIT_PATH')
                    options = {'executable_path': executable} if executable else {}
                    browser = playwright.webkit.launch(headless=True, **options)
                else:
                    executable = os.environ.get('STELLA_TEST_CHROMIUM_PATH')
                    options = {'executable_path': executable} if executable else {}
                    browser = playwright.chromium.launch(headless=True, **options)
                try:
                    context = browser.new_context(viewport={'width': 1440, 'height': 900}, reduced_motion='reduce')
                    exercise(context.new_page(), base, output)
                finally:
                    browser.close()
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()
    print(f'{engine}: research brief draft, review, save, and case isolation passed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--engine', choices=['chromium', 'webkit'], default='chromium')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    run(args.engine, args.output)
