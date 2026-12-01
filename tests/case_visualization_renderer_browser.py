"""Render anonymous boundary cases in Chromium or WebKit without a case database."""

import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]


def check(engine, executable):
    with sync_playwright() as playwright:
        browser_type = getattr(playwright, engine)
        options = {'executable_path': executable} if executable else {}
        browser = browser_type.launch(**options)
        try:
            page = browser.new_page()
            page.set_content('<main></main>')
            page.add_script_tag(path=str(ROOT / 'frontend/case-visualization-renderer.js'))
            results = page.evaluate(r"""async () => {
              const renderer = window.StellaCaseVisualizationRenderer;

              function show(document, options) {
                const output = renderer.render(document, options);
                window.document.querySelector('main').replaceChildren(output.svg);
                return output;
              }

              async function exportAsImage(document, options) {
                const markup = renderer.serialize(document, options);
                const exportXml = new DOMParser().parseFromString(markup, 'image/svg+xml');
                if (exportXml.querySelector('parsererror,[tabindex],[data-diagram-kind]')) return false;
                const url = URL.createObjectURL(new Blob([markup], {type:'image/svg+xml'}));
                try {
                  const image = new Image();
                  image.src = url;
                  await image.decode();
                  const canvas = window.document.createElement('canvas');
                  canvas.width = 800;
                  canvas.height = Math.round(800 * image.naturalHeight / image.naturalWidth);
                  canvas.getContext('2d').drawImage(image, 0, 0, canvas.width, canvas.height);
                  const output = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
                  return (output?.size || 0) > 8;
                } finally {
                  URL.revokeObjectURL(url);
                }
              }

              const mixedText = {title:'合同\u000b<拒付>A\uffff',layout:'network',
                nodes:[{id:'a',label:'甲&A\u000c方'}]};
              const mixedTextExport = await exportAsImage(mixedText);

              const table = show({title:'对比表',layout:'table',
                columns:[{id:'item',label:'名称'},{id:'detail',label:'内容'}],
                rows:[{id:'row',status:'manual',cells:['补录内容','！'.repeat(350) + ' 👩🏼‍⚖️ ZU中A'.repeat(8)]}],
              }).svg;
              const row = table.querySelector('[data-diagram-kind="row"]');
              const rowBox = row.querySelector('rect').getBoundingClientRect();
              const rowText = Array.from(row.querySelectorAll('tspan'));
              const textContained = rowText.every(span => span.getBoundingClientRect().right <= rowBox.right);
              const graphemesIntact = rowText.every(span => !/^\u200d|^\p{Emoji_Modifier}|\u200d$/u.test(span.textContent));

              const tree = show({title:'人工调整后仍有充足空间显示图稿标题'.repeat(4),layout:'tree',
                nodes:[{id:'a',label:'甲',x:100,y:250},{id:'b',label:'乙',x:300,y:0}],
                edges:[{id:'a-b',from:'a',to:'b',label:''}],
              });
              const edge = tree.svg.querySelector('[data-diagram-id="a-b"]');
              const moved = tree.svg.querySelector('[data-diagram-id="b"] rect').getBoundingClientRect();
              const heading = tree.svg.querySelector('[data-diagram-kind="document"]');
              const movedTreeClear = moved.top > heading.querySelector('text').getBoundingClientRect().bottom;
              const movedTreeDirectionVisible = !!edge.querySelector('path[fill]:not([fill=none])');
              edge.focus();
              const keyboardTargets = window.document.activeElement === edge &&
                ['甲','乙'].every(name => edge.getAttribute('aria-label').includes(name)) &&
                tree.svg.querySelector('[tabindex="0"]') === heading;

              const timeline = show({title:'时间轴',layout:'timeline',
                nodes:[{id:'a',label:'事件',date:'2024-02-01',end_date:'2024-02-28'}],
              }).svg;
              const marker = Array.from(timeline.querySelectorAll('text')).find(text => text.textContent === '1');

              const periods = show({title:'关键期间',layout:'periods',nodes:[
                {id:'a',label:'只知结束',end_date:'2024-06-01'},
                {id:'b',label:'无效日期',date:'2026-02-29',end_date:'2026-05-01'},
                {id:'c',label:'已知日期',date:'2024年2月29日',end_date:'2024年3月3日'},
              ]}).svg;
              const partialDateRetained = periods.textContent.includes('止于 2024-06-01');
              const invalidDateOmitted = !periods.querySelector('[data-diagram-id="b"] rect[height="16"]');
              const leapDayScaled = !!periods.querySelector('[data-diagram-id="c"] rect[height="16"]');

              const nodes = Array.from({length:10}, (_, index) => ({
                id:'n' + index, label:'匿名主体' + index, detail:'关联材料与主体信息。'.repeat(13),
              }));
              const edges = Array.from({length:42}, (_, index) => ({
                id:'e' + index, from:'n' + (index % 10),
                to:'n' + ((index + Math.floor(index / 10) + 1) % 10),
                status:'claimed', label:('第' + index + '项关联关系以相关方签署的文件为准，现增加细节说明。').repeat(3),
              }));
              const network = {title:'密集关联关系',layout:'network',nodes,edges};
              const networkSvg = show(network, {presentation:'connections'}).svg;
              const notesPreserveCaptions = networkSvg.textContent.includes('连线说明') &&
                networkSvg.textContent.replace(/\s/g, '').includes(edges.at(-1).label);

              const litigation = {
                title:'执行异议与审理关系',layout:'network',
                nodes:[
                  {id:'creditor',label:'申请执行人'},
                  {id:'debtor',label:'被执行人'},
                  {id:'third',label:'案外人',detail:'案外人主张设备所有权，执行申请人对其权属依据提出异议。',status:'disputed'},
                  {id:'court',label:'执行法院',detail:'执行法院受理书面异议后召开听证，另案实体争议仍需核实。'},
                  {id:'property',label:'涉案设备'},
                  {id:'ruling',label:'执行裁定'},
                  {id:'lawsuit',label:'案外人执行异议之诉'},
                  {id:'appeal',label:'二审法院'},
                ],
                edges:[
                  {id:'e1',from:'creditor',to:'court',label:'申请强制执行'},
                  {id:'e2',from:'court',to:'debtor',label:'采取执行措施'},
                  {id:'e3',from:'court',to:'property',label:'查封'},
                  {id:'e4',from:'third',to:'court',label:'提出书面异议',status:'claimed'},
                  {id:'e5',from:'third',to:'property',label:'主张设备所有权',status:'disputed'},
                  {id:'e6',from:'court',to:'ruling',label:'作出执行裁定'},
                  {id:'e7',from:'third',to:'lawsuit',label:'提起执行异议之诉'},
                  {id:'e8',from:'creditor',to:'appeal',label:'就一审判决上诉'},
                ],
              };
              const lanes = show(litigation);
              const relationRows = [...lanes.svg.querySelectorAll('[data-diagram-lane]')];
              const relationDirectionIntact = relationRows.length === litigation.edges.length &&
                relationRows.every((row, index) => {
                  const items = [...row.querySelectorAll('[data-diagram-id]')];
                  const ids = items.map(el => el.getAttribute('data-diagram-id'));
                  const relation = litigation.edges[index];
                  const positions = items.map(el => el.getBoundingClientRect().left);
                  return ids.join(',') === [relation.from, relation.id, relation.to].join(',') &&
                    positions[0] < positions[1] && positions[1] < positions[2] &&
                    !row.textContent.includes('案外人主张设备所有权，执行申请人对其权属依据提出异议。');
                });
              const relationTabOrder = lanes.svg.querySelectorAll('[data-diagram-id="third"][tabindex="0"]').length === 1;
              const renderedDetails = lanes.svg.textContent.includes('节点说明') &&
                lanes.svg.textContent.includes('案外人主张设备所有权，执行申请人对其权属依据提出异议。');
              litigation.nodes[0] = {...litigation.nodes[0],x:153,y:180};
              const manual = show(litigation);
              const chosenLanes = show(litigation, {presentation:'relations'});
              const backToConnection = show(litigation, {presentation:'connections'});
              return {
                mixedTextExport, textContained, graphemesIntact,
                manualStatusVisible:row.textContent.includes('人工提供'),
                keyboardTargets, movedTreeClear, movedTreeDirectionVisible,
                savedPositionUnchanged:tree.positions.get('b').y === 0,
                timelineEndRetained:timeline.textContent.includes('2024-02-28'),
                markerSelectable:!!marker?.closest('[data-diagram-kind="node"]'),
                partialDateRetained, invalidDateOmitted, leapDayScaled,
                notesPreserveCaptions, denseGraphExports:await exportAsImage(network),
                automaticRows:lanes.presentation === 'relations' && !lanes.movable,
                relationDirectionIntact, relationTabOrder, renderedDetails,
                preservedManual:manual.presentation === 'connections' && manual.positions.get('creditor').x === 153,
                reversibleRows:chosenLanes.presentation === 'relations' &&
                  backToConnection.movable && backToConnection.positions.get('creditor').x === 153,
                relationRowsExport:await exportAsImage(litigation, {presentation:'relations'}),
              };
            }""")
            failures = [name for name, passed in results.items() if not passed]
            assert not failures, ', '.join(failures)
        finally:
            browser.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--engine', choices=('chromium', 'webkit'), default='chromium')
    parser.add_argument('--executable')
    arguments = parser.parse_args()
    check(arguments.engine, arguments.executable)
