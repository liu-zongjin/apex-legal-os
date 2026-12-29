// Package operations that are independent of the renderer. Never mutate an
// open original or the bytes of a version already handed back to the host.
import {findNode,planRevisionBatch,reviewItemKey} from '@docx-editor.dev/core/store';
import {packDocx} from './docx-zip.js';
import {unzipSync,strFromU8,strToU8} from 'fflate';
import {bodyParagraphs,compact,noteIndex} from './note-ranges.js';
const W='http://schemas.openxmlformats.org/wordprocessingml/2006/main';
const R='http://schemas.openxmlformats.org/officeDocument/2006/relationships';
const main='word/document.xml', relPath='word/_rels/document.xml.rels';
const all=(root,name)=>[...root.getElementsByTagNameNS(W,name)];
const val=(el,key='id')=>el.getAttributeNS(W,key);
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
// The panel captures the exact selection before focus moves to its textarea.
// Never use quotation similarity to decide which paragraph to modify.
function reviewRange(ed,doc,{target,selected_text:quote}){
  const rows=bodyParagraphs(ed),paras=all(doc,'p');
  const row=rows[target.index],p=paras[target.index],start=target.offset;
  const end=start+quote.length;
  if(rows.length!==paras.length||!p||row?.blockId!==target.blockId||
     content(p)!==row.text||row.text.slice(start,end)!==quote){
    throw Error('无法准确定位原文，请避开域、图片或嵌套对象后重新选择。');
  }
  return {p,start,end};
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
function annotate(files,doc,notes,exact=null){
  if(!notes.length)return 0;
  const comments=ensurePart(files,'comments'),paras=all(doc,'p');
  const lookup=exact?null:noteIndex(paras.map(content));
  let id=nextId(all(comments,'comment')),detached=0;
  for(const note of notes){
    const quote=note.selected_text||'';
    const target=lookup?.locate(note);
    const p=exact?.p??paras[target?.first.index??0],last=exact?.p??paras[target?.last.index??0];
    let a=null,b=null;
    if(!p)throw Error('没有可附加批注的段落。');
    let detachedText='';
    if(exact){
      b=boundary(p,exact.end);a=boundary(p,exact.start);
    }else if(target){
      try{b=boundary(last,target.last.offset+1);a=boundary(p,target.first.offset)}
      catch{a=b=null}
    }
    if(!a&&quote){detached++;detachedText='原文未定位 · '+quote+'\n'}
    if(a){add(p,'commentRangeStart',{id},a);add(last,'commentRangeEnd',{id},b)}
    const r=add(a?last:paras[0],'r',{},b);add(r,'commentReference',{id});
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
    const doc=part(files[main]),known=new Map(readComments(files,doc).map(c=>[c.key,c]));
    // Keep the author's original comment. An edited personal note is distinct.
    const extra=notes.flatMap(n=>{
      const source=known.get(n.selection_anchor?.word_comment);
      if(!source)return [n];
      return source.content.trim()===n.content.trim()?[]:[{...n,selection_anchor:source.selection_anchor}];
    });
    if(!extra.length)return {bytes,detached:0};
    detached=annotate(files,doc,extra);
    files[main]=write(doc);
  }
  return {bytes:packDocx(files),detached};
}
// Limit XML edits to plain runs in body or table paragraphs. A paragraph
// inside a text box, content control or another revision is not independent.
function plainStory(node){
  const p=node.parentElement;
  if(p?.namespaceURI!==W||p.localName!=='p')return false;
  let parent=p.parentElement;
  while(parent?.namespaceURI===W&&['tc','tr','tbl'].includes(parent.localName))parent=parent.parentElement;
  return parent?.namespaceURI===W&&parent.localName==='body';
}

// revise() emits an adjacent deletion and insertion in one operation. Treat
// only this signature as a pair, never infer one from similar-looking text.
function pairedDeletion(change,node){
  if(change?.action!=='删除'||!change.author||node.previousElementSibling!==change.node)return false;
  const id=val(change.node),date=val(change.node,'date');
  // A local named reviewer uses the same millisecond ISO signature as
  // revise(). Don't group imported, coarsely timestamped office changes.
  if(change.author!=='Stella'&&!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/.test(date))return false;
  return val(node,'author')===change.author&&date&&date===val(node,'date')&&
    /^\d+$/.test(id)&&String(Number(id)+1)===val(node);
}

function readComments(files,doc){
  if(!files['word/comments.xml'])return [];
  const active=new Set(),quotes=new Map(),anchors=new Map(),chunks=[];
  let offset=0;
  for(const n of doc.getElementsByTagNameNS(W,'*')){
    if(n.localName==='commentRangeStart'){
      active.add(val(n));quotes.set(val(n),'');anchors.set(val(n),{start:offset});
    }
    if(n.localName==='commentRangeEnd')active.delete(val(n));
    if(n.localName==='t'){
      const text=compact(n.textContent);
      chunks.push(text);offset+=text.length;
      for(const id of active)quotes.set(id,quotes.get(id)+n.textContent);
    }
  }
  const body=chunks.join('');
  for(const [id,anchor] of anchors){
    const start=anchor.start,end=start+compact(quotes.get(id)).length;
    Object.assign(anchor,{version:1,end,prefix:body.slice(Math.max(0,start-64),start),suffix:body.slice(end,end+64)});
  }
  return all(part(files['word/comments.xml']),'comment').map(n=>({
    selection_anchor:anchors.get(val(n)),
    key:val(n),author:val(n,'author'),content:all(n,'p').map(content).join('\n'),selected_text:quotes.get(val(n))||'',created_at:val(n,'date')
  }));
}
const addressOf=node=>({id:val(node),author:val(node,'author'),date:val(node,'date')||''});
const signature=a=>JSON.stringify([a.id,a.author||'',a.date||'']);
const unsupported='修订编号有重复或包含关联修改，请在桌面办公软件中核对。';
const staleReview='文档已更新，请刷新审阅列表。';
function readReview(doc,wanted){
  // A w:r can also contain a field, picture or object. Never treat it as
  // plain text just because its parent is a revision wrapper. Bulk decisions
  // use this same list and must leave those other revisions untouched.
  const changes=[],seen=new Set();
  let complex=false;
  for(const node of doc.getElementsByTagNameNS(W,'*')){
    if(node.localName.endsWith('PrChange')||['moveFrom','moveTo','tblGridChange','cellIns','cellDel','cellMerge'].includes(node.localName))complex=true;
    if(!['ins','del'].includes(node.localName))continue;
    // Also count sites omitted from the pane (fields, objects, nested changes).
    if(wanted){
      const id=signature(addressOf(node));
      if(wanted.has(id)){
        if(seen.has(id))throw Error(unsupported);
        seen.add(id);
      }
    }
    const removed=node.localName==='del',tag=removed?'delText':'t';
    const text=all(node,tag).map(t=>t.textContent).join('');
    if(!text||!plainStory(node)||![...node.children].every(r=>
      r.namespaceURI===W&&r.localName==='r'&&[...r.children].every(n=>
        n.namespaceURI===W&&(n.localName===tag||n.localName==='rPr'&&!first(n,'rPrChange'))))){
      complex=true;
      continue;
    }
    const last=changes.at(-1);
    if(!removed&&pairedDeletion(last,node)){
      // Locate by the insertion displayed in the final view.
      Object.assign(last,{deletedNode:last.node,before:last.content,node,action:'替换',content:text});
    }else changes.push({node,key:changes.length,author:val(node,'author'),action:removed?'删除':'插入',content:text});
  }
  return {changes,complex};
}
// Model offsets include deleted text. Verify the whole paragraph first,
// since a quote alone can occur multiple times in the same paragraph.
function locateChanges(ed,doc,changes){
  const rows=bodyParagraphs(ed),paras=all(doc,'p');
  if(rows.length!==paras.length)return;
  const keyed=new Map(changes.map(change=>[change.node,change]));
  const changed=new Set(changes.map(change=>change.node.parentNode));
  paras.forEach((p,index)=>{
    if(!changed.has(p))return;
    const row=rows[index],offsets=[];
    let text='';
    for(const n of p.getElementsByTagNameNS(W,'*')){
      if(keyed.has(n))offsets.push([keyed.get(n),text.length]);
      if(n.localName==='t'||n.localName==='delText')text+=n.textContent;
      else if(n.localName==='tab')text+='\t';
      else if(n.localName==='br'||n.localName==='cr')text+='\n';
    }
    if(row.text!==text)return;
    for(const [change,start] of offsets){
      const length=change.content.length;
      if(!length||!text.startsWith(change.content,start))continue;
      change.position={blockId:row.blockId,start,length,expectedText:change.content};
      if(change.before&&start>=change.before.length&&text.slice(start-change.before.length,start)===change.before){
        change.originalPosition={blockId:row.blockId,start:start-change.before.length,length:change.before.length,expectedText:change.before};
      }
    }
  });
}
// The two sidebar consumers never need each other's XML. Cache only
// validated text and positions for a single document revision, not ZIP
// bytes, image data or the XML tree.
const reviewCache=new WeakMap();
export async function reviewData(ed,{positions=false}={}){
  ed.surface.flushPendingInput();
  const expected=ed.getDocumentHandle(),cached=reviewCache.get(ed);
  if(cached?.expected.loadId===expected.loadId&&cached?.expected.revision===expected.revision&&
     cached.positions===positions)return cached.data;
  const files=unzipSync(new Uint8Array(await ed.save()),{
    filter:({name})=>name===main||(!positions&&name==='word/comments.xml')
  });
  const current=ed.getDocumentHandle();
  if(current.loadId!==expected.loadId||current.revision!==expected.revision)throw Error('正文已变化，请刷新列表。');
  const doc=part(files[main]);
  if(!positions){
    const data={comments:readComments(files,doc),expected};
    reviewCache.set(ed,{expected,positions,data});
    return data;
  }
  const data=readReview(doc);
  if(positions&&data.changes.length)locateChanges(ed,doc,data.changes);
  // Keep the sidebar independent of the parsed XML tree. Accept/reject reads
  // fresh nodes from the full package after checking the document handle.
  const changes=data.changes.map(({node,deletedNode,...change})=>({
    ...change,addresses:[deletedNode,node].filter(Boolean).map(addressOf)
  }));
  const result={...data,changes,expected};
  reviewCache.set(ed,{expected,positions,data:result});
  return result;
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
function checkReview(ed,expected){
  ed.surface.flushPendingInput();
  const now=ed.getDocumentHandle(),state=ed.snapshot();
  if(expected&&(now.loadId!==expected.loadId||now.revision!==expected.revision))throw Error(staleReview);
  if(state.editingMode==='viewing'||state.reviewDisplayMode==='original')throw Error('当前视图只读。');
  return now;
}
async function mutate(ed,fn,expected){
  const handle=checkReview(ed,expected),mode=ed.snapshot().editingMode;
  const snapshot=await ed.save();
  checkReview(ed,handle);
  if(ed.snapshot().editingMode!==mode)throw Error('编辑模式已变化，请重新操作。');
  const files=unzipSync(new Uint8Array(snapshot)),doc=part(files[main]);
  fn(files,doc);
  files[main]=write(doc);
  const result=ed.exec({type:'replaceDocument',docx:packDocx(files),expected:handle});
  if(!result.ok)throw Error('文档已变化或当前无法修改，请重新选择。');
}
export const addComment=(ed,note,expected)=>mutate(ed,(files,doc)=>{
  if(annotate(files,doc,[note],reviewRange(ed,doc,note)))throw Error('无法唯一定位原文，请扩大选区。');
},expected);
function resolveNode(node,accept){
  if((node.localName==='ins')!==accept){node.remove();return}
  for(const t of all(node,'delText')){
    const value=node.ownerDocument.createElementNS(W,'w:t');
    value.textContent=t.textContent;
    value.setAttributeNS('http://www.w3.org/XML/1998/namespace','xml:space','preserve');
    t.replaceWith(value);
  }
  node.replaceWith(...node.childNodes);
}
// Suggesting mode forbids replacing the document. Match only the validated
// plain-text decisions, never silently include a format, move or header edit.
function decideTracked(ed,accept,wanted,changes){
  const keys=new Set(),matched=new Set();
  for(const item of ed.surface.session.reviewItems()){
    if(item.kind!=='revision'||!['insert','delete','replace'].includes(item.revisionKind)||
       item.ranges.some(r=>r.partName!=='/word/document.xml'))continue;
    const ids=item.addresses.map(signature);
    if(!ids.some(id=>wanted.has(id)))continue;
    // One review key can cover multiple adjacent XML wrappers. The engine
    // deduplicates addresses even when both sites would be modified.
    if(item.readOnly||item.nesting||item.ranges.length!==ids.length||ids.some(id=>matched.has(id)))throw Error(unsupported);
    if(ids.some(id=>!wanted.has(id))){
      const visible=new Set(changes.flatMap(c=>c.addresses.map(signature)));
      if(ids.every(id=>visible.has(id)))throw Error('这组连续修订需一起处理。请调整筛选条件，选中整组后再接受或拒绝。');
      throw Error(unsupported);
    }
    ids.forEach(id=>matched.add(id));
    keys.add(reviewItemKey(item));
  }
  if(!keys.size||matched.size!==wanted.size)throw Error(unsupported);
  const action=accept?'accept':'reject',list=[...keys];
  // Explicit keys can pull dependent edits into the engine's batch. Refuse
  // the entire decision before committing if any site falls outside it.
  const part=ed.surface.session.part();
  const plan=planRevisionBatch(part,action,list,undefined,{explicit:true,countRemaining:false});
  if(plan.swept?.length||plan.result.skipped.length||plan.result.resolved.length!==keys.size||
     plan.result.resolved.some(r=>!keys.has(r.key)))throw Error(unsupported);
  for(const op of plan.ops){
    if(op.op!==action+'AllRevisions'||!op.siteNodeIds)throw Error(unsupported);
    for(const site of op.siteNodeIds){
      const node=findNode(part,site);
      if(!['revisionInsert','revisionDelete'].includes(node?.kind))throw Error(unsupported);
      const attr=name=>node.attributes.find(a=>a.namespaceUri===W&&a.localName===name)?.value;
      if(!matched.delete(signature({id:attr('id'),author:attr('author'),date:attr('date')})))throw Error(unsupported);
    }
  }
  if(matched.size)throw Error(unsupported);
  const result=ed.exec({type:'resolveAllReviewChanges',action,keys:list,unsupported:'fail'});
  if(!result.ok||!result.changed)throw Error('无法处理此修订，请检查文档保护或关联修订。');
}
export function resolveChange(ed,index,accept,expected,changes){
  checkReview(ed,expected);
  const selected=index===null?changes:index instanceof Set?Array.from(index,i=>changes[i]):[changes[index]];
  if(!expected||!selected.length||selected.some(c=>!c||changes[c.key]!==c))throw Error(staleReview);
  const addresses=selected.flatMap(c=>c.addresses.map(signature)),wanted=new Set(addresses);
  if(!wanted.size||wanted.size!==addresses.length)throw Error(unsupported);
  if(ed.snapshot().editingMode==='suggesting')return decideTracked(ed,accept,wanted,changes);
  return mutate(ed,(files,doc)=>{
    const fresh=readReview(doc,wanted).changes;
    if(fresh.length!==changes.length)throw Error(staleReview);
    for(const c of selected){
      const current=fresh[c.key];
      if(current?.action!==c.action||current.before!==c.before||current.content!==c.content||
         [current.deletedNode,current.node].filter(Boolean).some((n,i)=>signature(addressOf(n))!==signature(c.addresses[i])))throw Error(staleReview);
      if(current.deletedNode)resolveNode(current.deletedNode,accept);
      resolveNode(current.node,accept);
    }
  },expected);
}
export function revise(ed,original,replacement,expected){
  return mutate(ed,(files,doc)=>{
    const {p,start,end}=reviewRange(ed,doc,original);
    const b=boundary(p,end),a=boundary(p,start),runs=[];
    for(let node=a;node&&node!==b;node=node.nextSibling){
      if(node.nodeType===3&&!node.textContent.trim())continue;
      if(node.localName!=='r'||[...node.children].some(n=>!['rPr','t'].includes(n.localName)))throw Error('选区含批注、域或修订，请分段修改。');
      runs.push(node);
    }
    if(runs.map(content).join('')!==original.selected_text)throw Error('选区与原文不一致，请重新选择。');
    const id=nextId([...all(doc,'del'),...all(doc,'ins')]),meta={author:ed.getConfiguredAuthor()||'Stella',date:new Date().toISOString()};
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
