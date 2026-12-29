// Run with node --test tests/document_editor_table_design.js after installing scripts/document_editor dependencies.
const test = require('node:test');
const assert = require('node:assert/strict');
const {createRequire} = require('node:module');
const {readFileSync} = require('node:fs');
const path = require('node:path');

const editor = path.resolve(__dirname, '../scripts/document_editor');
const local = createRequire(path.join(editor, 'package.json'));
const {tableCellWriter} = local('./build.cjs');
const {batchTableCells, tableStyleOps, presets, stroke} = local('./table-design.js');
const {allocateWidths, resizeTable, tableLayout, tableGeometry, tableSizeRange} = local('./table-layout.js');
const {readTablePosition,placementPatch} = local('./table-position.js');
const stock = local('@docx-editor.dev/core/store');
const meta = {name:'word/document.xml', contentType:'application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml'};
let batched;

// Exercise the actual pinned ESM writer, without building the UI or touching its assets.
test.before(async () => {
  let applied = false;
  const {outputFiles} = await local('esbuild').build({
    absWorkingDir:editor, write:false, bundle:true, format:'esm',
    stdin:{resolveDir:editor,contents:"export * from '@docx-editor.dev/core/store';export {tableLayout} from './table-layout.js';"},
    plugins:[{name:'table-cells', setup(build){
      build.onLoad({filter:/chunk-LT3DWIQO\.js$/}, ({path}) => {
        applied = true;
        return {contents:tableCellWriter(readFileSync(path,'utf8'))};
      });
    }}],
  });
  assert.ok(applied);
  batched = await import('data:text/javascript;base64,'+Buffer.from(outputFiles[0].contents).toString('base64'));
});

function sample(rows, cols, merge=false){
  const grid='<w:gridCol w:w="2000"/>'.repeat(cols);
  const row=i=>'<w:tr>'+Array.from({length:cols}, (_,j)=>{
    const v=merge&&i<2&&!j?'<w:tcPr><w:vMerge w:val="'+(i?'continue':'restart')+'"/></w:tcPr>':'';
    return '<w:tc>'+v+'<w:p><w:r><w:t>Cell '+i+' '+j+'</w:t></w:r></w:p></w:tc>';
  }).join('')+'</w:tr>';
  return '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'+
    '<w:tbl><w:tblPr/><w:tblGrid>'+grid+'</w:tblGrid>'+Array.from({length:rows},(_,i)=>row(i)).join('')+
    '</w:tbl></w:body></w:document>';
}

function tableOf(part){
  return part.root.children[0].children[0];
}

