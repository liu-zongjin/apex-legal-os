import React,{useImperativeHandle,useLayoutEffect,useMemo,useRef,useState} from 'react';
import {findOccurrences,SEARCH_MATCH_LIMIT as searchLimit,SEARCH_QUERY_MAX as queryLimit} from '@docx-editor.dev/core/store';
import {Icon} from './ribbon-icons.jsx';
import {Tick} from './paragraph-settings.jsx';
import {caretAt} from '@docx-editor.dev/core/layout';
import {confirmedFind,confirmedSubset} from './find-batch.js';
import './find-pane.css';

const marks='stellaFind',activeMark='stellaFindActive',batch=30;
const empty={hits:[],index:-1};
const scopes={all:'全文',body:'仅正文',selection:'选区'};
const sameRevision=(ed,expected)=>{
  const now=ed.getDocumentHandle();
  return expected&&expected.loadId===now.loadId&&expected.revision===now.revision;
};
function story(hit){
  if(hit.scope?.kind==='frame')return '文本框';
  const part=hit.blockId.split('#')[0];
  if(part.includes('/header'))return '页眉';
  if(part.includes('/footer'))return '页脚';
  if(part.includes('/footnotes'))return '脚注';
  if(part.includes('/endnotes'))return '尾注';
  return '正文';
}

// Keep both ends in model offsets. Distances from the outside edges stay
// constant when this pane makes shorter or longer replacements inside them.
function captureSelection(ed){
  const range=ed.getSelectionRange();
  if(range?.scope.kind!=='body')return null;
  const rows=ed.surface.session.paragraphIds();
  const [a,b]=[range.anchor,range.head].map(p=>({...p,index:rows.indexOf(p.blockId)}))
    .sort((x,y)=>x.index-y.index||x.offset-y.offset);
  if(a.index<0||a.index===b.index&&a.offset===b.offset)return null;
  return {handle:ed.getDocumentHandle(),blocks:rows.slice(a.index,b.index+1),
    a,b,tail:ed.getParagraphText(b.blockId).text.length-b.offset};
}

function findInBody(ed,query,options){
  const {matches,truncated}=ed.surface.session.findText(query,{...options,stories:'body'});
  return {hits:matches.filter(h=>!h.scope||h.scope.kind==='body'),truncated};
}

// The engine's story-wide cap must not consume the budget for a selection
// near the end of a long document. Keep whole-word context outside the edges.
function findInSelection(ed,query,options,{a,b,blocks,tail}){
  const hits=[];
  let special,truncated=false;
  for(const [i,blockId] of blocks.entries()){
    const row=ed.getParagraphText(blockId);
    if(!row)return {...empty,stale:true};
    const source=row.text,from=blockId===a.blockId?a.offset:0;
    const to=source.length-(blockId===b.blockId?tail:0);
    if(from>=to)continue;
    // Fields and special hyphens change the relation between display and
    // model offsets. A revision elsewhere in a paragraph does not.
    if(/[\u001e\u001f\u00ad\u2010\u2011\ufffc]/.test(source.slice(from,to)+query)){
      if(!special){
        const body=findInBody(ed,query,options);
        truncated=body.truncated;
        special=new Map();
        for(const hit of body.hits){
          if(!special.has(hit.blockId))special.set(hit.blockId,[]);
          special.get(hit.blockId).push(hit);
        }
      }
      for(const h of special.get(blockId)||[]){
        if(h.start>=from&&h.start+h.length<=to)hits.push(h);
      }
    }else{
      const local=findOccurrences(source,query,searchLimit+1-hits.length,{...options,from,to});
      for(const {start,length} of local.matches)hits.push({
        blockId,paragraphIndex:a.index+i,start,length,
        text:source.slice(start,start+length),contextBefore:source.slice(Math.max(0,start-16),start),
        contextAfter:source.slice(start+length,start+length+36)
      });
    }
    if(hits.length>searchLimit)return {hits:hits.slice(0,searchLimit),truncated:true};
  }
  return {hits,truncated};
}

