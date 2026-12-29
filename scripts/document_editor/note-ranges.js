import noteQuoteReplaced from '../../frontend/app-source/note-quote-context.js';

// Reader anchors count UTF-16 units after removing whitespace. The Word model
// also has object placeholders and tracked deletions that the reader omits.
const chars=/[^\s\u200b-\u200d\ufeff\ufffc]+/g;
export const compact=value=>String(value||'').match(chars)?.join('')||'';

export function noteIndex(texts){
  const blocks=[],chunks=[];
  let length=0;
  for(const text of texts){
    const chunk=compact(text);
    blocks.push({text,start:length,end:length+chunk.length});
    chunks.push(chunk);
    length+=chunk.length;
  }
  const body=chunks.join('');
  function point(offset){
    let lo=0,hi=blocks.length;
    while(lo<hi){
      const mid=(lo+hi)>>>1;
      if(blocks[mid].end<=offset)lo=mid+1;
      else hi=mid;
    }
    const block=blocks[lo];
    let local=offset-block.start;
    for(const run of block.text.matchAll(chars)){
      if(local<run[0].length)return {index:lo,offset:run.index+local};
      local-=run[0].length;
    }
  }
  // Prefer context after edits. A block index alone does not distinguish
  // identical phrases within the same paragraph. Never guess a tied hit.
  function locate(note){
    const a=note.selection_anchor||{};
    const quote=compact(a.quote)||compact(note.selected_text);
    if(!quote)return null;
    const prefix=compact(a.prefix).slice(-64),suffix=compact(a.suffix).slice(0,64);
    if(noteQuoteReplaced(body,quote,prefix,suffix,a.start))return null;
    const block=blocks[a.block_index];
    const local=block&&Number.isInteger(a.block_start)?block.start+a.block_start:-1;
    let best=-1,score=-1;
    for(let at=body.indexOf(quote);at!==-1;at=body.indexOf(quote,at+1)){
      const end=at+quote.length;
      let l=0,r=0;
      while(l<prefix.length&&body[at-l-1]===prefix[prefix.length-l-1])l++;
      while(r<suffix.length&&body[end+r]===suffix[r])r++;
      const weight=8*(l+r)+4*Number(at===a.start)+2*Number(at===local)+
        Number(!!block&&block.start<=at&&at<block.end);
      if(weight>score){score=weight;best=at}
      else if(weight===score)best=-1;
    }
    if(best<0)return null;
    const end=best+quote.length;
    return {start:best,end,first:point(best),last:point(end-1)};
  }
  return {body,blocks,locate};
}

export const bodyParagraphs=ed=>ed.getParagraphs().filter(p=>p.blockId.includes('/word/document.xml'));

export function selectedQuote(ed,multi=false){
  const range=ed.getSelectionRange();
  if(!range)return null;
  const rows=bodyParagraphs(ed);
  const [from,to]=[range.anchor,range.head].map(p=>({...p,index:rows.findIndex(row=>row.blockId===p.blockId)}))
    .sort((a,b)=>a.index-b.index||a.offset-b.offset);
  if(from.index<0||!multi&&from.index!==to.index)return null;
  const covered=rows.slice(from.index,to.index+1);
  if(covered.some(p=>p.acceptedText!==p.text))return null;
  const quote=covered.map((p,i)=>p.text.slice(i?0:from.offset,i===covered.length-1?to.offset:undefined)).join('\n');
  const clean=compact(quote);
  if(!clean)return null;
  const {blocks,body}=noteIndex(rows.map(p=>p.acceptedText));
  const offset=compact(covered[0].text.slice(0,from.offset)).length;
  const start=blocks[from.index].start+offset,end=start+clean.length;
  // Single-paragraph DOCX writes use the exact model position from the
  // current revision. The portable anchor is only for later relocation.
  return {selected_text:quote,...(!multi?{target:from}:{}),selection_anchor:{version:1,quote:clean,start,end,block_index:from.index,
    ...(covered.length===1?{block_start:offset,block_end:offset+clean.length}:{}),
    prefix:body.slice(Math.max(0,start-64),start),suffix:body.slice(end,end+64)}};
}

function rangesFor(rows,hit,key){
  const ranges=[];
  for(let i=hit.first.index;i<=hit.last.index;i++){
    const row=rows[i];
    const lo=i===hit.first.index?hit.first.offset:0;
    const hi=i===hit.last.index?hit.last.offset+1:row.acceptedText.length;
    for(const span of row.acceptedSpans){
      const left=Math.max(lo,span.acceptedStart);
      const length=Math.min(hi,span.acceptedStart+span.length)-left;
      if(length<=0)continue;
      const start=span.start+left-span.acceptedStart;
      ranges.push({blockId:row.blockId,start,length,expectedText:row.text.slice(start,start+length),key});
    }
  }
  return ranges;
}

export function linkedNotes(ed,notes,comments){
  const originals=new Map(comments.map(c=>[c.key,c]));
  const items=comments.map(c=>({key:'c'+c.key,source:c,word:true}));
  for(const n of notes){
    const original=originals.get(n.selection_anchor?.word_comment);
    if(original&&original.content.trim()===n.content.trim())continue;
    items.push({key:'n'+n.id,source:n,original});
  }
  if(!items.length)return [];
  const rows=bodyParagraphs(ed),lookup=noteIndex(rows.map(p=>p.acceptedText));
  for(const item of items){
    const hit=lookup.locate(item.original||item.source);
    item.position=hit?.start??Infinity;
    item.ranges=hit?rangesFor(rows,hit,item.key):[];
  }
  return items.sort((a,b)=>a.position-b.position).map((item,i)=>({...item,number:i+1}));
}