// Supply the same point-based fragments and zero-based selection bounds as the surface.
function row(id,height,flags={}){
  return {id,box:{height},cells:[],...flags};
}
function page(rows,columnEdges=[0,100,200],frame){
  return {contentBox:{width:500},fragments:[{kind:'table',tableId:'table',rows,columnEdges,
    alignmentFrame:frame?{alignment:'center',width:frame}:undefined}]};
}
function layout(pages,rowCount,selection=null,cell=null){
  const ops=[];
  const surface={
    flushPendingInput(){}, editingMode:()=>'edit', storyScope:()=>({kind:'body'}), layout:()=>({pages}),
    applyAutomationOps(build){ops.push(...build());return {committed:true,rejected:false}},
  };
  const ed={surface,getTableCellSelection:()=>selection,getSelectedTable:()=>({
    blockId:'table',rowCount,columnCount:pages[0].fragments[0].columnEdges.length-1,cell
  })};
  return {ops,range:()=>tableSizeRange(tableGeometry(ed)),run(mode,properties){resizeTable(ed,mode,properties);return ops.at(-1)}};
}
test('split rows retain their height and content across pages, excluding repeated headers', () => {
  const cell=(width,continued)=>({gridColumn:0,gridSpan:1,blocks:[{
    kind:'paragraph',paragraphId:'p1',paragraphEnd:!continued,lines:[{spans:[{box:{width}}]}]
  }]});
  const pages=[
    page([row('header',30),row('a',20,{hasContinuation:true,cells:[cell(20,true)]})]),
    page([row('header',30,{isHeaderRepeat:true,cells:[cell(450,false)]}),
      row('a',80,{isContinuation:true,cells:[cell(190,false)]}),row('b',20)])
  ];
  const {run}=layout(pages,3,{tableId:'table',rows:{from:1,to:2}});
  assert.deepEqual([...run('rows')[tableLayout].rows],[['a',1200],['b',1200]]);
  assert.deepEqual(run('contents').columnWidthsTwips,[4440,540]);
  assert.deepEqual(run('smart').columnWidthsTwips,[8916,1084]);
  assert.throws(()=>layout([pages[0]],2).run('contents'),/等待/);
});
test('fit uses inline drawing advances, soft vs hard line breaks, and the containing text column', () => {
  const line=width=>({spans:[{box:{width}}]});
  const para=(gridColumn,lines)=>({gridColumn,gridSpan:1,blocks:[{kind:'paragraph',lines}]});
  const cells=[
    para(0,[{spans:[],drawings:[{advanceStart:25,advanceEnd:205}]}]),
    para(1,[{...line(130),manualBreakAfter:true},line(90),line(20)])
  ];
  const {run}=layout([page([row('a',40,{cells})])],1);
  assert.deepEqual(run('contents').columnWidthsTwips,[3840,2840]);
  const columns=layout([page([row('a',40,{cells})],[0,50,200],240)],1);
  assert.deepEqual(columns.run('window').columnWidthsTwips,[1200,3600]);
  assert.equal(columns.run('smart').columnWidthsTwips.reduce((a,b)=>a+b),4800);
});
test('distribution honors selection and never expands a single row or column into a whole-table change', () => {
  const pages=[page([row('a',20),row('b',40),row('c',90)],[0,50,130,240.05])];
  const selection={tableId:'table',rows:{from:0,to:1},columns:{from:1,to:2}};
  const {run,ops}=layout(pages,3,selection);
  assert.deepEqual([...run('rows')[tableLayout].rows],[['a',600],['b',600]]);
  assert.deepEqual(run('columns').columnWidthsTwips,[1000,1901,1900]);
  selection.rows.to=0;
  selection.columns.to=1;
  assert.throws(()=>run('rows'),/两行/);
  assert.throws(()=>run('columns'),/两列/);
  selection.tableId='another';
  assert.throws(()=>run('columns'),/选区已变化/);
  assert.equal(ops.length,2);
  assert.deepEqual(layout(pages,3).run('columns').columnWidthsTwips,[1600,1601,1600]);
});
test('width allocation retains total twips and refuses invalid proportions or unsupported row heights', () => {
  assert.deepEqual(allocateWidths(2201,[1,1,3,5]),[300,300,600,1001]);
  assert.throws(()=>allocateWidths(599,[1,2]),/表宽/);
  assert.throws(()=>allocateWidths(1000,[0,1]),/表宽/);
  assert.throws(()=>allocateWidths(1000,[Number.MAX_VALUE,Number.MAX_VALUE]),/超出范围/);
  const {run,ops}=layout([page([row('a',2000),row('b',1800)])],2);
  assert.throws(()=>run('rows'),/平均行高/);
  assert.throws(()=>run('properties',{tableId:'table',width:'60'}),/表宽/);
  assert.equal(ops.length,0);
});

test('a large multi-cell update makes one native write and retains untouched rows', () => {
  const {part}=stock.readOoxmlPart(sample(100,10),meta);
  const table=tableOf(part);
  const rows=table.children.filter(row=>row.kind==='tableRow');
  const edits=rows.slice(1).flatMap(row=>row.children.map(cell=>Object.freeze({...cell})));
  let writes=0;
  const apply=(current,id,change,opts)=>{
    writes++;
    return stock.replaceNode(current,id,change,opts);
  };
  const result=batchTableCells(part,table,edits,{},apply,()=>assert.fail('unexpected sequential writes'));
  assert.equal(result.ok,true);
  assert.equal(writes,1);
  const after=tableOf(result.part).children.filter(row=>row.kind==='tableRow');
  assert.equal(after[0],rows[0]);
  assert.equal(after[1].children[0],edits[0]);
  assert.equal(after.at(-1).children.at(-1),edits.at(-1));
});

