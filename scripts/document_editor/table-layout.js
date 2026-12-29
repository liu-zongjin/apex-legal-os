// This extension stays internal to the pinned writer. Imported JSON cannot
// request extra WML mutations through the automation API.
export const tableLayout=Symbol('Stella table layout');
export const fitLabels={
  smart:'表格智能布局',window:'根据窗口调整表格',contents:'根据内容调整表格',
  rows:'平均分布各行',columns:'平均分布各列'
};
const minimum=300;
const maximum=31680;
const twips=points=>Math.round(points*20);
const gridIndex=cell=>cell.logicalGridColumn??cell.gridColumn;

// Inactive property tabs are unmounted. Check the entered centimetres before
// rounding, or 0.529 cm would pass the writer's 300-twip minimum.
function dimension(raw,min,label){
  if(raw==null||raw==='')return null;
  const cm=Number(raw);
  if(!Number.isFinite(cm)||cm<min||cm>55.88)
    throw Error(label+'应在 '+min+' 至 55.88 厘米之间。');
  return Math.round(cm*1440/2.54);
}

// Allocate integral twips without rounding the table past the page edge.
// Freeze small columns at the writer minimum before sharing the remainder.
export function allocateWidths(total,weights){
  if(!Number.isInteger(total)||!weights.length||total<weights.length*minimum||total>maximum||
      weights.some(n=>!Number.isFinite(n)||n<=0))throw Error('表宽不足或超出范围，每列至少需要 0.53 厘米。');
  const result=weights.map(()=>minimum);
  let remaining=weights.map((_,i)=>i);
  while(remaining.length){
    const sum=remaining.reduce((s,i)=>s+weights[i],0);
    if(!Number.isFinite(sum))throw Error('列宽超出范围，请先调整表格宽度。');
    const flexible=remaining.filter(i=>weights[i]/sum>=minimum/total);
    if(flexible.length===remaining.length){
      let cumulative=0,used=0;
      for(const i of remaining){
        cumulative+=weights[i];
        const end=Math.round(cumulative/sum*total);
        result[i]=end-used;
        used=end;
      }
      break;
    }
    total-=(remaining.length-flexible.length)*minimum;
    remaining=flexible;
  }
  return result;
}

// Reuse measured runs, including the document's font metrics, at any zoom.
// Count a spanning cell once and never measure a nested table as an outer row.
function preferredWidths(fragments,count,available){
  const wants=Array(count).fill(540);
  const continued=new Map();
  for(const row of fragments)for(const cell of row.cells){
    if(cell.vMergeContinue)continue;
    let preferred=0;
    for(const block of cell.blocks){
      if(block.kind!=='paragraph'){
        preferred=Math.max(preferred,block.box?.width||0);
        continue;
      }
      // Soft wraps can disappear after resizing. Manual line breaks cannot.
      // A split paragraph carries only the last unbroken line to its next page.
      const indent=Math.max(0,block.indent?.left||0)+Math.max(0,block.indent?.right||0);
      let width=continued.get(block.paragraphId)??(block.indent?.hanging?0:Math.max(0,block.indent?.firstLine||0));
      continued.delete(block.paragraphId);
      for(const line of block.lines){
        for(const span of line.spans)width+=span.box.width;
        if(line.drawings)for(const drawing of line.drawings)width+=drawing.advanceEnd-drawing.advanceStart;
        preferred=Math.max(preferred,width+indent);
        if(line.manualBreakAfter||line.breakAfter)width=0;
      }
      if(row.hasContinuation&&block.paragraphId&&!block.paragraphEnd&&cell.blocks.at(-1)===block)
        continued.set(block.paragraphId,width);
    }
    if(!preferred)continue;
    const width=Math.min(available,twips(preferred+12))/cell.gridSpan;
    const start=gridIndex(cell);
    for(let i=start;i<start+cell.gridSpan;i++)wants[i]=Math.max(wants[i],width);
  }
  return wants;
}
const sum=widths=>widths.reduce((s,n)=>s+n,0);
function limits(selection,last,unit){
  const from=selection?.from??0,end=selection?selection.to+1:last;
  if(!Number.isInteger(from)||!Number.isInteger(end)||from<0||end>last||end<=from)
    throw Error('选区已变化，请重新选择表格区域。');
  if(unit&&end-from<2)throw Error('请至少选择两'+unit+'再平均分布。');
  return [from,end];
}

// The surface reports only the leading logical grid position for a caret.
// A merged cell targets each of its underlying rows and columns. A rectangle
// already has explicit bounds and must never be expanded to the whole table.
export function tableSizeRange({cell,selection,widths,heights,fragments}){
  let rows=selection?.rows,columns=selection?.columns;
  if(!selection){
    if(!cell)return null;
    const rowId=[...heights.keys()][cell.row];
    const anchor=fragments.find(row=>row.id===rowId)?.cells.find(c=>gridIndex(c)===cell.column);
    if(!anchor||anchor.vMergeContinue)throw Error('无法定位当前单元格，请重新选择行或列。');
    rows={from:cell.row,to:cell.row+(anchor.rowSpan??1)-1};
    columns={from:cell.column,to:cell.column+anchor.gridSpan-1};
  }
  if(!rows||!columns)throw Error('选区已变化，请重新选择表格区域。');
  limits(rows,heights.size);
  limits(columns,widths.length);
  return {rows:{...rows},columns:{...columns}};
}

