"""Case hub visualization round trip on an anonymous workbench server."""
import argparse
from contextlib import closing
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from urllib.request import urlopen

from PIL import Image
from playwright.sync_api import expect, sync_playwright
from docx import Document


ROOT = Path(__file__).resolve().parents[1]


def check_table_reorder(view):
    canvas = view.locator('[data-v-part="canvas"]')
    columns = canvas.locator('[data-diagram-kind="column"]')
    rows = canvas.locator('[data-diagram-kind="row"]')
    summary = view.locator('summary').filter(has_text='拖动调整')
    grips = view.locator('[data-v-part="order"] .apex-reorder-grip')
    undo = view.get_by_role('button', name='撤销', exact=True)
    columns.first.click()
    summary.click()
    grips.nth(2).drag_to(grips.first)
    expect(columns.first).to_have_attribute('data-diagram-id', 'amount')
    expect(grips.first).to_be_focused()
    # Column cells move together, even when dragging a column other than the selected one.
    rows.last.click()
    expect(view.locator('[data-v-field="cell-0"]')).to_have_value('300元')
    summary.click()
    grips.last.press('Home')
    expect(rows.first).to_have_attribute('data-diagram-id', 'unverified')
    expect(view.locator('[data-v-field="cell-0"]')).to_have_value('300元')
    undo.click()
    expect(rows.first).to_have_attribute('data-diagram-id', 'receipt')
    undo.click()
    expect(columns.first).to_have_attribute('data-diagram-id', 'source')
    expect(view.locator('[data-v-action="save"]')).to_be_disabled()


def check_canvas_zoom(view):
    canvas = view.locator('[data-v-part="canvas"]')
    result = canvas.evaluate('''canvas => {
      const svg = canvas.querySelector('svg');
      const toolbar = canvas.previousElementSibling;
      const width = () => svg.getBoundingClientRect().width;
      const rect = canvas.getBoundingClientRect();
      const clientX = rect.left + rect.width / 2;
      const clientY = rect.top + rect.height / 3;
      const canvasAnchor = () => (clientX - svg.getBoundingClientRect().left) / width();
      const wheel = (target, ctrlKey, deltaY) => target.dispatchEvent(new WheelEvent('wheel', {
        bubbles:true, cancelable:true, ctrlKey, deltaY, clientX, clientY,
      }));
      const gesture = (type, scale) => svg.dispatchEvent(Object.assign(new Event(type, {
        cancelable:true, bubbles:true,
      }), {scale,clientX,clientY}));
      const touch = (type,offset) => svg.dispatchEvent(Object.assign(new Event(type, {
        cancelable:true, bubbles:true,
      }), {touches:offset ? [{target:svg,clientX:clientX - offset,clientY},
        {target:svg,clientX:clientX + offset,clientY}] : []}));
      const reading = width();
      const toolbarWidth = toolbar.getBoundingClientRect().width;
      const normalWheel = wheel(svg,false,60);
      const outsideWheel = wheel(toolbar,true,-60);
      const beforePinch = width();
      const anchorBefore = canvasAnchor();
      const wheelPinch = wheel(svg,true,-60);
      const spread = width();
      const anchorAfter = canvasAnchor();
      const wheelClose = wheel(svg,true,60);
      const closed = width();
      const gestureStart = gesture('gesturestart',1);
      const gestureChange = gesture('gesturechange',1.25);
      const grew = width();
      const gestureEnd = gesture('gestureend',1.25);
      touch('touchstart',30);
      const touchSpread = touch('touchmove',37.5);
      const touched = width();
      touch('touchend',0);
      return {reading, beforePinch, spread, closed, grew, touched, toolbarWidth, anchorBefore, anchorAfter,
        toolbarAfter:toolbar.getBoundingClientRect().width, normalWheel,outsideWheel,
        wheelPinch,wheelClose,gestureStart,gestureChange,gestureEnd,touchSpread};
    }''')
    assert result['normalWheel'] and result['outsideWheel']
    assert result['beforePinch'] == result['reading']
    assert result['spread'] > 1.5 * result['reading']
    assert abs(result['anchorAfter'] - result['anchorBefore']) < .01
    assert abs(result['closed'] - result['reading']) < 1
    assert abs(result['grew'] - 1.25 * result['closed']) < 1
    assert abs(result['touched'] - 1.25 * result['grew']) < 1
    assert result['toolbarWidth'] == result['toolbarAfter']
    assert not any(result[key] for key in ('wheelPinch','wheelClose','gestureStart','gestureChange','gestureEnd','touchSpread'))
    toggle = view.locator('[data-v-action="zoom"]')
    expect(toggle).to_have_text('缩放至整图')
    toggle.click()
    expect(toggle).to_have_text('恢复阅读尺寸')
    assert canvas.evaluate('''canvas => {
      const chart = canvas.querySelector('svg').getBoundingClientRect();
      const bounds = canvas.getBoundingClientRect();
      return chart.width <= bounds.width && chart.height <= bounds.height;
    }''')
    toggle.click()
    assert abs(canvas.locator('svg').bounding_box()['width'] - result['reading']) < 1
    expect(view.locator('[data-v-action="save"]')).to_be_disabled()