test('gallery and reset preserve content, commit as one unit and round-trip through undo and redo', () => {
  const xml=sample(4,5);
  const store=new batched.TreeDocumentStore(batched.readOoxmlPart(xml,meta).part);
  const save=()=>batched.serializeOoxmlPart(store.part);
  for(const preset of [...presets,null]){
    const before=save(), depth=store.historyDepth;
    const ops=tableStyleOps(tableOf(store.part),4,preset);
    const result=store.transact(ctx=>{for(const op of ops)ctx.apply(op)});
    assert.ok(result.ok,result.reason);
    assert.equal(store.historyDepth,depth+1);
    const after=save();
    assert.equal(after.match(/<w:t>Cell /g).length,20);
    assert.equal(after.match(/<w:shd /g)?.length||0,preset?.header?5:0);
    if(preset?.header)assert.equal(after.split('w:fill="'+preset.header+'"').length-1,5);
    if(!preset)assert.doesNotMatch(after,/w:val="(single|double)"/);
    store.undo();
    assert.equal(save(),before);
    store.redo();
    assert.equal(save(),after);
  }
});

test('an unrepresentable header spanning rows rolls the whole style transaction back', () => {
  const store=new batched.TreeDocumentStore(batched.readOoxmlPart(sample(3,4,true),meta).part);
  const before=batched.serializeOoxmlPart(store.part);
  const ops=tableStyleOps(tableOf(store.part),3,presets.find(p=>p.rules));
  const result=store.transact(ctx=>{for(const op of ops)ctx.apply(op)});
  assert.equal(result.ok,false);
  assert.equal(store.historyDepth,0);
  assert.equal(batched.serializeOoxmlPart(store.part),before);
});

test('batching preserves native XML, dirty cells, rejections and single-cell edits', () => {
  const basic=sample(3,4);
  const nested=basic.replace('<w:p>','<w:tbl><w:tblGrid><w:gridCol w:w="1"/></w:tblGrid><w:tr><w:tc><w:p/></w:tc></w:tr></w:tbl><w:p>');
  for(const xml of [basic,sample(3,4,true),nested,basic.replaceAll('w:','wp:').replace('xmlns:w=','xmlns:wp=')]){
    let a=stock.readOoxmlPart(xml,meta).part,b=batched.readOoxmlPart(xml,meta).part;
    const table=tableOf(a),tableId=table.id;
    const ids=table.children.filter(r=>r.kind==='tableRow').flatMap(r=>r.children.map(c=>c.id));
    function compare(op){
      const before=stock.applyTreeOp(a,op),after=batched.applyTreeOp(b,op);
      assert.equal(after.ok,before.ok);
      if(!before.ok){
        assert.equal(after.reason,before.reason);
        return;
      }
      a=before.part;
      b=after.part;
      assert.deepEqual(after.effect,before.effect);
      assert.equal(batched.serializeOoxmlPart(b),stock.serializeOoxmlPart(a));
    }
    for(const preset of [...presets,null]){
      for(const op of tableStyleOps(table,3,preset))compare(op);
    }
    for(const cellIds of [ids,ids.slice(0,4),ids.slice(0,1),ids.slice(0,-1),['unknown']]){
      for(const alignment of ['center','bottom','top'])compare({op:'setTableCellVerticalAlignment',tableId,cellIds,alignment});
      for(const scope of ['inner','inside','outside','top','left','right','bottom','all']){
        compare({op:'setTableCellBorders',tableId,cellIds,scope,spec:stroke('254A75',8,'double')});
      }
      compare({op:'setTableCellBorders',tableId,cellIds,scope:'none',target:'all'});
      for(const color of [{kind:'hex',value:'CCAAFF'},null])compare({op:'setTableCellFill',tableId,cellIds,color});
    }
  }
});

