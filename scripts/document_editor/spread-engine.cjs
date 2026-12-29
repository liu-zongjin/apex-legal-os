// Pinned core adapter. Never give the grid geometry to incremental layout,
// comparison or print. Only the interactive surface consumes it.
const helper=JSON.stringify(require('path').join(__dirname,'page-view.js'));
function patch(src,before,after,count=1){
  if(src.split(before).length!==count+1)throw Error('Review DOCX sheet geometry hook '+before);
  return src.replaceAll(before,()=>after);
}
exports.surface=src=>{
  src=patch(src,'let Fn=_Y(', 'const pageGrid=createPageGrid();let Fn=_Y(');
  src=patch(src,'current:()=>Re,','current:()=>pageGrid.original(Re),',2);
  src=patch(src,'bi.releaseLayout(),Re=v,Ue.resume()', 'bi.releaseLayout(),Re=pageGrid.project(v),Ue.resume()');
  src=patch(src,'Re=A.layout,A.caret','Re=pageGrid.project(A.layout),A.caret');
  src=patch(src,'Fn.finish();return Re}', 'Fn.finish();return pageGrid.original(Re)}');
  src=patch(src,'publishedLayout:()=>Re,drawingSelectionIntent:',`
    setPageColumns(count,margin){pt();Re=pageGrid.set(Re,count,margin);Ht(false)},
    publishedLayout:()=>Re,drawingSelectionIntent:`);
  src=patch(src,'function ew(e,t){','function ew(e,t){if(e.stellaGrid)return {width:e.stellaGrid.width,height:e.stellaGrid.height,pageOffsetX:new Map()};');
  src=patch(src,'return Wa({layout:t,viewport:a,overscanPages:1,pinnedPages:i})',
    'return t.stellaGrid?visibleSheets(t.stellaGrid,a,i):Wa({layout:t,viewport:a,overscanPages:1,pinnedPages:i})');
  src=patch(src,'function EJ(e,t,n){','function EJ(e,t,n,preferred){');
  src=patch(src,'revealPage(v,A){ty();let Z=Re.pages.find',
    'revealPage(v,A){ty();if(Re.stellaGrid)pageGrid.remember(v,B);let Z=Re.pages.find');
  src=patch(src,'a=o.top+o.height/2;for(let i of t.pages)','a=o.top+o.height/2;if(t.stellaGrid)return readingPage(t.stellaGrid,a,preferred);for(let i of t.pages)');
  src=patch(src,'EJ(e,Ue.preview()?.layout??Re,g$1)','EJ(e,Ue.preview()?.layout??Re,g$1,Re.stellaGrid?(pageGrid.target(B)??_g$1(We(),B.head)?.pageIndex):null)');
  for(const [layout,point,count] of [['e','t',2],['e','n',1],['o','s',2],['V.layout','T',1],['o','a',1],['J','B',1]]){
    src=patch(src,`qg$1(${layout},${point}.y)`,`sheetAt(${layout},${point}.y,${point}.x,qg$1)`,count);
  }
  for(const [layout,y,x] of [['$','j','q'],['B','Ae','ge'],['I','_','O']]){
    src=patch(src,`qg$1(${layout},${y})`,`sheetAt(${layout},${y},${x},qg$1)`);
  }
  return 'import {createPageGrid,visibleSheets,sheetAt,readingPage} from '+helper+';\n'+src;
};
exports.layout=src=>{
  src=patch(src,'Vk(e,t.y)','sheetAt(e,t.y,t.x,Vk)',2);
  src=patch(src,'a??Vk(r,n)','a??sheetAt(r,n,t,Vk)');
  return 'import {sheetAt} from '+helper+';\n'+src;
};