// The search engine also returns deleted, hidden and field-result text.
// Verify the entire model range, including gaps *inside* a partial match.
function blockedReason(ed,h){
  if(h.scope?.kind==='frame')return '文本框仅供查找';
  const row=ed.getParagraphText(h.blockId);
  if(!row)return '无法核对原文';
  const end=h.start+h.length,raw=row.text.slice(h.start,end);
  const visible=raw.replaceAll('\u001e','\u2011').replaceAll('\u001f','').replace(/[\u0000-\u001f\u007f-\u009f]/g,' ');
  if(raw.includes('\ufffc')||raw!==h.text&&visible!==h.text)return '域或对象';
  if(row.text===row.acceptedText)return;
  let cursor=h.start;
  for(const span of row.acceptedSpans){
    if(span.start+span.length<=cursor)continue;
    if(span.start>cursor&&/[^\u001f]/.test(row.text.slice(cursor,Math.min(span.start,end))))return '删文或隐藏';
    cursor=span.start+span.length;
    if(cursor>=end)return;
  }
  if(cursor<end)return '删文或隐藏';
}

function pageOf(layout,hit){
  if(hit.scope&&hit.scope.kind!=='body')return;
  const caret=caretAt(layout,{paragraphId:hit.blockId,offset:hit.start});
  if(caret)return caret.pageIndex+1;
}

// A local selection may begin inside a story-wide match, or beyond the
// engine's search limit. Those addresses need reverse-order single writes.
function replaceWithin(ed,hits,text){
  const historyGroup=ed.beginHistoryGroup();
  const replacements={replaced:0,skipped:0};
  try{
    for(let i=hits.length-1;i>=0;i--){
      const match=hits[i];
      const out=ed.exec({type:'replaceMatch',match,text},{historyGroup});
      if(out.ok&&out.changed)replacements.replaced++;
      else if(out.ok||['locked','bound','unsupported'].includes(out.code))replacements.skipped++;
      else return {ok:false,replacements};
    }
  }finally{historyGroup.end()}
  return {ok:true,replacements};
}

function replaceBatch(ed,hits,query,text,options){
  if(hits.length<2||!confirmedSubset(ed.surface.session.findText(query,{...options,stories:'all'}),hits))
    return replaceWithin(ed,hits,text);
  return ed.exec({type:'replaceAllMatches',query:'',text,...options,[confirmedFind]:{query,hits}});
}

function coverage(hits){
  const counts=new Map();
  for(const h of hits){
    const label=story(h);
    counts.set(label,(counts.get(label)||0)+1);
  }
  return [...counts].map(([label,n])=>label+' '+n+' 处').join(' · ');
}