export function tableGeometry(ed){
  const selected=ed.getSelectedTable(),surface=ed.surface;
  if(!selected||surface.editingMode()!=='edit')throw Error('请在编辑模式下选择表格。');
  const tableId=selected.blockId;
  const heights=new Map(),fragments=[];
  let widths,available=maximum;
  for(const page of surface.layout().pages){
    for(const fragment of page.fragments){
      if(fragment.kind!=='table'||fragment.tableId!==tableId)continue;
      const edges=fragment.columnEdges;
      widths??=edges.slice(1).map((edge,i)=>twips(edge-edges[0])-twips(edges[i]-edges[0]));
      available=Math.min(available,twips(fragment.alignmentFrame?.width??page.contentBox.width));
      // Exclude repeated headers but retain every real fragment of a split row.
      for(const row of fragment.rows)if(!row.isHeaderRepeat){
        heights.set(row.id,(heights.get(row.id)??0)+row.box.height);
        fragments.push(row);
      }
    }
  }
  if(heights.size!==selected.rowCount||widths?.length!==selected.columnCount||!widths?.length||
      fragments[0]?.isContinuation||fragments.at(-1)?.hasContinuation)
    throw Error('请等待表格排版完成。嵌套表格请使用单元格工具调整。');
  const range=ed.getTableCellSelection();
  if(range&&range.tableId!==tableId)throw Error('选区已变化，请重新选择表格区域。');
  // Page edges run left to right. The writer, selection and caret always
  // address the stored grid, which is reversed in a right-to-left table.
  if(fragments.find(row=>row.cells.length)?.cells[0].logicalGridColumn!=null)widths.reverse();
  return {tableId,available,widths,heights,fragments,selection:range,cell:selected.cell};
}

export function resizeTable(ed,mode,properties={}){
  const surface=ed.surface;
  surface.flushPendingInput();
  const geometry=tableGeometry(ed);
  const {tableId,widths,heights,fragments,available,selection}=geometry;
  const op={op:'setTableProperties',tableId};
  const layout={};
  if(mode==='properties'){
    if(properties.tableId!==tableId)throw Error('选中的表格已变化，请重新打开表格属性。');
    const width=dimension(properties.width,0.01,'表宽');
    const columnWidth=dimension(properties.columnWidth,0.53,'列宽');
    const rowHeight=dimension(properties.rowHeight,0.04,'行高');
    if(width&&columnWidth)throw Error('请分别设置整表宽度和列宽。');
    let range=selection;
    if(rowHeight||columnWidth){
      range=properties.wholeTable?null:tableSizeRange(geometry);
      // Selecting a different cell in the same table does not bump the
      // document revision. Refuse a stale target before creating any writes.
      if(properties.range&&!properties.wholeTable&&['rows','columns'].some(axis=>
        range?.[axis].from!==properties.range[axis].from||range[axis].to!==properties.range[axis].to))
        throw Error('选区已变化，请重新打开表格属性。');
    }
    if(properties.align)layout.align=properties.align;
    if(width)op.columnWidthsTwips=allocateWidths(width,widths);
    if(properties.placement)layout.placement=properties.placement;
    if(columnWidth){
      const columns=range?.columns;
      const next=widths.map((w,i)=>!columns||(i>=columns.from&&i<=columns.to)?columnWidth:w);
      if(next.some(w=>!Number.isInteger(w)||w<minimum)||sum(next)>maximum)
        throw Error('每列至少 0.53 厘米，整表宽度不超过 55.88 厘米。');
      op.columnWidthsTwips=next;
    }
    if(rowHeight){
      const rows=range?.rows;
      const ids=[...heights.keys()].slice(rows?.from??0,rows?rows.to+1:heights.size);
      layout.rows=new Map(ids.map(id=>[id,rowHeight]));
    }
    if(!Object.keys(layout).length&&!op.columnWidthsTwips)return;
  }else if(mode==='rows'){
    const subset=[...heights].slice(...limits(selection?.rows,heights.size,'行'));
    const height=Math.max(20,twips(subset.reduce((s,[,h])=>s+h,0)/subset.length));
    if(!Number.isFinite(height)||height>maximum)throw Error('选中区域的平均行高超出范围，请缩小行高后重试。');
    layout.rows=new Map(subset.map(([id])=>[id,height]));
  }else if(mode==='columns'){
    const [from,end]=limits(selection?.columns,widths.length,'列');
    const subset=widths.slice(from,end);
    widths.splice(from,subset.length,...allocateWidths(sum(subset),subset.fill(1)));
    if(sum(widths)>maximum||widths.some(w=>w<minimum))
      throw Error('未选中的列过窄或表格过宽，请先调整表宽。');
    op.columnWidthsTwips=widths;
  }else if(mode==='window'){
    op.columnWidthsTwips=allocateWidths(available,widths);
  }else if(mode==='contents'||mode==='smart'){
    const wants=preferredWidths(fragments,widths.length,available);
    const target=mode==='smart'?available:Math.min(available,Math.round(sum(wants)));
    op.columnWidthsTwips=allocateWidths(target,wants);
  }else throw Error('请选择一种表格调整方式。');
  op[tableLayout]=layout;
  const result=surface.applyAutomationOps(()=>[op],surface.storyScope());
  if(result.rejected)throw Error('无法调整此表格，请检查文档保护或合并单元格。');
}
