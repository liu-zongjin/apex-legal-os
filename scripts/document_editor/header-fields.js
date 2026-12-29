import {segmentsOf} from '@docx-editor.dev/core/store';

export const positionNames={header:'页眉',footer:'页脚'};
export const variantNames={default:'常规',first:'首页',even:'偶数页'};

function variantAt(ed,index,sectionStart,opts){
  if(opts?.titlePage&&index===sectionStart)return 'first';
  if(!opts?.evenAndOddHeaders)return 'default';
  // Match the page painted by the engine after a section restarts numbering.
  const number=ed.surface.layout().pages[index]?.pageFieldSource?.pageNumber??index+1;
  return number%2===0?'even':'default';
}

// A part may be shared across sections. Its relationship alone doesn't
// identify the page where the user is working.
export function pageSlot(ed){
  const current=ed.getHeaderFooterState();
  if(current?.editing)return current;
  const index=Math.max(0,ed.getCurrentPage('caret')-1);
  const {sectionIndex,sectionStart}=ed.surface.sectionAtPage(index);
  const opts=ed.surface.session.headerFooterResolutionBySection()[sectionIndex];
  const margins=ed.surface.sectionPropertiesAt(ed.getSelectionRange()?.head.blockId)?.margins;
  return {
    sectionIndex,variant:variantAt(ed,index,sectionStart,opts),
    titlePage:opts?.titlePage,evenAndOddHeaders:opts?.evenAndOddHeaders,
    headerDistanceTwips:margins?.headerTwips,footerDistanceTwips:margins?.footerTwips
  };
}

export function openSlot(ed,apply,position,slot=pageSlot(ed)){
  const {sectionIndex}=slot;
  const opts=ed.surface.session.headerFooterResolutionBySection()[sectionIndex];
  const current=Math.max(0,ed.getCurrentPage('caret')-1);
  const count=ed.getTotalPages();
  // Only scan for a matching sheet on explicit section/variant navigation.
  // Do not switch away from the current occurrence of a shared part.
  let pageIndex,variant;
  for(let i=-1;i<count;i++){
    const index=i===-1?current:i;
    const page=ed.surface.sectionAtPage(index);
    if(page.sectionIndex!==sectionIndex)continue;
    const kind=variantAt(ed,index,page.sectionStart,opts);
    if(slot.variant&&kind!==slot.variant)continue;
    pageIndex=index;variant=kind;
    break;
  }
  if(pageIndex==null)throw Error('本节暂时没有对应的页面，请选择其他页眉页脚。');
  apply('editHeaderFooter',{position,sectionIndex,variant});
  const active=ed.getHeaderFooterState();
  // The same rId can be painted in several sections. Retarget the sheet
  // explicitly when the engine opened the first occurrence of that part.
  if(active?.rId&&ed.getCurrentPage('caret')-1!==pageIndex){
    if(!ed.surface.enterHeaderFooter({kind:position,rId:active.rId,pageIndex,sectionIndex,variant})){
      throw Error('未能定位到目标页。');
    }
  }
  requestAnimationFrame(()=>{
    const band=document.querySelector('#mount [data-page-index="'+pageIndex+'"] [data-docx-hf-active]');
    const view=band?.closest('.docx-editor__scroll-container');
    if(!view)return;
    const rect=band.getBoundingClientRect(),bounds=view.getBoundingClientRect();
    if(rect.top<bounds.top+34||rect.bottom>bounds.bottom-8){
      view.scrollBy(0,position==='header'?rect.top-bounds.top-70:rect.bottom-bounds.bottom+16);
    }
  });
}

function walk(node,visit){
  visit(node);
  for(const child of node.children||[])walk(child,visit);
}
const attr=(node,name)=>node.attributes?.find(a=>a.localName===name)?.value;
function fieldCodes(paragraph){
  const codes=new Map();
  let start=null,depth=0;
  walk(paragraph,n=>{
    if(n.localName==='fldSimple'&&!depth)codes.set(n,attr(n,'instr')||'');
    if(n.localName==='fldChar'){
      const type=attr(n,'fldCharType');
      if(type==='begin'){
        if(depth===0){start=n;codes.set(start,'')}
        else if(start){codes.delete(start);start=null}
        depth++;
      }else if(type==='separate')start=null;
      else if(type==='end'){start=null;depth=Math.max(0,depth-1)}
    }
    if(start&&n.localName==='instrText')codes.set(start,codes.get(start)+n.children.map(c=>c.value||'').join(''));
  });
  return codes;
}

// Target a PAGE atom, never the numeral painted on screen or another field
// such as PAGEREF. Only consume punctuation from a recognized two-field pair.
export function pageNumberRange(ed){
  const scope=ed.surface.activeScope();
  if(scope.kind!=='headerFooter')return null;
  const part=ed.surface.session.partFor(scope);
  if(!part)return null;
  const caret=ed.getSelectionRange()?.head;
  const ranges=[];
  walk(part.root,p=>{
    if(p.kind!=='paragraph')return;
    const codes=fieldCodes(p);
    if(!codes.size)return;
    const fields=segmentsOf(p).filter(s=>codes.has(s.node));
    const code=s=>codes.get(s?.node)?.trim().split(/[\s\\]/)[0].toUpperCase();
    for(const [index,field] of fields.entries()){
      if(code(field)!=='PAGE')continue;
      const {text}=ed.getParagraphText(p.id);
      let {start,end}=field;
      if(text[start]!=='\ufffc'||end!==start+1)continue;
      const next=fields[index+1];
      if(['NUMPAGES','SECTIONPAGES'].includes(code(next))&&text[next.start]==='\ufffc'&&text.slice(end,next.start)===' / '){
        end=next.end;
      }else if(code(next)==='NUMPAGES'&&text[next.start]==='\ufffc'){
        const sep=text.slice(end,next.start);
        if(sep===' of ')end=next.end;
        if(sep==='页，共'&&text[start-1]==='第'&&text[next.end]==='页'){
          start--;end=next.end+1;
        }
      }
      if(start===field.start&&end===field.end){
        if(text[start-1]==='第'&&text[end]==='页'){start--;end++}
        else if(start>=2&&['– ','— '].includes(text.slice(start-2,start))&&text.slice(end,end+2)===' '+text[start-2]){
          start-=2;end+=2;
        }
      }
      ranges.push({scope,anchor:{blockId:p.id,offset:start},head:{blockId:p.id,offset:end}});
    }
  });
  if(ranges.length<2)return ranges[0]||null;
  const local=ranges.filter(r=>r.anchor.blockId===caret?.blockId);
  if(local.length===1)return local[0];
  const adjacent=local.filter(r=>r.anchor.offset<=caret.offset&&caret.offset<=r.head.offset);
  return adjacent.length===1?adjacent[0]:null;
}
