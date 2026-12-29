// All dimensions here are in document points. A spread changes the sheet
// origins only. Text, tables and drawings remain in their content coordinates.
const gap = 18;
function moveSheet(page,x,y) {
  const dx=x-page.box.x, dy=y-page.box.y;
  if(!dx&&!dy)return page;
  const move=box=>({...box,x:box.x+dx,y:box.y+dy});
  const story=item=>item&&({...item,box:move(item.box)});
  const notes=area=>area&&({...story(area),separator:story(area.separator),
    continuationNotice:story(area.continuationNotice),laterSeparators:area.laterSeparators?.map(story),
    notes:area.notes.map(story)});
  return {...page,box:move(page.box),contentBox:move(page.contentBox),header:story(page.header),
    footer:story(page.footer),footnotes:notes(page.footnotes),endnotes:notes(page.endnotes)};
}

export function createPageGrid() {
  let columns=1,lastJump,reviewWidth=0;
  const originals=new WeakMap(), sheets=new WeakMap();
  const original=layout=>originals.get(layout)??layout;
  function project(layout){
    if(columns===1||!layout.pages.length)return layout;
    const pages=[],rows=[];
    let width=0,top=0,maxHeight=0;
    for(const p of layout.pages)width=Math.max(width,p.box.width);
    const pitch=width+gap+reviewWidth;
    for(let first=0;first<layout.pages.length;first+=columns){
      const end=Math.min(first+columns,layout.pages.length);
      let height=0;
      for(let i=first;i<end;i++){
        const p=layout.pages[i], x=(i-first)*pitch+(width-p.box.width)/2;
        const old=sheets.get(p);
        const sheet=old?.box.x===x&&old.box.y===top?old:moveSheet(p,x,top);
        sheets.set(p,sheet);
        pages.push(sheet);
        height=Math.max(height,p.box.height);
      }
      maxHeight=Math.max(maxHeight,height);
      rows.push({first,end,top,bottom:top+height});
      top+=height+gap;
    }
    const stellaGrid={columns,rows,maxHeight,pitch,reviewWidth,width:pitch*columns-gap,height:top-gap};
    const result={...layout,pages,stellaGrid};
    originals.set(result,layout);
    return result;
  }
  return {
    original,project,
    set(layout,n,margin=0){
      reviewWidth=margin;
      const count=n===2||n===3?n:1;
      if(columns!==count)lastJump=undefined;
      columns=count;
      return project(original(layout));
    },
    // Going to a page scrolls without moving the caret. Prefer that sheet
    // until the selection changes, even when its neighbour shares the row.
    remember(index,selection){lastJump={index,selection}},
    target(selection){return lastJump?.selection===selection?lastJump?.index:undefined}
  };
}

// Y alone is ambiguous in a row. Snap gaps to the nearest sheet, including
// the missing column on the last row. Avoid scanning the document on drag.
function rowAt({rows},y){
  let lo=0,hi=rows.length-1;
  while(lo<hi){
    const mid=(lo+hi)>>1;
    if(y<rows[mid].bottom+gap/2)hi=mid;
    else lo=mid+1;
  }
  return lo;
}
export function sheetAt(layout,y,x,vertical){
  const grid=layout.stellaGrid;
  if(!grid)return vertical(layout,y);
  const row=grid.rows[rowAt(grid,y)];
  return Math.min(row.end-1,row.first+Math.max(0,Math.floor((x+gap/2)/grid.pitch)));
}
export function visibleSheets(grid,view,pinned){
  const start=Math.max(0,rowAt(grid,view.top)-1);
  const end=Math.min(grid.rows.length-1,rowAt(grid,view.top+view.height)+1);
  const visible=new Set(pinned);
  for(let i=grid.rows[start].first;i<grid.rows[end].end;i++)visible.add(i);
  return visible;
}
export function readingPage(grid,y,preferred){
  const row=grid.rows[rowAt(grid,y)];
  return 1+(preferred!=null&&preferred>=row.first&&preferred<row.end?preferred:row.first);
}