test('floating placement survives re-open, offset switches, undo and return to inline flow', () => {
  const xml=sample(3,2,true).replace('<w:tblPr/>','<w:tblPr><w:tblInd w:type="dxa" w:w="171"/></w:tblPr>');
  const store=new batched.TreeDocumentStore(batched.readOoxmlPart(xml,meta).part);
  const save=()=>batched.serializeOoxmlPart(store.part);
  const initial=save();
  const change=fields=>{
    const table=tableOf(store.part),before=readTablePosition(table);
    const placement=placementPatch(before,{...before,...fields});
    const result=store.transact(ctx=>ctx.apply({op:'setTableProperties',tableId:table.id,
      [batched.tableLayout]:{placement}}));
    assert.ok(result.ok,result.reason);
    const reopened=readTablePosition(tableOf(batched.readOoxmlPart(save(),meta).part));
    for(const [key,value] of Object.entries(fields))assert.equal(reopened[key],value,key);
    assert.equal(placementPatch(reopened,{...reopened}),undefined);
  };
  change({wrap:true,xMode:'center',xAnchor:'page',yAnchor:'text',y:'-1.27',overlap:false,
    leftFromText:'0.45',rightFromText:'1',topFromText:'0.2',bottomFromText:'0.3',caption:'表格 & 姓名',description:'测试'});
  const floating=save();
  assert.match(floating,/w:tblpY="-720"/);
  assert.match(floating,/w:tblOverlap w:val="never"/);
  assert.match(floating,/w:w="171"/);
  assert.equal(store.historyDepth,1);
  store.undo();assert.equal(save(),initial);
  store.redo();assert.equal(save(),floating);
  change({xMode:'offset',x:'2.54',yMode:'bottom',yAnchor:'margin'});
  assert.doesNotMatch(save(),/w:tblpXSpec=|w:tblpY=/);
  assert.match(save(),/w:tblpX="1440"/);
  change({wrap:false,indent:'0.7',caption:'',description:''});
  assert.doesNotMatch(save(),/w:tblpPr|w:tblOverlap|w:tblCaption|w:tblDescription/);
  assert.match(save(),/w:w="397"/);
  assert.equal(save().match(/<w:t>Cell /g).length,6);
});

test('placement validates distances and preserves unedited imported attributes', () => {
  const xml=sample(2,2).replace('<w:tblPr/>',
    '<w:tblPr><w:tblpPr w:tblpX="123" w:tblpY="17" w:leftFromText="89"/></w:tblPr>');
  const {part}=batched.readOoxmlPart(xml,meta);
  const table=tableOf(part),before=readTablePosition(table);
  for(const invalid of [{x:'NaN'},{x:'-56'},{y:''},{topFromText:'-1'},{xAnchor:'unknown'}])
    assert.throws(()=>placementPatch(before,{...before,...invalid}));
  const placement=placementPatch(before,{...before,leftFromText:'1'});
  assert.deepEqual(placement,{floating:{leftFromText:'567'}});
  const result=batched.applyTreeOp(part,{op:'setTableProperties',tableId:table.id,[batched.tableLayout]:{placement}});
  assert.ok(result.ok,result.reason);
  const saved=batched.serializeOoxmlPart(result.part);
  assert.match(saved,/w:tblpX="123"/);
  assert.match(saved,/w:tblpY="17"/);
  assert.match(saved,/w:leftFromText="567"/);
});

test('selected rows, columns and placement are changed in one operation', () => {
  const pages=[page([row('a',30),row('b',40),row('c',30)])];
  const target=layout(pages,3,{tableId:'table',rows:{from:1,to:2},columns:{from:0,to:0}});
  const op=target.run('properties',{tableId:'table',columnWidth:'2.54',rowHeight:'1.27',placement:{indent:'5'}});
  assert.deepEqual([...op[tableLayout].rows],[['b',720],['c',720]]);
  assert.deepEqual(op.columnWidthsTwips,[1440,2000]);
  assert.deepEqual(op[tableLayout].placement,{indent:'5'});
  assert.equal(target.ops.length,1);
  assert.throws(()=>target.run('properties',{tableId:'table',columnWidth:'0.2'}));
  assert.throws(()=>target.run('properties',{tableId:'table',columnWidth:'1',width:'12'}));
});

