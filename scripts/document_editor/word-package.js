// Package operations that are independent of the renderer. Never mutate an
// open original or the bytes of a version already handed back to the host.
import {unzipSync,zipSync,strFromU8,strToU8} from 'fflate';
const W='http://schemas.openxmlformats.org/wordprocessingml/2006/main';
const R='http://schemas.openxmlformats.org/officeDocument/2006/relationships';
const main='word/document.xml', relPath='word/_rels/document.xml.rels';
const all=(root,name)=>[...root.getElementsByTagNameNS(W,name)];
const val=(el,key='id')=>el.getAttributeNS(W,key);
const normalized=s=>s.replace(/[\s\u200b\ufeff]/g,'');
const content=p=>all(p,'t').map(t=>t.textContent).join('');
const first=(parent,tag)=>Array.from(parent.children).find(n=>n.localName===tag);
const commentPart=/^word\/(?:comments[^/]*|people)\.xml$/i;
function part(bytes,start){
  const doc=new DOMParser().parseFromString(bytes?strFromU8(bytes):'<w:'+start+' xmlns:w="'+W+'"/>','application/xml');
  if(doc.querySelector('parsererror')||doc.doctype)throw Error('文档部件无法读取。');
  return doc;
}
function add(parent,tag,attrs={},before=null){
  const el=parent.ownerDocument.createElementNS(W,'w:'+tag);
  for(const [name,v] of Object.entries(attrs))el.setAttributeNS(W,'w:'+name,String(v));
  parent.insertBefore(el,before);
  return el;
}
function write(doc){return strToU8(new XMLSerializer().serializeToString(doc))}
function textRun(p,text,old,deleted=false){
  const r=add(p,'r');
  if(old)r.append(old.cloneNode(true));
  const node=add(r,deleted?'delText':'t');
  node.setAttributeNS('http://www.w3.org/XML/1998/namespace','xml:space','preserve');
  node.textContent=text;
  return r;
}
function ensurePart(files,kind){
  const path='word/'+kind+'.xml';
  if(files[path])return part(files[path]);
  const types=part(files['[Content_Types].xml']),rels=files[relPath]?part(files[relPath]):
    new DOMParser().parseFromString('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>','application/xml');
  function append(doc,tag,attrs){
    const root=doc.documentElement,child=doc.createElementNS(root.namespaceURI,tag);
    for(const [k,v] of Object.entries(attrs))child.setAttribute(k,v);
    root.append(child);
  }
  append(types,'Override',{PartName:'/'+path,ContentType:'application/vnd.openxmlformats-officedocument.wordprocessingml.'+kind+'+xml'});
  append(rels,'Relationship',{Id:'rId'+crypto.randomUUID().replaceAll('-',''),Type:R+'/'+kind,Target:kind+'.xml'});
  files[relPath]=write(rels);
  files['[Content_Types].xml']=write(types);
  return part(null,kind);
}
function nextId(items,key='id'){
  return 1+items.reduce((m,n)=>Math.max(m,Number(val(n,key))||0),0);
}
function stripComments(files){
  for(const path of Object.keys(files)){
    if(commentPart.test(path)||/^word\/_rels\/(comments[^/]*|people)\.xml.rels$/i.test(path)){delete files[path];continue}
    if(!/\.xml$|\.rels$/i.test(path))continue;
    if(!/comment|people|person/i.test(strFromU8(files[path])))continue;
    const doc=part(files[path]);
    let changed=false;
    for(const tag of ['commentRangeStart','commentRangeEnd','commentReference'])for(const n of all(doc,tag)){n.remove();changed=true}
    for(const n of [...doc.documentElement.children]){
      if((n.localName==='Relationship'&&/\/(comments[^/]*|people|person)$/i.test(n.getAttribute('Type')))||
         (n.localName==='Override'&&commentPart.test(n.getAttribute('PartName').slice(1)))){n.remove();changed=true}
    }
    if(changed)files[path]=write(doc);
  }
}
function rangeOf(paras,quote,anchor){
  if(!quote)return null;
  const hits=[];
  for(const [index,p] of paras.entries()){
    const text=content(p);
    let start=text.indexOf(quote);
    while(start>=0){
      const before=normalized(text.slice(0,start)),after=normalized(text.slice(start+quote.length));
      const score=Number(index===anchor?.block_index)+2*Number(!!before&&anchor?.prefix?.endsWith(before.slice(-40)))+
        2*Number(!!after&&anchor?.suffix?.startsWith(after.slice(0,40)))+Number(before.length===anchor?.block_start);
      hits.push({p,start,end:start+quote.length,score});
      start=text.indexOf(quote,start+1);
    }
  }
  hits.sort((a,b)=>b.score-a.score);
  return hits.length>1&&hits[0].score===hits[1].score?null:hits[0];
}
// A run may contain fields or a drawing. Refuse to split such a run.
function boundary(p,offset){
  let at=0;
  for(const run of Array.from(p.children)){
    const text=content(run);
    if(!text)continue;
    if(at===offset)return run;
    if(at+text.length>offset){
      if(run.localName!=='r'||[...run.children].some(n=>!['rPr','t'].includes(n.localName)))throw Error('选区涉及域或对象，请选择普通文字。');
      const props=first(run,'rPr');
      const left=textRun(p,text.slice(0,offset-at),props),right=textRun(p,text.slice(offset-at),props);
      run.replaceWith(left,right);
      return right;
    }
    at+=text.length;
    if(at===offset)return run.nextSibling;
  }
  if(offset!==at)throw Error('原文位置已变化。');
  return null;
}
function annotate(files,doc,notes){
  if(!notes.length)return 0;
  const comments=ensurePart(files,'comments'),paras=all(doc,'p');
  let id=nextId(all(comments,'comment')),detached=0;
  for(const note of notes){
    const quote=note.selected_text||'';
    const target=rangeOf(paras,quote,note.selection_anchor);
    let p=target?.p||paras[0],a=null,b=null;
    if(!p)throw Error('没有可附加批注的段落。');
    let detachedText='';
    if(target){
      try{b=boundary(p,target.end);a=boundary(p,target.start)}
      catch{a=b=null}
    }
    if(!a&&quote){detached++;detachedText='原文未定位 · '+quote+'\n'}
    if(a){add(p,'commentRangeStart',{id},a);add(p,'commentRangeEnd',{id},b)}
    const r=add(p,'r',{},b);add(r,'commentReference',{id});
    const item=add(comments.documentElement,'comment',{id,author:note.author||'Stella',date:note.created_at||new Date().toISOString()});
    for(const line of (detachedText+note.content).split(/\r?\n/))textRun(add(item,'p'),line);
    id++;
  }
  files['word/comments.xml']=write(comments);
  return detached;
}
export function exportDocument(bytes,notes,include){
  if(include&&!notes.length)return {bytes,detached:0};
  const files=unzipSync(bytes);
  let detached=0;
  if(!include)stripComments(files);
  else{
    const doc=part(files[main]),known=new Map(readReview(files,doc).comments.map(c=>[c.key,c.content.trim()]));
    // Keep the author's original comment. An edited personal note is distinct.
    const extra=notes.filter(n=>known.get(n.selection_anchor?.word_comment)!==n.content.trim());
    if(!extra.length)return {bytes,detached:0};
    detached=annotate(files,doc,extra);
    files[main]=write(doc);
  }
  return {bytes:zipSync(files,{level:3}),detached};
}
function readReview(files,doc){
  const active=new Set(),quotes=new Map();
  for(const n of doc.getElementsByTagNameNS(W,'*')){
    if(n.localName==='commentRangeStart'){active.add(val(n));quotes.set(val(n),'')}
    if(n.localName==='commentRangeEnd')active.delete(val(n));
    if(n.localName==='t')for(const id of active)quotes.set(id,quotes.get(id)+n.textContent);
  }
  const comments=files['word/comments.xml']?all(part(files['word/comments.xml']),'comment').map(n=>({
    key:val(n),author:val(n,'author'),content:all(n,'p').map(content).join('\n'),selected_text:quotes.get(val(n))||'',created_at:val(n,'date')
  })):[];
  const changes=[...doc.getElementsByTagNameNS(W,'*')].filter(n=>
    ['ins','del'].includes(n.localName)&&n.parentNode.localName==='p'&&[...n.children].every(r=>r.localName==='r')
  ).map((n,i)=>({node:n,key:i,author:val(n,'author'),action:n.localName==='del'?'删除':'插入',content:n.textContent}));
  return {comments,changes};
}
export async function reviewData(ed){
  const snap=ed.save(),expected=ed.getDocumentHandle(),files=unzipSync(new Uint8Array(await snap));
  const doc=part(files[main]);
  return {...readReview(files,doc),expected};
}
function selectedParagraphs(ed,doc,initial){
  const range=ed.getSelectionRange();
  if(!initial||!range)throw Error('请将光标放在正文段落内。');
  // A selection change does not increment the document revision. Check both
  // endpoints after serialization, even if the editor gives us a fresh object.
  if(['anchor','head'].some(k=>initial[k].blockId!==range[k].blockId||initial[k].offset!==range[k].offset))
    throw Error('选区已变化，请重新选择正文段落。');
  const list=ed.getParagraphs().filter(p=>p.blockId.includes('/word/document.xml'));
  const pos=[range.anchor,range.head].map(q=>list.findIndex(p=>p.blockId===q.blockId)).sort((a,b)=>a-b);
  // A drag through a paragraph mark can end at offset zero in the next paragraph.
  if(pos[1]>pos[0]&&[range.anchor,range.head].some(p=>p.blockId===list[pos[1]]?.blockId&&p.offset===0))pos[1]--;
  const paras=all(doc,'p'),result=paras.slice(pos[0],pos[1]+1);
  if(pos[0]<0||!result.length||result.some((p,i)=>content(p)!==list[pos[0]+i]?.acceptedText))throw Error('无法准确定位该段，请避开域、图片和嵌套对象。');
  return result;
}
async function mutate(ed,fn,expected){
  const snapshot=ed.save(),handle=ed.getDocumentHandle();
  if(expected&&(handle.loadId!==expected.loadId||handle.revision!==expected.revision))throw Error('文档已更新，请刷新审阅列表。');
  const files=unzipSync(new Uint8Array(await snapshot)),doc=part(files[main]);
  fn(files,doc);
  files[main]=write(doc);
  const result=ed.exec({type:'replaceDocument',docx:zipSync(files,{level:3}),expected:handle});
  if(!result.ok)throw Error('文档已变化或当前无法修改，请重新选择。');
}
export const addComment=(ed,note,expected)=>mutate(ed,(files,doc)=>{
  if(annotate(files,doc,[note]))throw Error('无法唯一定位原文，请扩大选区。');
},expected);
export const resolveChange=(ed,index,accept,expected)=>mutate(ed,(files,doc)=>{
  const {changes}=readReview(files,doc);
  for(const {node,key} of changes){
    if(index!==null&&index!==key)continue;
    if((node.localName==='ins')!==accept){node.remove();continue}
    for(const t of all(node,'delText')){const value=add(t.parentNode,'t');value.textContent=t.textContent;
      value.setAttributeNS('http://www.w3.org/XML/1998/namespace','xml:space','preserve');t.replaceWith(value)}
    node.replaceWith(...node.childNodes);
  }
},expected);
export function revise(ed,original,replacement,expected){
  return mutate(ed,(files,doc)=>{
    const hit=rangeOf(all(doc,'p'),original.selected_text,original.selection_anchor);
    if(!hit)throw Error('无法准确定位，请重新选取一段文字。');
    const {p,start,end}=hit;
    const b=boundary(p,end),a=boundary(p,start),runs=[];
    for(let node=a;node&&node!==b;node=node.nextSibling){
      if(node.nodeType===3&&!node.textContent.trim())continue;
      if(node.localName!=='r'||[...node.children].some(n=>!['rPr','t'].includes(n.localName)))throw Error('选区含批注、域或修订，请分段修改。');
      runs.push(node);
    }
    const id=nextId([...all(doc,'del'),...all(doc,'ins')]),meta={author:'Stella',date:new Date().toISOString()};
    const deleted=add(p,'del',{id,...meta},a);
    for(const r of runs){textRun(deleted,content(r),first(r,'rPr'),true);r.remove()}
    if(replacement)textRun(add(p,'ins',{id:id+1,...meta},b),replacement,first(runs[0],'rPr'));
  },expected);
}
export async function wordList(ed,{level,mode,bullet}){
  const range=ed.getSelectionRange();
  return mutate(ed,(files,doc)=>{
    const paragraphs=selectedParagraphs(ed,doc,range);
    const nums=ensurePart(files,'numbering'),root=nums.documentElement;
    const name=bullet?'StellaBullet'+bullet.codePointAt(0):'StellaLegal';
    let abstract=all(nums,'abstractNum').find(n=>val(first(n,'name')||n,'val')===name);
    if(!abstract){
      abstract=add(root,'abstractNum',{abstractNumId:nextId(all(nums,'abstractNum'),'abstractNumId')},first(root,'num')||null);
      add(abstract,'multiLevelType',{val:bullet?'singleLevel':'multilevel'});add(abstract,'name',{val:name});
      (bullet?[bullet]:['%1、','（%2）','%3.','（%4）']).forEach((label,i)=>{
        const lvl=add(abstract,'lvl',{ilvl:i});add(lvl,'start',{val:1});
        add(lvl,'numFmt',{val:bullet?'bullet':i<2?'chineseCounting':'decimal'});add(lvl,'suff',{val:bullet?'space':'nothing'});
        add(lvl,'lvlText',{val:label});add(lvl,'lvlJc',{val:'left'});
        const pr=add(lvl,'pPr');add(pr,'ind',{left:560*(i+1),hanging:560});
      });
    }
    const abstractNumId=val(abstract,'abstractNumId');
    let num=mode==='continue'&&all(nums,'num').reverse().find(n=>val(first(n,'abstractNumId')||n,'val')===abstractNumId);
    if(!num){
      num=add(root,'num',{numId:nextId(all(nums,'num'),'numId')});
      add(num,'abstractNumId',{val:abstractNumId});
    }
    for(const p of paragraphs){
      const pr=first(p,'pPr')||add(p,'pPr',{},p.firstChild);
      first(pr,'numPr')?.remove();
      const item=add(pr,'numPr',{},[...pr.children].find(n=>!['pStyle','keepNext','keepLines','pageBreakBefore','framePr','widowControl'].includes(n.localName))||null);
      add(item,'ilvl',{val:['one','two','three','four'].indexOf(level)});add(item,'numId',{val:val(num,'numId')});
    }
    files['word/numbering.xml']=write(nums);
  });
}

// pBdr is a container of edges, not a scalar paragraph setting. Keep
// unrelated edges intact and write them in CT_PBdr order.
export function paragraphBorders(ed,edge){
  const range=ed.getSelectionRange();
  return mutate(ed,(_,doc)=>{
    for(const p of selectedParagraphs(ed,doc,range)){
      const pr=first(p,'pPr')||add(p,'pPr',{},p.firstChild);
      const border=first(pr,'pBdr')||add(pr,'pBdr',{},[...pr.children].find(n=>
        !['pStyle','keepNext','keepLines','pageBreakBefore','framePr','widowControl','numPr','suppressLineNumbers'].includes(n.localName))||null);
      const sides=['top','left','bottom','right','between','bar'];
      for(const side of sides){
        if(edge===side||['all','outside','none'].includes(edge)){
          first(border,side)?.remove();
          const line=edge!=='none'&&side!=='bar'&&(side!=='between'||edge==='all');
          add(border,side,line?{val:'single',sz:4,space:1,color:'auto'}:{val:'nil'},
            [...border.children].find(n=>sides.indexOf(n.localName)>sides.indexOf(side))||null);
        }
      }
    }
  });
}
