"""Render anonymous boundary cases in Chromium or WebKit without a case database."""

import argparse
from pathlib import Path
from runpy import run_path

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
            catalog = run_path(str(ROOT / 'backend/case_visualization_catalog.py'))['TEMPLATES']
            results = page.evaluate(r"""async catalog => {
              const renderer = window.StellaCaseVisualizationRenderer;
              const visibleText = text => text.replace(/\s+/g, '');

              const citationTable = {title:'争点对照',layout:'comparison',
                columns:[{id:'topic',label:'争点'},{id:'position',label:'意见'},{id:'source',label:'出处'}],
                rows:[{id:'r1',cells:['价款','主张','p1、p4'],source_ids:['s1','s2']},
                      {id:'r2',cells:['履行','待核','p9'],source_ids:[]},
                      {id:'r3',cells:['补充','待核','原件第2页'],source_ids:[]}],
                sources:[{id:'s1',path:'案卷/合同.pdf',locator:'第 3 页',quote:'合同价款'},
                         {id:'s2',path:'案卷/答辩状.docx',locator:'提取文本片段 1（未取得原件页码或段落位置）',quote:'答辩意见'}]};
              const citationSvg = renderer.serialize(citationTable);
              const citationReadable = citationSvg.includes('合同.pdf') && citationSvg.includes('第 3 页') &&
                citationSvg.includes('答辩状.docx') && citationSvg.includes('出处待核对') &&
                citationSvg.includes('原件第2页') && !citationSvg.includes('p1、p4');
              const citationPreserved = citationTable.rows[0].cells[2] === 'p1、p4';
              const emptySourceCell = structuredClone(citationTable);
              emptySourceCell.rows[0].cells[2] = '';
              const emptySourceSvg = renderer.render(emptySourceCell).svg;
              const blankSourceShowsRetainedReferences =
                emptySourceSvg.querySelector('[data-diagram-id="r1"] [data-diagram-source="s1"]')?.textContent.includes('合同.pdf');
              const citationIndex = {
                items:[{label:'第 1 行 · 甲方主张',numbers:[1],pending:true}],
                sources:[{number:1,label:'匿名证据一',locator:'第 3 页'}],
                pending:true,
                indexedRows:['r1'],
              };
              const citationOptions = {citationIndex};
              const citedMarkup = renderer.serialize(citationTable,citationOptions);
              const citedPreview = renderer.render(citationTable,{...citationOptions,interactive:false}).svg.textContent;
              const citedContentsStayPublic = ['出处索引','〔1〕匿名证据一','本图含待核内容','见出处索引','出处待核对',
                '第 1 行 · 甲方主张'].every(value => citedMarkup.includes(value) && citedPreview.includes(value)) &&
                ['合同.pdf','答辩状.docx','p1、p4','合同价款','原件第2页'].every(value => !citedMarkup.includes(value));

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

              const figures = {title:'款项核对',layout:'comparison',
                columns:[{id:'item',label:'事项'},{id:'left',label:'请求金额'},{id:'right',label:'认可金额'},{id:'source',label:'出处'}],
                rows:[{id:'item-1',cells:['第一笔','0','','见本行关联出处'],source_ids:['ref'],emphasis:true},
                      {id:'item-2',cells:['第二笔','12,000 元','明确未回应','']}],
                sources:[{id:'ref',path:'匿名材料.pdf',locator:'第 2 页'}]};
              const figuresSvg = show(figures).svg;
              const figureRow = figuresSvg.querySelector('[data-diagram-id="item-1"]');
              const headerWidth = id => +figuresSvg.querySelector(`[data-diagram-id="${id}"] rect`).getAttribute('width');
              const zero = [...figureRow.querySelectorAll('text')].find(text => text.textContent === '0');
              const figuresReadable = headerWidth('left') === headerWidth('right') &&
                headerWidth('source') < headerWidth('left') && zero?.getAttribute('text-anchor') === 'end' &&
                figureRow.textContent.includes('未填写') && figures.rows[0].cells[2] === '' &&
                figureRow.getAttribute('aria-label').includes('重点') && figureRow.querySelector('[data-diagram-source="ref"]') &&
                figureRow.querySelector('rect[fill="#f9e8e6"][stroke="#991b1b"]') &&
                figuresSvg.querySelector('[data-diagram-id="item-2"]').textContent.includes('明确未回应');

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

              const emphasisDocument = {title:'突出显示',layout:'network',
                nodes:[
                  {id:'fill',type:'subject',label:'甲方',emphasis:true,emphasis_style:'fill'},
                  {id:'outline',type:'subject',label:'乙方',emphasis:true,emphasis_style:'outline'},
                  {id:'legacy',type:'subject',label:'丙方',emphasis:true},
                ],
                edges:[{id:'edge',from:'fill',to:'outline',label:'合同关系',emphasis:true,emphasis_style:'outline'}],
              };
              const emphasisOptions = {presentation:'connections'};
              const emphasized = show(emphasisDocument, emphasisOptions).svg;
              const targetFor = id => emphasized.querySelector(`[data-diagram-id="${id}"]`);
              const emphasisExport = renderer.serialize(emphasisDocument, emphasisOptions);
              const emphasisStylesRendered =
                targetFor('fill').querySelector('rect[fill="#f9e8e6"]:not([stroke="#991b1b"])') &&
                targetFor('outline').querySelector('rect[fill="#fff"][stroke="#991b1b"]') &&
                targetFor('legacy').querySelector('rect[fill="#f9e8e6"][stroke="#991b1b"]') &&
                targetFor('edge').querySelector('path[stroke="#991b1b"][stroke-width="3"]') &&
                !emphasized.textContent.includes('重点') && emphasisExport.includes('stroke="#991b1b"') &&
                emphasisExport.includes('fill="#f9e8e6"') && await exportAsImage(emphasisDocument, emphasisOptions);

              const timelineDocument = {title:'时间轴',layout:'timeline',nodes:[
                {id:'a',label:'事件',date:'2024-02-01',end_date:'2024-02-28'},
                {id:'b',label:'提交申请',date:'2024-03-04'},
                {id:'c',label:'一方主张送达',date:'2024-02-27',status:'disputed',emphasis:true},
                {id:'d',label:'后续回复待核'},
              ]};
              const timeline = show(timelineDocument).svg;
              const marker = Array.from(timeline.querySelectorAll('text')).find(text => text.textContent === '1');
              const timelineNodes = [...timeline.querySelectorAll('[data-diagram-kind="node"]')];
              const timelineReadable = timelineNodes.map(item => item.getAttribute('data-diagram-id')).join(',') === 'a,b,c,d' &&
                new Set(timelineNodes.map(item => item.querySelector('circle').getAttribute('cx'))).size === 1 &&
                timeline.textContent.includes('间距不代表时长') && timeline.textContent.includes('部分日期未按先后排列') &&
                timelineNodes[2].textContent.includes('存在争议') && timelineNodes[3].textContent.includes('日期待核');

              const periodDocument = {title:'关键期间',layout:'periods',nodes:[
                {id:'a',label:'只知结束',end_date:'2024-06-01'},
                {id:'b',label:'无效日期',date:'2026-02-29',end_date:'2026-05-01'},
                {id:'c',label:'已知日期',date:'2024年2月29日',end_date:'2024年3月3日'},
                {id:'d',label:'提交申请',type:'event',date:'2024-03-04'},
                {id:'e',label:'起日待核',date:'2024-03-04'},
                {id:'f',label:'当日有效',date:'2024-03-03',end_date:'2024-03-03',status:'claimed'},
                {id:'g',label:'长两倍',date:'2024-02-29',end_date:'2024-03-06'},
              ]};
              const periods = show(periodDocument).svg;
              const partialDateRetained = periods.textContent.includes('止于 2024-06-01');
              const invalidDateOmitted = !periods.querySelector('[data-diagram-id="b"] rect[height="16"]');
              const leapDayScaled = !!periods.querySelector('[data-diagram-id="c"] rect[height="16"]');
              const datedEventIsPoint = !!periods.querySelector('[data-diagram-id="d"] circle') &&
                !periods.querySelector('[data-diagram-id="e"] circle');
              const periodWidth = id => +periods.querySelector(`[data-diagram-id="${id}"] rect[height="16"]`).getAttribute('width');
              const sameDay = periods.querySelector('[data-diagram-id="f"]');
              const periodsReadable = Math.abs(periodWidth('g') / periodWidth('c') - 2) < .0001 &&
                sameDay.textContent.includes('同日期间') && !sameDay.querySelector('circle') &&
                periods.textContent.indexOf('提交申请') < periods.textContent.indexOf('以下日期未绘入比例轴') &&
                periods.textContent.indexOf('以下日期未绘入比例轴') < periods.textContent.indexOf('只知结束');
              const ticks = [...show({title:'相邻日期',layout:'periods',
                nodes:[{id:'a',label:'持续期间',date:'2026-06-01',end_date:'2026-06-19'}]}).svg.querySelectorAll('text')]
                .filter(label => /^2026-06-\d\d$/.test(label.textContent));
              const periodTicksClear = ticks[0].textContent === '2026-06-01' && ticks.at(-1).textContent === '2026-06-19' &&
                ticks.every((tick, index) => !index ||
                  ticks[index - 1].getBoundingClientRect().right + 4 < tick.getBoundingClientRect().left);

              const semantic = {title:'工程与合同关系图',layout:'network',nodes:[
                {id:'builder',label:'示例建设有限公司'},
                {id:'worker',label:'施工方甲',detail:'原告：主张参与施工'},
                {id:'talk',label:'2026年2月5日以房抵款协商',date:'2026-02-05',status:'claimed'},
                {id:'site',label:'示例商住小区项目（3-7号楼）'},
                {id:'contract',label:'工程施工合同',type:'contract',date:'2024-01-01'},
                {id:'misc',label:'示例物业有限公司',type:'generic'},
              ],edges:[
                {id:'both',from:'builder',to:'talk',direction:'both',status:'disputed',label:'协商付款'},
                {id:'none',from:'site',to:'contract',direction:'none',label:'约定标的'},
                {id:'forward',from:'worker',to:'site',direction:'forward',label:'参与施工'},
              ]};
              const semanticGraph = show(semantic, {presentation:'connections'}).svg;
              const graphItem = id => semanticGraph.querySelector(`[data-diagram-id="${id}"]`);
              const typesVisible = ['subject','subject','event','project','contract','generic'].every((type, index) =>
                graphItem(semantic.nodes[index].id).getAttribute('data-node-type') === type);
              const distinctShapes = ['builder','talk','site','contract'].every(id =>
                !!graphItem(id).querySelector('rect[stroke]') && !graphItem(id).querySelector('circle'));
              const eventTextPreserved = graphItem('talk').textContent.includes(semantic.nodes[2].label) &&
                graphItem('talk').textContent.includes('一方主张') && !graphItem('talk').textContent.includes('2026-02-05');
              const heads = (parent, id) => parent.querySelectorAll(`[data-diagram-id="${id}"] path[fill]:not([fill="none"])`).length;
              const bothRelation = graphItem('both');
              const reciprocalDisclosure = heads(semanticGraph, 'both') === 2 ||
                ['示例建设有限公司', '2026年2月5日以房抵款协商', '协商付款', '存在争议', '双向']
                  .every(part => visibleText(bothRelation.textContent).includes(part)) &&
                bothRelation.getAttribute('aria-label').includes('双向');
              const directionsVisible = reciprocalDisclosure && heads(semanticGraph, 'none') === 0 &&
                heads(semanticGraph, 'forward') === 1 && !bothRelation.querySelector('path[stroke-dasharray="5 4"]') &&
                bothRelation.textContent.includes('存在争议');
              const semanticRows = show(semantic, {presentation:'relations'}).svg;
              const rowsKeepTypesAndDirections = semanticRows.querySelector('[data-diagram-lane] [data-node-type="project"]').textContent.includes('项目') &&
                semanticRows.querySelector('[data-diagram-lane] [data-node-type="contract"]').textContent.includes('合同／协议') &&
                heads(semanticRows, 'both') === 2 &&
                heads(semanticRows, 'none') === 0 && !semanticRows.querySelector('[data-diagram-id="both"] line[stroke-dasharray="5 4"]') &&
                semanticRows.querySelector('[data-diagram-lane] [data-diagram-id="talk"]').textContent.includes('一方主张');
              const exportedGraph = new DOMParser().parseFromString(renderer.serialize(semantic, {presentation:'connections'}), 'image/svg+xml');
              const exportedShapesMatch = ['subject','event','project','contract'].every(type => {
                const selector = `[data-node-type="${type}"] > :first-child`;
                const liveShape = semanticGraph.querySelector(selector), exportShape = exportedGraph.querySelector(selector);
                return liveShape?.localName === exportShape?.localName && liveShape.getAttributeNames().every(name =>
                  liveShape.getAttribute(name) === exportShape.getAttribute(name));
              });

              const edgeGroup = (svg, id) => svg.querySelector(`[data-diagram-kind="edge"][data-diagram-id="${id}"]`);
              const unconnectedDocument = {title:'合同关系',layout:'network',nodes:[
                {id:'a',type:'subject',label:'甲公司'}, {id:'b',type:'subject',label:'乙公司'},
                {id:'contract',type:'contract',label:'买卖协议',date:'2025-09-01',detail:'价款待核',status:'claimed',source_ids:['s1']}
              ],edges:[{id:'ab',from:'a',to:'b',label:'签订协议'}],sources:[{id:'s1'}]};
              const unconnectedBefore = JSON.stringify(unconnectedDocument);
              const unconnectedView = show(unconnectedDocument);
              const unconnectedElement = unconnectedView.svg.querySelector('[data-diagram-id="contract"]');
              renderer.setSelected(unconnectedView.svg,{kind:'node',id:'contract'});
              const unconnectedExport = renderer.serialize(unconnectedDocument);
              const connectedDocument = {...unconnectedDocument,edges:[...unconnectedDocument.edges,
                {id:'ref',from:'a',to:'contract',label:'签订协议'}]};
              const reconnected = show(connectedDocument);
              const manualDocument = {...unconnectedDocument,nodes:unconnectedDocument.nodes.map(node =>
                node.id === 'contract' ? {...node,x:400,y:400} : node)};
              const manuallyPlaced = show(manualDocument);
              const unconnectedRemainsEditable = unconnectedView.hasUnconnectedNodes && !unconnectedView.positions.has('contract') &&
                unconnectedElement?.hasAttribute('data-diagram-note') && unconnectedElement.getAttribute('aria-pressed') === 'true' &&
                ['买卖协议','2025-09-01','价款待核','一方主张'].every(text => unconnectedElement.textContent.includes(text) && unconnectedExport.includes(text)) &&
                unconnectedView.svg.textContent.includes('未连接的节点（请核对）') && JSON.stringify(unconnectedDocument) === unconnectedBefore &&
                reconnected.positions.has('contract') && !reconnected.svg.querySelector('[data-diagram-id="contract"]')?.hasAttribute('data-diagram-note') &&
                manuallyPlaced.positions.has('contract');
              const zeroEdges = {...unconnectedDocument,edges:[]};
              const zeroView = show(zeroEdges);
              const zeroContract = zeroView.svg.querySelector('[data-diagram-id="contract"]');
              renderer.setSelected(zeroView.svg,{kind:'node',id:'contract'});
              const zeroExport = renderer.serialize(zeroEdges);
              const zeroConnectionsRemainEditable = zeroView.hasUnconnectedNodes && zeroView.positions.size === 0 &&
                zeroView.svg.textContent.includes('未连接的节点（请核对）') &&
                zeroView.svg.querySelectorAll('[data-diagram-note]').length === zeroEdges.nodes.length &&
                zeroContract?.getAttribute('aria-pressed') === 'true' &&
                ['买卖协议','2025-09-01','价款待核','一方主张'].every(text => zeroContract.textContent.includes(text) && zeroExport.includes(text)) &&
                JSON.stringify(unconnectedDocument) === unconnectedBefore;
              const groupingGraph = {title:'多项关系',layout:'network',nodes:[
                {id:'a',type:'subject',label:'甲方',x:60,y:190},
                {id:'b',type:'subject',label:'乙方',x:760,y:190}
              ],edges:[
                {id:'contract1',from:'a',to:'b',label:'签订认购书购买案涉房屋',status:'uncertain',source_ids:['s1']},
                {id:'contract2',from:'a',to:'b',label:'签订预售合同',status:'uncertain',source_ids:['s2']},
                {id:'payment1',from:'a',to:'b',label:'支付购房款100元',status:'claimed',source_ids:['s1']},
                {id:'payment2',from:'a',to:'b',label:'支付购房款200元',status:'claimed',source_ids:['s2']},
                {id:'differentStatus',from:'a',to:'b',label:'支付购房款300元',status:'uncertain'},
                {id:'opposite',from:'b',to:'a',label:'支付购房款400元',status:'claimed'},
                {id:'conditional',from:'a',to:'b',label:'应支付购房款500元',status:'claimed'}
              ]};
              const beforeGrouping = JSON.stringify(groupingGraph);
              const groupedView = show(groupingGraph,{presentation:'connections'}).svg;
              const groupIds = [...groupedView.querySelectorAll('[data-diagram-edge-group]')].map(node =>
                JSON.parse(node.getAttribute('data-diagram-edge-group')).join(','));
              const groupedLabels = groupingGraph.edges.every(edge => visibleText(groupedView.textContent).includes(edge.label));
              renderer.setSelected(groupedView,{kind:'edge',id:'contract2'});
              const groupedSelection = groupedView.querySelector('[data-diagram-edge-group]')?.getAttribute('aria-pressed') === 'true';
              const groupedExport = renderer.serialize(groupingGraph,{presentation:'connections'});
              const groupedExportText = new DOMParser().parseFromString(groupedExport,'image/svg+xml').documentElement.textContent;
              const groupedShown = show(groupingGraph,{presentation:'connections',showUncertain:true}).svg;
              const groupedContract = groupedShown.querySelector('[data-diagram-edge-group]');
              const shownStatusPerFact = (groupedContract.textContent.match(/待核实/g) || []).length === 2;
              const citationIndexForGroup = {items:[
                {label:'签订认购书购买案涉房屋',numbers:[1]}, {label:'签订预售合同',numbers:[2]}
              ],sources:[{number:1,label:'认购材料'},{number:2,label:'预售材料'}],pending:false};
              const groupedCitations = renderer.serialize(groupingGraph,{presentation:'connections',citationIndex:citationIndexForGroup});
              const citationText = new DOMParser().parseFromString(groupedCitations,'image/svg+xml').documentElement.textContent;
              const groupedRows = show(groupingGraph,{presentation:'relations'}).svg;
              const safeGroupedRelations = groupIds.includes('contract1,contract2') && groupIds.includes('payment1,payment2') &&
                groupIds.length === 2 && groupedLabels && groupedSelection && shownStatusPerFact && JSON.stringify(groupingGraph) === beforeGrouping &&
                groupingGraph.edges.every(edge => visibleText(groupedExportText).includes(edge.label) && edgeGroup(groupedRows,edge.id)) &&
                visibleText(citationText).includes('签订认购书购买案涉房屋〔1〕') &&
                visibleText(citationText).includes('签订预售合同〔2〕');
              const weightedGraph = {title:'分组前后主体关系',layout:'network',nodes:[
                {id:'a',type:'subject',label:'甲方'}, {id:'b',type:'subject',label:'乙方'},
                {id:'c',type:'subject',label:'丙方'}],edges:[
                {id:'e1',from:'a',to:'b',label:'签订认购书'},
                {id:'e2',from:'a',to:'b',label:'签订买卖合同'},
                {id:'e3',from:'a',to:'b',label:'签订补充协议'},
                {id:'e4',from:'b',to:'c',label:'提出异议'},
                {id:'e5',from:'b',to:'c',label:'通知送达'},
                {id:'e6',from:'c',to:'a',label:'提出请求'},
              ]};
              const weightedOriginal = JSON.stringify(weightedGraph);
              const weightedGrouped = show(weightedGraph,{presentation:'connections'});
              // Color differences prevent display grouping without changing the facts.
              const ungroupedGraph = {...weightedGraph,edges:weightedGraph.edges.map((edge,i) =>
                i < 3 ? {...edge,color:['blue','green','gold'][i]} : edge)};
              const weightedSeparate = show(ungroupedGraph,{presentation:'connections'});
              const weightedSpineStable = [weightedGrouped,weightedSeparate].every(view => {
                const a = view.positions.get('a'), b = view.positions.get('b'), c = view.positions.get('c');
                return Math.abs(a.y + a.height/2 - b.y - b.height/2) < .0001 && a.x < b.x && c.y > a.y;
              }) && JSON.stringify(weightedGraph) === weightedOriginal &&
                weightedGraph.edges.every(edge => visibleText(weightedGrouped.svg.textContent).includes(edge.label));

              const styledGraph = {title:'图形样式',layout:'network',nodes:[
                {id:'s',type:'object',label:'财产',shape:'pill',color:'blue',emphasis:true,emphasis_style:'both',x:80,y:180},
                {id:'t',type:'event',label:'事件',shape:'rectangle',color:'green',x:600,y:180}
              ],edges:[{id:'e',from:'s',to:'t',label:'关系',color:'gold'}]};
              const styled = show(styledGraph,{presentation:'connections'}).svg;
              const styledMarkup = renderer.serialize(styledGraph,{presentation:'connections'});
              const styledExport = new DOMParser().parseFromString(styledMarkup,'image/svg+xml');
              const styledNode = styled.querySelector('[data-diagram-id="s"] rect');
              const styledNodeExport = styledExport.querySelector('rect[stroke="#315f91"]');
              const graphStylesPersistInExport = styledNode.getAttribute('stroke') === '#315f91' &&
                styledNode.getAttribute('fill') === '#cddff1' && styledNode.getAttribute('stroke-width') === '2.5' &&
                +styledNode.getAttribute('rx') > 8 && styledNodeExport.getAttribute('fill') === styledNode.getAttribute('fill') &&
                styled.querySelector('[data-diagram-id="t"] rect').getAttribute('rx') === '0' &&
                edgeGroup(styled,'e').querySelector('path[stroke="#886820"]') && styledMarkup.includes('#886820');
              const blackGraph = {...styledGraph, nodes:styledGraph.nodes.map(node => ({...node,color:'black',emphasis:false})),
                edges:styledGraph.edges.map(edge => ({...edge,color:'black'}))};
              const blackLive = show(blackGraph,{presentation:'connections'}).svg;
              const blackExport = renderer.serialize(blackGraph,{presentation:'connections'});
              const blackStyleExports = blackLive.querySelector('[data-diagram-id="s"] rect[stroke="#000000"][fill="#ffffff"]') &&
                edgeGroup(blackLive,'e').querySelector('path[stroke="#000000"]') && blackExport.includes('stroke="#000000"') &&
                await exportAsImage(blackGraph,{presentation:'connections'});
              const alignmentGraph = {title:'主体与文字',layout:'network',nodes:[
                {id:'a',type:'subject',label:'主体甲',x:70,y:170},
                {id:'b',type:'subject',label:'主体乙',color:'blue',emphasis_override:true,text_align:'right',x:600,y:170},
                {id:'c',type:'event',label:'事件丙',text_align:'left',x:330,y:400}
              ],edges:[{id:'ab',from:'a',to:'b',label:'关系'}]};
              const alignmentMatches = ['connections','relations'].every(presentation => {
                const rendered = show(alignmentGraph,{presentation}).svg;
                const first = rendered.querySelector('[data-diagram-id="a"]');
                const second = rendered.querySelector('[data-diagram-id="b"]');
                const firstRect = first.querySelector('rect[stroke]');
                const secondRect = second.querySelector('rect[stroke]');
                const exported = renderer.serialize(alignmentGraph,{presentation});
                return firstRect.getAttribute('fill') === '#f9e8e6' && firstRect.getAttribute('stroke') === '#991b1b' &&
                  firstRect.getAttribute('stroke-width') === '2.5' && first.querySelector('text').getAttribute('text-anchor') === 'middle' &&
                  secondRect.getAttribute('stroke') === '#315f91' && secondRect.getAttribute('stroke-width') === '1.25' &&
                  second.querySelector('text').getAttribute('text-anchor') === 'end' &&
                  exported.includes('text-anchor="middle"') && exported.includes('text-anchor="end"') && exported.includes('#991b1b');
              });
              const leftAligned = show(alignmentGraph,{presentation:'connections'}).svg
                .querySelector('[data-diagram-id="c"] text').getAttribute('text-anchor') === 'start';
              const connector = (svg, id) => edgeGroup(svg, id)?.querySelector('path[fill="none"][stroke]:not([stroke="transparent"]):not([data-diagram-outline])');
              const pathPoints = path => [...(path?.getAttribute('d') || '').matchAll(/[ML]\s+([-+\d.eE]+)\s+([-+\d.eE]+)/g)]
                .map(([, x, y]) => ({x:+x,y:+y}));
              const isStraight = path => /^M\s+[-+\d.eE]+\s+[-+\d.eE]+\s+L\s+[-+\d.eE]+\s+[-+\d.eE]+$/.test(path?.getAttribute('d') || '');
              const close = (a,b) => Math.abs(a - b) < .0001;
              const orthogonal = path => { const pts = pathPoints(path); return pts.length >= 2 && pts.slice(1).every((p,i) => close(p.x,pts[i].x) || close(p.y,pts[i].y)); };

              const debtAssignment = {title:'借款债权转让与还款请求',layout:'network',nodes:[
                {id:'borrowers',type:'subject',label:'匿名丙、丁',detail:'借款人'},
                {id:'assignor',type:'subject',label:'匿名甲',detail:'原出借人；债权转让人'},
                {id:'assignee',type:'subject',label:'匿名乙',detail:'申请人；债权受让人'},
              ],edges:[
                {id:'loan',from:'assignor',to:'borrowers',label:'出借60万元'},
                {id:'assignment',from:'assignor',to:'assignee',label:'转让借款债权本息'},
                {id:'notice',from:'assignee',to:'borrowers',label:'寄出转让通知，被拒收退回',status:'uncertain'},
                {id:'claim',from:'assignee',to:'borrowers',label:'请求共同偿还本息',status:'claimed'},
              ]};
              const debtGraph = show(debtAssignment, {showUncertain:true});
              const debtRoles = [['assignor', '原出借人'], ['assignee', '债权受让人'], ['borrowers', '借款人']];
              const debtStoryOrder = debtRoles.map(([id]) => debtGraph.positions.get(id)?.x);
              const debtGraphInline = debtAssignment.edges.every(relation => {
                const target = edgeGroup(debtGraph.svg, relation.id);
                return target?.getAttribute('tabindex') === '0' && heads(debtGraph.svg, relation.id) === 1 &&
                  visibleText(target.textContent).includes(visibleText(relation.label));
              }) && edgeGroup(debtGraph.svg, 'notice').textContent.includes('待核实') &&
                edgeGroup(debtGraph.svg, 'claim').textContent.includes('一方主张');
              const debtExport = new DOMParser().parseFromString(renderer.serialize(debtAssignment), 'image/svg+xml');
              const debtExportsInline = !/\[\d+\]|其余关系/.test(debtExport.documentElement.textContent) &&
                debtAssignment.edges.every(edge => visibleText(debtExport.documentElement.textContent).includes(edge.label)) &&
                await exportAsImage(debtAssignment);
              const debtRows = show(debtAssignment, {presentation:'relations',showUncertain:true}).svg;
              const visibilityFixture = structuredClone(debtAssignment);
              visibilityFixture.nodes[0].status = 'uncertain';
              const beforeVisibility = JSON.stringify(visibilityFixture);
              const uncertainVisibility = ['connections','relations'].every(presentation => {
                const hidden = renderer.render(visibilityFixture,{presentation}).svg.textContent;
                const shown = renderer.render(visibilityFixture,{presentation,showUncertain:true}).svg.textContent;
                const hiddenExport = renderer.serialize(visibilityFixture,{presentation});
                const shownExport = renderer.serialize(visibilityFixture,{presentation,showUncertain:true});
                return !hidden.includes('待核实') && !hiddenExport.includes('待核实') &&
                  shown.includes('待核实') && shownExport.includes('待核实') &&
                  hidden.includes('一方主张') && hiddenExport.includes('一方主张');
              }) && JSON.stringify(visibilityFixture) === beforeVisibility;
              const reportedFixture = structuredClone(visibilityFixture);
              reportedFixture.nodes[0].reported_status = 'claimed';
              reportedFixture.edges.find(edge => edge.id === 'notice').reported_status = 'disputed';
              const reportedVisibility = ['connections','relations'].every(presentation => {
                const hidden = renderer.render(reportedFixture,{presentation}).svg.textContent;
                const shown = renderer.render(reportedFixture,{presentation,showUncertain:true}).svg.textContent;
                const exported = renderer.serialize(reportedFixture,{presentation});
                return hidden.includes('原标一方主张') && hidden.includes('原标存在争议') && !hidden.includes('待核实') &&
                  shown.includes('待核实') && exported.includes('原标一方主张') && exported.includes('原标存在争议');
              });
              const debtorLanes = [...debtRows.querySelectorAll('[data-diagram-lane]')];
              const borrowerPair = debtorLanes.at(-1);
              const groupedDebtRelationships = debtorLanes.length === 3 &&
                debtRows.querySelectorAll('[data-diagram-lane] [data-diagram-kind="edge"][tabindex="0"]').length === 4 &&
                [...borrowerPair.querySelectorAll('[data-diagram-id]')].map(el => el.getAttribute('data-diagram-id')).join(',') ===
                  'assignee,notice,claim,borrowers' &&
                heads(borrowerPair, 'notice') === 1 && heads(borrowerPair, 'claim') === 1 &&
                edgeGroup(borrowerPair, 'notice').textContent.includes('待核实') &&
                edgeGroup(borrowerPair, 'claim').textContent.includes('一方主张');

              const sharedSide = show({title:'同侧两条关系',layout:'network',nodes:[
                {id:'a',label:'建设公司甲',type:'subject',x:90,y:200},
                {id:'b',label:'签订协议',type:'event',x:550,y:183},
                {id:'c',label:'示例工程',type:'project',x:540,y:357},
              ],edges:[{id:'ab',from:'a',to:'b'},{id:'ac',from:'a',to:'c'}]}).svg;
              const depart = id => pathPoints(connector(sharedSide,id))[0];
              const upperPort = depart('ab'), lowerPort = depart('ac');
              const separateStartPorts = upperPort && lowerPort && upperPort.y < lowerPort.y;
              const displacedEdgesStayStraight = ['ab','ac'].every(id => orthogonal(connector(sharedSide,id)));

              const projectDispute = {title:'工程履行关系',layout:'network',nodes:[
                {id:'builder',label:'示例建设公司',type:'subject'}, {id:'worker',label:'示例施工方',type:'subject'},
                {id:'project',label:'示例工程',type:'project'}, {id:'settlement',label:'工程结算',type:'event'},
                {id:'proposal',label:'付款协商',type:'event'},
              ],edges:[
                {id:'engagement',from:'builder',to:'worker',label:'安排施工'},
                {id:'payment',from:'builder',to:'worker',label:'主张尚欠价款',status:'claimed'},
                {id:'management',from:'builder',to:'project',label:'承建'},
                {id:'work',from:'worker',to:'project',label:'参与施工'},
                {id:'settle',from:'worker',to:'settlement',label:'提出结算'},
                {id:'propose',from:'builder',to:'proposal',label:'提出补充方案'},
                {id:'respond',from:'proposal',to:'worker',label:'未达成一致',status:'disputed'},
              ]};
              const savedProject = JSON.stringify(projectDispute);
              const projectGraph = show(projectDispute, {presentation:'connections'});
              const center = id => {
                const {x,y,width,height} = projectGraph.positions.get(id);
                return {x:x + width / 2,y:y + height / 2};
              };
              const builder = center('builder'), worker = center('worker');
              const project = center('project'), settlement = center('settlement'), proposal = center('proposal');
              const betweenParties = point => point.x > Math.min(builder.x,worker.x) && point.x < Math.max(builder.x,worker.x);
              const projectStructureReadable = close(builder.y,worker.y) && betweenParties(project) && project.y > builder.y &&
                proposal.y > builder.y && settlement.y > worker.y &&
                Math.abs(settlement.x - worker.x) < Math.abs(settlement.x - builder.x) &&
                projectDispute.edges.every(relation => edgeGroup(projectGraph.svg,relation.id)) &&
                JSON.stringify(projectDispute) === savedProject;

              const executionDispute = {title:'样例设备执行异议案',layout:'network',nodes:[
                {id:'buyer',type:'subject',label:'匿名买受方'},
                {id:'seller',type:'subject',label:'匿名出卖方'},
                {id:'creditor',type:'subject',label:'匿名申请执行方'},
                {id:'order',type:'document',label:'样例执行裁定'},
                {id:'payment',type:'issue',label:'价款是否付清'},
                {id:'equipment',type:'object',label:'样例机床'},
                {id:'procedure',type:'issue',label:'异议审查程序争议'},
                {id:'seizure',type:'event',label:'查封设备'},
                {id:'agreement',type:'contract',label:'样例设备订购协议'},
              ],edges:[
                {id:'sale',from:'buyer',to:'seller',label:'订购设备'},
                {id:'contract',from:'buyer',to:'seller',label:'签订买卖合同'},
                {id:'objection',from:'buyer',to:'order',label:'提出执行异议'},
                {id:'debt',from:'creditor',to:'seller',label:'主张债权'},
                {id:'lawsuit',from:'creditor',to:'order',label:'不服裁定提起诉讼'},
                {id:'review-payment',from:'order',to:'payment',direction:'none',label:'涉及付款事实'},
                {id:'suspension',from:'order',to:'equipment',label:'裁定中止执行'},
                {id:'review-procedure',from:'order',to:'procedure',direction:'none',label:'涉及审查程序'},
                {id:'seizure-asset',from:'seizure',to:'equipment',label:'查封标的'},
                {id:'agreement-asset',from:'agreement',to:'equipment',direction:'none',label:'约定标的'},
                {id:'agreement-party',from:'buyer',to:'agreement',label:'签订协议'},
              ]};
              const savedExecution = JSON.stringify(executionDispute);
              const execution = show(executionDispute,{presentation:'connections'});
              const branchedIds = ['order','payment','equipment','procedure','seizure','agreement'];
              const branchColumns = new Set(branchedIds.map(id => execution.positions.get(id).x));
              const executionRows = show(executionDispute, {presentation:'relations'}).svg;
              const executionBranchesStayReadable = branchColumns.size >= 3 &&
                close(execution.positions.get('buyer').y,execution.positions.get('seller').y) &&
                executionDispute.edges.every(edge => {
                  const arrows = edge.direction === 'none' ? 0 : 1;
                  if (heads(executionRows, edge.id) !== arrows) return false;
                  if (connector(execution.svg, edge.id)) return heads(execution.svg, edge.id) === arrows;
                  const relation = edgeGroup(execution.svg, edge.id);
                  const from = executionDispute.nodes.find(node => node.id === edge.from).label;
                  const to = executionDispute.nodes.find(node => node.id === edge.to).label;
                  return relation?.getAttribute('tabindex') === '0' &&
                    [from, to, edge.label].every(part => relation.textContent.includes(part)) &&
                    relation.getAttribute('aria-label').includes(from) && relation.getAttribute('aria-label').includes(to);
                }) &&
                JSON.stringify(executionDispute) === savedExecution;

              const parallel = {title:'共有端点的多条关系',layout:'network',nodes:[
                {id:'a',label:'甲公司',type:'subject',x:90,y:230},
                {id:'b',label:'乙公司',type:'subject',x:690,y:306},
              ],edges:[{id:'one',from:'a',to:'b'},{id:'two',from:'a',to:'b'},{id:'three',from:'b',to:'a'}]};
              const parallelSvg = show(parallel,{presentation:'connections'}).svg;
              const laneHeights = [];
              const parallelArrowsSeparate = parallel.edges.every((relation,index) => {
                const painted = connector(parallelSvg,relation.id);
                const points = pathPoints(painted), a = points[0], b = points.at(-1);
                if (!orthogonal(painted)) return false;
                const arrow = pathPoints(edgeGroup(parallelSvg,relation.id).querySelector('path[fill]:not([fill="none"])'))[0];
                const towardRight = index < 2;
                laneHeights.push(a.y);
                return (b.x > a.x) === towardRight && arrow && close(arrow.x,b.x) && close(arrow.y,b.y);
              }) && laneHeights.every((height,index) => laneHeights.slice(index + 1).every(other => Math.abs(height - other) >= 4));
              const exportedParallel = new DOMParser().parseFromString(renderer.serialize(parallel,{presentation:'connections'}),'image/svg+xml');
              const sameGeometryInExport = parallel.edges.every(relation => [...exportedParallel.querySelectorAll('path')]
                .some(path => path.getAttribute('d') === connector(parallelSvg,relation.id)?.getAttribute('d')));

              const captionGraph = {title:'多条关系',layout:'network',nodes:[
                {id:'a',label:'甲公司',type:'subject',x:80,y:260},
                {id:'b',label:'乙公司',type:'subject',x:760,y:260},
              ],edges:[{id:'sale',from:'a',to:'b',label:'签订合同'},
                       {id:'payment',from:'a',to:'b',label:'支付价款'}]};
              const captionSvg = show(captionGraph,{presentation:'connections'}).svg;
              const captionBoxes = captionGraph.edges.map(({id}) => {
                const group = edgeGroup(captionSvg,id);
                const bg = group?.querySelector('[data-edge-label-background]');
                const path = connector(captionSvg,id);
                const box = bg?.getBBox(), points = path && pathPoints(path);
                const onLine = box && points?.slice(1).some((p,i) => {
                  const q = points[i], cx = box.x + box.width / 2, cy = box.y + box.height / 2;
                  return Math.abs((cx-q.x)*(p.y-q.y)-(cy-q.y)*(p.x-q.x)) < .1 &&
                    cx >= Math.min(p.x,q.x)-.1 && cx <= Math.max(p.x,q.x)+.1 &&
                    cy >= Math.min(p.y,q.y)-.1 && cy <= Math.max(p.y,q.y)+.1;
                });
                return {box,onLine,opacity:Number(bg?.getAttribute('fill-opacity'))};
              });
              const captionsOnSeparateLines = captionBoxes.every(item => item.onLine && item.opacity > 0 && item.opacity < 1) &&
                (captionBoxes[0].box.y + captionBoxes[0].box.height <= captionBoxes[1].box.y ||
                 captionBoxes[1].box.y + captionBoxes[1].box.height <= captionBoxes[0].box.y ||
                 captionBoxes[0].box.x + captionBoxes[0].box.width <= captionBoxes[1].box.x ||
                 captionBoxes[1].box.x + captionBoxes[1].box.width <= captionBoxes[0].box.x);

              const obstacle = {title:'人工布局下的遮挡',layout:'network',nodes:[
                {id:'left',label:'甲方',type:'subject',x:80,y:260}, {id:'block',label:'其他主体',type:'subject',x:370,y:260},
                {id:'right',label:'乙方',type:'subject',x:665,y:260},
              ],edges:[{id:'detour',from:'left',to:'right',label:'通知交付'}]};
              const obstacleSvg = show(obstacle,{presentation:'connections'}).svg;
              const detour = connector(obstacleSvg,'detour');
              const blocker = obstacleSvg.querySelector('[data-diagram-id="block"] rect').getBBox();
              const avoids = (points, box) => points.slice(1).every((end,index) => {
                const start = points[index];
                const steps = Math.ceil(Math.hypot(end.x - start.x,end.y - start.y));
                for (let step = 0; step <= steps; step++) {
                  const x = start.x + (end.x - start.x) * step / steps;
                  const y = start.y + (end.y - start.y) * step / steps;
                  if (x > box.x && x < box.x + box.width && y > box.y && y < box.y + box.height) return false;
                }
                return true;
              });
              const blockedEdgeGetsSafeDetour = pathPoints(detour).length > 2 && !detour.getAttribute('d').includes('Q') &&
                avoids(pathPoints(detour),blocker);
              const stacked = {title:'同列节点的独立连线',layout:'network',nodes:['source','block','near','far']
                .map((id,index) => ({id,label:`样例节点 ${index + 1}`,x:130,y:180 + index * 180})),edges:[
                {id:'nearby',from:'source',to:'near',label:'第一项关系'},
                {id:'farther',from:'source',to:'far',label:'第二项关系'},
              ]};
              const stackedSvg = show(stacked,{presentation:'connections'}).svg;
              const verticalSegments = path => {
                const points = pathPoints(path);
                return points.slice(1).flatMap((end,index) => {
                  const start = points[index];
                  return close(start.x,end.x) ? [{x:start.x,min:Math.min(start.y,end.y),max:Math.max(start.y,end.y)}] : [];
                });
              };
              const [nearby,farther] = stacked.edges.map(edge => verticalSegments(connector(stackedSvg,edge.id)));
              const independentDetours = nearby.length > 0 && farther.length > 0 && nearby.every(a =>
                farther.every(b => !close(a.x,b.x) || Math.min(a.max,b.max) - Math.max(a.min,b.min) <= 8));
              const longParallelRunsHaveSpacing = nearby.every(a => farther.every(b =>
                Math.min(a.max,b.max) - Math.max(a.min,b.min) <= 26 || Math.abs(a.x-b.x) >= 18 - .001));
              const overlap = show({...obstacle,nodes:[obstacle.nodes[0],{...obstacle.nodes[2],x:80,y:260}]},
                {presentation:'connections'}).svg;
              const blockedRelation = edgeGroup(overlap,'detour');
              const blockedRelationRemainsEditable = !connector(overlap,'detour') && overlap.textContent.includes('其余关系') &&
                blockedRelation?.getAttribute('tabindex') === '0' &&
                ['甲方', '乙方', '通知交付'].every(part => blockedRelation.textContent.includes(part));
              const selfLoop = show({...obstacle,nodes:[obstacle.nodes[0]],edges:[{id:'loop',from:'left',to:'left',label:'内部分工'}]},
                {presentation:'connections'}).svg;
              const loop = connector(selfLoop,'loop');
              const selfLoopRetainsDirection = pathPoints(loop).length > 2 && !loop.getAttribute('d').includes('Q') && heads(selfLoop,'loop') === 1;

              const spacedLabel = show({title:'斜线旁的独立关系',layout:'network',nodes:[
                {id:'a',label:'申请人',type:'subject',x:80,y:200}, {id:'b',label:'受领人',type:'subject',x:900,y:820},
                {id:'c',label:'付款人',type:'subject',x:80,y:680}, {id:'d',label:'代收人',type:'subject',x:450,y:680},
              ],edges:[{id:'diagonal',from:'a',to:'b'},{id:'labeled',from:'c',to:'d',label:'代收款项'}]}, {presentation:'connections'}).svg;
              const textBesideDiagonal = edgeGroup(spacedLabel,'labeled')?.querySelector('text');
              const diagonal = connector(spacedLabel,'diagonal');
              const labelBox = textBesideDiagonal?.getBBox(), diagonalBox = diagonal?.getBBox();
              const diagonalLabelHasRoom = orthogonal(diagonal) && orthogonal(connector(spacedLabel,'labeled')) &&
                textBesideDiagonal?.textContent === '代收款项' && avoids(pathPoints(diagonal),labelBox);

              const crossingFixture = {title:'关系避让',layout:'network',nodes:[
                {id:'left',label:'左',x:90,y:350}, {id:'right',label:'右',x:850,y:350},
                {id:'top',label:'上',x:460,y:180}, {id:'bottom',label:'下',x:460,y:540},
              ],edges:[{id:'horizontal',from:'left',to:'right'},{id:'vertical',from:'top',to:'bottom'}]};
              const crossing = show(crossingFixture,{presentation:'connections'}).svg;
              const reversedCrossing = show({...crossingFixture, edges:[...crossingFixture.edges].reverse()},
                {presentation:'connections'}).svg;
              const bendTotal = svg => crossingFixture.edges.reduce((sum, edge) => sum +
                Math.max(0, pathPoints(connector(svg,edge.id)).length - 2), 0);
              const routingOrderStable = crossingFixture.edges.every(edge => connector(reversedCrossing,edge.id)) &&
                bendTotal(crossing) === bendTotal(reversedCrossing);
              const firstLine = pathPoints(connector(crossing,'horizontal'));
              const secondLine = pathPoints(connector(crossing,'vertical'));
              const properCross = (a,b,c,d) => {
                const cross = (p,q,r) => (q.x-p.x)*(r.y-p.y)-(q.y-p.y)*(r.x-p.x);
                return cross(a,b,c)*cross(a,b,d) < 0 && cross(c,d,a)*cross(c,d,b) < 0;
              };
              const crossingAvoided = firstLine.length > 1 && secondLine.length > 1 &&
                firstLine.slice(1).every((b,i) => secondLine.slice(1).every((d,j) =>
                  !properCross(firstLine[i],b,secondLine[j],d)));

              const centered = {title:'主体优先',layout:'network',nodes:[
                {id:'a',type:'subject',label:'主体甲'}, {id:'middle',type:'subject',label:'主体乙'},
                {id:'c',type:'subject',label:'主体丙'}],edges:[
                {id:'ab',from:'a',to:'middle'}, {id:'bc',from:'middle',to:'c'},
                {id:'ac',from:'a',to:'c'}, {id:'ac2',from:'a',to:'c'}]};
              const centeredGraph = show(centered,{presentation:'connections'});
              const mainLine = connector(centeredGraph.svg,'ac');
              const mainSubjectsAligned = centeredGraph.positions.get('a').y === centeredGraph.positions.get('c').y &&
                pathPoints(mainLine).length === 2 && orthogonal(mainLine);
              const elbowGraph = show({title:'简单折线',layout:'network',nodes:[
                {id:'a',label:'甲',x:80,y:200}, {id:'b',label:'乙',x:660,y:480}],
                edges:[{id:'elbow',from:'a',to:'b'}]}, {presentation:'connections'});
              const elbowPath = connector(elbowGraph.svg,'elbow');
              const singleElbowPreferred = orthogonal(elbowPath) && pathPoints(elbowPath).length === 3 &&
                elbowGraph.positions.get('a').x === 80 && elbowGraph.positions.get('b').x === 660;

              const regularGraph = count => {
                const nodes = Array.from({length:count}, (_, i) => ({id:`p${i}`, type:'subject', label:`主体${i}`}));
                nodes.push({id:'fact',type:'event',label:'相关事件'});
                const edges = Array.from({length:count}, (_, i) => ({id:`e${i}`, from:`p${i}`,to:`p${(i+1)%count}`}));
                edges.push({id:'fact-edge',from:'p0',to:'fact'});
                return show({title:'规则主体布局',layout:'network',nodes,edges}, {presentation:'connections'});
              };
              const partyCenters = (result,count) => Array.from({length:count}, (_, i) => {
                const card = result.positions.get(`p${i}`);
                return {x:card.x + card.width/2, y:card.y + card.height/2};
              });
              const triangleCenters = partyCenters(regularGraph(3),3), rectangleCenters = partyCenters(regularGraph(4),4);
              const regularSubjectLayouts = [triangleCenters,rectangleCenters].every((points,index) => {
                const xs = [...new Set(points.map(point => point.x))], ys = [...new Set(points.map(point => point.y))];
                return xs.length === 2 && ys.length === 2 &&
                  new Set(points.map(point => `${point.x},${point.y}`)).size === index + 3;
              });
              const asymmetricParties = show({title:'四主体不对称连接',layout:'network',nodes:
                ['a','b','c','d'].map(id => ({id,type:'subject',label:`主体${id}`})),edges:[
                {id:'ab1',from:'a',to:'b'}, {id:'ab2',from:'a',to:'b'},
                {id:'ac',from:'a',to:'c'}, {id:'bc',from:'b',to:'c'}, {id:'ad',from:'a',to:'d'}]},
                {presentation:'connections'});
              const asymmetricCenters = ['a','b','c','d'].map(id => {
                const node = asymmetricParties.positions.get(id);
                return `${node.x + node.width/2},${node.y + node.height/2}`;
              });
              const asymmetricRectangle = new Set(asymmetricCenters).size === 4 &&
                new Set(asymmetricCenters.map(point => point.split(',')[0])).size === 2 &&
                new Set(asymmetricCenters.map(point => point.split(',')[1])).size === 2;
              const separated = show({title:'多条关系的间距',layout:'network',nodes:[
                {id:'a',type:'subject',label:'主体甲',x:90,y:240},
                {id:'b',type:'subject',label:'主体乙',x:730,y:240}],
                edges:Array.from({length:4}, (_, i) => ({id:`r${i}`,from:'a',to:'b'}))},
                {presentation:'connections'}).svg;
              const separatedPaths = Array.from({length:4},(_,i) => pathPoints(connector(separated,`r${i}`)));
              const separatedStraightLines = separatedPaths.every(points => points.length === 2 && close(points[0].y,points[1].y)) &&
                separatedPaths.every((points,index) => separatedPaths.slice(index+1).every(other => Math.abs(points[0].y-other[0].y) >= 22));

              const stableCase = {title:'多主体案件关系',layout:'network',nodes:[
                {id:'buyer',type:'subject',label:'买受人'}, {id:'seller',type:'subject',label:'出卖人'},
                {id:'creditor',type:'subject',label:'申请人'}, {id:'asset',type:'object',label:'案涉财产'},
                {id:'ruling',type:'document',label:'执行裁定'}, {id:'issue',type:'issue',label:'执行异议条件'},
              ],edges:[
                {id:'buy',from:'buyer',to:'seller',label:'购买'}, {id:'contract',from:'buyer',to:'seller',label:'签订合同'},
                {id:'claim',from:'creditor',to:'seller',label:'建设工程纠纷'}, {id:'s',from:'creditor',to:'asset',label:'申请查封'},
                {id:'object',from:'buyer',to:'asset',label:'请求排除执行'}, {id:'judgment',from:'creditor',to:'ruling',label:'对裁定提出异议'},
                {id:'halt',from:'ruling',to:'asset',label:'中止执行'}, {id:'condition',from:'issue',to:'buyer',label:'关联条件'},
              ]};
              const stableA = show(stableCase,{presentation:'connections'});
              const stableB = show({...stableCase,nodes:[...stableCase.nodes].reverse(),edges:[...stableCase.edges].reverse()},
                {presentation:'connections'});
              const samePositions = stableCase.nodes.every(node => {
                const a = stableA.positions.get(node.id), b = stableB.positions.get(node.id);
                return a && b && close(a.x,b.x) && close(a.y,b.y);
              });
              const stableCaseReadable = samePositions && stableCase.edges.every(edge => {
                const first = edgeGroup(stableA.svg,edge.id), second = edgeGroup(stableB.svg,edge.id);
                return first && second && visibleText(first.textContent).includes(visibleText(edge.label)) &&
                  visibleText(second.textContent).includes(visibleText(edge.label));
              });

              const targetLayout = {title:'多方及共同标的',layout:'network',nodes:[
                {id:'buyer',type:'subject',label:'甲买受方'}, {id:'seller',type:'subject',label:'乙出卖方'},
                {id:'creditor',type:'subject',label:'丙申请方'}, {id:'asset',type:'object',label:'共同标的'},
                {id:'outcome',type:'outcome',label:'程序结果'}, {id:'issue',type:'issue',label:'相关请求'}],edges:[
                {id:'sale',from:'buyer',to:'seller',label:'签署协议'},
                {id:'price',from:'buyer',to:'seller',label:'支付款项'},
                {id:'notice',from:'buyer',to:'seller',label:'发出通知'},
                {id:'dispute',from:'creditor',to:'seller',label:'合同纠纷'},
                {id:'buyer-asset',from:'buyer',to:'asset',label:'主张权利'},
                {id:'creditor-asset',from:'creditor',to:'asset',label:'申请保全'},
                {id:'creditor-outcome',from:'creditor',to:'outcome',label:'提出异议'},
                {id:'outcome-asset',from:'outcome',to:'asset',label:'中止执行'},
                {id:'issue-asset',from:'issue',to:'asset',label:'相关请求'},
              ]};
              const targetA = show(targetLayout,{presentation:'connections'});
              const targetB = show({...targetLayout,nodes:[...targetLayout.nodes].reverse(),edges:[...targetLayout.edges].reverse()},
                {presentation:'connections'});
              const targetStructure = [targetA,targetB].every(view => {
                const center = id => { const p = view.positions.get(id); return {x:p.x+p.width/2,y:p.y+p.height/2}; };
                const buyer = center('buyer'), seller = center('seller'), creditor = center('creditor');
                const asset = center('asset'), result = center('outcome'), issue = center('issue');
                return close(buyer.y,seller.y) && buyer.y < creditor.y && close(creditor.y,asset.y) &&
                  asset.x > Math.min(buyer.x,seller.x) && asset.x < Math.max(buyer.x,seller.x) &&
                  result.y > creditor.y && issue.y > asset.y &&
                  targetLayout.edges.every(edge => edgeGroup(view.svg,edge.id) ||
                    view.svg.querySelector(`[data-diagram-edge-group*="${edge.id}"]`));
              });

              const sparseTarget = {...targetLayout,
                nodes:[...targetLayout.nodes,{id:'orphan',type:'contract',label:'未连接的合同'}],
                edges:targetLayout.edges.filter(edge => edge.id !== 'buyer-asset')};
              const sparseTargetView = show(sparseTarget,{presentation:'connections'});
              const sparsePositions = sparseTargetView.positions;
              const centerX = id => { const p = sparsePositions.get(id); return p.x + p.width/2; };
              const sparseAnchorReadable = centerX('asset') > Math.min(centerX('buyer'),centerX('seller')) &&
                centerX('asset') < Math.max(centerX('buyer'),centerX('seller')) &&
                sparsePositions.get('asset').y > sparsePositions.get('buyer').y &&
                sparseTargetView.svg.textContent.includes('未连接的合同');

              const arrowFixture = {title:'箭头避让',layout:'network',nodes:[
                {id:'n0',label:'节点0',x:210,y:280},{id:'n1',label:'节点1',x:810,y:540},
                {id:'n2',label:'节点2',x:960,y:410},{id:'n3',label:'节点3',x:60,y:410},
                {id:'n4',label:'节点4',x:660,y:410}],edges:[
                {id:'e0',from:'n4',to:'n1'}, {id:'e1',from:'n1',to:'n0'},
                {id:'e2',from:'n4',to:'n2'}, {id:'e3',from:'n2',to:'n3'},
                {id:'e4',from:'n3',to:'n2'}]};
              const arrowSvg = show(arrowFixture,{presentation:'connections'}).svg;
              const segmentsIntersect = (a,b,c,d) => {
                const cross = (p,q,r) => (q.x-p.x)*(r.y-p.y)-(q.y-p.y)*(r.x-p.x);
                const on = (p,q,r) => Math.abs(cross(p,q,r)) < .001 && r.x >= Math.min(p.x,q.x)-.001 &&
                  r.x <= Math.max(p.x,q.x)+.001 && r.y >= Math.min(p.y,q.y)-.001 && r.y <= Math.max(p.y,q.y)+.001;
                const x=cross(a,b,c),y=cross(a,b,d),z=cross(c,d,a),w=cross(c,d,b);
                return (x*y<0 && z*w<0) || on(a,b,c) || on(a,b,d) || on(c,d,a) || on(c,d,b);
              };
              const arrowLines = arrowFixture.edges.map(edge => ({edge,line:connector(arrowSvg,edge.id),group:edgeGroup(arrowSvg,edge.id)}))
                .filter(item => item.line);
              const arrowsAvoidOtherLines = arrowLines.length >= 3 && arrowLines.every(item => {
                const triangle = pathPoints(item.group.querySelector('path[fill]:not([fill="none"])'));
                return triangle.length === 3 && arrowLines.filter(other => other !== item).every(other => {
                  const line = pathPoints(other.line);
                  return line.slice(1).every((end,i) => triangle.every((vertex,k) =>
                    !segmentsIntersect(line[i],end,vertex,triangle[(k+1)%3])));
                });
              });

              const flowDocument = {title:'处理流程',layout:'flow',nodes:[
                {id:'start',label:'申请',kind:'terminal',type:'event'},
                {id:'review',label:'符合立案条件？',kind:'decision',type:'issue'},
                {id:'result',label:'立案',kind:'step',type:'outcome'},
              ],edges:[{id:'first',from:'start',to:'review'},{id:'second',from:'review',to:'result',label:'是'}]};
              const flow = show(flowDocument).svg;
              const flowKeepsStructure = +flow.querySelector('[data-diagram-id="start"] rect').getAttribute('rx') > 20 &&
                !!flow.querySelector('[data-diagram-id="review"] path') && !!flow.querySelector('[data-diagram-id="result"] rect[rx="8"]') &&
                flow.querySelector('[data-diagram-id="review"]').textContent.includes('争点／要件') &&
                flow.querySelector('[data-diagram-id="review"]').textContent.includes('请核对') &&
                flow.querySelectorAll('[data-diagram-kind="edge"][tabindex="0"]').length === 2;

              const nodes = Array.from({length:10}, (_, index) => ({
                id:'n' + index, label:'匿名主体' + index, detail:'关联材料与主体信息。'.repeat(13),
              }));
              const edges = Array.from({length:42}, (_, index) => ({
                id:'e' + index, from:'n' + (index % 10),
                to:'n' + ((index + Math.floor(index / 10) + 1) % 10),
                status:'claimed', label:('第' + index + '项关联关系以相关方签署的文件为准，现增加细节说明。').repeat(3),
              }));
              const network = {title:'密集关联关系',layout:'network',nodes,edges};
              const defaultNetwork = show(network);
              const defaultNetworkConnections = defaultNetwork.presentation === 'connections' && defaultNetwork.movable &&
                defaultNetwork.svg.textContent.includes('其余关系') &&
                renderer.serialize(network) === renderer.serialize(network,{presentation:'connections'});
              const networkSvg = show(network, {presentation:'connections'}).svg;
              const notesPreserveCaptions = networkSvg.textContent.includes('其余关系') && edges.every(edge => {
                  const text = [...networkSvg.querySelectorAll(`[data-diagram-kind=\"edge\"][data-diagram-id=\"${edge.id}\"]`)]
                    .map(relation => relation.textContent).join('');
                  return visibleText(text).includes(edge.label) && text.includes('一方主张');
                });
              const denseExportKeepsLabels = ['connections', 'auto'].every(presentation => {
                const markup = renderer.serialize(network, {presentation});
                const exported = new DOMParser().parseFromString(markup, 'image/svg+xml').documentElement.textContent;
                return edges.every(edge => visibleText(exported).includes(edge.label));
              });

              const denseReferencedLines = [...networkSvg.querySelectorAll('[data-diagram-kind="edge"]')].filter(group =>
                connector(networkSvg,group.getAttribute('data-diagram-id')) === group.querySelector('path[fill="none"][stroke]:not([stroke="transparent"]):not([data-diagram-outline])') &&
                /^\[\d+\]$/.test(group.textContent.trim()));
              const denseLinesStayConnected = denseReferencedLines.length > 0 && denseReferencedLines.every(group => {
                const id = group.getAttribute('data-diagram-id'), match = group.textContent.match(/\[(\d+)\]/);
                const edge = edges.find(item => item.id === id);
                const siblings = [...networkSvg.querySelectorAll(`[data-diagram-kind="edge"][data-diagram-id="${id}"]`)];
                return !!edge && siblings.some(item => item !== group && item.textContent.includes(`[${match[1]}]`) &&
                  visibleText(item.textContent).includes(edge.label));
              });

              const denseLabelBoxes = [...networkSvg.querySelectorAll('[data-edge-label-background]')].map(item => item.getBBox());
              const denseLabelsDoNotOverlap = denseLabelBoxes.every((box,i) => denseLabelBoxes.slice(i+1).every(other =>
                box.x + box.width <= other.x || other.x + other.width <= box.x ||
                box.y + box.height <= other.y || other.y + other.height <= box.y));

              const largePairs = [[5,7],[4,7],[5,8],[0,2],[6,7],[0,6],[0,5],[0,4],
                [3,8],[2,7],[4,5],[1,5],[0,7],[1,3],[3,7],[3,6]];
              const largeRepeats = [1,3,3,2,1,2,1,3,3,2,2,1,3,3,2,2];
              const largeTrialFixture = {title:'大图文字试排',layout:'network',nodes:
                Array.from({length:9},(_,i) => ({id:`n${i}`,type:'subject',label:`主体${i}`,
                  x:80+(i%3)*390,y:150+Math.floor(i/3)*180})),edges:largePairs.map(([a,b],i) => ({
                    id:`e${i}`,from:`n${a}`,to:`n${b}`,label:(`合同履行事实举证说明${i}`).repeat(largeRepeats[i])}))};
              const beforeLargeTrial = JSON.stringify(largeTrialFixture);
              const largeTrialView = show(largeTrialFixture,{presentation:'connections'}).svg;
              const largeInline = largeTrialFixture.edges.filter(edge => {
                const group = edgeGroup(largeTrialView,edge.id);
                return !!connector(largeTrialView,edge.id) && visibleText(group.textContent).includes(edge.label);
              });
              const largeTrialCaptions = largeInline.length >= 9 && JSON.stringify(largeTrialFixture) === beforeLargeTrial &&
                largeTrialFixture.edges.every(edge => visibleText(largeTrialView.textContent).includes(edge.label));

              const longEdgeLabel = '示例说明文字'.repeat(50);
              const longEdgeFixture = {title:'长说明关系',layout:'network',nodes:[
                {id:'a',type:'subject',label:'关联方甲',x:80,y:210},
                {id:'b',type:'subject',label:'关联方乙',x:760,y:210}],edges:[
                {id:'long',from:'a',to:'b',label:longEdgeLabel}]};
              const longEdgeSvg = show(longEdgeFixture,{presentation:'connections'}).svg;
              const longEdge = edgeGroup(longEdgeSvg,'long');
              const reference = longEdge.textContent.match(/\[(\d+)\]/)?.[1];
              const retainedLineWithCaption = !!connector(longEdgeSvg,'long') && !!reference &&
                visibleText(longEdgeSvg.textContent).includes(longEdgeLabel) &&
                longEdgeSvg.textContent.includes(`[${reference}]`) && longEdge.getAttribute('tabindex') === '0' &&
                visibleText(new DOMParser().parseFromString(renderer.serialize(longEdgeFixture,{presentation:'connections'}),
                  'image/svg+xml').documentElement.textContent).includes(longEdgeLabel);

              const nameA = '甲方名称'.repeat(10), nameB = '乙方名称'.repeat(10);
              const originalCaption = `${nameA}向${nameB}未支付2025年1月1日到期的100元`;
              const shortFixture = {title:'完整关系说明',layout:'network',nodes:[
                {id:'a',type:'subject',label:nameA,x:80,y:210},
                {id:'b',type:'subject',label:nameB,x:760,y:210}],
                edges:[{id:'e',from:'a',to:'b',label:originalCaption,status:'claimed',source_ids:['s1']}],
                sources:[{id:'s1',path:'匿名付款记录.pdf',locator:'第 1 页',quote:originalCaption}]};
              const fixtureBefore = JSON.stringify(shortFixture);
              const shortOptions = {presentation:'connections',citationIndex:{items:[{label:'付款关系',numbers:[1]}],
                sources:[{number:1,label:'匿名付款记录.pdf',locator:'第 1 页'}],indexedRows:[]}};
              const shortSvg = show(shortFixture,shortOptions).svg;
              const shortGroup = edgeGroup(shortSvg,'e');
              const shortLines = [...shortSvg.querySelectorAll('[data-diagram-kind="edge"][data-diagram-id="e"]')];
              const shortExport = new DOMParser().parseFromString(renderer.serialize(shortFixture,shortOptions),'image/svg+xml');
              const safeCaptionShortening = visibleText(shortGroup.textContent).includes('向对方未支付2025年1月1日到期的100元') &&
                shortGroup.textContent.includes('一方主张') && !/\[\d+\]/.test(shortGroup.textContent) &&
                shortSvg.textContent.includes('连线完整说明') && shortLines.some(group => visibleText(group.textContent).includes(originalCaption)) &&
                shortGroup.getAttribute('aria-label').includes(originalCaption) && shortGroup.getAttribute('tabindex') === '0' &&
                visibleText(shortExport.documentElement.textContent).includes(originalCaption) &&
                shortExport.documentElement.textContent.includes('匿名付款记录.pdf') && JSON.stringify(shortFixture) === fixtureBefore;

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
              const lanes = show(litigation, {presentation:'relations'});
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
              const compact = {...semantic, edges:semantic.edges.slice(0,2).map(edge =>
                ({...edge, label:'这条关系需要逐字保留相关条件与意见归属。'.repeat(6)}))};
              const longLabelsStayReadable = show(compact, {presentation:'relations'}).presentation === 'relations' &&
                show(compact, {presentation:'connections'}).svg.textContent.includes('其余关系');
              const contractDispute = {title:'设备交付争议',subtitle:'请求交付验收设备',layout:'network',nodes:[
                {id:'supplier',type:'subject',label:'示例自动化系统工程有限公司',status:'uncertain',
                  detail:'原告；补充协议中约定由受托单位代表其核对交接清单，具体审核内容仍待核实。',source_ids:['ref']},
                {id:'buyer',type:'subject',label:'示例设备采购有限公司',status:'claimed',
                  detail:'被告；主张只收到部分设备，通知已经按约发出。'},
                {id:'storage',type:'subject',label:'示例仓储受托服务有限公司',detail:'第三人'},
                {id:'request',type:'issue',label:'请求交付验收设备',status:'claimed'},
                {id:'equipment',type:'object',label:'样品生产线验收设备',status:'uncertain',
                  detail:'设备清单同时包含配件及安装资料，最终交收日期待核。'},
                {id:'issue',type:'issue',label:'交付数量争议',status:'disputed'},
              ], edges:[
                {id:'delivery',from:'supplier',to:'buyer',direction:'forward',status:'claimed',source_ids:['ref'],
                  label:'供方主张已依照补充协议完成交付并发出移交通知，具体货物规格、数量、交付地点及接收人员需要与书面签收回单核对'},
                {id:'storage-report',from:'buyer',to:'storage',direction:'both',status:'disputed',
                  label:'保管方称设备已按清单移交，接收方称清单不完整且对移交日期有异议，实际交接时间及验收结论仍然需要复核'},
                {id:'request-edge',from:'supplier',to:'request',direction:'forward',label:'提出交付请求'},
                {id:'asset-edge',from:'storage',to:'equipment',direction:'forward',status:'uncertain',label:'约定保管'},
                {id:'dispute-edge',from:'equipment',to:'issue',direction:'none',label:'同一验收事项'},
              ], sources:[{id:'ref',path:'匿名交接单.pdf',locator:'第 2 页',quote:'依照补充协议完成交付并发出移交通知'}]};
              const placedDispute = {...contractDispute,nodes:contractDispute.nodes.map((node, index) => ({
                ...node, x:75 + index % 3 * 304, y:208 + Math.floor(index / 3) * 166,
              }))};
              const storedDispute = JSON.stringify(placedDispute);
              const readableDispute = [contractDispute, placedDispute].every(diagram => {
                const view = show(diagram, {showUncertain:true,presentation:'relations'});
                const rows = [...view.svg.querySelectorAll('[data-diagram-lane]')];
                const supplierName = rows[0]?.querySelector('[data-diagram-id="supplier"] text');
                return view.presentation === 'relations' && !view.movable && !view.positions.size &&
                  !/\[\d+\]/.test(view.svg.textContent) && !view.svg.textContent.includes('连线说明') &&
                  supplierName?.lastElementChild?.textContent.endsWith('有限公司') &&
                  rows.length === diagram.edges.length && rows.every((row, index) => {
                    const relation = diagram.edges[index];
                    const items = [...row.querySelectorAll('[data-diagram-id]')];
                    return items.map(item => item.getAttribute('data-diagram-id')).join(',') ===
                      [relation.from, relation.id, relation.to].join(',') &&
                      visibleText(items[1].textContent).includes(visibleText(relation.label)) &&
                      heads(row, relation.id) === [1,2,1,1,0][index];
                  }) &&
                  rows[0].querySelector('[data-diagram-id="delivery"]').textContent.includes('一方主张') &&
                  rows[1].querySelector('[data-diagram-id="storage-report"]').textContent.includes('存在争议') &&
                  rows[3].querySelector('[data-diagram-id="asset-edge"]').textContent.includes('待核实');
              });
              const placedConnections = show(placedDispute, {presentation:'connections',showUncertain:true});
              const supplierCard = placedConnections.svg.querySelector('[data-diagram-id="supplier"]:not([data-diagram-note])');
              const supplierNote = placedConnections.svg.querySelector('[data-diagram-note][data-diagram-id="supplier"]');
              const placedExport = new DOMParser().parseFromString(
                renderer.serialize(placedDispute, {presentation:'connections'}), 'image/svg+xml');
              const compactNodesKeepDetails = supplierCard.textContent.includes('原告') && supplierCard.textContent.includes('待核实') &&
                !supplierCard.textContent.includes('主体') && !supplierCard.textContent.includes('补充协议') &&
                visibleText(supplierNote.textContent).includes(visibleText(contractDispute.nodes[0].detail)) &&
                visibleText(placedExport.documentElement.textContent).includes(visibleText(contractDispute.nodes[0].detail));
              const explicitDiagramPreservesPositions = placedConnections.movable &&
                placedDispute.nodes.every(node => placedConnections.positions.get(node.id).x === node.x &&
                  placedConnections.positions.get(node.id).y === node.y) && JSON.stringify(placedDispute) === storedDispute;
              const sparseManual = show({...placedDispute,nodes:placedDispute.nodes.slice(0,3),
                edges:[{id:'handover',from:'supplier',to:'buyer',direction:'forward',label:'移交'}]});
              const partyRequest = '诉讼请求 · 请求继续查封涉案房屋（一方主张）';
              const partyGraph = {title:'当事人及法律关系',layout:'network',nodes:[
                {id:'seller',type:'subject',label:'匿名甲公司',detail:'原告；补充说明\n' + partyRequest},
                {id:'buyer',type:'subject',label:'匿名乙方',detail:'被告\n答辩意见 · 请求驳回'},
              ],edges:[{id:'sale',from:'seller',to:'buyer',label:'商品房买卖合同关系',direction:'none'}]};
              const parties = show(partyGraph, {presentation:'connections'}).svg;
              const namedParty = parties.querySelector('[data-diagram-id="seller"]:not([data-diagram-note])');
              const partyNote = parties.querySelector('[data-diagram-id="seller"][data-diagram-note]');
              const partyRows = show(partyGraph, {presentation:'relations'}).svg;
              const rowParty = partyRows.querySelector('[data-diagram-lane] [data-diagram-id="seller"]');
              const positionsWithParty = visibleText(namedParty?.textContent || '').includes(visibleText(partyRequest)) &&
                visibleText(rowParty?.textContent || '').includes(visibleText(partyRequest)) &&
                partyNote?.textContent.includes('补充说明') && !partyNote.textContent.includes('诉讼请求') &&
                [...parties.querySelectorAll('[data-diagram-kind="edge"]')].some(edge =>
                  edge.textContent.includes('商品房买卖合同关系'));
              const fixtures = {
                network:semantic, tree:{...semantic,nodes:semantic.nodes.slice(0,2),edges:[]},
                flow:flowDocument, comparison:figures, table:figures,
                timeline:timelineDocument, periods:periodDocument,
              };
              const catalogRenders = catalog.length === 50 && new Set(catalog.map(template => template.id)).size === 50 &&
                catalog.every(({name, layout}) => {
                  const markup = renderer.serialize({...fixtures[layout], layout, title:name});
                  const chart = new DOMParser().parseFromString(markup, 'image/svg+xml');
                  return !chart.querySelector('parsererror') && chart.querySelector('title').textContent === name;
                });
              return {
                emphasisStylesRendered,
                mixedTextExport, textContained, graphemesIntact,
                citedContentsStayPublic, citedPng:await exportAsImage(citationTable,citationOptions),
                figuresReadable, catalogRenders, timelineReadable, periodsReadable, periodTicksClear, longLabelsStayReadable,
                manualStatusVisible:row.textContent.includes('人工提供'),
                keyboardTargets, movedTreeClear, movedTreeDirectionVisible, citationReadable, citationPreserved,
                blankSourceShowsRetainedReferences,
                savedPositionUnchanged:tree.positions.get('b').y === 0,
                timelineEndRetained:timeline.textContent.includes('2024-02-28'),
                markerSelectable:!!marker?.closest('[data-diagram-kind="node"]'),
                partialDateRetained, invalidDateOmitted, leapDayScaled, datedEventIsPoint,
                typesVisible, distinctShapes, graphStylesPersistInExport, blackStyleExports, alignmentMatches, leftAligned, eventTextPreserved, directionsVisible, rowsKeepTypesAndDirections,
                exportedShapesMatch, separateStartPorts, displacedEdgesStayStraight, flowKeepsStructure,
                projectStructureReadable, executionBranchesStayReadable, parallelArrowsSeparate, sameGeometryInExport, captionsOnSeparateLines, blockedEdgeGetsSafeDetour,
                blockedRelationRemainsEditable, independentDetours, longParallelRunsHaveSpacing, selfLoopRetainsDirection, diagonalLabelHasRoom, crossingAvoided, routingOrderStable, mainSubjectsAligned, singleElbowPreferred, regularSubjectLayouts, asymmetricRectangle, separatedStraightLines, stableCaseReadable, targetStructure, sparseAnchorReadable, arrowsAvoidOtherLines,
                semanticGraphExports:await exportAsImage(semantic), projectGraphExports:await exportAsImage(projectDispute,{presentation:'connections'}),
                debtGraphInline, debtExportsInline, groupedDebtRelationships, retainedLineWithCaption, safeCaptionShortening, denseLinesStayConnected, denseLabelsDoNotOverlap, largeTrialCaptions, safeGroupedRelations, unconnectedRemainsEditable, zeroConnectionsRemainEditable, weightedSpineStable, uncertainVisibility, reportedVisibility, notesPreserveCaptions, denseExportKeepsLabels, defaultNetworkConnections,
                denseGraphExports:await exportAsImage(network),
                chosenRows:lanes.presentation === 'relations' && !lanes.movable,
                relationDirectionIntact, relationTabOrder, renderedDetails,
                manualDenseIsReadable:manual.presentation === 'connections' && manual.movable,
                readableDispute, compactNodesKeepDetails, explicitDiagramPreservesPositions, positionsWithParty,
                sparseManualKeepsConnections:sparseManual.presentation === 'connections' && sparseManual.movable,
                reversibleRows:chosenLanes.presentation === 'relations' &&
                  backToConnection.movable && backToConnection.positions.get('creditor').x === 153,
                relationRowsExport:await exportAsImage(litigation, {presentation:'relations'}),
                readableDisputeExport:await exportAsImage(placedDispute),
                timelineExports:await exportAsImage(timelineDocument), periodsExport:await exportAsImage(periodDocument),
              };
            }""", catalog)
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
