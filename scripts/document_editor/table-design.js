// The engine constructs all cell edits before committing any of them. Passing
// sibling replacements through its writer one by one reindexes the same part
// for every cell. Share unchanged rows and ask that writer to replace their
// common table once, retaining the engine's validation and identity handling.
export function batchTableCells(part,table,edits,options,replace,series){
  // Keep the original sequence for single edits, extra namespace writes
  // (functions), and any cells in wrappers we cannot account for directly.
  const original=()=>series(part,edits.map(edit=>typeof edit==='function'?edit:
    current=>replace(current,edit.id,edit,options)),options);
  if(edits.length<2||edits.some(cell=>cell.kind!=='tableCell'))return original();

  const pending=new Map(edits.map(cell=>[cell.id,cell]));
  if(pending.size!==edits.length)return original();
  const children=table.children.map(row=>{
    if(row.kind!=='tableRow'||!pending.size)return row;
    let cells;
    for(let i=0;i<row.children.length;i++){
      const old=row.children[i],next=pending.get(old.id);
      if(!next||old.kind!=='tableCell')continue;
      if(!cells)cells=row.children.slice();
      cells[i]=next;
      pending.delete(old.id);
    }
    return cells?Object.freeze({...row,children:Object.freeze(cells)}):row;
  });
  if(pending.size)return original();
  return replace(part,table.id,Object.freeze({...table,children:Object.freeze(children)}),options);
}

export const presets=[
  {name:'素雅网格',ink:'535B65'},
  {name:'蓝灰表头',ink:'7892AC',header:'DCE8F5'},
  {name:'经典三线',ink:'252930',rules:true},
  {name:'外粗内细',ink:'454545',frame:'single'},
  {name:'青竹表头',ink:'648D87',header:'D9EDE8'},
  {name:'暖灰表头',ink:'978775',header:'EEE6DB'},
  {name:'浅灰细框',ink:'B6BEC8',size:2},
  {name:'双线外框',ink:'545962',frame:'double'},
  {name:'朱红表头',ink:'A76156',header:'FAE5DF'}
];
export const hex=value=>({kind:'hex',value});
export const stroke=(ink,size=4,style='single')=>({style,size,color:hex(ink)});

export function tableStyleOps(table,rowCount,preset){
  const tableId=table.id;
  const rows=table.children.filter(n=>n.kind==='tableRow').map(row=>
    row.children.filter(n=>n.kind==='tableCell').map(cell=>cell.id));
  if(!rows.length||rows.length!==rowCount||rows.some(row=>!row.length)){
    throw Error('暂不支持将整表样式应用到此结构的表格。');
  }
  const cells=rows.flat();
  const ops=[];
  const border=(scope,spec,cellIds=cells)=>ops.push({op:'setTableCellBorders',tableId,cellIds,
    ...(spec?{scope,spec}:{scope:'none',target:scope})});
  const fill=(cellIds,ink)=>ops.push({op:'setTableCellFill',tableId,cellIds,color:ink?hex(ink):null});
  if(preset?.header){
    fill(rows[0],preset.header);
    if(rows.length>1)fill(cells.slice(rows[0].length),null);
  }else fill(cells,null);
  if(preset?.rules){
    border('all',null);
    border('top',stroke(preset.ink,10));
    border('bottom',stroke(preset.ink,10));
    if(rows.length>1)border('bottom',stroke(preset.ink),rows[0]);
  }else{
    border('all',preset&&stroke(preset.ink,preset.size));
    if(preset?.frame)border('outside',stroke(preset.ink,10,preset.frame));
  }
  return ops;
}
