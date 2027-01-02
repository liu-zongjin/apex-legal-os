// Only the editing surface needs optical corrections. DOCX offsets, line
// breaking, pagination and the print painter must keep the original metrics.
const han=/\p{Script=Han}/u;
const contextual=/[“”‘’]|[、。！？，；：）】》」』〉〕］][、。！？，；：（）【】《》「」『』〈〉〔〕［］]/u;
const contexts=new WeakMap();

function plain(span){
  return span?.style&&typeof span.text==='string'&&!span.projected&&!span.fieldAtom&&!span.equation&&!span.unsupported&&
    !span.style.shaping&&!span.glyphOffsetPt&&span.text.length===span.range.end-span.range.start;
}

// Font substitution and synthetic weight can change every advance, even
// on a line with no paired punctuation. Cache eligibility, never pixel
// coordinates or DOM nodes. Both can change after a zoom or font load.
function geometry(line){
  let entry=contexts.get(line);
  if(!entry){
    const punctuation=line.spans.some(s=>contextual.test(s.text));
    entry={
      measure:punctuation||line.spans.some(s=>han.test(s.text)),
      pointer:!line.drawings?.length&&line.spans.every(s=>plain(s)&&!/[\t\n\r\uFFFC]/.test(s.text)),
      track:punctuation
    };
    contexts.set(line,entry);
  }
  return entry;
}

function matches(node,line,head){
  if(node?.nodeType!==3)return false;
  const run=node.parentElement;
  return run?.matches('.layout-run-text[data-start]')&&run.childNodes.length===1&&
    run.dataset.paragraphId===head.paragraphId&&run.closest('[data-line-id]')?.dataset.lineId===line.id&&
    !run.closest('[data-docx-field],[contenteditable="false"]')&&
    Number(run.dataset.end)-Number(run.dataset.start)===node.length&&
    line.spans.some(s=>s.range.start===Number(run.dataset.start)&&s.text===node.data&&plain(s));
}

function renderedX(host,line,head,resolve){
  const row=host.querySelector('[data-line-id="'+CSS.escape(line.id)+'"]');
  const point=row&&resolve(row,head);
  if(!matches(point?.node,line,head))return;
  const {node,offset}=point;
  if(offset+Number(node.parentElement.dataset.start)!==head.offset)return;
  const range=host.ownerDocument.createRange();
  // A collapsed WebKit range can round the last advance to a whole pixel.
  range.setStart(node,offset===node.length?0:offset);
  range.setEnd(node,offset);
  const rect=range.getBoundingClientRect();
  if(rect.height>0)return rect.right-host.getBoundingClientRect().left-host.clientLeft;
}

// One CSS-pixel stem. Sit between ink edges rather than on the next glyph
// when justification or automatic Han/Latin spacing opens a gap.
export function textCaretLeft(host,line,head,left,scale,resolve){
  if(!line?.spans.length||line.drawings?.length)return left;
  const {offset}=head;
  const before=line.spans.find(s=>s.range.start<offset&&s.range.end>=offset);
  const after=line.spans.find(s=>s.range.start<=offset&&s.range.end>offset);
  if((before&&!plain(before))||(after&&!plain(after)))return left;
  const info=geometry(line);
  if(info.measure&&!host.closest('[data-zooming]')){
    const x=renderedX(host,line,head,resolve);
    if(Number.isFinite(x)){
      // Use the measured end unconditionally. Inside a run keep subpixel
      // layout precision if the browser rounded a collapsed selection.
      const shifted=Math.abs(x-left)>1;
      if(shifted)info.track=true;
      if(shifted||!after)left=x;
    }
  }
  const prev=before?.text[offset-before.range.start-1]||'';
  const next=after?.text[offset-after.range.start]||'';
  if(!han.test(prev)&&!han.test(next))return left;
  if(!before)return left-1;
  const em=before.style.fontSizePt*scale;
  const tracking=(before.style.characterSpacingPt??0)*scale;
  if(!after){
    // Negative tracking also shortens the last advance, even though there is
    // no following glyph. Leave the final bold stroke fully visible.
    return left+Math.min(em/3,Math.max(0,-tracking)+(before.style.bold?Math.min(1,em/20):0));
  }
  if(/\s/.test(prev+next)||after.wrapAdvanceBefore)return left;
  const gap=after===before?0:(after.box.x-before.box.x-before.box.width)*scale;
  if(Math.abs(gap)>em/2)return left;
  return left-0.5-Math.max(-em/4,Math.min(em/4,(gap+tracking)/2));
}

// Preserve the engine's page, cell, protection and drag rules. A browser
// position is usable only within the same plain, one-to-one text line.
export function textHit(pages,hit,x,y,line,dragging,resolve){
  if(!hit||hit.drawing||hit.contentControlId||!line)return hit;
  const info=geometry(line);
  // Check the initial click even before the line has had a caret. Repeated
  // drag events on ordinary, matching text stay on the fast layout path.
  if(!info.measure||!info.pointer||(dragging&&!info.track)||pages.closest('[data-zooming]'))return hit;
  const doc=pages.ownerDocument;
  const pos=doc.caretPositionFromPoint?.(x,y)??doc.caretRangeFromPoint?.(x,y);
  const node=pos?.offsetNode??pos?.startContainer;
  if(!matches(node,line,hit.position)||!pages.contains(node)||
      Number(node.parentElement.closest('[data-page-index]')?.dataset.pageIndex)!==hit.pageIndex)return hit;
  const offset=Number(node.parentElement.dataset.start)+(pos.offset??pos.startOffset);
  if(offset===hit.position.offset||offset<line.range.start||offset>line.range.end)return hit;
  const position={...hit.position,offset};
  const caret=resolve(position);
  if(caret?.lineId!==hit.lineId||caret.pageIndex!==hit.pageIndex)return hit;
  info.track=true;
  return {...hit,position,caret};
}