export function FindPane({ed,initial,focusTarget,returnToMatch,editingMode,display}){
  const readOnly=editingMode==='viewing'||display==='original';
  const [query,type]=useState(initial.text),[replacement,write]=useState('');
  const [options,configure]=useState({matchCase:false,wholeWord:false});
  const [scope,choose]=useState('all'),selection=useRef(null);
  const [result,set]=useState(empty),[notice,tell]=useState('');
  const [confirm,ask]=useState(false),[composing,ime]=useState(false);
  const [showReplace,expand]=useState(initial.replace);
  // null means ordinary replacement. Keep an empty set after invalidation so
  // the same click can never silently widen a chosen subset to all matches.
  const [picked,pick]=useState(null);
  const picking=picked!==null;
  const clearPicked=()=>pick(prev=>prev?.size?new Set():prev);
  const field=useRef(),substitute=useRef(),list=useRef(),timer=useRef();
  const {hits,index,truncated,stale}=result;
  useImperativeHandle(returnToMatch,()=>()=>{
    if(confirm||composing||index<0||!hits[index]||!sameRevision(ed,result.handle))return false;
    return ed.selectMatch(hits[index]).ok;
  },[ed,confirm,composing,result]);

  function scan(){
    clearTimeout(timer.current);
    const handle=ed.getDocumentHandle();
    const selected=selection.current;
    if(scope==='selection'&&!sameRevision(ed,selected?.handle))return {...empty,handle,stale:true};
    if(query.length>queryLimit)return {...empty,handle,tooLong:true};
    if(query&&scope==='selection')return {...findInSelection(ed,query,options,selected),handle,index:-1};
    if(query&&scope==='body')return {...findInBody(ed,query,options),handle,index:-1};
    const hits=query?ed.findMatches(query,options):[];
    const truncated=hits.length===searchLimit&&ed.surface.session.findText(query,{...options,stories:'all'}).truncated;
    return {hits,handle,truncated,index:-1};
  }
  function changeScope(next){
    ask(false);tell('');clearPicked();
    if(next==='selection'){
      selection.current=captureSelection(ed);
      if(scope===next)set(scan());
    }
    choose(next);
  }
  useLayoutEffect(()=>{
    const target=initial.replace&&initial.text&&substitute.current?substitute.current:field.current;
    target.focus({preventScroll:true});target.select();
  },[initial]);
  useLayoutEffect(()=>{
    focusTarget.current=replace=>{
      if(replace)expand(true);
      requestAnimationFrame(()=>{
        const input=(replace&&field.current?.value&&substitute.current?substitute:field).current;
        input?.focus();input?.select();
      });
    };
    return ()=>{focusTarget.current=null};
  },[focusTarget]);

  useLayoutEffect(()=>{
    const invalidate=()=>{
      clearTimeout(timer.current);
      ask(false);tell('');clearPicked();set(empty);
      if(!composing&&(query||scope==='selection'))timer.current=setTimeout(()=>set(scan()),90);
    };
    invalidate();
    const off=ed.on('change',invalidate);
    return ()=>{off();clearTimeout(timer.current)};
  },[ed,query,options,composing,scope,editingMode,display]);

  useLayoutEffect(()=>{
    if(!confirm)return;
    const cancel=e=>{
      if(e.key!=='Escape'||e.isComposing||e.keyCode===229||e.defaultPrevented||
          document.querySelector('#shelf:not([hidden]),dialog[open],[role=menu],.article-context-menu,#proof:not([hidden])'))return;
      e.preventDefault();e.stopPropagation();
      ask(false);
      substitute.current?.focus({preventScroll:true});
    };
    window.addEventListener('keydown',cancel,true);
    return ()=>window.removeEventListener('keydown',cancel,true);
  },[confirm]);

  useLayoutEffect(()=>{
    if(!hits.length)return;
    ed.setHighlights(marks,hits,{className:'wr-found',priority:10});
    return ()=>ed.clearHighlights(marks);
  },[ed,hits]);
  useLayoutEffect(()=>{
    if(index<0)return;
    // Moving through results must not discard and rebuild all 2,000 ranges.
    const hit=hits[index];
    ed.setHighlights(activeMark,[hit],{className:'wr-found wf-current',priority:11,activeIndex:0});
    list.current?.querySelector('[aria-current=true]')?.scrollIntoView({block:'nearest'});
    const reveal=()=>{
      const mark=document.querySelector('#mount .wf-current');
      mark?.scrollIntoView({block:'nearest',inline:'nearest'});
      return !!mark;
    };
    let frame;
    if(!reveal()){
      // Scrolling the virtualised body should not replace a user's selection.
      const page=pageOf(ed.surface.publishedLayout(),hit);
      if(page&&ed.scrollToPage(page))frame=requestAnimationFrame(reveal);
      else if(!hit.scope||hit.scope.kind==='body'){
        if(!ed.scrollToBlock(hit.blockId,{block:'centerIfNeeded'}))tell('未能跳到此处，请重新查找。');
        else frame=requestAnimationFrame(reveal);
      }else{
        const focus=document.activeElement;
        if(!ed.selectMatch(hit).ok)tell('未能跳到此处，请重新查找。');
        focus?.focus({preventScroll:true});
      }
    }
    return ()=>{cancelAnimationFrame(frame);ed.clearHighlights(activeMark)};
  },[ed,hits,index]);

  function move(by,to){
    const next=sameRevision(ed,result.handle)?result:scan();
    const count=next.hits.length;
    ask(false);tell('');
    const active=next.index;
    const jump=to!=null&&to<count?to:active<0?(by<0?count-1:0):(active+count+by)%count;
    if(count&&active>=0&&to==null&&jump!==active+by)tell(by<0?'已回到末尾':'已回到开头');
    set(!count?next:{...next,index:jump});
  }
  function key(e){
    if(composing||e.nativeEvent.isComposing||e.keyCode===229||e.altKey||e.ctrlKey||e.metaKey)return;
    if(!['Enter','ArrowUp','ArrowDown','F3'].includes(e.key))return;
    // Never allow the original Enter to reach the document after navigation.
    e.preventDefault();e.stopPropagation();
    if(e.key==='Enter'&&e.target===substitute.current&&!e.shiftKey){
      if(!e.repeat)replace(picking);
    }
    else move(e.key==='ArrowUp'||e.shiftKey?-1:1);
  }
  function replace(all){
    if(confirm&&(!all||!writable.length)||readOnly||composing)return;
    ed.surface.flushPendingInput();
    const now=ed.snapshot();
    if(!sameRevision(ed,result.handle)||now.editingMode!==editingMode||now.reviewDisplayMode!==display){
      ask(false);clearPicked();set(scan());tell('内容或审阅方式已变化，请重新核对匹配项。');return;
    }
    if(!hits.length||all&&(picking?!picked.size:truncated))return;
    if(all&&!confirm){ask(true);return}
    ask(false);
    if(!all&&index<0){move(1);tell('已定位，确认后再点替换。');return}
    const match=hits[index];
    const reason=!all&&blockedReason(ed,match);
    if(reason){tell(reason+'，请跳到下一处。');return}
    const before=all?null:ed.getParagraphText(match.blockId);
    const out=all?replaceBatch(ed,writable,query,replacement,options):
      ed.exec({type:'replaceMatch',match,text:replacement});
    if(scope==='selection')selection.current.handle=ed.getDocumentHandle();
    const {replaced}=out.replacements||{};
    const skipped=(out.replacements?.skipped||0)+excluded;
    if(!all&&!out.ok){
      tell('此处无法替换，请检查修订、域或编辑保护，或跳到下一处。');
      return;
    }
    clearPicked();
    const next=scan();
    if(!all&&next.hits.length){
      // Tracked changes may keep the deleted text in the model. Advance by
      // the actual length delta, past both that deletion and the new text.
      const after=ed.getParagraphText(match.blockId);
      const resume=before&&after?match.start+match.length+after.text.length-before.text.length:
        match.start+replacement.length;
      const later=new Set(hits.slice(index+1).map(h=>h.blockId));
      next.index=next.hits.findIndex(h=>(h.blockId===match.blockId?h.start>=resume:later.has(h.blockId))&&
        !blockedReason(ed,h));
    }
    set(next);
    substitute.current?.focus({preventScroll:true});
    if(replaced!=null)tell((out.ok?'':'操作中断，')+'已替换 '+replaced+' 处'+(skipped?'，跳过 '+skipped+' 处':'')+(replaced?'，可撤销。':'。'));
    else if(!out.ok)tell('未能全部替换，请检查修订、域或编辑保护。');
    else if(!out.changed)tell('内容未变。');
    else tell(next.index<0?'已替换，已到末尾。':'已替换一处。');
  }
  const first=Math.floor(Math.max(0,index)/batch)*batch;
  // Preflight once per confirmation, before any mutation invalidates the
  // paragraph cache. replaceMatch validates the text again when it writes.
  const targets=useMemo(()=>confirm?(picked?hits.filter(h=>picked.has(h)):hits):empty.hits,[confirm,hits,picked]);
  const writable=useMemo(()=>targets.filter(h=>!blockedReason(ed,h)),[ed,targets]);
  const excluded=targets.length-writable.length;
  const layout=hits.length?ed.surface.publishedLayout():null;
  const rows=useMemo(()=>hits.slice(first,first+batch).map(hit=>({
    hit,page:pageOf(layout,hit),blocked:blockedReason(ed,hit)
  })),[ed,hits,first,layout]);
  function chooseHit(hit,checked){
    ask(false);tell('');
    const next=new Set(picked);
    if(checked)next.add(hit);
    else next.delete(hit);
    pick(next);
  }
  return <div className="wf-pane">
    <div className="wf-scopes" role="group" aria-label="查找范围">
      {Object.entries(scopes).map(([key,label])=><button key={key} aria-pressed={scope===key}
        aria-label={label} title={key==='selection'?'锁定当前正文选区，重新选择后再点一次可更新范围':key==='body'?'不含页眉、页脚、注释和文本框':'包括页眉、页脚和注释'}
        onClick={()=>changeScope(key)}>{label}</button>)}
    </div>
    <div className="wf-search">
      <Icon name="search" size={16}/>
      <input ref={field} value={query} aria-label="查找内容" placeholder="查找内容" autoComplete="off"
        onCompositionStart={()=>ime(true)} onCompositionEnd={()=>ime(false)}
        onChange={e=>type(e.target.value)} onKeyDown={key}/>
      {query&&<button aria-label="清除查找" onClick={()=>{type('');field.current.focus()}}>×</button>}
      <button aria-label="上一个" title="上一个（Shift + Enter）" disabled={!query} onClick={()=>move(-1)}><Icon name="up" size={16}/></button>
      <button aria-label="下一个" title="下一个（Enter）" disabled={!query} onClick={()=>move(1)}><Icon name="down" size={16}/></button>
    </div>
    <div className="wf-row">
      {Object.entries({matchCase:'区分大小写',wholeWord:'全字匹配'}).map(([k,label])=>
        <Tick key={k} label={label} checked={options[k]} onChange={v=>configure({...options,[k]:v})}/>)}
      {readOnly?<span>只读</span>:<button className="wf-expand" aria-expanded={showReplace} onClick={()=>{
        expand(!showReplace);ask(false);pick(null);if(!showReplace)focusTarget.current(true);
      }}>替换<Icon name={showReplace?'up':'down'} size={14}/></button>}
    </div>
    {showReplace&&!readOnly&&<>
      <input id="wr-replacement" ref={substitute} value={replacement} aria-label="替换为" placeholder="替换为（留空将删除）"
        onCompositionStart={()=>ask(false)}
        onChange={e=>{ask(false);write(e.target.value)}} onKeyDown={key}/>
      {confirm?<div className="wf-confirm">
        <strong>{picking?'已勾选':scopes[scope]} · {replacement?'替换':'删除'} {writable.length} 处</strong>
        <span>“{query}”{replacement?' → “'+replacement+'”':' 将被删除'}</span>
        {scope==='all'&&writable.length>0&&<small>{coverage(writable)}</small>}
        {excluded>0&&<small>跳过 {excluded} 处不可替换的内容</small>}
        {editingMode==='suggesting'&&<small>修订模式下将保留修改记录</small>}
        <div className="wf-row"><button onClick={()=>ask(false)}>取消</button>
          <button className="wr-primary" disabled={!writable.length} onClick={()=>replace(true)}>确认{replacement?'替换':'删除'}</button></div>
      </div>:<div className="wf-row wf-actions">
        <button className="wf-pick" aria-pressed={picking} onClick={()=>{pick(picking?null:new Set());tell('')}}>
          {picking?'退出勾选':'勾选替换'}</button>
        {picking?<button className="wr-primary" disabled={!picked.size} onClick={()=>replace(true)}>
          {replacement?'替换':'删除'}所选（{picked.size}）</button>:<>
          <button disabled={!hits.length||truncated} onClick={()=>replace(true)}>全部替换</button>
          <button className="wr-primary" disabled={!hits.length} onClick={()=>replace(false)}>{index<0?'定位第一处':'替换'}</button>
        </>}
      </div>}
    </>}
    <div className="wf-summary" role="status" aria-atomic="true">
      <span>{stale?(selection.current?'正文已变化，请重新选中并点击「选区」。':'请先选中正文，再点「选区」锁定范围。'):
        !query?'输入关键词查找':result.tooLong?'关键词请控制在 '+queryLimit+' 个字符以内':!result.handle?'查找中…':!hits.length?(truncated?'未能完整查找':'未找到匹配项'):index<0?
        '共 '+hits.length+(truncated?'+':'')+' 处':(index+1)+' / '+hits.length+(truncated?'+':'')}</span>
      {truncated&&<span>匹配项过多，请增加关键词后再全部替换。</span>}
      {scope==='selection'&&result.handle&&!stale&&<span>已锁定原选区</span>}
      {notice&&<span>{notice}</span>}
    </div>
    <div className="wf-results" ref={list}>
      {first>0&&<button onClick={()=>move(-1,first-1)}>上一组</button>}
      {rows.map(({hit:h,page,blocked},i)=>{
        const checked=picking&&picked.has(h);
        return <div key={first+i} className="wf-hit">
          {picking&&!readOnly&&<Tick checked={checked} disabled={!!blocked}
            label={<span className="wf-hidden">选择第 {first+i+1} 处</span>} onChange={v=>chooseHit(h,v)}/>}
          <button aria-current={index===first+i} onClick={()=>move(1,first+i)}
            onDoubleClick={()=>{if(sameRevision(ed,result.handle))ed.selectMatch(h)}}>
            <small><b>{first+i+1}</b>{page?'第 '+page+' 页':story(h)} · 第 {h.paragraphIndex+1} 段
              {blocked&&<em>{blocked}</em>}</small>
            <span>{h.contextBefore?.slice(-16)}<mark>{h.text}</mark>{h.contextAfter?.slice(0,36)}</span>
            {checked&&<span className="wf-preview">{replacement?'改为 “'+replacement+'”':'删除所选文字'}</span>}
          </button>
        </div>;
      })}
      {hits.length>first+batch&&<button onClick={()=>move(1,first+batch)}>下一组</button>}
    </div>
  </div>;
}