test('sizes are checked in centimetres before rounding, including values from inactive tabs', () => {
  const target=layout([page([row('a',30)],[0,100])],1);
  const set=fields=>target.run('properties',{tableId:'table',wholeTable:true,...fields});
  for(const fields of [{rowHeight:'0.036'},{columnWidth:'0.529'},{width:'55.8801'},
    {columnWidth:'55.8801'},{rowHeight:'55.8801'},{rowHeight:'1e'}]){
    assert.throws(()=>set({...fields,placement:{caption:'not committed'}}),/厘米/);
  }
  set({width:'',rowHeight:'',columnWidth:null});
  assert.equal(target.ops.length,0);
  const op=set({rowHeight:'0.04',columnWidth:'0.53'});
  assert.equal(op[tableLayout].rows.get('a'),23);
  assert.deepEqual(op.columnWidthsTwips,[300]);
  assert.deepEqual(set({width:'55.88'}).columnWidthsTwips,[31680]);
});

test('setting a column fixes the visible widths and undo recovers the original percentage layout', () => {
  const xml=sample(2,2).replace('<w:tblPr/>',
    '<w:tblPr><w:tblW w:type="pct" w:w="5000"/><w:tblLayout w:type="autofit"/></w:tblPr>');
  const store=new batched.TreeDocumentStore(batched.readOoxmlPart(xml,meta).part);
  const save=()=>batched.serializeOoxmlPart(store.part);
  const original=save();
  const target=layout([page([row('a',30),row('b',30)])],2,
    {tableId:'table',rows:{from:0,to:0},columns:{from:1,to:1}});
  const op=target.run('properties',{tableId:'table',columnWidth:'2.54',range:target.range()});
  const result=store.transact(ctx=>ctx.apply({...op,tableId:tableOf(store.part).id}));
  assert.ok(result.ok,result.reason);
  const fixed=save();
  assert.match(fixed,/w:tblLayout w:type="fixed"/);
  assert.match(fixed,/w:gridCol w:w="2000".*w:gridCol w:w="1440"/);
  store.undo();
  assert.equal(save(),original);
});

test('a caret inside a merged cell sizes only its grid span and refuses a moved target', () => {
  const cells=[{gridColumn:0,gridSpan:1},{gridColumn:1,gridSpan:2,rowSpan:2}];
  const pages=[page([row('a',30),row('b',40,{cells}),row('c',30)],[0,50,130,230])];
  const cell={row:1,column:1};
  const target=layout(pages,3,null,cell);
  const range=target.range();
  assert.deepEqual(range,{rows:{from:1,to:2},columns:{from:1,to:2}});
  const edit={tableId:'table',range,columnWidth:'2.54',rowHeight:'1.27'};
  const op=target.run('properties',edit);
  assert.deepEqual([...op[tableLayout].rows],[['b',720],['c',720]]);
  assert.deepEqual(op.columnWidthsTwips,[1000,1440,1440]);
  cell.column=0;
  assert.throws(()=>target.run('properties',edit),/选区已变化/);
  assert.equal(target.ops.length,1);
  const all=target.run('properties',{...edit,wholeTable:true});
  assert.deepEqual([...all[tableLayout].rows.keys()],['a','b','c']);
  assert.deepEqual(all.columnWidthsTwips,[1440,1440,1440]);
  cell.column=1;
  cells[1].gridSpan=3;
  assert.throws(()=>target.run('properties',edit),/选区已变化/);
  assert.equal(target.ops.length,2);
});

test('right-to-left tables keep unselected widths in stored grid order', () => {
  const cells=[0,1,2].map(i=>({gridColumn:2-i,logicalGridColumn:i,gridSpan:1,blocks:[]}));
  const pages=[page([row('a',30,{cells})],[0,50,130,230])];
  const target=layout(pages,1,null,{row:0,column:1});
  const op=target.run('properties',{tableId:'table',range:target.range(),columnWidth:'2.54'});
  assert.deepEqual(op.columnWidthsTwips,[2000,1440,1000]);
});

test('a live rectangle cannot broaden the saved target while the dialog is open', () => {
  const pages=[page([row('a',30),row('b',30)])];
  const selection={tableId:'table',rows:{from:0,to:0},columns:{from:1,to:1}};
  const target=layout(pages,2,selection);
  const range=target.range();
  selection.rows.to=1;
  assert.throws(()=>target.run('properties',{tableId:'table',range,rowHeight:'1.27'}),/选区已变化/);
  assert.equal(target.ops.length,0);
});