def check(output=None, executable=None):
    with tempfile.TemporaryDirectory(prefix='stella-visualization-browser-') as temporary:
        runtime = Path(temporary)
        materials = runtime / '匿名材料'
        materials.mkdir()
        source_file = materials / '可视化核验.txt'
        source_file.write_text('甲公司向乙公司支付货款10000元。', encoding='utf-8')
        Image.new('RGB', (300, 100), 'white').save(materials / '扫描核验.png')
        word = Document()
        word.add_paragraph('匿名合同上下文。')
        word.add_table(rows=1, cols=1).cell(0, 0).text = '表格记载交付款项。'
        word.save(materials / '匿名文书.docx')
        second = source_file.stat().st_mtime_ns // 1_000_000_000 * 1_000_000_000
        os.utime(source_file, ns=(second, second + 100_000_000))
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            port = listener.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(ROOT / 'scripts/case_workflow_preview.py'),
                                   '--port', str(port), '--runtime', str(runtime), '--vision'], cwd=ROOT,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        base = f'http://127.0.0.1:{port}'
        try:
            for _ in range(150):
                try:
                    urlopen(base + '/case-workflows', timeout=1).close()
                    break
                except OSError:
                    if server.poll() is not None:
                        raise RuntimeError(server.stderr.read().decode())
                    time.sleep(.1)
            else:
                raise RuntimeError('workbench fixture did not start')
            with sync_playwright() as playwright:
                if os.getenv('STELLA_TEST_WEBKIT') == '1':
                    browser_path = executable or os.getenv('STELLA_TEST_WEBKIT_PATH')
                    browser = playwright.webkit.launch(**({'executable_path': browser_path} if browser_path else {}))
                elif executable:
                    browser = playwright.chromium.launch(executable_path=executable)
                elif sys.platform == 'darwin':
                    browser = playwright.chromium.launch()
                else:
                    try:
                        browser = playwright.chromium.launch()
                    except Exception:
                        browser = playwright.chromium.launch(channel='chrome')
                page = browser.new_page(viewport={'width': 1440, 'height': 900}, reduced_motion='reduce')
                def exported_diagram(control):
                    with page.expect_response(lambda response: '/visualizations/' in response.url and '/export?' in response.url) as saved:
                        control.click()
                    response = saved.value
                    assert response.ok, response.text()
                    path = materials / response.json()['path']
                    assert path.parent == materials / 'stella办案工作成果' / '诉讼可视化'
                    return path

                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.add_init_script('''
                  const realFetch = window.fetch;
                  window.fetch = async (...args) => {
                    const address = String(args[0]);
                    if (address.includes('/citation-page') || address.includes('locate=true')) {
                      const delay = window.citationDelay ?? (location.search === '?fast-citation' ? 0 : 800);
                      if (delay) await new Promise(resolve => setTimeout(resolve, delay));
                    }
                    return realFetch(...args);
                  };
                  if (location.pathname === '/case-files') {
                    const BrowserEventSource = window.EventSource;
                    window.activeFileStreams = new Set();
                    window.EventSource = class extends BrowserEventSource {
                      constructor(...args) { super(...args); window.activeFileStreams.add(this); }
                      close() { window.activeFileStreams.delete(this); super.close(); }
                    };
                  }
                ''')
                page.goto(base + '/case-workflows?case_id=1&mode=fact')
                expect(page.locator('#visualizationActions')).to_be_hidden()
                active_streams = "document.getElementById('filePicker').contentWindow.activeFileStreams?.size"
                page.wait_for_function(active_streams + ' === 1')
                page.locator('#visualizationMode').click()
                page.wait_for_function(active_streams + ' === 0')
                view = page.locator('#caseVisualization')
                action = lambda name: view.locator(f'[data-v-action="{name}"]')
                canvas = view.locator('[data-v-part="canvas"]')
                notice = view.locator('[data-v-part="notice"]')
                node = lambda name: canvas.locator(f'[data-diagram-kind="node"][data-diagram-id="{name}"]')
                picker = page.frame_locator('#visualizationFilePicker')
                picker_dialog = page.get_by_role('dialog', name='从案件文件选择材料')
                def choose_material(name):
                    action('choose-files').click()
                    picker_dialog.wait_for()
                    picker.locator('.file-row').filter(has_text=name).click()
                    picker.locator('#archiveAssignBtn').click()
                    picker_dialog.wait_for(state='hidden')
                    view.get_by_role('button', name='移除 ' + name, exact=True).wait_for()
                view.get_by_text('50 种', exact=True).wait_for()
                assert page.locator('#visualizationMode').get_attribute('aria-pressed') == 'true'
                assert page.locator('#work').is_hidden()
                assert not view.get_by_role('checkbox', name='允许对所用扫描材料进行云端 OCR').count()
                if output:
                    output.mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=str(output / 'templates.png'))

                action('recommend').click()
                notice.get_by_text('找到 2 种适合本案的模板').wait_for()
                view.get_by_text('材料记录付款双方和金额，适合标注资金方向。').wait_for()
                view.locator('#cv-instruction').fill('帮我生成资金流向图和付款明细表。')
                action('generate').click()
                notice.get_by_text('已生成 2 份可编辑图稿').wait_for(timeout=20000)
                assert action('draft').count() == 2
                create = page.locator('#visualizationActions [data-v-action="setup"]')
                expect(create).to_have_text('新建示意图')
                expect(create).to_be_visible()
                assert not view.locator('.cv-heading').count()
                assert view.locator('.cv-editor').bounding_box()['y'] < 300
                create.click()
                expect(create).to_have_text('返回图稿')
                create.click()
                expect(create).to_have_text('新建示意图')
                page.locator('#timelineMode').click()
                expect(page.locator('#visualizationActions')).to_be_hidden()
                page.locator('#visualizationMode').click()
                expect(create).to_be_visible()
                expect(action('uncertain')).to_have_text('显示待核实')
                expect(action('uncertain')).to_have_attribute('aria-pressed', 'false')
                action('uncertain').click()
                expect(action('uncertain')).to_have_text('隐藏待核实')
                expect(action('uncertain')).to_have_attribute('aria-pressed', 'true')
                action('uncertain').click()
                expect(action('uncertain')).to_have_attribute('aria-pressed', 'false')
                check_canvas_zoom(view)
                warning = view.locator('[data-v-part="diagram-warnings"]')
                if warning.count() and '未获引句直接支持' in warning.inner_text():
                    expect(warning).to_have_attribute('open', '')
                    warning.locator('summary').click()
                    node('payer').click()
                    assert not warning.evaluate('element => element.open')
                    action('select-document').click()
                    assert not warning.evaluate('element => element.open')
                undo = view.get_by_role('button', name='撤销', exact=True)
                expect(undo).to_be_disabled()
                title = view.locator('[data-v-field="title"]')
                original_title = title.input_value()
                title.fill('匿名付款关系复核图')
                chart_nodes = canvas.locator('[data-diagram-kind="node"]')
                node_count = chart_nodes.count()
                view.get_by_role('button', name='添加节点').click()
                expect(chart_nodes).to_have_count(node_count + 1)
                undo.click()
                expect(chart_nodes).to_have_count(node_count)
                expect(title).to_have_value('匿名付款关系复核图')
                undo.click()
                expect(title).to_have_value(original_title)
                expect(action('save')).to_be_disabled()
                expect(undo).to_be_disabled()

                # Unconnected nodes live in the notes area but must remain selectable by either marquee gesture.
                view.get_by_role('button', name='添加节点').click()
                unconnected = canvas.locator('[data-diagram-kind="node"][data-diagram-note]').last
                expect(unconnected).to_contain_text('新节点')
                unconnected.click()
                expect(view.locator('[data-v-field="label"]')).to_have_value('新节点')
                action('zoom').click()
                svg_box = canvas.locator('svg').bounding_box()
                page.mouse.move(svg_box['x'] + 3, svg_box['y'] + 3)
                page.mouse.down(button='right')
                page.mouse.move(svg_box['x'] + svg_box['width'] - 3, svg_box['y'] + svg_box['height'] - 3, steps=5)
                page.mouse.up(button='right')
                expect(view.get_by_text('批量编辑 · 4 项')).to_be_visible()
                expect(view.get_by_text('已选 3 个节点、1 条连线', exact=False)).to_be_visible()
                view.locator('summary[aria-label="颜色"]').click()
                view.locator('[data-v-key="batch-color"][data-v-value="blue"]').click()
                undo.click()
                action('clear-selection').click()
                action('zoom').click()
                unconnected.scroll_into_view_if_needed()
                note_box = unconnected.evaluate('''element => {
                  const boxes = [...element.querySelectorAll('text')].map(text => text.getBoundingClientRect()).filter(box => box.width && box.height);
                  const left = Math.min(...boxes.map(box => box.left)), top = Math.min(...boxes.map(box => box.top));
                  return {x:left,y:top,width:Math.max(...boxes.map(box => box.right))-left,
                    height:Math.max(...boxes.map(box => box.bottom))-top};
                }''')
                assert note_box['width'] < unconnected.bounding_box()['width']
                action('box-mode').click()
                page.mouse.move(note_box['x'] - 2, note_box['y'] - 2)
                page.mouse.down()
                page.mouse.move(note_box['x'] + note_box['width'] + 2, note_box['y'] + note_box['height'] + 2, steps=5)
                page.mouse.up()
                expect(view.get_by_text('批量编辑 · 1 项')).to_be_visible()
                expect(unconnected).to_have_attribute('aria-pressed', 'true')
                action('box-mode').click()
                action('clear-selection').click()
                undo.click()
                expect(chart_nodes).to_have_count(node_count)

                # Category selection applies one reversible edit to every matching node.
                category = view.locator('summary[aria-label="按类别全选"]')
                original_viewport = page.viewport_size
                page.set_viewport_size({'width': 390, 'height': 900})
                category.click()
                menu = view.locator('[aria-label="选择元素类别"]')
                bounds = menu.bounding_box()
                assert bounds['x'] >= 0 and bounds['x'] + bounds['width'] <= 390 and bounds['y'] + bounds['height'] <= 900
                last_option = menu.locator('button').last
                last_option.scroll_into_view_if_needed()
                last_bounds = last_option.bounding_box()
                assert last_bounds['y'] >= bounds['y'] and last_bounds['y'] + last_bounds['height'] <= bounds['y'] + bounds['height']
                category.click()
                page.set_viewport_size(original_viewport)
                toolbar = view.locator('.cv-stage-toolbar')
                toolbar_height = toolbar.bounding_box()['height']
                category.focus()
                category.press('Enter')
                assert abs(toolbar.bounding_box()['height'] - toolbar_height) < 1
                menu = view.locator('[aria-label="选择元素类别"]')
                assert menu.evaluate("el => getComputedStyle(el).position") == 'absolute'
                action('select-type').filter(has_text='事件').press('Enter')
                expect(notice).to_contain_text('该类别没有元素')
                category.press('Enter')
                action('select-type').filter(has_text='主体').press('Enter')
                expect(view.get_by_text('批量编辑 · 2 项')).to_be_visible()
                action('draft').nth(1).click()
                expect(view.get_by_text('批量编辑 · 2 项')).to_have_count(0)
                action('draft').first.click()
                expect(view.get_by_text('批量编辑 · 2 项')).to_be_visible()
                view.locator('summary[aria-label="颜色"]').click()
                view.locator('[data-v-key="batch-color"][data-v-value="blue"]').click()
                view.locator('summary[aria-label="节点形状"]').click()
                view.locator('[data-v-key="batch-shape"][data-v-value="pill"]').click()
                view.locator('summary[aria-label="节点文字对齐"]').click()
                view.locator('[data-v-key="batch-text_align"][data-v-value="right"]').click()
                action('save').click()
                notice.get_by_text('图稿已保存').wait_for()
                styled = page.request.get(base + '/api/case-workflows/cases/1/visualizations').json()['diagrams'][0]['document']
                assert all(item.get('color') == 'blue' and item.get('shape') == 'pill' and item.get('text_align') == 'right' for item in styled['nodes'])
                undo.click()
                undo.click()
                undo.click()
                action('save').click()
                notice.get_by_text('图稿已保存').wait_for()
                action('clear-selection').click()

                # Both the explicit trackpad mode and right-button drag select contained nodes and edges.
                action('zoom').click()
                def frame_all(button):
                    box = canvas.locator('svg').bounding_box()
                    page.mouse.move(box['x'] + 3, box['y'] + 3)
                    page.mouse.down(button=button)
                    page.mouse.move(box['x'] + box['width'] - 3, box['y'] + box['height'] - 3, steps=5)
                    page.mouse.up(button=button)
                    expect(view.get_by_text('批量编辑 · 3 项')).to_be_visible()
                action('box-mode').click()
                frame_all('left')
                action('clear-selection').click()
                action('box-mode').click()
                frame_all('right')
                view.locator('summary[aria-label="颜色"]').click()
                view.locator('[data-v-key="batch-color"][data-v-value="red"]').click()
                action('save').click()
                notice.get_by_text('图稿已保存').wait_for()
                styled = page.request.get(base + '/api/case-workflows/cases/1/visualizations').json()['diagrams'][0]['document']
                assert all(item.get('color') == 'red' for item in styled['nodes'] + styled['edges'])
                page.reload()
                page.locator('#visualizationMode').click()
                action('draft').first.click()
                expect(node('payer').locator('rect[stroke="#a02c28"]')).to_be_visible()
                expect(canvas.locator('[data-diagram-kind="edge"][data-diagram-id="payment"] path[stroke="#a02c28"]').first).to_be_attached()
                action('zoom').click()
                frame_all('right')
                view.locator('summary[aria-label="颜色"]').click()
                view.locator('[data-v-key="batch-color"][data-v-value=""]').click()
                action('save').click()
                notice.get_by_text('图稿已保存').wait_for()
                action('clear-selection').click()
                action('zoom').click()

                # A grouped connector keeps each relationship editable and its own citations accessible.
                canvas.locator('[data-diagram-kind="edge"][data-diagram-id="payment"]').press('Enter')
                view.locator('[data-v-field="label"]').fill('支付购房款100元')
                view.get_by_role('button', name='添加连线').click()
                view.locator('[data-v-field="label"]').fill('支付购房款200元')
                group = canvas.locator('[data-diagram-edge-group]')
                expect(group).to_have_count(1)
                group.press('Enter')
                expect(view.get_by_text('合并显示的关系 · 2 条')).to_be_visible()
                group_items = action('group-edge')
                expect(group_items).to_have_count(2)
                group_items.filter(has_text='100元').press('Enter')
                expect(view.locator('[data-v-field="label"]')).to_have_value('支付购房款100元')
                expect(view.get_by_text('所选元素出处', exact=False)).to_be_visible()
                group.press('Enter')
                action('group-edge').filter(has_text='200元').press('Enter')
                view.locator('[data-v-field="label"]').fill('支付购房款300元')
                undo.click()
                expect(view.locator('[data-v-field="label"]')).to_have_value('支付购房款200元')
                undo.click()
                undo.click()
                undo.click()
                expect(group).to_have_count(0)

                node('payer').click()
                view.locator('summary[aria-label="文字对齐"]').click()
                view.locator('[data-v-key="text_align"][data-v-value="left"]').click()
                expect(view.locator('summary[aria-label="文字对齐"]')).to_contain_text('左对齐')
                undo.click()
                # Scrolling the editor must not move the diagram or the outer page.
                inspector = view.locator('[data-v-part="inspector"]')
                inspector.evaluate('(el) => { el.scrollTop = 0; }')
                inspector.hover()
                before = canvas.bounding_box()
                page_y = page.evaluate('scrollY')
                page.mouse.wheel(0, 500)
                page.wait_for_function("document.querySelector('[data-v-part=inspector]').scrollTop > 0")
                assert abs(canvas.bounding_box()['y'] - before['y']) < 1
                assert abs(page.evaluate('scrollY') - page_y) < 1
                type_menu = view.locator('summary[aria-label="元素类型"]')
                assert '自动' in type_menu.inner_text()
                expect(node('payer')).to_have_attribute('data-node-type', 'subject')
                type_menu.click()
                view.locator('[data-v-key="type"][data-v-value="generic"]').click()
                assert type_menu.evaluate('element => document.activeElement === element')
                expect(node('payer')).to_have_attribute('data-node-type', 'generic')
                assert '材料支持' in view.locator('summary[aria-label="事实标注"]').inner_text()
                highlight = view.locator('summary[aria-label="突出显示"]')
                highlight.click()
                view.locator('[data-v-key="emphasis_style"][data-v-value="fill"]').click()
                expect(highlight).to_have_text('底色')
                expect(node('payer').locator('rect[fill="#f9e8e6"]')).to_be_visible()
                canvas.locator('[data-diagram-kind="edge"][data-diagram-id="payment"][tabindex="0"]').press('Enter')
                view.locator('summary[aria-label="箭头方向"]').click()
                view.locator('[data-v-key="direction"][data-v-value="forward"]').click()
                highlight.click()
                view.locator('[data-v-key="emphasis_style"][data-v-value="outline"]').click()
                expect(highlight).to_have_text('加粗连线')
                action('save').click()
                notice.get_by_text('图稿已保存').wait_for()
                normalized = page.request.get(base + '/api/case-workflows/cases/1/visualizations').json()['diagrams'][0]['document']
                assert normalized['nodes'][0]['type'] == 'generic'
                assert normalized['nodes'][0]['status'] == 'supported' and normalized['nodes'][0]['source_ids']
                assert normalized['edges'][0]['direction'] == 'forward' and normalized['edges'][0]['status'] == 'supported'
                assert normalized['nodes'][0]['emphasis_style'] == 'fill'
                assert normalized['edges'][0]['emphasis_style'] == 'outline'

                action('review').click()
                review = view.get_by_role('dialog', name='图稿复核')
                review.locator('[data-v-review-item]').first.wait_for()
                review.get_by_role('button', name='标题与副标题', exact=False).click()
                review.get_by_role('button', name='事实陈述', exact=True).click()
                expect(review.get_by_role('button', name='确认已对照原文')).to_be_disabled()
                review.get_by_role('button', name='保存复核设置').click()
                expect(review.get_by_text('事实陈述型标题缺少独立出处')).to_be_visible()
                expect(review.get_by_role('button', name='事实陈述', exact=True)).to_have_attribute('aria-pressed', 'true')

                review.get_by_role('button', name='节点 · 甲公司', exact=False).click()
                expect(review.get_by_text('事实标注 · 材料支持')).to_be_visible()
                review.get_by_role('button', name='查看原文').click()
                attached_preview = view.get_by_role('dialog', name='案卷原文')
                attached_preview.locator('pre').get_by_text('甲公司向乙公司支付货款10000元。').wait_for()
                attached_preview.get_by_role('button', name='关闭原文').click()
                expect(review.get_by_role('heading', name='节点 · 甲公司')).to_be_visible()
                with page.expect_request(lambda req: req.method == 'PUT' and req.url.endswith('/review')) as review_request:
                    review.get_by_role('button', name='确认已对照原文').click()
                assert review_request.value.post_data_json['source_checks']
                expect(review.get_by_text('已记录本版复核。')).to_be_visible()
                review.get_by_role('button', name='已对照', exact=True).click()
                expect(review.locator('[data-v-review-item]')).to_have_count(1)
                expect(review.locator('[data-v-review-item]')).to_contain_text('节点 · 甲公司')
                review.get_by_role('button', name='关闭复核').click()
                expect(action('review')).to_be_focused()

                action('review').click()
                review = view.get_by_role('dialog', name='图稿复核')
                review.locator('[data-v-review-item]').first.wait_for()
                review.get_by_role('button', name='一键确认已核对').click()
                expect(review.get_by_role('status')).to_contain_text('项为本版已对照')
                review.get_by_role('button', name='带出处导出').click()
                cited = view.get_by_role('dialog', name='带出处导出')
                paper = cited.get_by_role('region', name='带出处图稿预览')
                source_alias = cited.locator('.cv-export-source').filter(has_text='可视化核验.txt').locator('input')
                source_alias.fill('匿名证据一')
                expect(source_alias).to_be_focused()
                expect(cited.get_by_role('button', name='导出带出处 SVG')).to_be_enabled()
                expect(paper).to_contain_text('〔1〕匿名证据一')
                assert '可视化核验.txt' not in paper.text_content()
                for cited_format in ('SVG', 'PNG'):
                    exported = exported_diagram(cited.get_by_role('button', name='导出带出处 ' + cited_format))
                    data = exported.read_bytes()
                    assert '含出处' in exported.name
                    if cited_format == 'SVG':
                        markup = data.decode('utf-8')
                        assert '〔1〕匿名证据一' in markup and '出处索引' in markup
                        assert '可视化核验.txt' not in markup and '甲公司向乙公司支付货款10000元。' not in markup
                    else:
                        assert data.startswith(b'\x89PNG')
                before_version = source_file.stat()
                os.utime(source_file, ns=(before_version.st_atime_ns, before_version.st_mtime_ns + 1_000_000_000))
                cited.get_by_role('button', name='导出带出处 SVG').click()
                cited.get_by_text('核对结果有变化，请查看更新后的预览，再选择导出。').wait_for()
                assert '原件已变化' in paper.text_content()
                os.utime(source_file, ns=(before_version.st_atime_ns, before_version.st_mtime_ns))
                cited.get_by_role('button', name='关闭').click()

                node('payer').click()
                view.get_by_role('button', name='可视化核验.txt').click()
                preview = view.get_by_role('dialog', name='案卷原文')
                preview.locator('pre').get_by_text('甲公司向乙公司支付货款10000元。').wait_for()
                assert preview.locator('.cv-source-changed').is_hidden()
                view.get_by_role('button', name='关闭原文').click()
                source_file.write_text('甲公司向乙公司支付货款20000元。', encoding='utf-8')
                os.utime(source_file, ns=(second, second + 200_000_000))
                view.get_by_role('button', name='可视化核验.txt').click()
                preview.locator('pre').get_by_text('甲公司向乙公司支付货款20000元。').wait_for()
                assert preview.locator('.cv-source-changed').is_visible()
                assert '甲公司向乙公司支付货款10000元。' in preview.locator('blockquote').inner_text()
                view.get_by_role('button', name='关闭原文').click()
                switch_to_connections = view.get_by_role('button', name='切换为连线图')
                if switch_to_connections.is_visible():
                    switch_to_connections.click()
                view.locator('[data-v-field="label"]').fill('甲公司（人工校对）')
                payer_label = node('payer').get_by_text('甲公司（人工校对）', exact=True)
                expect(payer_label).to_be_visible()
                connector = canvas.locator('[data-diagram-kind="edge"][data-diagram-id="payment"] > path').first
                auto_path = connector.get_attribute('d')

                def drag_payer():
                    payer_label.evaluate("element => element.scrollIntoView({block:'center', inline:'center', behavior:'instant'})")
                    payer_label.hover()
                    payer = payer_label.bounding_box()
                    x, y = payer['x'] + payer['width'] / 2, payer['y'] + payer['height'] / 2
                    page.mouse.move(x, y)
                    page.mouse.down()
                    page.mouse.move(x - 20, y + 42, steps=7)
                    page.mouse.up()
                    view.get_by_role('button', name='恢复自动位置').wait_for()

                drag_payer()
                expect(connector).not_to_have_attribute('d', auto_path)
                undo.click()
                expect(connector).to_have_attribute('d', auto_path)
                expect(payer_label).to_be_visible()
                drag_payer()
                node('payee').click()
                view.get_by_role('textbox', name='AI 微调指令').fill('将选定节点改为乙公司（收款方）。')
                action('revise').click()
                notice.get_by_text('已保存调整后的图稿').wait_for()
                node('payer').get_by_text('甲公司（人工校对）', exact=True).wait_for()
                node('payee').get_by_text('乙公司（收款方）', exact=True).wait_for()
                saved = page.request.get(base + '/api/case-workflows/cases/1/visualizations').json()['diagrams'][0]
                assert {'x', 'y'} <= set(saved['document']['nodes'][0])
                manual_path = connector.get_attribute('d')
                action('arrange').click()
                expect(connector).not_to_have_attribute('d', manual_path)
                expect(view.get_by_role('button', name='撤回重新排布')).to_be_focused()
                expect(action('save')).to_be_enabled()
                view.get_by_role('button', name='撤回重新排布').click()
                expect(connector).to_have_attribute('d', manual_path)
                expect(action('save')).to_be_disabled()
                undo.click()
                expect(node('payee').get_by_text('乙公司', exact=True)).to_be_visible()
                expect(payer_label).to_be_visible()
                expect(action('save')).to_be_enabled()
                view.get_by_role('textbox', name='AI 微调指令').fill('将选定节点改为乙公司（收款方）。')
                action('revise').click()
                notice.get_by_text('已保存调整后的图稿').wait_for()
                expect(node('payee').get_by_text('乙公司（收款方）', exact=True)).to_be_visible()
                saved = page.request.get(base + '/api/case-workflows/cases/1/visualizations').json()['diagrams'][0]

                # The real workspace is embedded inside Stella. Test the same-origin
                # iframe boundary, including editing and both exit controls.
                nested = browser.new_page(viewport={'width': 1100, 'height': 700}, reduced_motion='reduce')
                nested.add_init_script("Element.prototype.requestFullscreen = function() { return Promise.reject(new Error('unavailable')); };")
                nested.on('dialog', lambda dialog: dialog.accept())
                nested.route('**/test-visual-shell', lambda route: route.fulfill(
                    content_type='text/html; charset=utf-8', body='<!doctype html><html><body>'
                    '<iframe title="workflow" allow="fullscreen" allowfullscreen '
                    'style="width:85vw;height:80vh;border:0" '
                    'src="/case-workflows?case_id=1&mode=visualization"></iframe></body></html>'))
                nested.goto(base + '/test-visual-shell')
                frame = nested.frame_locator('iframe[title="workflow"]')
                try:
                    frame.locator('#caseVisualization').wait_for(timeout=8000)
                except Exception as error:
                    raise AssertionError(f'nested frame URLs: {[item.url for item in nested.frames]}; '
                                         f'body: {nested.content()[:1000]}') from error
                back_to_draft = frame.get_by_role('button', name='返回图稿')
                if back_to_draft.is_visible():
                    back_to_draft.click()
                frame.locator('#caseVisualization [data-v-action="fullscreen"]').wait_for(timeout=10000)
                frame.locator('#caseVisualization [data-v-action="fullscreen"]').click()
                frame.locator('#caseVisualization.cv-fullscreen').wait_for()
                nested.wait_for_function("document.querySelector('iframe').style.position === 'fixed'")
                bounds = nested.locator('iframe[title="workflow"]').bounding_box()
                assert abs(bounds['width'] - 1100) < 1 and abs(bounds['height'] - 700) < 1
                exit_button = frame.get_by_role('button', name='退出展开')
                assert exit_button.is_visible()
                check_canvas_zoom(frame.locator('#caseVisualization'))
                # The pressed state must not paint red text on the red button.
                for dark in (False, True):
                    frame.locator('html').evaluate("(el, dark) => el.classList.toggle('dark-mode', dark)", dark)
                    contrast = exit_button.evaluate('''el => {
                      const style = getComputedStyle(el);
                      const lum = value => {
                        const channels = value.match(/[\\d.]+/g).slice(0,3).map(Number).map(v => {
                          v /= 255; return v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4;
                        });
                        return .2126 * channels[0] + .7152 * channels[1] + .0722 * channels[2];
                      };
                      const a = lum(style.color), b = lum(style.backgroundColor);
                      return (Math.max(a,b) + .05) / (Math.min(a,b) + .05);
                    }''')
                    assert contrast >= 4.5, f'fullscreen exit button contrast in dark={dark}: {contrast}'
                frame.locator('[data-diagram-kind="node"][data-diagram-id="payer"]').click()
                label_field = frame.locator('[data-v-field="label"]')
                label_field.fill('甲公司（全屏核对）')
                frame.get_by_text('甲公司（全屏核对）', exact=True).first.wait_for()
                exit_button.click()
                frame.locator('#caseVisualization.cv-fullscreen').wait_for(state='detached')
                assert nested.locator('iframe[title="workflow"]').evaluate("el => el.style.position") != 'fixed'
                frame.get_by_text('甲公司（全屏核对）', exact=True).first.wait_for()
                nested.set_viewport_size({'width': 390, 'height': 844})
                frame.locator('#caseVisualization [data-v-action="fullscreen"]').click()
                frame.get_by_role('button', name='退出展开').wait_for(state='visible')
                assert frame.locator('#caseVisualization [data-v-part="inspector"]').is_visible()
                nested.keyboard.press('Escape')
                frame.locator('#caseVisualization.cv-fullscreen').wait_for(state='detached')
                # This isolated page stays open until browser teardown; it holds
                # deliberately unsaved edits used to check state preservation.

                for width, height, dark in [(1440, 900, False), (1024, 768, True), (390, 844, False)]:
                    page.set_viewport_size({'width': width, 'height': height})
                    page.evaluate('window.scrollTo(0,0)')
                    page.evaluate("dark => window.postMessage({type:'theme',dark},location.origin)", dark)
                    page.wait_for_function("dark => document.documentElement.classList.contains('dark-mode') === dark", arg=dark)
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    chart = canvas.locator('svg')
                    assert chart.evaluate('''svg =>
                        svg.getBoundingClientRect().width / svg.viewBox.baseVal.width >= 12 / 14
                    ''')
                    if width == 390:
                        reading_width = chart.bounding_box()['width']
                        expect(action('zoom')).to_have_text('缩放至整图')
                        action('zoom').click()
                        expect(action('zoom')).to_have_text('恢复阅读尺寸')
                        assert chart.bounding_box()['width'] < reading_width
                        action('zoom').click()
                        expect(action('zoom')).to_have_text('缩放至整图')
                        assert abs(chart.bounding_box()['width'] - reading_width) < 1
                    if output:
                        page.screenshot(path=str(output / f'editor-{width}.png'))

                page.set_viewport_size({'width': 1440, 'height': 900})
                payment_group = canvas.locator('[data-diagram-kind="edge"][data-diagram-id="payment"]').first
                payment_group.press('Enter')
                overlay = payment_group.locator('[data-diagram-outline]')
                expect(overlay).to_have_attribute('visibility', 'visible')
                selected_path = payment_group.locator('path[fill="none"][stroke]:not([stroke="transparent"]):not([data-diagram-outline])').first.get_attribute('d')
                assert overlay.get_attribute('d') == selected_path
                for format in ['svg', 'png']:
                    artifact = exported_diagram(action(format))
                    assert artifact.suffix == '.' + format
                    data = artifact.read_bytes()
                    if format == 'svg':
                        assert b'<svg' in data and '乙公司（收款方）'.encode() in data
                        output_svg = ET.fromstring(data)
                        paths = [element for element in output_svg.iter() if element.tag.endswith('path')]
                        assert any(element.get('d') == selected_path for element in paths)
                        assert not any('data-diagram-outline' in element.attrib or element.get('stroke-dasharray') == '4 4' for element in paths)
                    else:
                        assert data.startswith(b'\x89PNG\r\n\x1a\n')
                page.reload()
                node('payer').get_by_text('甲公司（人工校对）', exact=True).wait_for()
                node('payee').get_by_text('乙公司（收款方）', exact=True).wait_for()
                node('payer').click()
                view.locator('[data-v-field="label"]').fill('甲公司（待保存）')
                page.reload()
                notice.get_by_text('已恢复 1 份未保存图稿').wait_for()
                node('payer').get_by_text('甲公司（待保存）', exact=True).wait_for()
                assert action('save').is_enabled()
                edited_elsewhere = saved['document']
                edited_elsewhere['title'] = '另一窗口已保存标题'
                response = page.request.put(base + '/api/case-workflows/cases/1/visualizations/' + saved['id'],
                                            data={'revision': saved['revision'], 'document': edited_elsewhere})
                assert response.ok, response.text()
                action('save').click()
                action('reload-draft').wait_for()
                node('payer').get_by_text('甲公司（待保存）', exact=True).wait_for()
                action('reload-draft').click()
                view.get_by_role('button', name='重新读取', exact=True).click()
                canvas.get_by_role('button', name='另一窗口已保存标题', exact=False).wait_for()
                node('payer').get_by_text('甲公司（人工校对）', exact=True).wait_for()

                catalog_url = base + '/api/case-workflows/cases/1/visualizations'
                original = response.json()['diagram']
                binding_id = page.request.get(catalog_url).json()['binding_id']
                node('payer').click()
                view.locator('[data-v-field="label"]').fill('甲公司（重画前的未保存修改）')
                regenerate_url = catalog_url + '/' + original['id'] + '/regenerate'
                with page.expect_response(regenerate_url) as regeneration:
                    view.get_by_role('button', name='重新生成', exact=True).click()
                generated = regeneration.value
                assert generated.ok, generated.text()
                assert generated.request.method == 'POST'
                assert generated.request.post_data_json == {'revision': original['revision'], 'binding_id': binding_id}
                regenerated, = generated.json()['diagrams']
                assert regenerated['id'] != original['id']
                new_draft = view.locator(f'[data-v-action="draft"][data-v-value="{regenerated["id"]}"]')
                expect(new_draft).to_have_attribute('aria-current', 'true')
                expect(action('draft')).to_have_count(3)
                expect(undo).to_be_disabled()
                stored = page.request.get(catalog_url).json()['diagrams']
                assert next(diagram for diagram in stored if diagram['id'] == original['id']) == original
                view.locator(f'[data-v-action="draft"][data-v-value="{original["id"]}"]').click()
                expect(node('payer').get_by_text('甲公司（重画前的未保存修改）', exact=True)).to_be_visible()
                expect(action('save')).to_be_enabled()
                undo.click()
                expect(node('payer').get_by_text('甲公司（人工校对）', exact=True)).to_be_visible()
                expect(action('save')).to_be_disabled()

                action('draft').filter(has_text='付款与抵扣明细表').click()
                canvas.locator('[data-diagram-kind="row"]').get_by_text('货款', exact=True).wait_for()
                create.click()
                shallow = materials / '补充材料'
                deep = materials / '往来文件' / '二级目录'
                shallow.mkdir()
                deep.mkdir(parents=True)
                (shallow / '补充核验甲.txt').write_text('匿名补充甲。', encoding='utf-8')
                (deep / '补充核验乙.txt').write_text('匿名补充乙。', encoding='utf-8')
                action('choose-files').click()
                picker_dialog.wait_for()
                picker.get_by_role('checkbox', name='选中 可视化核验.txt').check()
                picker.get_by_role('button', name='补充材料', exact=True).click()
                picker.get_by_role('checkbox', name='选中 补充核验甲.txt').check()
                picker.get_by_role('button', name='往来文件', exact=True).click()
                picker.get_by_role('button', name='二级目录', exact=True).click()
                picker.get_by_role('checkbox', name='选中 补充核验乙.txt').check()
                expect(picker.locator('#archiveSelectionCount')).to_have_text('已选 3 项')
                picker.locator('#fileSearch').fill('补充核验')
                picker.locator('.search-row').first.wait_for()
                expect(picker.get_by_role('checkbox', name='选中 补充核验甲.txt')).to_be_checked()
                picker.get_by_role('checkbox', name='选中 补充核验甲.txt').uncheck()
                expect(picker.locator('#archiveSelectionCount')).to_have_text('已选 2 项')
                picker.locator('#archiveAssignBtn').click()
                picker_dialog.wait_for(state='hidden')
                view.get_by_role('button', name='移除 可视化核验.txt', exact=True).wait_for()
                view.get_by_role('button', name='移除 往来文件/二级目录/补充核验乙.txt', exact=True).click()
                expect(view.get_by_role('button', name='移除 补充材料/补充核验甲.txt', exact=True)).to_have_count(0)
                view.locator('#cv-instruction').fill('检查选中的材料。')
                assert action('generate').is_enabled()
                original_file = materials / '可视化核验.txt'
                renamed_file = original_file.rename(materials / '可视化核验（更名）.txt')
                action('generate').click()
                notice.get_by_text('当前范围没有可用于绘图的案卷文字', exact=False).wait_for()
                view.get_by_role('button', name='移除 可视化核验.txt', exact=True).wait_for()
                renamed_file.rename(original_file)
                page.goto(base + '/case-workflows?case_id=2&mode=visualization')
                view.get_by_text('50 种', exact=True).wait_for()
                assert not action('draft').count()
                pending = []
                first_case = base + '/api/case-workflows/cases/1'
                page.route(first_case, lambda route: pending.append(route))
                page.goto(base + '/case-workflows?case_id=1&mode=visualization', wait_until='domcontentloaded')
                page.locator('#caseTitleSwitch').click()
                page.get_by_role('option', name='另案演示（匿名）', exact=False).click()
                page.wait_for_url('**/case-workflows?case_id=2&mode=visualization')
                assert len(pending) == 1
                with page.expect_response(first_case):
                    pending[0].continue_()
                page.evaluate('new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))')
                assert 'case_id=2' in page.url and not action('draft').count()
                choose_material('扫描核验.png')
                view.locator('#cv-instruction').fill('从这份扫描材料画出资金流向图和付款明细表。')
                action('generate').click()
                notice.get_by_text('已生成 2 份可编辑图稿').wait_for(timeout=20000)
                scan_result = page.request.get(base + '/api/case-workflows/cases/2/visualizations').json()
                assert scan_result['vision_capable']
                assert {source['path'] for source in scan_result['diagrams'][0]['document']['sources']} == {'扫描核验.png'}
                assert scan_result['diagrams'][0]['document']['sources'][0]['vision'] is True
                # Historical p labels were model excerpt IDs, never page numbers.
                diagram = scan_result['diagrams'][0]
                diagram['template_id'] = 'issues-positions'
                diagram['document'] = {'title': '匿名历史图稿', 'layout': 'comparison',
                    'columns': [{'id':'issue','label':'争点'}, {'id':'source','label':'出处'}],
                    'nodes': [], 'edges': [], 'warnings': [],
                    'sources': [
                        {'id':'txt','path':'可视化核验.txt','locator':'提取文本片段 1（未取得原件页码或段落位置）','quote':'甲公司向乙公司支付货款10000元。'},
                        {'id':'word','path':'匿名文书.docx','locator':'第1表第1行','quote':'表格记载交付款项。'},
                        {'id':'pdf','path':'01_合同.pdf','locator':'第 1 页','quote':'匿名合同'},
                        {'id':'unknown','path':'01_合同.pdf','locator':'提取文本片段 2（未取得原件页码或段落位置）','quote':'匿名合同'},
                    ],
                    'rows': [{'id':'row1','cells':['合同争点','p1、p4'], 'status':'uncertain',
                              'source_ids':['txt','word','pdf','unknown']}]}
                scan_result['diagrams'] = [diagram]
                catalog = base + '/api/case-workflows/cases/2/visualizations'
                page.route(catalog, lambda route: route.fulfill(json=scan_result) if route.request.method == 'GET' else route.continue_())
                page.reload()
                canvas.locator('tspan').get_by_text('匿名历史图稿', exact=True).wait_for()
                links = canvas.locator('[data-diagram-source]')
                assert links.count() == 4
                canvas.locator('[data-diagram-source="txt"]').click()
                preview = view.get_by_role('dialog', name='案卷原文')
                preview.get_by_text('未能在当前文字中精确定位引句，请查找原文核对。').wait_for()
                view.get_by_role('button', name='关闭原文').click()
                source_file.write_text('甲公司向乙公司支付货款10000元。', encoding='utf-8')
                canvas.locator('[data-diagram-source="txt"]').click()
                preview.locator('mark').get_by_text('甲公司向乙公司支付货款10000元。').wait_for()
                view.get_by_role('button', name='关闭原文').click()
                links.filter(has=page.get_by_text('匿名文书.docx',exact=False)).focus()
                page.keyboard.press('Enter')
                try:
                    preview.locator('mark').get_by_text('表格记载交付款项。').wait_for(timeout=8000)
                except Exception as error:
                    raise AssertionError(f'Word preview: {preview.inner_text()} | page errors: {errors}') from error
                preview.get_by_text('已定位到第1表第1行。请结合上下文核对。').wait_for()
                view.get_by_role('button', name='关闭原文').click()
                png = (materials / '扫描核验.png').read_bytes()
                citation_requests = []
                citation_status = ['partial_ocr']
                def citation_page(route):
                    citation_requests.append(route.request.post_data_json)
                    route.fulfill(status=200, content_type='image/png', body=png, headers={
                        'X-Stella-Citation-Status': citation_status[0],
                        'X-Stella-Citation-Page': '2', 'X-Stella-Citation-Y': '0.5'})
                page.route('**/local-files/citation-page', citation_page)
                links.nth(2).click()
                preview.locator('iframe').wait_for(timeout=500)
                preview.get_by_text('正在定位原件中的引句…').wait_for(timeout=500)
                preview.get_by_text('已通过本机识别在第 2 页定位部分引句，请对照原件核对。').wait_for()
                assert preview.locator('.cv-citation-page img').get_attribute('alt') == '原件第 2 页'
                assert preview.get_by_role('link', name='打开完整原件').get_attribute('href').endswith('#page=2')
                assert citation_requests[-1]['page'] == 1
                view.get_by_role('button', name='关闭原文').click()
                plain_requests = []
                page.on('request', lambda req: plain_requests.append(req.url) if '/local-files/preview-content?' in req.url else None)
                page.evaluate('window.citationDelay = 0')
                links.nth(3).click()
                preview.get_by_text('已通过本机识别在第 2 页定位部分引句，请对照原件核对。').wait_for()
                assert not plain_requests, plain_requests
                view.get_by_role('button', name='关闭原文').click()
                citation_status[0] = 'not_found'
                links.nth(2).click()
                preview.get_by_text('未能定位引句，请在原件中核对。').wait_for()
                assert preview.locator('iframe').is_visible()
                view.get_by_role('button', name='关闭原文').click()

                # Timeline uses the same located image, and manual navigation must not
                # auto-jump back to the cited passage.
                template = (ROOT / 'frontend/case-workflow-preview.html').read_text(encoding='utf-8')
                import json
                html = template.replace('__PAGE_CONFIG__', json.dumps({
                    'page': 1, 'count': 3, 'citation': True, 'url': base + '/test-material-page?x=1'}))
                html = html.replace('__TEXT_LOCATION__', '').replace('__TEXT_SUMMARY__', '').replace('__TEXT_SECTIONS__', '')
                calls = []
                def material_page(route):
                    calls.append(route.request.url)
                    locate = 'locate=true' in route.request.url
                    route.fulfill(status=200, content_type='image/png', body=png, headers={
                        'X-Stella-Citation-Status': 'local_ocr', 'X-Stella-Citation-Page': '2',
                        'X-Stella-Citation-Y': '0.5'} if locate else {})
                page.route('**/test-material-page?*', material_page)
                page.route('**/test-timeline-preview*', lambda route: route.fulfill(status=200, content_type='text/html', body=html))
                page.goto(base + '/test-timeline-preview')
                page.get_by_text('第 1 / 3 页').wait_for(timeout=500)
                page.locator('#page').wait_for(state='visible', timeout=500)
                assert 'page=1&locate=false' in page.locator('#page').get_attribute('src')
                page.get_by_text('第 2 / 3 页').wait_for()
                page.get_by_text('已通过本机识别定位，请对照原件核对。').wait_for()
                page.get_by_role('button', name='下一页').click()
                page.get_by_text('第 3 / 3 页').wait_for()
                assert 'page=3&locate=false' in calls[-1]
                assert page.locator('#citationStatus').is_hidden()
                page.reload()
                page.get_by_text('第 1 / 3 页').wait_for()
                page.get_by_role('button', name='下一页').click()
                page.wait_for_timeout(1100)
                assert page.get_by_text('第 2 / 3 页').is_visible()
                assert 'page=2&locate=false' in page.locator('#page').get_attribute('src')
                assert page.locator('#citationStatus').is_hidden()
                calls.clear()
                page.goto(base + '/test-timeline-preview?fast-citation')
                page.get_by_text('第 2 / 3 页').wait_for()
                assert len(calls) == 1 and 'page=1&locate=true' in calls[0], calls

                page.unroute(catalog)
                pilot = page.request.post(catalog + '/generate', data={
                    'template_ids': ['issues-positions', 'claim-amounts'], 'paths': ['03_草稿.txt']
                })
                assert pilot.ok, pilot.text()
                diagrams = pilot.json()['diagrams']
                assert len(diagrams) == 2
                issue_diagram = diagrams[0]
                positions = issue_diagram['document']
                plaintiff_text = '请求：支付价款。\n理由：合同约定的付款期限已届满。'
                defendant_text = '认为价款尚未到期，要求先完成验收。'
                court_text = '核对付款条款与验收记录。'
                second_topic = '付款条件是否因验收记录变化而调整及其适用范围'
                positions['columns'][0]['label'] = '争点'
                positions['columns'][1:1] = [
                    {'id': 'plaintiff', 'label': '原告甲方'}, {'id': 'defendant', 'label': '被告乙方'},
                    {'id': 'court', 'label': '法院审查'}, {'id': 'notes', 'label': '补充说明'},
                    {'id': 'source', 'label': '出处'},
                ]
                positions['rows'][0]['cells'][1:1] = [plaintiff_text, defendant_text, court_text, '', '见本行关联出处']
                positions['rows'].append({
                    'id': 'acceptance', 'status': 'uncertain', 'source_ids': [],
                    'cells': [second_topic, '认为验收条件已满足。', '认为还有待核对的项目。',
                              '核对验收记录。', '', '', '300元'],
                })
                saved_positions = page.request.put(catalog + '/' + issue_diagram['id'], data={
                    'revision': issue_diagram['revision'], 'document': positions,
                })
                assert saved_positions.ok, saved_positions.text()
                diagrams[0] = saved_positions.json()['diagram']
                for diagram, (width, height) in zip(diagrams, [(1024, 768), (390, 844)]):
                    page.set_viewport_size({'width': width, 'height': height})
                    page.goto(base + '/case-workflows?case_id=2&mode=visualization')
                    action('draft').filter(has_text=diagram['document']['title']).click()
                    action('review').click()
                    review = view.get_by_role('dialog', name='图稿复核')
                    row_toggle = review.locator('[data-v-review-group="receipt"]')
                    reading = review.locator('.cv-review-reading')
                    row_toggle.click()
                    if diagram['id'] == issue_diagram['id']:
                        second_toggle = review.locator('[data-v-review-group="acceptance"]')
                        groups = review.locator('.cv-review-group')
                        labels = ['整行复核', '原告甲方', '被告乙方', '法院审查', '金额']
                        first_items = groups.filter(has=page.locator('[data-v-review-group="receipt"]')).locator('.cv-review-children strong')
                        expect(row_toggle).to_have_attribute('aria-expanded', 'true')
                        expect(row_toggle).to_contain_text('5 待核')
                        expect(first_items).to_have_text(labels)
                        expect(second_toggle).to_have_attribute('aria-expanded', 'false')
                        expect(second_toggle).to_contain_text(second_topic)
                        expect(reading.locator('.cv-review-topic dt')).to_have_text('争点')
                        expect(reading.locator('.cv-review-topic dd')).to_have_text('货款')
                        fields = reading.locator('.cv-review-fields > .cv-review-field')
                        expect(fields.locator('dt')).to_have_text(['原告甲方', '被告乙方', '法院审查', '补充说明', '金额'])
                        assert fields.nth(0).locator('dd').text_content() == plaintiff_text
                        expect(fields.nth(1).locator('dd')).to_have_text(defendant_text)
                        expect(fields.nth(2).locator('dd')).to_have_text(court_text)
                        expect(fields.nth(3).locator('dd')).to_have_text('未填写')
                        left, right = (fields.nth(index).bounding_box() for index in (0, 1))
                        assert left['x'] < right['x'] and abs(left['y'] - right['y']) < 1
                        if output:
                            review.screenshot(path=str(output / 'row-review-1024.png'))
                        page.set_viewport_size({'width': 390, 'height': 844})
                        above, below = (fields.nth(index).bounding_box() for index in (0, 1))
                        assert abs(above['x'] - below['x']) < 1 and above['y'] + above['height'] <= below['y']
                        if output:
                            review.screenshot(path=str(output / 'row-review-390.png'))
                        page.set_viewport_size({'width': width, 'height': height})
                        second_toggle.click()
                        expect(row_toggle).to_have_attribute('aria-expanded', 'false')
                        expect(second_toggle).to_have_attribute('aria-expanded', 'true')
                        expect(reading.locator('.cv-review-topic dd')).to_have_text(second_topic)
                        row_toggle.click()
                        expect(second_toggle).to_have_attribute('aria-expanded', 'false')
                    amount = review.get_by_role('button', name='金额 待核对', exact=True)
                    amount.click()
                    if diagram['id'] == issue_diagram['id']:
                        expect(amount).to_have_attribute('aria-current', 'true')
                        row_toggle.press('Enter')
                        expect(row_toggle).to_have_attribute('aria-expanded', 'false')
                        expect(reading.locator('.cv-review-field dt')).to_have_text('金额')
                        row_toggle.press('Enter')
                        expect(amount).to_have_attribute('aria-current', 'true')
                        expect(reading.locator('.cv-review-topic dd')).to_have_text('货款')
                        expect(reading.locator('.cv-review-field dt')).to_have_text('金额')
                    expect(review.get_by_text('仅关联本行', exact=False)).to_be_visible()
                    expect(review.get_by_text('本行事实标注', exact=False)).to_be_visible()
                    review.locator('[data-v-review-ref]').check()
                    if diagram['id'] == issue_diagram['id']:
                        second_toggle.click()
                        expect(review.get_by_text('请先保存或还原当前复核设置。')).to_be_visible()
                        expect(amount).to_have_attribute('aria-current', 'true')
                    review.get_by_role('button', name='确认已对照原文').click()
                    expect(review.get_by_text('已记录本版复核。')).to_be_visible()
                    if output:
                        review.screenshot(path=str(output / f'cell-review-{width}.png'))
                    if diagram['id'] == issue_diagram['id']:
                        expect(row_toggle).to_contain_text('4 待核')
                        review.get_by_role('button', name='已对照', exact=True).click()
                        expect(groups).to_have_count(1)
                        expect(first_items).to_have_text(['金额'])
                        expect(review.get_by_role('button', name='金额 本版已对照', exact=True)).to_have_attribute('aria-current', 'true')
                        review.get_by_role('button', name='待核对', exact=True).click()
                        expect(groups).to_have_count(2)
                        expect(row_toggle).to_have_attribute('aria-expanded', 'true')
                        expect(first_items).to_have_text(labels[:-1])
                        expect(review.get_by_role('button', name='整行复核 待核对', exact=True)).to_have_attribute(
                            'aria-current', 'true')
                    review.get_by_role('button', name='带出处导出').click()
                    cited = view.get_by_role('dialog', name='带出处导出')
                    paper = cited.get_by_role('region', name='带出处图稿预览')
                    cited.locator('[data-cv-export-name]').fill('匿名付款证据')
                    cited.locator('[data-cv-export-name]').press('Tab')
                    expect(paper).to_contain_text('第 1 行 · 金额')
                    expect(paper).to_contain_text('〔1〕匿名付款证据')
                    pilot_svg = exported_diagram(cited.get_by_role('button', name='导出带出处 SVG')).read_text(encoding='utf-8')
                    assert '〔1〕匿名付款证据' in pilot_svg and '03_草稿.txt' not in pilot_svg
                    page.evaluate('''() => {
                      window.citedRasterSource = null;
                      const createURL = URL.createObjectURL;
                      URL.createObjectURL = function(blob) {
                        if (blob.type?.startsWith('image/svg+xml')) {
                          URL.createObjectURL = createURL;
                          window.citedRasterSource = blob.text();
                        }
                        return createURL.call(this, blob);
                      };
                    }''')
                    with Image.open(exported_diagram(cited.get_by_role('button', name='导出带出处 PNG'))) as raster:
                        assert raster.format == 'PNG' and raster.height > 1
                    assert page.evaluate('window.citedRasterSource') == pilot_svg
                    cited.get_by_role('button', name='关闭').click()

                old_directory = materials / '备查材料'
                old_directory.mkdir()
                material_name = '03_草稿.txt'
                (old_directory / material_name).write_bytes((materials / material_name).read_bytes())
                relative_material = (old_directory / material_name).relative_to(materials).as_posix()
                table = page.request.post(catalog + '/generate', data={
                    'template_ids': ['payment-ledger'], 'paths': [relative_material]
                }).json()['diagrams'][0]
                table_document = table['document']
                table_document['title'] = '匿名出处导出核验表'
                table_document['columns'].insert(0, {'id': 'source', 'label': '出处'})
                table_document['rows'][0]['cells'].insert(0, '档案/内部路径.txt')
                table_document['rows'].append({'id': 'unverified', 'status': 'uncertain',
                                               'cells': ['', '第二笔货款', '300元'], 'source_ids': []})
                table_api = catalog + '/' + table['id']
                edited = page.request.put(table_api, data={'revision': table['revision'], 'document': table_document})
                assert edited.ok, edited.text()
                page.set_viewport_size({'width': 1024, 'height': 768})
                page.reload()
                action('draft').filter(has_text=table_document['title']).click()
                check_table_reorder(view)
                action('review').click()
                receipt_group = review.locator('[data-v-review-group="receipt"]')
                expect(receipt_group).to_contain_text('货款')
                expect(receipt_group).not_to_contain_text('内部路径.txt')
                receipt_group.click()
                review.get_by_role('button', name='确认已对照原文').click()
                expect(review.get_by_text('已记录本版复核。')).to_be_visible()
                review.get_by_role('button', name='带出处导出').click()
                cited.locator('[data-cv-export-name]').fill('匿名付款证据')
                cited.locator('[data-cv-export-name]').press('Tab')
                assert '内部路径.txt' not in paper.text_content()
                expect(paper).to_contain_text('出处待核对')
                expect(paper).to_contain_text('第 1 行　〔1〕（待核）')
                expect(paper).to_contain_text('第 2 行　（待核）')
                expect(paper).to_contain_text('定位待核')
                cited_table_svg = exported_diagram(cited.get_by_role('button', name='导出带出处 SVG')).read_text(encoding='utf-8')
                assert '内部路径.txt' not in cited_table_svg and '定位待核' in cited_table_svg

                current_table = next(item for item in page.request.get(catalog).json()['diagrams'] if item['id'] == table['id'])
                current_table['document']['title'] += '（另一窗口）'
                conflict = page.request.put(table_api, data={
                    'revision': current_table['revision'], 'document': current_table['document'],
                })
                assert conflict.ok, conflict.text()
                cited.get_by_role('button', name='导出带出处 SVG').click()
                expect(cited.get_by_text('图稿已有更新', exact=False)).to_be_visible()
                cited.get_by_role('button', name='关闭').click()
                expect(action('reload-draft')).to_be_focused()
                expect(action('review')).to_be_disabled()
                action('reload-draft').click()
                view.get_by_role('dialog', name='重新读取图稿').get_by_role('button', name='重新读取').click()
                action('review').click()
                review.locator('[data-v-review-group="receipt"]').click()
                new_directory = materials / '已归档材料'
                old_real_path = old_directory.resolve()
                directory_identity = old_directory.stat()
                old_directory.rename(new_directory)
                with closing(sqlite3.connect(runtime / 'fixture.db')) as connection, connection:
                    connection.execute('''INSERT INTO case_manager_folder_path_changes
                        (root_path,old_path,new_path,source_inode,completed_at) VALUES(?,?,?,?,?)''',
                        (str(materials.resolve()), str(old_real_path), str(new_directory.resolve()),
                         str(directory_identity.st_ino), time.time()))
                latest = page.request.post(table_api + '/review', data={
                    'revision': conflict.json()['diagram']['revision'],
                    'binding_id': page.request.get(catalog).json()['binding_id'],
                })
                assert latest.ok and latest.json()['sources'][0].get('preview_path') == (
                    new_directory / material_name).relative_to(materials).as_posix(), latest.text()
                review.get_by_role('button', name='查看原文').click()
                preview = view.get_by_role('dialog', name='案卷原文')
                expect(preview.locator('pre')).to_contain_text('价款为10000元。')
                preview.get_by_role('button', name='关闭原文').click()

                rebound = runtime / '另一个匿名案卷'
                (rebound / relative_material).parent.mkdir(parents=True)
                (rebound / relative_material).write_text('替换案卷的同名文件。', encoding='utf-8')
                info = rebound.stat()
                rebound_path = str(rebound.resolve())
                with closing(sqlite3.connect(runtime / 'fixture.db')) as connection, connection:
                    # A new binding must not inherit the previous folder's native identity.
                    connection.execute('''UPDATE case_manager_folder_bindings
                        SET folder_path=?, real_path=?, inode=?, device_id=?, native_locator=NULL WHERE case_id=2''',
                        (rebound_path, rebound_path, info.st_ino, info.st_dev))
                binding = page.request.get(base + '/api/case-manager/cases/2/folder-binding')
                assert binding.ok and binding.json()['real_path'] == rebound_path, binding.text()
                review.get_by_role('button', name='查看原文').click()
                expect(review.get_by_text('案件绑定文件夹已变化', exact=False)).to_be_visible()
                expect(view.get_by_role('dialog', name='案卷原文')).not_to_be_visible()
                review.get_by_role('button', name='关闭复核').click()

                assert not errors, errors
                browser.close()
        finally:
            server.terminate()
            server.communicate(timeout=12)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path)
    parser.add_argument('--executable')
    arguments = parser.parse_args()
    check(arguments.output, arguments.executable)
