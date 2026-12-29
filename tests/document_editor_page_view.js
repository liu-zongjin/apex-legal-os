const test=require('node:test');
const assert=require('node:assert/strict');
const {createPageGrid,sheetAt,visibleSheets,readingPage}=require('../scripts/document_editor/page-view.js');

function page(index,width=600,height=800){
  const y=820*index;
  const story=dy=>({box:{x:70,y:y+dy,width:460,height:12},fragments:[]});
  return {index,box:{x:0,y,width,height},contentBox:{x:70,y:y+60,width:width-140,height:height-120},
    header:story(15),footer:story(760),fragments:[],anchoredDrawings:[],
    footnotes:{...story(650),separator:story(650),notes:[story(670)],continuationNotice:story(702)},
    endnotes:{...story(720),notes:[story(724)],laterSeparators:[story(723)]}};
}

test('spreads translate absolute story and note origins without mutating layout or copying body runs',()=>{
  const grid=createPageGrid();
  const original={pages:[page(0),page(1),page(2)]};
  const initial=structuredClone(original);
  const view=grid.set(original,2);
  const p=view.pages[1];
  assert.deepEqual(p.box,{x:618,y:0,width:600,height:800});
  assert.equal(p.contentBox.x,688);
  assert.equal(p.footer.box.y,760);
  assert.equal(p.header.box.x,688);
  assert.equal(p.footnotes.notes[0].box.y,670);
  assert.equal(p.footnotes.continuationNotice.box.x,688);
  assert.equal(p.endnotes.laterSeparators[0].box.y,723);
  assert.equal(p.fragments,original.pages[1].fragments);
  assert.equal(p.anchoredDrawings,original.pages[1].anchoredDrawings);
  assert.equal(grid.original(view),original);
  assert.equal(grid.project({...original}).pages[1],p);
  assert.equal(grid.set(grid.set(view,3),1),original);
  assert.deepEqual(original,initial);
});

test('hit testing honours mixed paper sizes, row gaps and an incomplete final spread',()=>{
  const grid=createPageGrid(), original={pages:[page(0,800,600),page(1),page(2,800,600),page(3)]};
  const view=grid.set(original,3);
  assert.equal(view.pages[1].box.x,918);
  assert.equal(view.pages[3].box.y,818);
  assert.equal(view.stellaGrid.height,1618);
  assert.equal(sheetAt(view,2,80),0);
  assert.equal(sheetAt(view,790,960),1);
  assert.equal(sheetAt(view,802,1800),2);
  assert.equal(sheetAt(view,814,1800),3);
  assert.equal(sheetAt(view,2000,-10),3);
  assert.equal(sheetAt(original,40,50,(l,y)=>l.pages.length+y),44);
  assert.equal(readingPage(view.stellaGrid,500,2),3);
  assert.equal(readingPage(view.stellaGrid,1000,2),4);
});

test('long documents materialize neighbouring rows and pinned selections',()=>{
  const view=createPageGrid().set({pages:Array.from({length:1000},(_,i)=>page(i))},2);
  const visible=visibleSheets(view.stellaGrid,{top:818*320+10,height:615},[1,999]);
  assert.deepEqual([...visible],[1,999,638,639,640,641,642,643]);
});

test('deletion balloons reserve a margin per sheet without moving text within pages',()=>{
  const grid=createPageGrid(), original={pages:[page(0),page(1)]};
  const view=grid.set(original,2,156);
  assert.equal(view.pages[1].box.x,774);
  assert.equal(view.pages[1].contentBox.x,844);
  assert.equal(view.stellaGrid.width,1530);
  assert.equal(sheetAt(view,100,818),1);
  const selection={};
  grid.remember(1,selection);
  assert.equal(grid.set(view,2,0).pages[1].box.x,618);
  assert.equal(grid.target(selection),1);
  grid.set(original,3);
  assert.equal(grid.target(selection),undefined);
  assert.equal(original.pages[1].box.x,0);
});
